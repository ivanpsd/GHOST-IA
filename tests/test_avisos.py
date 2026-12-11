"""Central de avisos: espera silêncio, prioridade, junta avisos e descarta os velhos."""
import pytest

from ghost.nucleo import avisos


@pytest.fixture(autouse=True)
def fila_limpa():
    avisos._fila.clear()
    yield
    avisos._fila.clear()


def test_espera_silencio_e_fala_quando_livre():
    avisos.anunciar("Senhor, WhatsApp: Leonard.")
    ocupado = lambda s: False  # noqa: E731
    falando = lambda: False  # noqa: E731
    assert avisos.escolher(avisos._fila[0]["t"] + 10, ocupado, falando) == ([], [])     # sala com conversa: espera
    silencio = []
    falar, _ = avisos.escolher(avisos._fila[0]["t"] + 10, lambda s: silencio.append(s) or True, falando)
    assert [a["texto"] for a in falar] == ["Senhor, WhatsApp: Leonard."] and silencio == [6.0]


def test_critico_primeiro_juntos_numa_frase():
    avisos.anunciar("Senhor, WhatsApp: Leonard.")
    avisos.anunciar("Senhor, o SERVIDOR-SADIN caiu.", "critica")
    falar, _ = avisos.escolher(avisos._fila[0]["t"] + 1, lambda s: True, lambda: False)
    assert avisos._juntar(falar) == "Senhor, 2 avisos. O SERVIDOR-SADIN caiu. WhatsApp: Leonard."


def test_critico_fala_mesmo_sem_silencio_depois_de_esperar_e_comum_vence():
    avisos.anunciar("Senhor, apareceu um aparelho novo na rede.")
    avisos.anunciar("Senhor, a internet caiu.", "critica")
    t0 = max(a["t"] for a in avisos._fila)
    falar, vencidos = avisos.escolher(t0 + 400, lambda s: False, lambda: False)
    assert [a["texto"] for a in falar] == ["Senhor, a internet caiu."]               # esperou 90 s: fala
    assert [a["texto"] for a in vencidos] == ["Senhor, apareceu um aparelho novo na rede."]   # 5 min: descartado
    assert avisos.escolher(t0 + 400, lambda s: True, lambda: False) == ([], [])


def test_mesma_chave_substitui():
    avisos.anunciar("internet caiu", "critica", chave="internet")
    avisos.anunciar("internet voltou", "critica", chave="internet")
    assert [a["texto"] for a in avisos._fila] == ["internet voltou"]


def test_frase_da_pausa_diz_o_que_mede():
    from ghost.servicos import alertas
    assert alertas.texto_pausa(60) == "Senhor, já faz 1 hora usando o computador sem parar. Que tal levantar e tomar uma água?"
    assert "1 hora e 30 minutos" in alertas.texto_pausa(90)
    assert "2 horas usando" in alertas.texto_pausa(120)
    assert alertas.PAUSA_APOS_MIN == 60 and alertas.PARADO_CONTA_COMO_PAUSA_MIN == 3


def _av(texto, prio="normal", t=0):
    return {"t": t, "texto": texto, "prioridade": prio, "chave": None}


def test_muitos_avisos_viram_resumo():
    itens = [_av("Senhor, WhatsApp: DEVOLUÇÕES.", t=1), _av("Senhor, WhatsApp: DEVOLUÇÕES.", t=2),
             _av("Senhor, WhatsApp: Jorge.", t=3), _av("Senhor, Outlook: Banco Itaú.", t=4),
             _av("Senhor, o SERVIDOR-SADIN caiu.", "critica", t=5)]
    r = avisos.resumir(itens)
    assert r.startswith("Senhor, 5 avisos. O SERVIDOR-SADIN caiu.")
    assert "WhatsApp: DEVOLUÇÕES (2), Jorge." in r and "Outlook: Banco Itaú." in r
    assert avisos.resumir(itens[:2]) == avisos._juntar(itens[:2])           # poucos: como antes


def test_fora_do_pc_junta_e_resume_na_volta(monkeypatch):
    falado, celular, ocioso = [], [], [600]
    monkeypatch.setattr(avisos, "_falar", falado.append)
    monkeypatch.setattr(avisos, "_celular", celular.append)
    monkeypatch.setattr(avisos, "_ocioso", lambda: ocioso[0])
    avisos._ausencia.update(fora=False, itens=[], enviados=0, ultimo_envio=0)
    avisos.anunciar("Senhor, WhatsApp: Jorge.")
    assert avisos._cuidar_ausencia(1000) is True and not falado and not avisos._fila
    avisos.anunciar("Senhor, o SERVIDOR-SADIN caiu.", "critica")
    avisos._cuidar_ausencia(1001)
    assert celular and "SERVIDOR-SADIN" in celular[-1]                        # crítico vai na hora para o chat
    ocioso[0] = 2
    assert avisos._cuidar_ausencia(1100) is False
    assert falado and falado[0].startswith("Enquanto o senhor esteve fora.") and "Jorge" in falado[0]
