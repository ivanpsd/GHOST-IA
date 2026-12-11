"""
GHOST - Central de avisos: tudo o que o Ghost fala SEM o senhor ter pedido (mensagens, aparelho novo na rede,
servidor caiu, lembrete, tarefa concluída...) passa por aqui, numa fila só.

Regras (para não atropelar nada):
- Nunca fala enquanto: o senhor conversa com o Ghost, o Ghost responde, há uma pergunta/confirmação esperando
  resposta, a janela de resposta está aberta, ou o F9 está apertado.
- Espera o ambiente ficar em SILÊNCIO (ninguém falando perto do microfone) — assim não fala por cima de uma
  conversa sua com outra pessoa. Quanto mais importante o aviso, menos silêncio exige.
- Avisos acumulados saem juntos numa frase só, do mais importante para o menos.
- Aviso comum velho demais é descartado (fica só no painel). Aviso crítico, se esperar demais, fala assim que o
  Ghost terminar o que estiver falando.
- Enquanto fala um aviso, voz alta na sala NÃO o interrompe (só "Ghost" ou F9) — para não cortar no meio.
- Muita coisa de uma vez (4+): vira RESUMO ("WhatsApp: Devoluções (3), Jorge (2)...") em vez de uma fila longa.
- Senhor FORA do PC (sem mexer em teclado/mouse há 5 min): não fala para a sala vazia. Junta tudo; a cada 20 min
  manda um resumo para o chat (painel + app do celular) e, quando o senhor volta, fala um resumo curto.
"""
import re
import threading
import time

# prioridade: (silêncio exigido em s, espera máxima em s até falar mesmo sem silêncio, validade em s)
PRIORIDADES = {
    "critica": (1.5, 90, None),        # servidor/internet caiu
    "alta": (3.0, 300, 3600),          # lembrete, tarefa concluída
    "normal": (6.0, None, 300),        # WhatsApp, aparelho novo, alertas de rotina
}
ORDEM = {"critica": 0, "alta": 1, "normal": 2}
MAX_JUNTOS = 3
RESUMIR_A_PARTIR = 4
INTERVALO_S = 0.5
AUSENTE_S = 300                # sem teclado/mouse por 5 min = fora do PC
RESUMO_CELULAR_S = 1200        # fora do PC: resumo no chat a cada 20 min (se houver novidade)
_ausencia = {"itens": [], "enviados": 0, "ultimo_envio": 0.0, "fora": False}
_ocioso = None                 # ocioso() -> segundos sem mexer no PC
_celular = None                # celular(texto) -> manda para o chat do painel/celular

_fila = []
_trava = threading.Lock()
_falar = None
_livre = None              # livre(segundos_de_silencio) -> True se pode falar agora
_ghost_falando = None      # ghost_falando() -> True enquanto sai áudio
_thread = None


def anunciar(texto, prioridade="normal", chave=None):
    """Põe um aviso na fila. chave: avisos com a mesma chave substituem o anterior ainda não falado."""
    texto = (texto or "").strip()
    if not texto:
        return
    prioridade = prioridade if prioridade in PRIORIDADES else "normal"
    with _trava:
        if chave:
            _fila[:] = [a for a in _fila if a["chave"] != chave]
        _fila.append({"t": time.time(), "texto": texto, "prioridade": prioridade, "chave": chave})
    print(f"\n[AVISO {prioridade}]: na fila: {texto}")


def pendentes():
    with _trava:
        return [dict(a) for a in _fila]


def _juntar(itens):
    """Vários avisos -> uma fala só: "Senhor, 2 avisos. O servidor caiu. WhatsApp: Leonard." """
    if len(itens) == 1:
        return itens[0]["texto"]
    partes = []
    for a in itens:
        t = a["texto"].strip()
        if t.lower().startswith("senhor,"):
            t = t[7:].strip()
        partes.append((t[:1].upper() + t[1:]).rstrip(".") + ".")
    return f"Senhor, {len(itens)} avisos. " + " ".join(partes)


_RE_NOTIF = re.compile(r"^(?:senhor,\s*)?(?P<app>[\w][\w .-]{1,25}):\s*(?P<quem>[^.]{1,60})\.?$", re.I)


def resumir(itens, maximo_textos=2):
    """Muitos avisos -> uma frase (função pura). Notificações ('Senhor, WhatsApp: Jorge.') viram contagem por
    app e remetente; os demais avisos (rede, servidor...) saem por extenso, os mais importantes primeiro."""
    if len(itens) < RESUMIR_A_PARTIR:
        return _juntar(itens)
    apps, outros = {}, []
    for a in sorted(itens, key=lambda a: (ORDEM.get(a["prioridade"], 2), a["t"])):
        m = _RE_NOTIF.match(a["texto"].strip())
        if m and a["prioridade"] == "normal" and not m.group("quem").lower().startswith(("nova notifica", "apareceu")):
            quem = apps.setdefault(m.group("app").strip(), {})
            quem[m.group("quem").strip()] = quem.get(m.group("quem").strip(), 0) + 1
        else:
            outros.append(a)
    partes = []
    for a in outros[:maximo_textos]:
        t = re.sub(r"^senhor,\s*", "", a["texto"].strip(), flags=re.I)
        partes.append((t[:1].upper() + t[1:]).rstrip(".") + ".")
    if len(outros) > maximo_textos:
        partes.append(f"Mais {len(outros) - maximo_textos} aviso(s) no painel.")
    for app, quem in apps.items():
        top = sorted(quem.items(), key=lambda x: -x[1])
        lista = ", ".join(f"{q} ({n})" if n > 1 else q for q, n in top[:3]) + (" e outros" if len(top) > 3 else "")
        partes.append(f"{app}: {lista}.")
    return f"Senhor, {len(itens)} avisos. " + " ".join(partes)


def escolher(agora, livre, falando):
    """Decide o que falar agora (função pura, testável). Devolve (lista de avisos a falar, lista de vencidos)."""
    with _trava:
        vencidos = [a for a in _fila if PRIORIDADES[a["prioridade"]][2] and agora - a["t"] > PRIORIDADES[a["prioridade"]][2]]
        for a in vencidos:
            _fila.remove(a)
        if not _fila:
            return [], vencidos
        _fila.sort(key=lambda a: (ORDEM[a["prioridade"]], a["t"]))
        primeiro = _fila[0]
        silencio, espera_max, _ = PRIORIDADES[primeiro["prioridade"]]
        pode = livre(silencio) or (espera_max is not None and agora - primeiro["t"] > espera_max and not falando())
        if not pode:
            return [], vencidos
        n = len(_fila) if len(_fila) >= RESUMIR_A_PARTIR else MAX_JUNTOS   # muita coisa: sai tudo num resumo
        juntos = _fila[:n]
        del _fila[:n]
        return juntos, vencidos


def _tirar_tudo():
    with _trava:
        itens = list(_fila)
        _fila.clear()
    return itens


def _cuidar_ausencia(agora):
    """True enquanto o senhor está fora do PC (aí nada é falado)."""
    fora = bool(_ocioso) and _ocioso() >= AUSENTE_S
    aus = _ausencia
    if fora:
        if not aus["fora"]:
            aus.update(fora=True, itens=[], enviados=0, ultimo_envio=agora)
        aus["itens"] += _tirar_tudo()
        criticos = [a for a in aus["itens"][aus["enviados"]:] if a["prioridade"] == "critica"]
        novos = aus["itens"][aus["enviados"]:]
        if _celular and novos and (criticos or agora - aus["ultimo_envio"] >= RESUMO_CELULAR_S):
            _celular("(Fora do PC) " + resumir(novos) if len(novos) > 1 else "(Fora do PC) " + novos[0]["texto"])
            aus.update(enviados=len(aus["itens"]), ultimo_envio=agora)
        return True
    if aus["fora"]:                               # voltou: um resumo curto em voz, tudo junto
        aus["fora"] = False
        itens = aus["itens"]
        if itens and _falar:
            r = resumir(itens) if len(itens) > 1 else itens[0]["texto"]
            _falar("Enquanto o senhor esteve fora. " + re.sub(r"^Senhor,\s*", "", r))
        aus["itens"] = []
    return False


def _laco():
    while True:
        time.sleep(INTERVALO_S)
        try:
            if _cuidar_ausencia(time.time()):
                continue
            falar_agora, vencidos = escolher(time.time(), _livre, _ghost_falando)
            for a in vencidos:
                print(f"\n[AVISO]: descartado por ficar velho (o senhor estava ocupado): {a['texto']}")
            if falar_agora and _falar:
                _falar(resumir(falar_agora))
        except Exception as e:
            print(f"\n[AVISO]: erro na central de avisos ({e!r}).")


def iniciar(falar, livre, ghost_falando, ocioso=None, celular=None):
    """falar(texto): fala como AVISO (não interrompível por voz alta). livre(s): pode falar agora com s de silêncio?
    ocioso(): segundos sem mexer no PC; celular(texto): manda ao chat (resumo enquanto o senhor está fora)."""
    global _falar, _livre, _ghost_falando, _thread, _ocioso, _celular
    _falar, _livre, _ghost_falando, _ocioso, _celular = falar, livre, ghost_falando, ocioso, celular
    if _thread is None:
        _thread = threading.Thread(target=_laco, daemon=True, name="avisos")
        _thread.start()


def para(prioridade="normal"):
    """Função 'falar' para entregar a um serviço: tudo o que ele falar vira aviso com essa prioridade."""
    return lambda texto: anunciar(texto, prioridade)
