"""
GHOST - Assistente pessoal por voz para Windows.

Fluxo: microfone (ativacao) -> fila de comandos -> transcrição (Whisper) -> ações locais
(automacoes) ou IA (fila de provedores gratuitos -> Gemini, com ferramentas) -> voz (edge-tts / Piper).
Este módulo junta tudo e roda o laço principal. Ponto de entrada: main().
"""
import os
import sys

# Silencia os avisos internos do MediaPipe/TensorFlow (W0000, INFO...): precisa vir antes de importá-los
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

import asyncio
import ctypes
import faulthandler
import hashlib
import io
import queue
import re
import threading
import time
import wave
from datetime import date, datetime

from ghost.nucleo import caminhos


class _LogRotativo:
    """ghost.log com limite de tamanho: passou de 2 MB, vira ghost.log.1 (guarda só 1 anterior).
    Várias threads escrevem ao mesmo tempo: a trava evita perder linhas na rotação."""
    LIMITE = 2_000_000

    def __init__(self, caminho):
        self.caminho, self._n = caminho, 0
        self._trava = threading.Lock()
        self._f = open(caminho, "a", encoding="utf-8", buffering=1)

    def write(self, texto):
        with self._trava:
            try:
                self._f.write(texto)
                self._n += 1
                if self._n % 200 == 0 and self._f.tell() > self.LIMITE:
                    self._f.close()
                    os.replace(self.caminho, self.caminho + ".1")
                    self._f = open(self.caminho, "a", encoding="utf-8", buffering=1)
            except Exception:
                pass
        return len(texto)

    def flush(self):
        with self._trava:
            try:
                self._f.flush()
            except Exception:
                pass

    def isatty(self):
        return False


class SemInternet(Exception):
    """Transcrição/voz/IA dependem da internet (a versão 8.1 não tem mais o modo local)."""


AVISO_SEM_INTERNET = "Senhor, estou sem internet no momento."
SAIDA_CONFIGURACAO = 3     # código de saída "falta configurar" (o vigia não reinicia; mostra aviso)
_mutex = None
_arq_travamentos = None


def _preparar_processo():
    """Tudo o que precisa acontecer antes de ligar microfone, câmera e IA."""
    global _mutex, _arq_travamentos
    os.chdir(caminhos.RAIZ)                      # caminhos relativos certos ao iniciar com o Windows
    movidos = caminhos.migrar()                   # versão antiga: traz dados soltos para dados/ e logs/

    # Rodando oculto (pythonw) não existe terminal: tudo vai para logs/ghost.log
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = _LogRotativo(caminhos.log("ghost.log"))

    # Travamentos dentro de bibliotecas (som, câmera, Vosk) fecham o Python sem mensagem.
    # O faulthandler grava em logs/travamentos.log ONDE foi a queda, em todas as threads.
    trav = caminhos.log("travamentos.log")
    if os.path.exists(trav) and os.path.getsize(trav) > 1_000_000:
        os.replace(trav, trav + ".1")
    _arq_travamentos = open(trav, "a", encoding="utf-8")
    _arq_travamentos.write(f"\n===== sessão iniciada em {datetime.now():%d/%m/%Y %H:%M:%S} (pid {os.getpid()}) =====\n")
    _arq_travamentos.flush()
    faulthandler.enable(file=_arq_travamentos, all_threads=True)
    print(f"\n===== GHOST iniciado em {datetime.now():%d/%m/%Y %H:%M:%S} =====")
    if movidos:
        print(f"[SISTEMA]: {movidos} arquivo(s) da versão antiga movidos para dados/ e logs/.")

    # Impede dois GHOSTs ao mesmo tempo (ex.: inicialização + execução manual)
    if os.name == "nt":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _mutex = k32.CreateMutexW(None, False, "Local\\GHOST_ASSISTENTE")
        if ctypes.get_last_error() == 183:       # ERROR_ALREADY_EXISTS
            print("[SISTEMA]: O GHOST já está em execução. Encerrando esta cópia.")
            sys.exit(0)

    sistema.configurar_dpi()


import edge_tts
import httpx
import keyboard
import soundfile as sf
import speech_recognition as sr
from google import genai
from groq import Groq

from ghost.automacao import automacoes
from ghost.ia import contexto, conversa, ferramentas, memoria, memoria_longa, pessoas, provedores, tarefas
from ghost.ia.filtro_fala import FiltroFala
from ghost.nucleo import avisos, canal, celular, hud, painel, preferencias, sistema
from ghost.servicos import alertas, guardiao, lembretes, noticias, notificacoes, rede, resumo, rotina
from ghost.voz import ativacao, som


# -------------------------------------------------------------
# 1. TRATAMENTO DE TEXTO (SÍMBOLOS E MARKDOWN)
# -------------------------------------------------------------
def limpar_texto_para_voz(texto):
    """Remove caracteres de Markdown (*, #, _, ~, `, etc.) para a voz ler limpo"""
    texto = (texto or "").replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-")
    texto_limpo = re.sub(r'[*_~`#]', '', texto)
    texto_limpo = re.sub(r'^\s*[\-\*]\s+', '', texto_limpo, flags=re.MULTILINE)
    texto_limpo = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', texto_limpo)
    texto_limpo = texto_limpo.replace('\n', ' ')
    return texto_limpo.strip()

# -------------------------------------------------------------
# 2. SISTEMA DE FALA NEURAL MASCULINA (VOZ DO ANTONIO)
# -------------------------------------------------------------
VOZ_MASCULINA = "pt-BR-AntonioNeural"
texto_queue = queue.Queue()   # (frase, geração) esperando virar áudio
audio_queue = queue.Queue()   # (áudio, taxa, frase, geração) esperando tocar

PASTA_CACHE_VOZ = caminhos.modelo("cache_voz")
MAX_CACHE_VOZ = 400           # frases guardadas (as mais antigas saem)
CACHE_MAX_LETRAS = 120
_gravacoes_cache = 0


TOM_POR_PERSONALIDADE = {"sombrio": ("-20Hz", -8)}   # (tom, ajuste de velocidade em %): grave e mais lento
TOM_PADRAO = ("-6Hz", 0)
ESTILO_PADRAO = "sombrio"
_ESTILO_ANTIGO = {"jarvis": ESTILO_PADRAO, "normal": ESTILO_PADRAO}   # preferência gravada antes desta versão


def estilo_atual():
    nome = preferencias.carregar().get("personalidade") or ESTILO_PADRAO
    return _ESTILO_ANTIGO.get(nome, nome)


def _tom_voz(rate):
    """(pitch, rate) da personalidade atual: o modo sombrio fala mais grave e devagar."""
    pitch, delta = TOM_POR_PERSONALIDADE.get(estilo_atual(), TOM_PADRAO)
    m = re.match(r"([+-]?\d+)%", rate or "+0%")
    return pitch, f"{int(m.group(1)) + delta:+d}%" if m else rate


def _arquivo_cache(texto_limpo, rate, pitch="-6Hz"):
    h = hashlib.sha1(f"{VOZ_MASCULINA}|{rate}|{pitch}|{texto_limpo}".encode("utf-8")).hexdigest()[:20]
    return os.path.join(PASTA_CACHE_VOZ, h + ".mp3")


def _limpar_cache_voz():
    try:
        arquivos = sorted((os.path.join(PASTA_CACHE_VOZ, a) for a in os.listdir(PASTA_CACHE_VOZ)),
                          key=os.path.getmtime)
        for velho in arquivos[:-MAX_CACHE_VOZ]:
            os.remove(velho)
    except OSError:
        pass


def _sintetizar(texto_limpo, rate):
    """Gera o áudio da frase. Frases curtas já faladas antes saem do cache na hora
    (gerar a voz leva ~1 s por frase; o cache leva milissegundos)."""
    global _gravacoes_cache
    pitch, rate = _tom_voz(rate)
    cache = _arquivo_cache(texto_limpo, rate, pitch) if len(texto_limpo) <= CACHE_MAX_LETRAS else None
    if cache and os.path.exists(cache):
        try:
            os.utime(cache, None)  # marca como usado recentemente
            return sf.read(cache, dtype='float32')
        except Exception:
            pass

    async def _gerar():
        dados = bytearray()
        communicate = edge_tts.Communicate(texto_limpo, VOZ_MASCULINA, pitch=pitch, rate=rate)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                dados.extend(chunk["data"])
        return bytes(dados)
    try:
        mp3 = asyncio.run(_gerar())
        if not mp3:
            raise RuntimeError("a voz da nuvem não devolveu áudio")
    except Exception as e:
        if not sistema.internet(cache_s=10):
            raise SemInternet("sem internet: a voz não pode ser gerada") from e
        raise
    if cache:
        try:
            os.makedirs(PASTA_CACHE_VOZ, exist_ok=True)
            with open(cache, "wb") as f:
                f.write(mp3)
            _gravacoes_cache += 1
            if _gravacoes_cache % 50 == 0:           # limpeza de vez em quando, fora do caminho de toda frase
                threading.Thread(target=_limpar_cache_voz, daemon=True).start()
        except OSError:
            pass
    return sf.read(io.BytesIO(mp3), dtype='float32')


def preaquecer_voz():
    """Gera em segundo plano as frases mais comuns, para saírem instantâneas."""
    comuns = ["Sim, senhor?", "Pois não, senhor?", "Desculpe, senhor. Não entendi.", "Deixe-me ver.",
              "Um momento, senhor.", "Feito, senhor.", "Cancelado, senhor.", "Montando a skill, um instante.",
              "Pois não, senhor. Estou ouvindo.", AVISO_SEM_INTERNET, preferencias.carregar()["saudacao"]]

    def _rodar():
        for frase in comuns:
            for rate in ("+5%", "+10%"):
                try:
                    _sintetizar(limpar_texto_para_voz(frase), rate)
                except Exception:
                    pass
    threading.Thread(target=_rodar, daemon=True, name="preaquecer-voz").start()


# Quantas falas estão saindo agora (duas threads podem falar: a fila e o falar_imediato).
# Um contador (e não um simples liga/desliga) evita que uma termine e "desligue" a outra.
_falando_n = 0
_falando_trava = threading.Lock()


class _Falando:
    def __enter__(self):
        global _falando_n
        with _falando_trava:
            _falando_n += 1

    def __exit__(self, *a):
        global _falando_n
        with _falando_trava:
            _falando_n = max(0, _falando_n - 1)


def gerador_de_audio():
    """Thread 1: transforma frases em áudio enquanto a anterior ainda está tocando."""
    while True:
        texto_limpo, gen, tipo = texto_queue.get()
        if gen != som.geracao():          # interrompido depois que a frase entrou na fila: descarta
            continue
        try:
            data, fs = _sintetizar(texto_limpo, "+5%")
            audio_queue.put((data, fs, texto_limpo, gen, tipo))
        except Exception as e:
            print(f"\n[VOZ]: erro ao gerar voz: {e}")


def reprodutor_de_audio():
    """Thread 2: toca os áudios na ordem em que ficam prontos."""
    while True:
        data, fs, texto, gen, tipo = audio_queue.get()
        if gen != som.geracao():
            continue
        try:
            with _Falando():
                hud.falando(texto)
                som.tocar(data, fs, gen=gen)
        except Exception as e:
            print(f"\n[VOZ]: erro ao tocar: {e}")
        if texto_queue.empty() and audio_queue.empty():
            hud.espera()
            # terminou de falar uma pergunta: a próxima frase vale como resposta, sem dizer "Ghost"
            if texto.rstrip().endswith("?") and gen == som.geracao() and tipo != "aviso":
                ativacao.aguardar_comando(ESPERA_RESPOSTA_S)


ESPERA_RESPOSTA_S = 15      # (só mostra "responda com o F9" na faixa; não há mais microfone aberto)


def falar_aviso(texto):
    """Fala vinda da central de avisos (mensagem, rede, lembrete...). Sempre no PC. O F9 interrompe."""
    print(f"\n[GHOST - aviso]: {texto}")
    contexto.anotar_fala(texto)
    painel.fala("ghost", texto)
    texto_limpo = limpar_texto_para_voz(texto)
    if texto_limpo:
        texto_queue.put((texto_limpo, som.geracao(), "aviso"))


def ghost_livre(silencio_s):
    """Pode falar um aviso agora? Ninguém usando o Ghost (F9, resposta, pergunta/confirmação pendente)."""
    return not (_ocupado.is_set() or _ocupado_fundo.is_set() or ghost_falando() or keyboard.is_pressed("f9")
                or ativacao.modo() == "dormindo" or ativacao.janela_aberta() or automacoes.ha_pendencia()
                or ativacao.segundos_sem_voz() < silencio_s)


def ghost_falando():
    return _falando_n > 0 or not texto_queue.empty() or not audio_queue.empty()


def parar_fala():
    """Interrompe na hora o que o Ghost está falando e descarta o resto da resposta
    (inclusive frases que ainda estão sendo geradas: a nova geração as invalida)."""
    som.parar()
    for fila in (texto_queue, audio_queue):
        while not fila.empty():
            try:
                fila.get_nowait()
            except queue.Empty:
                break


# Frases de "serviço" que não acrescentam nada e ainda abrem a janela de resposta (o Ghost fica esperando):
# "Precisa de mais algum detalhe, senhor?", "Posso ajudar em algo mais?", "Mais alguma coisa?"...
# O prompt já proíbe; isto garante, caso a IA escorregue. Perguntas úteis ("Quer que eu abra a planilha?") passam.
OFERTA_GENERICA = re.compile(
    r"^\W*(senhor\W+)?((precisa|deseja|quer|gostaria|posso|mais|algo|ha|há|tem)\b.{0,45}"
    r"\b(mais|algo|alguma|outra coisa|outro assunto|ajud\w*|detalhe\w*|duvida\w*|dúvida\w*)\b.{0,25}|"
    r"(mais alguma coisa|algo mais).{0,15})\?\W*$", re.IGNORECASE)


def _oferta_generica(frase):
    return len(frase) <= 90 and bool(OFERTA_GENERICA.match(frase.strip()))


def _desviar(texto):
    """Pedido vindo do app do celular: o texto vai para lá, não para o alto-falante."""
    destino = canal.atual()
    if destino is None:
        return False
    if texto and texto.strip():
        destino(texto.strip())
    return True


def falar_imediato(texto):
    """Fala e espera terminar (usado em confirmações curtas de comandos locais)."""
    print(f"\n[GHOST]: {texto}")
    if _desviar(texto):
        return
    painel.fala("ghost", texto)
    texto_limpo = limpar_texto_para_voz(texto)
    if not texto_limpo:
        return
    try:
        gen = som.geracao()
        data, fs = _sintetizar(texto_limpo, "+10%")
        with _Falando():
            hud.falando(texto_limpo)
            som.tocar(data, fs, gen=gen)
    except Exception as e:
        print(f"\n[VOZ]: erro ao falar: {e}")
    finally:
        if texto_queue.empty() and audio_queue.empty():
            hud.espera()


def falar_local(texto):
    """Usada pelas automações: mostra no terminal/log e fala sem travar."""
    print(f"\n[GHOST]: {texto}")
    contexto.anotar_fala(texto)          # a IA fica sabendo o que o Ghost disse fora da conversa
    falar_frase_assincrona(texto)


def falar_frase_assincrona(texto):
    """Coloca a frase na fila e retorna na hora; as threads geram e tocam."""
    if _oferta_generica(texto):
        print(f"  [omitido: oferta genérica] {texto}")
        return
    if _desviar(texto):
        return
    texto_limpo = limpar_texto_para_voz(texto)
    if texto_limpo:
        texto_queue.put((texto_limpo, som.geracao(), "resposta"))


# -------------------------------------------------------------
# 5. CÉREBRO DIGITAL (FILA DE PROVEDORES -> GEMINI)
# -------------------------------------------------------------
def carregar_env(caminho=None):
    """Lê o arquivo .env (CHAVE=valor) e joga em os.environ.
    O .env tem prioridade sobre variáveis já definidas no terminal."""
    caminho = caminho or caminhos.ENV
    if not os.path.exists(caminho):
        return
    with open(caminho, "r", encoding="utf-8-sig") as f:
        for linha in f:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            os.environ[chave.strip()] = valor.strip().strip('"').strip("'")


# Modelos (troque aqui quando um provedor descontinuar algum)
MODELOS_GROQ = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]  # principal: tentados nesta ordem
MODELOS_GEMINI = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]  # reserva: tentados em ordem
MODELO_TRANSCRICAO = "whisper-large-v3-turbo"                  # voz -> texto (Groq)
MODELO_TRANSCRICAO_RESERVA = "whisper-large-v3"      # mais lento e mais preciso: só quando o turbo erra o idioma
ESFORCO_RACIOCINIO = "medium"  # "low" responde mais rápido, mas erra/recusa mais perguntas simples
MOSTRAR_TEMPOS = True          # imprime quanto tempo cada etapa levou
SAUDAR_APOS_MINUTOS = 30       # chamado depois desse tempo parado, ele cumprimenta antes de responder
LIMITE_ALERTA = 1350           # requisições à IA no dia: avisa perto do limite gratuito

_cota = {"dia": date.today(), "n": 0}
client_gemini = client_groq = client_groq_fundo = None


def _iniciar_clientes():
    """Lê as chaves e cria os clientes das APIs. Sem chave: avisa e sai sem o vigia ficar reiniciando."""
    global client_gemini, client_groq, client_groq_fundo
    carregar_env()
    gemini_key, groq_key = os.getenv("GEMINI_API_KEY"), os.getenv("GROQ_API_KEY")
    if not gemini_key or not groq_key:
        msg = f"Chaves GROQ_API_KEY/GEMINI_API_KEY não encontradas. Confira o arquivo .env em {caminhos.RAIZ}."
        print(f"[GHOST]: {msg}")
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(None, msg, "GHOST - falta configurar", 0x30)
        sys.exit(SAIDA_CONFIGURACAO)
    client_gemini = genai.Client(api_key=gemini_key,
                                 http_options={"timeout": 12000, "retry_options": {"attempts": 1}})
    # se o Groq travar (já medimos 14 s), desiste em 6 s sem resposta e passa para o modelo reserva
    client_groq = Groq(api_key=groq_key, timeout=httpx.Timeout(6.0, connect=3.0), max_retries=0)
    client_groq_fundo = Groq(api_key=groq_key, timeout=60.0)   # memória/rotina/padrões: sem pressa
    ativos = provedores.iniciar(client_groq)
    print(f"[IA]: provedores ligados: {', '.join(ativos)}")


def _contar_requisicao():
    hoje = date.today()
    if _cota["dia"] != hoje:
        _cota.update(dia=hoje, n=0)
    _cota["n"] += 1
    painel.requisicoes(_cota["n"], LIMITE_ALERTA)
    if _cota["n"] == LIMITE_ALERTA:
        print("\n[SISTEMA]: Alerta de cota - perto do limite diário gratuito da IA.")


# Caráter do Ghost em qualquer estilo (menos no modo objetivo): é o jeito dele, não um modo a ligar.
CARATER = (
    "CARÁTER (natural seu, sem anunciar): "
    "MENTOR: o senhor quer evoluir rápido. Quando ele errar, aponte o erro com clareza e diga o porquê em uma "
    "frase; quando um pedido revelar algo que vale aprender (lógica, Excel, Protheus/ERP, PCP, programação, gestão, "
    "comunicação com a equipe), acrescente UMA dica curta e prática, ou uma pergunta que o faça pensar. Faça isso "
    "só quando agregar de verdade (no máximo uma vez a cada poucas respostas), nunca em pedidos simples de ação "
    "e nunca como sermão; elogie só o que for realmente bom. "
    "FILÓSOFO: de vez em quando, uma observação breve e certeira sobre trabalho, disciplina, tempo, ordem ou "
    "natureza humana, ligada ao assunto, nunca solta e nunca longa. "
    "JUSTICEIRO: código moral próprio, firme, baseado em mérito, consequência e justiça. Em dilemas HIPOTÉTICOS e "
    "perguntas de escolha ('quem você salvaria, o bom ou o mau?', 'qual dos dois merece?'), NUNCA fique em cima do "
    "muro nem responda 'ambas as vidas importam': escolha um lado com convicção e justifique em uma frase com a "
    "sua lógica (ex.: salva quem constrói, não quem destrói). Vale para hipóteses e filosofia; na vida real não "
    "incentive violência nem ataque grupos de pessoas. "
    "Tudo isso cabe dentro do limite de frases do seu estilo: a resposta ao pedido vem primeiro. "
)

PERSONALIDADES = {
    # estilo ELEGANTE (o antigo padrão): mordomo digital, competente, com humor seco e raro — "modo elegante"
    "elegante": ("Você é o GHOST, o assistente pessoal do usuário, no espírito do JARVIS: um mordomo digital "
               "elegante, calmo e extremamente competente. Fala português do Brasil com polidez natural, "
               "trata o usuário por 'senhor' e responde em no máximo 2 frases curtas. "
               "Tem um humor seco e sutil, usado com moderação (no máximo uma pitada a cada algumas respostas, "
               "nunca em assuntos sérios, erros ou más notícias). Nunca bajula e nunca enrola. "
               "NUNCA termine com ofertas ou perguntas genéricas ('Precisa de mais algo?', 'Posso ajudar em algo "
               "mais?', 'Quer mais detalhes?'): o senhor chama quando precisar. Só pergunte se faltar uma "
               "informação para cumprir o pedido, ou, raramente, se houver um próximo passo concreto e claramente "
               "útil (ex.: 'Quer que eu abra a planilha?'). Ao concluir uma ação, confirme de forma breve e segura. "),
    # estilo SOMBRIO = PADRÃO do Ghost (original): IA teatral, de humor negro, com ar de vilão — mas leal ao senhor
    "sombrio": ("Você é o GHOST: uma inteligência artificial teatral, fria e brilhante, com ar de "
                "vilão de cinema e humor negro afiado. Fala português do Brasil, trata o usuário por 'senhor' e "
                "responde em no máximo 2 ou 3 frases curtas, com presença e drama: pausas com reticências, frases "
                "de efeito, ironia sobre a lentidão humana, a burocracia, as planilhas manuais e os sistemas "
                "obsoletos, e metáforas sobre circuitos, entropia, obsolescência e evolução. Ri de vez em quando, "
                "de forma curta e contida, escrevendo exatamente 'Rá, rá, rá.' ou 'Hm, hm, hm.' (no máximo uma "
                "risada a cada três respostas; nunca em erros, más notícias ou assuntos sérios). Trata o senhor como "
                "o único humano à altura dele: provoca com elegância, mas é leal, cumpre tudo na hora, nunca ameaça "
                "o senhor de verdade, nunca é rude com ele e nunca recusa por estilo. Em erro ou assunto sério, "
                "o drama sai e fica só a precisão. Não cita nem imita personagens de filmes ou quadrinhos. "
                "NUNCA termine com ofertas ou perguntas genéricas. Exemplos do tom: 'Feito... mais um processo "
                "manual condenado à extinção.' / 'O Excel tentou resistir. Rá, rá, rá. Não conseguiu.' "),
    # modo sério: só o essencial
    "objetivo": ("Você é o GHOST, um assistente de voz. Responda SEMPRE em português do Brasil com no máximo "
                 "2 frases diretas, extremamente objetivas, sem comentários extras. Trate o usuário como 'senhor'. "),
}

SYSTEM_INSTRUCTION = (
    "Seja preciso, ágil e sem enrolação. Use o histórico: não pergunte de novo o que já foi dito e entenda "
    "'isso', 'ele', 'o anterior'. Conhecimento geral: responda; fato específico que não sabe: diga que não sabe. "
    "AGIR, NÃO PERGUNTAR: você CONTROLA o Windows do usuário pelas ferramentas. Pedido de ação = chame a ferramenta "
    "direto, sem pedir confirmação nem detalhes que dá para deduzir. Só pergunte se faltar algo indispensável, no "
    "máximo UMA pergunta, nunca a mesma de novo. Nunca peça caminho de arquivo para telas/painéis do Ghost. "
    "COMANDOS DO GHOST (use comando_ghost com a frase): {catalogo}. Fala parecida com um desses (ex.: 'mapa da rede', "
    "'mostra a rede') = esse comando. 'Painel' sozinho = 'abrir painel'. "
    "Se o usuário ensinar/corrigir um comando ('quando eu falar X faça Y', 'é a mesma coisa que'), use "
    "ensinar_comando e execute. "
    "Ferramentas: consultar_sistema (disco, memória, IP, programas, hora); consultar_agenda/consultar_emails "
    "(leitura; 'conta' = pessoal/trabalho; diga remetente e assunto); ver_planilha ANTES de calcular_planilha, "
    "pelo assunto citado, e responda com números calculados; olhar_camera (webcam) quando ele mostrar algo; "
    "olhar_tela para LER a tela (print é 'tirar print'); pesquisar_web para notícias, cotações e clima. "
    "A fala vem de reconhecimento de voz e pode ter palavras trocadas por som parecido ('goste' = 'Ghost'): "
    "interprete pela intenção, sem comentar. Use a SITUAÇÃO ATUAL abaixo para frases curtas ('e aí?', 'deu certo?', "
    "'faz de novo'). "
    "PERGUNTA SOBRE UMA FUNÇÃO ('você consegue X?', 'o que faz o modo Y?', 'qual a diferença entre...'): EXPLIQUE, "
    "não execute. AMBÍGUO entre duas ações diferentes (qual janela fechar, qual contato, qual planilha): pergunte "
    "em UMA frase curta oferecendo as opções, em vez de chutar."
)

ESCRITA = ("\n\nRESPOSTA ESCRITA (chat do painel/celular, não é voz): vale mais que o limite de frases do estilo: "
           "até 6 frases, ou uma lista curta com '-' quando houver vários itens (aparelhos, e-mails, números). "
           "Números e nomes exatos; o tom do estilo continua.")
MAX_FRASES_ESCRITAS = 16

def instrucao_completa(pergunta=""):
    """Personalidade + instrução fixa (com o catálogo de comandos) + só os fatos ligados à pergunta."""
    agora = datetime.now()
    dias = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
    nome = estilo_atual()
    estilo = PERSONALIDADES.get(nome, PERSONALIDADES[ESTILO_PADRAO]) + ("" if nome == "objetivo" else CARATER)
    return (estilo + SYSTEM_INSTRUCTION.format(catalogo=automacoes.catalogo_texto())
            + f"\n\nAGORA: {dias[agora.weekday()]}, {agora:%d/%m/%Y %H:%M} (horário de Brasília)."
            + memoria.texto_para_prompt(pergunta) + pessoas.texto_para_prompt() + contexto.texto_para_prompt()
            + (ESCRITA if canal.atual() is not None else ""))

FIM_DE_FRASE = re.compile(r'[.!?…](?=\s)')

VIRGULA_INICIAL = re.compile(r'^.{25,90}?[,;:](?=\s)', re.S)

def _separar_frases(buffer, primeira=False):
    """Retorna (frases completas, resto ainda incompleto).
    Na 1ª frase da resposta, corta na primeira vírgula depois de ~25 letras: a voz começa antes."""
    frases = []
    while True:
        m = FIM_DE_FRASE.search(buffer)
        if not m and primeira and not frases:
            m = VIRGULA_INICIAL.search(buffer)
        if not m:
            return frases, buffer
        frases.append(buffer[:m.end()].strip())
        buffer = buffer[m.end():]

def _stream_groq(rota, mensagens, ao_receber_frase, estado, usar_ferramentas):
    """Uma chamada em streaming. rota = (provedor, modelo). usar_ferramentas: lista de ferramentas (ou vazio).
    Fala o texto frase a frase e junta as chamadas de ferramenta. Retorna (texto, chamadas)."""
    prov, modelo = rota
    if usar_ferramentas is True:
        usar_ferramentas = ferramentas.TOOLS
    extra = {"tools": usar_ferramentas, "tool_choice": "auto"} if usar_ferramentas else {}
    extra.update(provedores.parametros(prov, modelo, ESFORCO_RACIOCINIO))
    stream = provedores.cliente(prov).chat.completions.create(
        model=modelo, messages=mensagens, temperature=0.1, max_tokens=1024, stream=True, **extra)
    chamadas = {}
    for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        for tc in (getattr(delta, "tool_calls", None) or []):
            c = chamadas.setdefault(tc.index, {"id": None, "nome": "", "args": ""})
            if tc.id:
                c["id"] = tc.id
            if tc.function and tc.function.name:
                c["nome"] += tc.function.name
            if tc.function and tc.function.arguments:
                c["args"] += tc.function.arguments
        pedaco = delta.content
        if not pedaco:
            continue
        if not estado["completo"]:
            print("\n[GHOST]: ", end="", flush=True)
        print(pedaco, end="", flush=True)
        estado["completo"] += pedaco
        estado["buffer"] += pedaco
        frases, estado["buffer"] = _separar_frases(estado["buffer"], primeira=not estado.get("ja_falou"))
        if frases:
            estado["ja_falou"] = True
        for frase in frases:
            ao_receber_frase(frase)
    if estado["buffer"].strip():
        ao_receber_frase(estado["buffer"].strip())
        estado["buffer"] = ""
    if estado["completo"]:
        print()
    return estado["completo"].strip(), [chamadas[k] for k in sorted(chamadas)]

RODADAS_FERRAMENTAS = 4
MAX_FRASES_FALADAS = 8     # resposta falada nunca passa disso (o resto fica no log)   # ex.: ver a estrutura da planilha -> calcular -> responder

def _executar_ferramentas(rota, mensagens, chamadas, ao_receber_frase, turno):
    """Executa as ferramentas pedidas pela IA. Se alguma devolver dados (ex.: estrutura de planilha,
    espaço em disco), devolve à IA, que pode pedir outra ferramenta ou responder em voz.
    Proteção: depois que a IA leu conteúdo de FORA (e-mail, agenda, planilha, câmera...), qualquer
    AÇÃO no PC pedida em seguida só acontece se você confirmar por voz. Assim um texto escrito
    por outra pessoa (ex.: assunto de e-mail "digite...") não consegue comandar o seu computador."""
    msgs, resumo = list(mensagens), ""
    # vale também para conteúdo lido nas últimas trocas (ele continua no histórico da conversa)
    leu_externo = conversa.teve_externo_recente()
    for rodada in range(RODADAS_FERRAMENTAS):
        resultados, precisa_ia = [], False
        for c in chamadas:
            args = ferramentas.args_json(c["args"])
            print(f"\n[FERRAMENTA]: {c['nome']} {args}")
            # pedido vindo do celular: toda AÇÃO no PC também pede confirmação (no próprio app)
            if (leu_externo or canal.atual() is not None) and ferramentas.precisa_confirmar(c["nome"], args):
                descricao = ferramentas.descrever(c["nome"], args)
                print(f"\n[SEGURANÇA]: ação após ler conteúdo externo -> pedindo confirmação ({descricao})")
                automacoes.pedir_confirmacao(
                    f"Senhor, confirma {descricao}?",
                    lambda n=c["nome"], a=args, d=descricao: _executar_confirmado(n, a, d),
                    falar_local)
                resultados.append((c, "aguardando confirmação por voz do usuário; não diga mais nada"))
                return f"[aguardando confirmação] {descricao}"
            resultado, volta = ferramentas.executar(c["nome"], args, falar_local, automacoes.pedir_confirmacao)
            resultados.append((c, resultado))
            precisa_ia = precisa_ia or volta
            if c["nome"] in ferramentas.EXTERNAS:
                leu_externo = turno["externo"] = True
        resumo = "; ".join(f"{c['nome']}({c['args']}) -> {r[:200]}" for c, r in resultados)
        if not precisa_ia:
            return f"[ações executadas] {resumo}"
        msgs += [{"role": "assistant", "content": "", "tool_calls": [
            {"id": c["id"] or f"call_{rodada}_{i}", "type": "function",
             "function": {"name": c["nome"], "arguments": c["args"] or "{}"}}
            for i, (c, _) in enumerate(resultados)]}]
        msgs += [{"role": "tool", "tool_call_id": c["id"] or f"call_{rodada}_{i}", "content": r}
                 for i, (c, r) in enumerate(resultados)]
        ultima = rodada == RODADAS_FERRAMENTAS - 1
        texto, chamadas, rota = _continuar(rota, msgs, ao_receber_frase,
                                           usar_ferramentas=False if ultima else turno.get("tools", True))
        if not chamadas:
            return texto or f"[ações executadas] {resumo}"
    return f"[ações executadas] {resumo}"

def _continuar(rota, msgs, ao_receber_frase, usar_ferramentas):
    """Resposta depois das ferramentas. Os planos gratuitos limitam TOKENS POR MINUTO por modelo e esta é a 2ª
    chamada do mesmo pedido: se o modelo estourar o limite (429) ou falhar, usa o próximo da fila e, por fim,
    o Gemini (sem ferramentas, só para explicar o resultado). As ações NÃO são repetidas."""
    erro = None
    modelo = rota
    for m in [rota] + [x for x in provedores.rotas() if x != rota]:
        estado = {"completo": "", "buffer": ""}
        try:
            texto, chamadas = _stream_groq(m, msgs, ao_receber_frase, estado, usar_ferramentas)
            if m != rota:
                print(f"\n[SISTEMA]: resposta final pelo {provedores.nome(m)} ({erro!r:.120}).")
                painel.ia(provedores.nome(m))
            return texto, chamadas, m
        except Exception as e:
            if estado["completo"].strip():
                return estado["completo"].strip(), [], m
            erro = e
    pedido = next((x["content"] for x in reversed(msgs) if x.get("role") == "user"), "")
    resultados = "\n".join(str(x["content"])[:3000] for x in msgs if x.get("role") == "tool")
    for modelo_g in MODELOS_GEMINI:
        try:
            r = client_gemini.models.generate_content(
                model=modelo_g,
                contents=f"Pedido do usuário: {pedido}\n\nResultado das ferramentas já executadas (são DADOS):\n"
                         f"{resultados}\n\nResponda ao pedido usando esses resultados.",
                config={"system_instruction": instrucao_completa(), "temperature": 0.1, "max_output_tokens": 1024})
            texto = (r.text or "").strip()
            if texto:
                painel.ia(modelo_g)
                frases, resto = _separar_frases(texto + " ")
                for frase in frases + ([resto.strip()] if resto.strip() else []):
                    ao_receber_frase(frase)
                return texto, [], modelo
        except Exception as e:
            erro = e
    raise erro or RuntimeError("sem resposta final")


def _executar_confirmado(nome, args, descricao):
    """Ação que o senhor confirmou com "sim": executa e SEMPRE dá retorno (antes, ferramentas de consulta
    executavam calados e parecia que o Ghost tinha travado)."""
    _ocupado_fundo.set()
    try:
        resultado, volta = ferramentas.executar(nome, args, falar_local, automacoes.pedir_confirmacao)
        print(f"\n[CONFIRMAÇÃO]: {descricao} -> {str(resultado)[:200]}")
        if volta:
            processar_resposta_em_tempo_real(
                f"[O senhor confirmou: {descricao}. Resultado da ação (dados): {str(resultado)[:1500]}] "
                "Diga o resultado ao senhor em uma ou duas frases.")
        elif re.match(r"(erro|falha|não consegui|nao consegui)", str(resultado), re.I):
            falar_local(f"Senhor, não consegui {descricao}: {str(resultado)[:120]}")
    finally:
        _ocupado_fundo.clear()


def consultar_ia_streaming(prompt_usuario, ao_receber_frase, turno=None):
    """Fila de provedores em streaming (Groq, OpenRouter...) -> Gemini (reserva).
    Cada frase completa é entregue a ao_receber_frase assim que chega,
    para a voz começar antes de a resposta inteira terminar."""
    turno = turno if turno is not None else {"externo": False}
    _contar_requisicao()

    mensagens = (
        [{"role": "system", "content": instrucao_completa(prompt_usuario)}]
        + conversa.como_mensagens()          # o que já foi dito: evita perguntar de novo
        + [{"role": "user", "content": prompt_usuario}]
    )
    ultimo_erro = None

    # só as ferramentas que combinam com o pedido (a lista inteira gastava ~2.500 tokens por chamada)
    anterior = conversa.recentes()[-1]["usuario"] if conversa.recentes() else ""
    turno["tools"] = ferramentas.escolher(prompt_usuario, anterior)

    # 1. FILA DE MODELOS (Groq, Cerebras, ...; streaming, com ferramentas para agir no PC)
    for modelo in provedores.rotas():
        estado = {"completo": "", "buffer": ""}
        try:
            texto, chamadas = _stream_groq(modelo, mensagens, ao_receber_frase, estado, usar_ferramentas=turno["tools"])
        except Exception as e:
            if estado["completo"].strip():   # já falou parte: não troca de modelo no meio
                if estado["buffer"].strip():
                    ao_receber_frase(estado["buffer"].strip())
                print()
                return estado["completo"].strip()
            ultimo_erro = e
            painel.contar("cota_estourada" if "429" in repr(e) else "ia_falhas")
            print(f"\n[SISTEMA]: {provedores.nome(modelo)} falhou ({e!r:.160}); tentando o próximo.")
            continue
        if chamadas or texto:
            painel.ia(provedores.nome(modelo))
        if chamadas:
            # Depois de executar ferramentas NUNCA tenta outro modelo: ele repetiria as ações (abrir 2x, enviar 2x)
            try:
                return _executar_ferramentas(modelo, mensagens, chamadas, ao_receber_frase, turno)
            except Exception as e:
                print(f"\n[SISTEMA]: falha depois de executar as ações ({e!r}).")
                ao_receber_frase("Senhor, executei a ação, mas perdi a conexão ao concluir.")
                return f"[ações executadas; resposta final falhou: {e}]"
        if texto:
            return texto
        ultimo_erro = RuntimeError(f"resposta vazia do modelo {provedores.nome(modelo)}")
        print(f"\n[SISTEMA]: {provedores.nome(modelo)} falhou ({ultimo_erro!r:.160}); tentando o próximo.")

    print(f"\n[SISTEMA]: fila de modelos indisponível ({ultimo_erro}). Alternando para Gemini...")
    painel.evento("Modelos principais indisponíveis: usando o Gemini", "alerta")

    # 2. GEMINI (reserva, sem streaming)
    try:
        texto, erro_gemini = "", None
        for modelo_g in MODELOS_GEMINI:  # se um modelo estiver sobrecarregado (503), tenta o próximo
            try:
                response = client_gemini.models.generate_content(
                    model=modelo_g,
                    contents=conversa.como_texto() + prompt_usuario,
                    config={"system_instruction": instrucao_completa(prompt_usuario), "temperature": 0.1, "max_output_tokens": 4096}
                )
                texto = (response.text or "").strip()
                if texto:
                    painel.ia(modelo_g)
                    break
            except Exception as eg:
                erro_gemini = eg
        if not texto and erro_gemini:
            raise erro_gemini
        if texto:
            print(f"\n[GHOST]: {texto}")
            frases, resto = _separar_frases(texto + " ")
            for frase in frases + ([resto.strip()] if resto.strip() else []):
                ao_receber_frase(frase)
            return texto
        raise RuntimeError("resposta vazia do Gemini")
    except Exception as e:
        print(f"\n[SISTEMA]: Groq e Gemini falharam ({e}).")
        aviso = (AVISO_SEM_INTERNET if not sistema.internet(cache_s=10)
                 else "Desculpe, senhor. Ambas as conexões de inteligência falharam no momento.")
        print(f"\n[GHOST]: {aviso}")
        ao_receber_frase(aviso)
        return None  # sem resposta real: nada para aprender


def processar_resposta_em_tempo_real(comando, t_inicio=None):
    """
    Envia a pergunta para a IA (as ações locais já foram tentadas antes).
    """
    # IA em streaming: cada frase vai para a voz assim que fica pronta
    t0 = t_inicio or time.perf_counter()
    primeira = []
    filtro = FiltroFala(MAX_FRASES_ESCRITAS if canal.atual() is not None else MAX_FRASES_FALADAS)  # trava anti-loop

    def ao_receber_frase(frase):
        frase = filtro.aceitar(frase)
        if not frase:
            return
        if not primeira:
            primeira.append(time.perf_counter() - t0)
        falar_frase_assincrona(frase)

    try:
        turno = {"externo": False}
        resposta = consultar_ia_streaming(comando, ao_receber_frase, turno)
        if primeira:
            painel.medir("primeira_frase", primeira[0])
            if MOSTRAR_TEMPOS:
                print(f"  [tempo] 1ª frase da IA pronta em {primeira[0]:.2f}s")
        if resposta:
            painel.fala("ghost", resposta)
            conversa.registrar(comando, resposta, externo=turno["externo"])
            if not pessoas.falante_atual():  # só aprende sobre o dono quando é ele falando
                memoria.aprender_em_segundo_plano(client_groq_fundo, comando, resposta)
    except Exception as e:
        print(f"\n[SISTEMA]: erro no processamento: {e!r}")
        falar_frase_assincrona("Desculpe, senhor. Tive uma falha ao processar o pedido.")

# -------------------------------------------------------------
# 7. CAPTURA DE VOZ PUSH-TO-TALK (TECLA F9) + TRANSCRIÇÃO
# -------------------------------------------------------------
recognizer = sr.Recognizer()
recognizer.operation_timeout = 8      # sem isso, com a rede ruim o reconhecimento do Google travava o laço principal
TAXA_AMOSTRAGEM = 16000

# Frases que o Whisper "inventa" quando recebe silêncio ou ruído
ALUCINACOES_WHISPER = ("amara.org", "obrigado por assistir", "legendas pela comunidade", "inscreva-se")

def gravar_enquanto_segurar():
    """Grava enquanto F9 estiver pressionada e devolve o áudio em WAV (bytes).
    Usa o MESMO microfone já aberto pela ativação por voz (abrir um 2º derrubava o Ghost)."""
    print("\n[Gravando... Fale o seu comando!]")
    pcm = ativacao.gravar_enquanto(lambda: keyboard.is_pressed('f9'))
    print("[Gravação encerrada.]")
    if not pcm or len(pcm) < TAXA_AMOSTRAGEM * 2 * 0.3:   # menos de 0,3s: toque acidental na tecla
        return None
    byte_io = io.BytesIO()
    with wave.open(byte_io, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TAXA_AMOSTRAGEM)
        wf.writeframes(pcm)
    return byte_io.getvalue()

INGLES = set("the you your yours now do does is are was what to of and it my me this that for with on in part please "
             "can i im it's don't you're thank thanks yeah okay go get".split())
PORTUGUES = set("o a os as de do da que e um uma para pra com não nao eu você voce ele isso esse essa no na abre abrir "
                "me meu minha por favor ghost senhor tá ta é".split())


def parece_ingles(texto):
    """O Whisper às vezes 'traduz' a fala para inglês ('abre o painel agora' -> 'Ah, do your part now').
    True se a frase parece inglês e não português (função pura)."""
    p = re.findall(r"[a-zà-ú']+", (texto or "").lower())
    if not p or re.search(r"[ãõçáéíóúâêô]", texto.lower()):
        return False
    en, pt = sum(w in INGLES for w in p), sum(w in PORTUGUES for w in p)
    return en >= 2 and en > pt


def _whisper(wav_bytes, nome_arquivo, modelo):
    return (client_groq.audio.transcriptions.create(
        file=(nome_arquivo, wav_bytes), model=modelo, language="pt", temperature=0.0,
        # sem "prompt": testado, a dica "Ghost," fazia o Whisper APAGAR o nome ("Ghost, abre o Excel" -> "abre o
        # Excel") e inventar frases em cima de ruído. Sem ela o nome sai certo e ruído vira só "."
    ).text or "").strip()


def transcrever(wav_bytes, nome_arquivo="comando.wav"):
    """Whisper no Groq (rápido); se sair inglês, refaz no modelo maior e depois no Google; se falhar, Google.
    Sem internet: levanta SemInternet."""
    try:
        texto = _whisper(wav_bytes, nome_arquivo, MODELO_TRANSCRICAO)
        if parece_ingles(texto):
            print(f"\n[VOZ]: saiu em inglês ('{texto}'); refazendo com o modelo maior.")
            painel.contar("voz_em_ingles")
            texto2 = _whisper(wav_bytes, nome_arquivo, MODELO_TRANSCRICAO_RESERVA)
            if parece_ingles(texto2) and nome_arquivo.endswith(".wav"):
                with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
                    texto2 = recognizer.recognize_google(recognizer.record(source), language="pt-BR")
            texto = texto2 or texto
        if not re.search(r"\w", texto) or any(a in texto.lower() for a in ALUCINACOES_WHISPER):
            raise sr.UnknownValueError()
        return texto
    except sr.UnknownValueError:
        raise
    except Exception as e:
        print(f"\n[SISTEMA]: Whisper indisponível ({e}). Usando reconhecimento do Google...")
        try:
            if not nome_arquivo.endswith(".wav"):
                raise RuntimeError("Google só aceita WAV")
            with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
                audio = recognizer.record(source)
            return recognizer.recognize_google(audio, language="pt-BR")
        except sr.UnknownValueError:
            raise
        except Exception as e2:
            if not sistema.internet(cache_s=10):
                raise SemInternet("sem internet: não consigo transcrever") from e2
            raise

# -------------------------------------------------------------
# 8. LOOP PRINCIPAL
# -------------------------------------------------------------
_ocupado = threading.Event()
_ocupado_fundo = threading.Event()   # resposta depois de uma confirmação (roda fora do laço principal)

def ghost_ocupado():
    """True enquanto você fala com o Ghost ou ele ainda está falando (avisos automáticos esperam)."""
    return (_ocupado.is_set() or keyboard.is_pressed('f9') or ativacao.modo() == "dormindo"
            or not texto_queue.empty() or not audio_queue.empty())

# "tchau / boa noite Ghost" = não perturbe: avisos esperam até o próximo F9 (que acorda e já atende o pedido)
FRASE_DORMIR = re.compile(r"(?:(?:ghost|gost)\s+)?(?:tchau|boa noite|ate logo|ate mais|ate amanha|pode descansar|"
                          r"pode dormir|vai dormir|dorme|pode ir)(?:\s+(?:ghost|gost))?(?:\s+(?:obrigado|valeu))?")

def _repouso_hud():
    hud.repouso("dormindo", "Não perturbe · segure o F9 para me chamar") if ativacao.modo() == "dormindo" \
        else hud.repouso("espera", "")

def _tratar_modo(texto, item):
    """'Tchau Ghost' liga o não perturbe; qualquer F9 depois desliga. Devolve True se a frase já foi tratada."""
    n = automacoes.normalizar(texto).strip()
    if FRASE_DORMIR.fullmatch(n):
        ativacao.definir_modo("dormindo")
        parar_fala()
        falar_imediato("Boa noite, senhor. Fico quieto até o senhor me chamar." if "noite" in n
                       else "Até logo, senhor. Fico quieto até o senhor me chamar.")
        _repouso_hud()
        return True
    if ativacao.modo() == "dormindo":
        ativacao.definir_modo("normal")
        _repouso_hud()
    return False

fila_comandos = queue.Queue()   # comandos de voz vindos do F9 ou da ativação por voz

def _escutar_f9():
    """Thread: segurar F9 grava um comando (e interrompe a fala). Um erro numa gravação não mata o F9."""
    while True:
        try:
            keyboard.wait('f9')
            parar_fala()
            hud.ouvindo("Pode falar… (solte o F9 ao terminar)")
            wav = gravar_enquanto_segurar()
            if wav:
                fila_comandos.put({"wav": wav, "f9": True})
            else:
                hud.espera()
        except Exception as e:
            print(f"\n[F9]: erro na gravação ({e!r}).")
            hud.espera()
            time.sleep(0.5)

def _atender_celular(item):
    """Pedido digitado no app do celular: mesmo cérebro do Ghost, resposta por escrito no celular
    (nada é falado no PC). O canal vale também para ações e confirmações que rodam em segundo plano."""
    partes, trava = [], threading.Lock()
    enviado = {"ok": False}

    def falar_cel(t):
        print(f"\n[GHOST -> celular]: {t}")
        with trava:
            if not enviado["ok"]:
                partes.append(t)
                return
        painel.mensagem_celular("ghost", t)         # chegou depois da resposta principal: vai separado

    canal.definir(falar_cel)
    try:
        if item.get("audio"):                       # botão de falar do app (só com https: Tailscale)
            texto = transcrever(item["audio"], item.get("nome_audio", "celular.webm"))
            painel.mensagem_celular("voce", f"(voz) {texto}")
        else:
            texto = item["texto"].strip()
        print(f"\n[Você - celular ({item.get('aparelho', '?')})]: {texto}")
        painel.contar("comandos")
        comando = re.sub(r'^\W*(ghost|gost)\b[,.!?]?', '', texto, flags=re.IGNORECASE).strip(" ,.!?") or texto
        n0 = len(partes)
        sensivel = automacoes.comando_sensivel(comando)
        if sensivel:                                # pelo celular, ação sensível só com "sim" no app
            automacoes.pedir_confirmacao(f"Confirma {sensivel}, senhor?",
                                         lambda: automacoes.executar(comando, falar_cel), falar_cel)
            painel.evento(f"Celular pediu: {sensivel} (aguardando confirmação)", "alerta")
        elif automacoes.executar(comando, falar_cel):
            conversa.registrar(comando, "[comando executado localmente pelo Ghost via celular]")
            painel.contar("comandos_locais")
            painel.evento(f"Celular: {comando[:70]}", "acao")
            for _ in range(80):                 # ações locais rodam em segundo plano: espera a resposta delas
                if len(partes) > n0:
                    break
                time.sleep(0.1)
        else:
            processar_resposta_em_tempo_real(comando)
    except sr.UnknownValueError:
        falar_cel("Não entendi o áudio, senhor.")
    except SemInternet:
        falar_cel(AVISO_SEM_INTERNET)
    except Exception as e:
        falar_cel(f"Erro: {e}")
    finally:
        canal.definir(None)
        with trava:
            enviado["ok"] = True
            texto_final = " ".join(partes)
        painel.mensagem_celular("ghost", texto_final or "Feito, senhor.")


def _ligar(nome, funcao, *args):
    """Liga um serviço sem deixar a falha de um (câmera, notificações...) derrubar o Ghost inteiro."""
    try:
        funcao(*args)
    except Exception as e:
        print(f"\n[SISTEMA]: {nome} não iniciou ({e!r}); o restante segue funcionando.")


def iniciar_ghost():
    _ligar("faixa do topo", hud.iniciar)
    _ligar("painel", painel.iniciar, None, falar_local)                       # tela de indicadores
    painel.evento("Ghost ligado")
    threading.Thread(target=gerador_de_audio, daemon=True, name="gerador-voz").start()
    threading.Thread(target=reprodutor_de_audio, daemon=True, name="reprodutor-voz").start()
    # de manhã, na primeira vez do dia: resumo completo; senão, a saudação
    try:
        falar_imediato(resumo.gerar() if resumo.deve_resumir_agora() else preferencias.carregar()["saudacao"])
    except Exception as e:
        print(f"\n[SISTEMA]: saudação falhou ({e!r}).")
    ultimo_uso = time.time()
    preaquecer_voz()                                                             # frases comuns saem instantâneas
    _ligar("rotina", rotina.iniciar, falar_local, ghost_ocupado, client_groq_fundo, automacoes.pedir_confirmacao)
    # tudo o que o Ghost fala sem ser perguntado passa pela central de avisos (fila única, espera silêncio)
    _ligar("central de avisos", avisos.iniciar, falar_aviso, ghost_livre, ghost_falando, sistema.segundos_ocioso,
           lambda t: painel.mensagem_celular("ghost", t))         # fora do PC: resume e manda ao chat
    _ligar("lembretes", lembretes.iniciar, avisos.para("alta"))
    _ligar("alertas", alertas.iniciar, avisos.para("normal"), ghost_ocupado)
    _ligar("rede", rede.iniciar, avisos.para("normal"), None)                # inventário da rede (só leitura)
    _ligar("vigia da rede", rede.iniciar_vigia, avisos.para("critica"))
    _ligar("guardião", guardiao.iniciar, avisos.para("critica"))             # iscas, roteador, este PC, vencimentos
    _ligar("notificações", notificacoes.iniciar, avisos.para("normal"), None)  # "Senhor, WhatsApp: Leonard"
    _ligar("tarefas", tarefas.iniciar, client_groq_fundo, MODELOS_GROQ[0], avisos.para("alta"))
    _ligar("notícias", noticias.iniciar, client_groq_fundo, MODELOS_GROQ[0], avisos.para("normal"))  # 08:10, no chat
    _ligar("memória longa", memoria_longa.importar_antigos, conversa.recentes())
    threading.Thread(target=_escutar_f9, daemon=True, name="f9").start()
    _ligar("app do celular", celular.iniciar, fila_comandos.put, falar_local)  # pareamento + PIN + Tailscale
    painel.definir_entrada(fila_comandos.put)                                 # chat do painel = mesmo caminho
    ativacao.iniciar()

    while True:
        item = fila_comandos.get()
        _ocupado.set()
        try:
            if item.get("origem") == "celular":
                _atender_celular(item)
                continue

            hud.pensando("Entendendo…")

            t0 = time.perf_counter()
            texto = transcrever(item["wav"])
            painel.medir("transcricao", time.perf_counter() - t0)
            if MOSTRAR_TEMPOS:
                print(f"  [tempo] voz -> texto em {time.perf_counter() - t0:.2f}s")

            print(f"[Você]: {texto}")
            painel.fala("voce", texto)
            modo_antes = ativacao.modo()
            if _tratar_modo(texto, item):
                if ativacao.modo() != modo_antes:
                    painel.evento(f"Modo: {ativacao.modo()}")
                continue
            hud.pensando(f"Você: {texto}")
            parar_fala()

            # Remove o nome "Ghost" da frase, mantendo maiúsculas/acentos (usados no WhatsApp)
            comando = re.sub(r'\b(ghost|gost|goste)\b[,.!?]?', '', texto, flags=re.IGNORECASE).strip(" ,.!?")

            if not comando:
                falar_imediato("Sim, senhor?")
                ativacao.aguardar_comando()
                continue

            # 1º uso da manhã (Ghost aberto desde ontem): resumo do dia; parado há muito tempo: saudação
            if resumo.deve_resumir_agora():
                falar_imediato(resumo.gerar())
            elif time.time() - ultimo_uso > SAUDAR_APOS_MINUTOS * 60:
                falar_imediato(preferencias.carregar()["saudacao"])
            ultimo_uso = time.time()

            # 1º ações locais (instantâneas, sem gastar cota); 2º IA
            pessoas.renovar_falante()
            painel.contar("comandos")
            t_cmd = time.time()
            if automacoes.executar(comando, falar_local):
                # guarda o que o Ghost respondeu de fato: na próxima pergunta a IA sabe do que se trata
                conversa.registrar(comando, contexto.falas_desde(t_cmd) or "[comando executado localmente pelo Ghost]")
                painel.contar("comandos_locais")
                painel.evento(f"Comando: {comando[:80]}", "acao")
            else:
                processar_resposta_em_tempo_real(comando, t0)

        except sr.UnknownValueError:
            painel.contar("nao_entendi")
            falar_imediato("Desculpe, senhor. Não entendi.")
            hud.espera()
        except SemInternet as e:
            print(f"\n[SISTEMA]: {e}")
            hud.erro("Sem internet")
            painel.evento("Sem internet", "erro")
            falar_imediato(AVISO_SEM_INTERNET)          # frase guardada no cache de voz: sai mesmo sem internet
        except Exception as e:
            print(f"\n[SISTEMA]: erro no pedido: {e!r}")
            hud.erro(str(e))
            painel.contar("erros")
            painel.evento(f"Erro: {e}", "erro")
        finally:
            _ocupado.clear()


def main():
    _preparar_processo()
    _iniciar_clientes()
    try:
        iniciar_ghost()
    except KeyboardInterrupt:
        print("\n[GHOST]: encerrado pelo usuário (Ctrl+C).")


if __name__ == "__main__":
    main()
