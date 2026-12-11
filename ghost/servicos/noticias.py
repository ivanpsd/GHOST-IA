"""
GHOST - Notícias que importam para a empresa (para se precaver), uma vez por dia, de graça.

Fonte: Google Notícias (RSS público, sem chave), por temas: segurança digital (ransomware, golpes de boleto,
falhas no Windows/MikroTik/TOTVS), fiscal (reforma tributária, NF-e, Receita/SPED) e o setor (Anvisa,
trigo, transporte). A IA gratuita de fundo filtra o que exige atenção e diz em uma frase por que importa.
Entrega: chat do painel + app do celular, às 08:10 (ou na 1ª varredura depois disso).
Temas mudam em dados/preferencias.json -> "noticias_temas": {"tema": ["busca 1", "busca 2"]}.
"""
import html
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from ghost.nucleo import arquivo, caminhos, preferencias

ARQ = caminhos.dado("noticias.json")
HORA = "08:10"
JANELA_H = 36
MAX_POR_BUSCA = 6
TEMAS_PADRAO = {
    "segurança": ["ransomware empresa Brasil", "golpe boleto falso empresas", "vulnerabilidade crítica Windows atualização",
                  "vulnerabilidade MikroTik", "TOTVS ataque OR vulnerabilidade OR instabilidade"],
    "fiscal": ["reforma tributária CBS IBS empresas", "NF-e nota técnica SEFAZ", "Receita Federal prazo obrigação empresas",
               "SPED EFD prazo"],
    "setor": ["indústria de alimentos Anvisa", "preço do trigo", "greve caminhoneiros OR transporte de cargas"],
}
EMPRESA = ("Pedacinho do Sol Alimentos: indústria de alimentos em Santana de Parnaíba/SP, tributada pelo Lucro Real, "
           "usa ERP TOTVS Protheus (migrando para UPsoftware), rede com roteador MikroTik e PCs Windows.")


def url_busca(termo):
    q = urllib.parse.quote(f"{termo} when:2d")
    return f"https://news.google.com/rss/search?q={q}&hl=pt-BR&gl=BR&ceid=BR:pt-419"


def ler_rss(xml_bytes, tema):
    """RSS do Google Notícias -> [{titulo, fonte, link, t, tema}] (função pura)."""
    itens = []
    for it in ET.fromstring(xml_bytes).iter("item"):
        titulo = html.unescape(it.findtext("title") or "").strip()
        fonte = (it.findtext("source") or "").strip()
        if fonte and titulo.endswith(" - " + fonte):
            titulo = titulo[: -len(fonte) - 3].strip()
        try:
            t = parsedate_to_datetime(it.findtext("pubDate") or "").timestamp()
        except (TypeError, ValueError):
            t = 0
        itens.append({"titulo": titulo, "fonte": fonte, "link": it.findtext("link") or "", "t": t, "tema": tema})
    return itens


def _chave(titulo):
    return re.sub(r"\W+", " ", titulo.lower()).strip()[:70]


def juntar(listas, agora, janela_h=JANELA_H):
    """Junta as buscas, tira repetidas (mesma manchete em vários sites) e as velhas. Mais novas primeiro."""
    vistos, saida = set(), []
    for it in sorted((i for lst in listas for i in lst), key=lambda i: -i["t"]):
        k = _chave(it["titulo"])
        if not it["titulo"] or k in vistos or agora - it["t"] > janela_h * 3600:
            continue
        vistos.add(k)
        saida.append(it)
    return saida


def buscar(temas=None):
    temas = temas or preferencias.carregar().get("noticias_temas") or TEMAS_PADRAO
    listas = []
    for tema, buscas in temas.items():
        for termo in buscas:
            try:
                req = urllib.request.Request(url_busca(termo), headers={"User-Agent": "Mozilla/5.0 Ghost"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    listas.append(ler_rss(r.read(), tema)[:MAX_POR_BUSCA])
            except Exception as e:
                print(f"\n[NOTÍCIAS]: busca '{termo}' falhou ({e!r:.80}).")
    return juntar(listas, time.time())


def prompt_filtro(itens):
    linhas = "\n".join(f"{n}. [{i['tema']}] {i['titulo']} ({i['fonte']})" for n, i in enumerate(itens, 1))
    return (f"EMPRESA: {EMPRESA}\n\nManchetes das últimas 36 h:\n{linhas}\n\n"
            "Escolha NO MÁXIMO 6 que exigem atenção ou ação desta empresa (risco de ataque/golpe, prazo ou mudança "
            "fiscal, custo de insumo, logística). Ignore política, celebridades, opinião e notícia repetida. "
            "Responda só as linhas, neste formato exato: '<número>|<por que importa, até 15 palavras>'. "
            "Se nenhuma importar, responda NENHUMA.")


def aplicar_filtro(resposta, itens):
    """'3|motivo' -> [(item, motivo)] (função pura; ignora linhas fora do formato)."""
    out = []
    for linha in (resposta or "").splitlines():
        m = re.match(r"\s*(\d+)\s*\|\s*(.+)", linha)
        if m and 1 <= int(m.group(1)) <= len(itens):
            out.append((itens[int(m.group(1)) - 1], m.group(2).strip()))
    return out[:6]


def texto_digest(escolhidas, dt):
    if not escolhidas:
        return f"Notícias de {dt:%d/%m}: nada que exija atenção da empresa hoje, senhor."
    linhas = [f"Notícias de {dt:%d/%m} que importam para nós:"]
    for it, motivo in escolhidas:
        linhas.append(f"- [{it['tema']}] {it['titulo']} ({it['fonte']}). {motivo}")
    return "\n".join(linhas)


def gerar(cliente, modelo):
    itens = buscar()[:40]
    if not itens:
        return None
    try:
        r = cliente.chat.completions.create(model=modelo, temperature=0.1, messages=[
            {"role": "user", "content": prompt_filtro(itens)}])
        escolhidas = aplicar_filtro(r.choices[0].message.content, itens)
    except Exception as e:                          # IA fora: manda as 5 mais novas de segurança/fiscal, sem filtro
        print(f"\n[NOTÍCIAS]: filtro da IA falhou ({e!r:.80}); mandando as manchetes.")
        escolhidas = [(i, "") for i in itens if i["tema"] != "setor"][:5]
    dt = datetime.now()
    texto = texto_digest(escolhidas, dt)
    arquivo.salvar_json(ARQ, {"dia": f"{dt:%Y-%m-%d}", "texto": texto,
                              "itens": [dict(i, motivo=m) for i, m in escolhidas]})
    return texto


def ultimas():
    """Para a IA (leitura): o resumo de hoje (ou o último)."""
    d = arquivo.ler_json(ARQ, {}) or {}
    return d.get("texto") or "Ainda não separei as notícias de hoje."


def vencido(ultimo_dia, dt, hora=HORA):
    return ultimo_dia != f"{dt:%Y-%m-%d}" and f"{dt:%H:%M}" >= hora


def iniciar(cliente, modelo, avisar=None):
    def laco():
        while True:
            try:
                dt = datetime.now(timezone.utc).astimezone().replace(tzinfo=None)
                if cliente and vencido((arquivo.ler_json(ARQ, {}) or {}).get("dia"), dt):
                    texto = gerar(cliente, modelo)
                    if texto:
                        from ghost.nucleo import painel
                        painel.mensagem_celular("ghost", texto)
                        painel.evento("Notícias do dia separadas no chat", "info")
                        if avisar and "nada que exija" not in texto:
                            avisar(f"Senhor, separei {texto.count(chr(10))} notícia(s) que importam para nós. Estão no chat do painel.")
            except Exception as e:
                print(f"\n[NOTÍCIAS]: {e!r:.160}")
            time.sleep(600)
    threading.Thread(target=laco, daemon=True, name="noticias").start()
