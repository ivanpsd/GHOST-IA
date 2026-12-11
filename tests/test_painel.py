"""Tela de indicadores: contadores, foto do momento, exportação e servidor local."""
import json
import urllib.request

import pytest

from ghost.nucleo import painel
from tests.conftest import windows


def test_contadores_e_falas():
    painel.contar("teste_x")
    painel.contar("teste_x", 2)
    painel.fala("voce", "abre o excel")
    painel.estado("pensando", "Você: abre o excel")
    painel.medir("transcricao", 0.4)
    f = painel.foto()
    assert f["contadores"]["teste_x"] == 3
    assert f["falas"]["voce"] == "abre o excel"
    assert f["estado"]["nome"] == "pensando"
    assert 0.4 in f["medidas"]["transcricao"]
    json.dumps(f, default=str)                        # a janela recebe isso como JSON


def test_exportar_gera_excel(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    monkeypatch.setattr(painel, "PASTA_EXPORTAR", str(tmp_path))
    painel.evento("teste de exportação", "acao")
    caminho = painel.exportar()
    wb = openpyxl.load_workbook(caminho)
    assert wb.sheetnames == ["Resumo", "Histórico", "Eventos", "Rotina de hoje"]
    assert wb["Resumo"]["A1"].value == "Indicador"


def test_servidor_exige_token(monkeypatch):
    monkeypatch.setattr(painel, "PORTA", 0)
    monkeypatch.setattr(painel, "_coletar", lambda: None)
    painel.iniciar(abrir=False)
    base = painel.endereco().split("?")[0]
    with pytest.raises(urllib.error.HTTPError) as erro:
        urllib.request.urlopen(base + "estado?t=errado", timeout=5)
    assert erro.value.code == 403
    with urllib.request.urlopen(painel.endereco().replace("/?", "/estado?"), timeout=5) as r:
        assert "estado" in json.loads(r.read())
    with urllib.request.urlopen(painel.endereco(), timeout=5) as r:
        html = r.read().decode()
    assert "__GHOST_TOKEN__" not in html and html.startswith("<!doctype html>")


def test_criar_demonstracao(tmp_path, monkeypatch):
    monkeypatch.setattr(painel, "PASTA_DEMO", str(tmp_path))
    caminho = painel.criar_demonstracao(abrir=False)
    html = open(caminho, encoding="utf-8").read()
    assert "GhostNucleo" in html and 'src="nucleo.js"' not in html and "__GHOST_TOKEN__" in html
    assert (tmp_path / "celular.html").exists() and (tmp_path / "icone-192.png").exists()


def test_imagem_para_o_celular():
    from PIL import Image

    from ghost.nucleo import painel
    ids = [painel.imagem_celular(Image.new("RGB", (2560, 1440), "black"), f"Monitor {i}") for i in range(10)]
    assert painel.imagem(ids[0]) is None and painel.imagem(ids[-1])[:2] == b"\xff\xd8"     # guarda só as últimas
    msg = painel.foto()["celular"][-1]
    assert msg["imagem"] == ids[-1] and msg["texto"] == "Monitor 9"


def test_pedido_de_print():
    pytest.importorskip("pyautogui")
    from ghost.automacao import automacoes as a
    assert a._pedido_de_print(a.normalizar("Me manda print da tela?"))
    assert a._pedido_de_print(a.normalizar("Quero print do monitor 1"))
    assert not a._pedido_de_print(a.normalizar("imprime o relatório"))
    assert not a._pedido_de_print(a.normalizar("como tirar print no Excel?"))


def test_resumo_saude_calcula_percentual_e_modelos():
    from ghost.nucleo import painel
    r = painel.resumo_saude({"dia": "2026-12-10", "comandos": 20, "comandos_locais": 15, "ia_respostas": 5,
                             "cota_estourada": 2, "modelo:groq": 4, "modelo:gemini": 1})
    assert r["pct_local"] == 75 and r["cota_estourada"] == 2 and r["modelos"] == {"groq": 4, "gemini": 1}
    assert painel.resumo_saude({"dia": "x"})["pct_local"] is None


@windows
def test_rotas_novas_chat_seguranca_memoria_saude(tmp_path, monkeypatch):
    import json
    import urllib.request

    from ghost.automacao import automacoes
    from ghost.ia import memoria
    from ghost.nucleo import painel
    from ghost.servicos import rede
    monkeypatch.setattr(rede, "ARQUIVO", str(tmp_path / "rede.json"))
    monkeypatch.setattr(rede, "ARQ_PRESENCA", str(tmp_path / "presenca.jsonl"))
    monkeypatch.setattr(rede, "ARQ_AUDITORIA", str(tmp_path / "auditoria.json"))
    monkeypatch.setattr(rede, "gateway", lambda: None)
    monkeypatch.setattr(memoria, "ARQUIVO", str(tmp_path / "memoria.json"))
    monkeypatch.setattr(automacoes, "ARQ_ENSINADOS", str(tmp_path / "ensinados.json"))
    monkeypatch.setattr(painel, "ARQ_SAUDE", str(tmp_path / "saude.jsonl"))
    memoria._salvar_fatos([{"texto": "gosta de café", "data": "2026-12-01"}])
    automacoes.ensinar("mapa", "mostrar o link neural da rede")
    rede._salvar({"aa-bb-cc-00-00-01": {"mac": "aa-bb-cc-00-00-01", "ip": "10.0.0.5", "nome": "PC1",
                                         "ultima_vez": 9e12, "primeira_vez": 9e12}})
    recebidos = []
    painel.definir_entrada(recebidos.append)
    monkeypatch.setattr(painel, "PORTA", 0)
    monkeypatch.setattr(painel, "_coletar", lambda: None)
    painel.iniciar(abrir=False)
    base = painel.endereco().split("/?")[0] + "/"
    token = painel.endereco().split("t=")[1]

    def get(rota):
        with urllib.request.urlopen(f"{base}{rota}?t={token}", timeout=5) as r:
            return json.loads(r.read())

    def post(rota, corpo):
        req = urllib.request.Request(f"{base}{rota}?t={token}", data=json.dumps(corpo).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    assert post("chat", {"texto": "oi Ghost"}) == {"ok": True}
    assert recebidos[-1] == {"texto": "oi Ghost", "origem": "celular", "aparelho": "painel"}
    s = get("seguranca")
    assert s["resumo"]["ligados"] == 1 and s["aparelhos"][0]["situacao"] == "desconhecido"
    assert post("seguranca/marcar", {"mac": "aa-bb-cc-00-00-01", "situacao": "conhecido"}) == {"ok": True}
    assert get("seguranca")["aparelhos"][0]["situacao"] == "conhecido"
    m = get("memoria")
    assert m["fatos"][0]["texto"] == "gosta de café" and m["comandos"] == [{"frase": "mapa", "faz": "mostrar o link neural da rede"}]
    assert post("memoria/esquecer", {"texto": "gosta de café"}) == {"ok": True} and memoria.carregar_fatos() == []
    assert post("comandos/esquecer", {"frase": "mapa"}) == {"ok": True} and automacoes.ensinados() == {}
    assert isinstance(get("saude")["dias"], list)
