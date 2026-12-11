"""Notícias: leitura do RSS, junção sem repetidas e filtro da IA (sem internet)."""
from datetime import datetime

from ghost.servicos import noticias

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Ransomware ataca ind&#250;strias em SP - G1</title><link>https://x/1</link>
<pubDate>Fri, 11 Dec 2026 10:00:00 GMT</pubDate><source url="https://g1">G1</source></item>
<item><title>Ransomware ataca ind\xc3\xbastrias em SP - Folha</title><link>https://x/2</link>
<pubDate>Fri, 11 Dec 2026 09:00:00 GMT</pubDate><source url="https://f">Folha</source></item>
<item><title>Noticia velha - G1</title><link>https://x/3</link>
<pubDate>Mon, 01 Dec 2026 09:00:00 GMT</pubDate><source url="https://g1">G1</source></item>
</channel></rss>"""


def test_rss_junta_sem_repetidas_e_sem_velhas():
    itens = noticias.ler_rss(RSS, "segurança")
    assert itens[0]["titulo"] == "Ransomware ataca indústrias em SP" and itens[0]["fonte"] == "G1"
    juntas = noticias.juntar([itens], datetime.fromisoformat("2026-12-11T12:00:00+00:00").timestamp())
    assert [i["titulo"] for i in juntas] == ["Ransomware ataca indústrias em SP"]


def test_filtro_da_ia_e_texto():
    itens = [{"titulo": "A", "fonte": "G1", "tema": "fiscal"}, {"titulo": "B", "fonte": "Valor", "tema": "segurança"}]
    esc = noticias.aplicar_filtro("2| golpe novo de boleto\nlixo\n9|fora\n1|prazo da NF-e", itens)
    assert [(i["titulo"], m) for i, m in esc] == [("B", "golpe novo de boleto"), ("A", "prazo da NF-e")]
    t = noticias.texto_digest(esc, datetime(2026, 12, 11))
    assert t.startswith("Notícias de 11/12") and "- [segurança] B (Valor). golpe novo de boleto" in t
    assert "nada que exija" in noticias.texto_digest([], datetime(2026, 12, 11))
    assert noticias.vencido("2026-12-10", datetime(2026, 12, 11, 8, 30)) and not noticias.vencido(
        "2026-12-10", datetime(2026, 12, 11, 7, 0))
