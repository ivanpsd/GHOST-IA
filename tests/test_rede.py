"""Rede (somente leitura): leitura do ARP e do NetBIOS, inventário, procura e apelidos."""
from ghost.servicos import rede

ARP = """
Interface: 192.168.50.37 --- 0x9
  Endereço IP           Endereço físico       Tipo
  192.168.50.1          18-fd-74-ac-ab-15     dinâmico
  192.168.50.7          5c-53-10-4d-4c-2e     dinâmico
  192.168.50.255        ff-ff-ff-ff-ff-ff     estático
  224.0.0.22            01-00-5e-00-00-16     estático
  192.168.50.40         5c:53:10:aa:bb:cc     dynamic
"""

NBT = """
           Tabela de nomes NetBIOS da máquina remota
       Nome               Tipo         Status
    ---------------------------------------------
    TI_GUSTAVO     <00>  EXCLUSIVO   Registrado
    TI             <00>  GRUPO       Registrado
    TI_GUSTAVO     <20>  EXCLUSIVO   Registrado
"""


def test_arp_e_nbtstat():
    t = rede.ler_arp(ARP)
    assert t == {"192.168.50.1": "18-fd-74-ac-ab-15", "192.168.50.7": "5c-53-10-4d-4c-2e",
                 "192.168.50.40": "5c-53-10-aa-bb-cc"}
    assert rede.ler_nbtstat(NBT) == ("TI_GUSTAVO", "TI")
    assert rede.ler_nbtstat("Host não encontrado.") == (None, None)


def test_mac_aleatorio_de_celular():
    assert rede.mac_aleatorio("da-a1-19-00-00-01") and not rede.mac_aleatorio("5c-53-10-4d-4c-2e")


def test_inventario_novos_procura_e_apelido(monkeypatch, tmp_path):
    monkeypatch.setattr(rede, "ARQUIVO", str(tmp_path / "rede.json"))
    inv = {}
    novos = rede.mesclar(inv, {"5c-53-10-4d-4c-2e": {"ip": "192.168.50.7", "nome": "TI_GUSTAVO"}}, agora=1000)
    assert novos == ["5c-53-10-4d-4c-2e"]
    assert rede.mesclar(inv, {"5c-53-10-4d-4c-2e": {"ip": "192.168.50.8", "nome": None}}, agora=2000) == []
    a = inv["5c-53-10-4d-4c-2e"]
    assert a["ip"] == "192.168.50.8" and a["nome"] == "TI_GUSTAVO" and a["primeira_vez"] == 1000   # nome não some
    rede._salvar(inv)
    feito, n = rede.nomear("192.168.50.8", apelido="PC do Gustavo", responsavel="Gustavo", departamento="TI")
    assert n == 1 and feito["responsavel"] == "Gustavo"
    assert rede.procurar(rede.carregar(), "gustavo")[0]["apelido"] == "PC do Gustavo"
    assert rede.nomear("nao-existe")[0] is None
    assert rede.online(a, agora=2000 + 60) and not rede.online(a, agora=2000 + rede.ONLINE_S + 1)


def test_ip_exato_nao_pega_vizinhos():
    inv = {"a": {"ip": "192.168.50.1", "mac": "a"}, "b": {"ip": "192.168.50.10", "mac": "b"}}
    assert [x["mac"] for x in rede.procurar(inv, "192.168.50.1")] == ["a"]


def test_alerta_so_depois_de_2_falhas_e_aviso_de_volta():
    e = {}
    assert rede.registrar_teste("srv", False, 0, e) == (None, None)          # 1 falha: ainda não avisa
    assert rede.registrar_teste("srv", False, 60, e) == ("caiu", None)
    assert rede.registrar_teste("srv", False, 120, e) == (None, None)        # não repete
    assert rede.registrar_teste("srv", True, 300, e) == ("voltou", 5)
    assert rede.registrar_teste("srv", False, 360, e) == (None, None)        # oscilou 1 vez: sem alarme
    assert rede.registrar_teste("srv", True, 420, e) == (None, None)


def test_historico_da_internet_separa_provedor_de_rede_interna():
    linhas = [{"t": 0, "gw_ms": 1, "net_ms": 5}, {"t": 60, "gw_ms": 1, "net_ms": None}, {"t": 120, "gw_ms": 1, "net_ms": None},
              {"t": 180, "gw_ms": 1, "net_ms": 7}, {"t": 240, "gw_ms": None, "net_ms": None}, {"t": 300, "gw_ms": 2, "net_ms": 6}]
    r = rede.resumir_internet(linhas, 0, 300)
    assert r["disponibilidade"] == 50.0 and r["latencia_media"] == 6 and r["latencia_max"] == 7
    assert [(q["min"], q["causa"]) for q in r["quedas"]] == [(2, "provedor de internet"), (1, "rede interna/roteador")]


def test_exportar_excel(monkeypatch, tmp_path):
    import pytest
    openpyxl = pytest.importorskip("openpyxl")
    from ghost.nucleo import arquivo
    monkeypatch.setattr(rede, "ARQUIVO", str(tmp_path / "rede.json"))
    monkeypatch.setattr(rede, "PASTA_EXPORTAR", str(tmp_path / "rel"))
    monkeypatch.setattr(rede, "ARQ_INTERNET", str(tmp_path / "internet.jsonl"))
    monkeypatch.setattr(rede, "ARQ_EVENTOS", str(tmp_path / "eventos.jsonl"))
    rede._salvar({"m1": {"mac": "m1", "ip": "192.168.50.120", "nome": "SERVIDOR-SADIN", "critico": True,
                         "primeira_vez": 1, "ultima_vez": 2}})
    arquivo.acrescentar_jsonl(rede.ARQ_INTERNET, {"t": 1_800_000_000, "gw_ms": 1, "net_ms": 5})
    arquivo.acrescentar_jsonl(rede.ARQ_EVENTOS, {"t": 1_800_000_000, "nome": "SERVIDOR-SADIN", "tipo": "caiu", "min": None})
    wb = openpyxl.load_workbook(rede.exportar())
    assert wb.sheetnames == ["Inventário", "Quedas", "Internet por dia"]
    assert wb["Inventário"]["D2"].value == "SERVIDOR-SADIN" and wb["Inventário"]["H2"].value == "sim"
    assert wb["Internet por dia"]["B2"].value == 100.0


def test_tipo_de_aparelho_para_o_mapa():
    t = lambda nome, ip="192.168.50.9": rede.tipo_aparelho({"nome": nome, "ip": ip}, "192.168.50.1")  # noqa: E731
    assert t("x", "192.168.50.1") == "roteador" and t("SERVIDOR-SADIN") == "servidor"
    assert t("IMP_FIN") == "impressora" and t("NPI3328AD") == "impressora" and t("SEC8425196B52B5") == "impressora"
    assert t("ADM-PAULA") == "computador" and t(None) == "desconhecido"


def test_hud_da_rede_servido_com_a_chave(monkeypatch, tmp_path):
    import json
    import urllib.request

    from ghost.nucleo import painel
    monkeypatch.setitem(painel.HUDS, "rede", ("Link neural da rede", lambda: {"aparelhos": [], "internet": {}, "gerado": 1}))
    painel.iniciar(abrir=False)
    base = f"http://127.0.0.1:{painel._servidor.server_address[1]}"
    html = urllib.request.urlopen(f"{base}/hud/rede?t={painel._token}").read().decode()
    assert "LINK NEURAL" in html and painel._token in html and "__GHOST_TOKEN__" not in html
    assert json.loads(urllib.request.urlopen(f"{base}/hud/rede/dados?t={painel._token}").read())["gerado"] == 1
    import urllib.error
    try:
        urllib.request.urlopen(f"{base}/hud/rede/dados?t=errada")
        raise AssertionError("deveria negar")
    except urllib.error.HTTPError as e:
        assert e.code == 403


def test_departamentos_e_edicao_pela_tela(monkeypatch, tmp_path):
    monkeypatch.setattr(rede, "ARQUIVO", str(tmp_path / "rede.json"))
    monkeypatch.setattr(rede, "ARQ_DEPARTAMENTOS", str(tmp_path / "deps.json"))
    rede._salvar({"m1": {"mac": "m1", "ip": "192.168.50.13", "nome": "SEC8425196B52B5"},
                  "m2": {"mac": "m2", "ip": "192.168.50.18", "nome": "ADM-PAULA"}})
    assert rede.definir_departamentos(["TI", "Financeiro", "Comercial", "RH", "Produção", "rh"]) == \
        ["TI", "Financeiro", "Comercial", "RH", "Produção"]                       # "rh" repetido não duplica
    feitos, nao, amb = rede.atribuir_departamento(["192.168.50.18", "192.168.50.99"], "Financeiro")
    assert feitos == ["ADM-PAULA"] and nao == ["192.168.50.99"] and amb == []
    a = rede.editar("m1", {"apelido": "Impressora Financeiro", "departamento": "Administrativo", "critico": False})
    assert a["apelido"] == "Impressora Financeiro" and a["critico"] is False
    assert "Administrativo" in rede.departamentos()                               # criado ao usar
    assert "responsavel" not in rede.editar("m1", {"responsavel": ""})            # vazio apaga
    assert rede.definir_departamentos(["Produção"], remover=True).count("Produção") == 0
    assert rede.editar("nao-existe", {"apelido": "x"}) is None


def test_frase_de_departamento_nao_reabre_o_mapa(monkeypatch):
    import pytest
    pytest.importorskip("pyautogui")
    from ghost.automacao import automacoes as a
    from ghost.nucleo import painel
    abertos = []
    monkeypatch.setattr(painel, "abrir_hud", lambda nome: abertos.append(nome) or True)
    assert a._tratar_hud(a.normalizar("mostre o link neural da rede"), lambda t: None) is True
    assert abertos == ["rede"]
    for frase in ("Consegue criar quatro departamentos no link neural? RH, financeiro, comercial e produção",
                  "no link neural coloque a impressora no financeiro"):
        assert a._tratar_hud(a.normalizar(frase), lambda t: None) is not True
    assert abertos == ["rede"]


# ---------------- agentes MeshCentral
GUSTAVO = {"name": "Ti_Gustavo", "ip": "192.168.50.7", "conn": 1, "users": ["TI_GUSTAVO\\gusta"],
           "lastbootuptime": 1792148496000, "osdesc": "Windows 11 Home", "idletime": 12,
           "av": [{"product": "Windows Defender", "updated": True, "enabled": True}],
           "wsc": {"antiVirus": "OK", "autoUpdate": "OK", "firewall": "OK"}, "pr": []}
IVAN = {"name": "Ti-Ivan", "ip": "192.168.50.37", "conn": 1, "users": ["TI-IVAN\\TI-Ivan"],
        "av": [{"product": "Windows Defender", "updated": True, "enabled": True}],
        "wsc": {"antiVirus": "OK", "autoUpdate": "OK", "firewall": "WARNING"}, "pr": ["File Rename"]}
INV = {"m": {"ip": "192.168.50.7", "apelido": "PC do Gustavo", "responsavel": "Gustavo", "departamento": "TI"}}


def test_resumo_e_problemas():
    r = rede.resumo_agente(IVAN)
    assert r["usuarios"] == ["TI-Ivan"] and r["ligado"] and not r["firewall_ok"]
    assert rede.problemas_agente(r) == ["firewall com alerta", "reinício pendente"]
    assert rede.problemas_agente(rede.resumo_agente(GUSTAVO)) == []


def test_texto_procura_alertas_e_sem_tempo_de_inatividade():
    t = rede.texto_agentes([GUSTAVO, IVAN], INV, "procurar", "gustavo")
    assert "PC do Gustavo (Gustavo, TI)" in t and "logado: gusta" in t and "segurança em ordem" in t
    assert "inativ" not in t.lower()                                 # tempo ocioso da pessoa não é informado
    a = rede.texto_agentes([GUSTAVO, IVAN], INV, "alertas")
    assert "Ti-Ivan: firewall com alerta, reinício pendente" in a and "Gustavo" not in a
    assert "Nenhuma máquina" in rede.texto_agentes([GUSTAVO], INV, "procurar", "paula")


def test_sem_configuracao(monkeypatch):
    for k in ("MESH_URL", "MESH_USUARIO", "MESH_SENHA"):
        monkeypatch.delenv(k, raising=False)
    rede._cache_mesh.update(t=0, dados=None, erro=None)
    assert "não está configurado" in rede.consultar_agentes()


# ---------------- ações manuais e impressoras
def test_pacote_wake_on_lan():
    p = rede.pacote_wol("5c-53-10-4d-4c-2e")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("5c53104d4c2e")
    import pytest
    with pytest.raises(ValueError):
        rede.pacote_wol("xx")


def test_acao_manual_so_lista_fechada(monkeypatch, tmp_path):
    import pytest
    monkeypatch.setattr(rede, "ARQUIVO", str(tmp_path / "rede.json"))
    rede._salvar({"m1": {"mac": "m1", "ip": "192.168.50.7"}})
    with pytest.raises(ValueError, match="não permitida"):
        rede.acao_manual("m1", "formatar")
    with pytest.raises(ValueError, match="inventário"):
        rede.acao_manual("nao-existe", "ligar")
    with pytest.raises(ValueError, match="vazia"):
        rede.acao_manual("m1", "mensagem", "  ")


def test_snmp_ida_e_volta():
    pedido = rede.snmp_pedido("1.3.6.1.2.1.43.11.1.1.9.1", proximo=True)
    assert pedido[0] == 0x30 and b"public" in pedido and bytes([0xA1]) in pedido
    # resposta fabricada: GetResponse com o nível 1234 no OID 1.3.6.1.2.1.43.11.1.1.9.1.1
    vb = rede._ber(0x30, rede._ber(0x30, rede._ber_oid("1.3.6.1.2.1.43.11.1.1.9.1.1") + rede._ber_int(1234)))
    pdu = rede._ber(0xA2, rede._ber_int(1) + rede._ber_int(0) + rede._ber_int(0) + vb)
    resp = rede._ber(0x30, rede._ber_int(0) + rede._ber(0x04, b"public") + pdu)
    assert rede.snmp_resposta(resp) == ("1.3.6.1.2.1.43.11.1.1.9.1.1", 1234)


def test_erros_e_nivel_da_impressora():
    assert rede.erros_impressora(bytes([0b00110000, 0b00000100])) == ["pouco toner", "sem toner", "bandeja vazia"]
    assert rede.nivel_pct(380, 1000) == "38%" and rede.nivel_pct(-3, -2) == "tem (sem medida)"


def test_agente_casa_pelo_nome_mesmo_com_ip_ipv6():
    inv = {"aa": {"mac": "aa", "ip": "192.168.50.7", "nome": "TI_GUSTAVO"},
           "bb": {"mac": "bb", "ip": "192.168.50.37", "nome": "TI-IVAN"}}
    assert rede.aparelho_do_agente({"nome": "Ti_Gustavo", "ip": "fe80::1%9"}, inv)["mac"] == "aa"
    assert rede.aparelho_do_agente({"nome": "Ti-Ivan", "ip": "192.168.50.37"}, inv)["mac"] == "bb"
    assert rede.aparelho_do_agente({"nome": "Outro", "ip": "192.168.50.37"}, inv)["mac"] == "bb"   # cai no IP
    assert rede.aparelho_do_agente({"nome": "Outro", "ip": "10.0.0.1"}, inv) is None



def test_fabricante_pela_lista_do_ieee():
    tabela = rede.ler_oui("D8-36-5F   (hex)\t\tIntelbras\nD836 5F     (base 16)\t\tIntelbras\n"
                          "04-BF-1B   (hex)\t\tDell Inc.\n")
    assert tabela == {"d8365f": "Intelbras", "04bf1b": "Dell Inc."}
    assert rede.fabricante("d8-36-5f-e9-39-df", tabela) == "Intelbras"
    assert rede.fabricante("12-e9-01-ac-fb-c0", tabela) == "MAC privado (celular/notebook)"
    assert rede.fabricante("aa-00-00-00-00-00", {}) is not None        # bit local ligado = privado
    assert rede.fabricante("00-11-22-33-44-55", tabela) is None


def test_presenca_entra_na_hora_e_sai_depois_de_duas_varreduras():
    aus = {}
    assert rede.eventos_presenca(None, {"a"}, aus) == ([], [])
    assert rede.eventos_presenca({"a"}, {"a", "b"}, aus) == (["b"], [])
    assert rede.eventos_presenca({"a", "b"}, {"a"}, aus) == ([], [])          # 1ª ausência: ainda não saiu
    assert rede.eventos_presenca({"a"}, {"a"}, aus) == ([], ["b"])            # 2ª ausência seguida: saiu
    assert rede.eventos_presenca({"a"}, {"a"}, aus) == ([], [])               # não repete
    aus2 = {}
    rede.eventos_presenca({"a", "c"}, {"a"}, aus2)
    assert rede.eventos_presenca({"a"}, {"a", "c"}, aus2) == ([], [])         # piscou e voltou: sem evento


def test_auditoria_ajusta_risco_pelo_tipo():
    a = {"mac": "m", "ip": "1.1.1.1", "nome": "X"}
    niveis = {x["porta"]: x["nivel"] for x in rede.achados_de(a, [3389, 445, 9100], "computador")}
    assert niveis == {3389: "alto", 445: "medio", 9100: "baixo"}
    assert [x["porta"] for x in rede.achados_de(a, [9100, 80], "impressora")] == [80]
    assert rede.achados_de(a, [80], "camera")[0]["nivel"] == "medio"
    assert rede.achados_de(a, [445], "servidor")[0]["nivel"] == "baixo"


def test_fabricante_pela_lista_reserva_do_wireshark():
    t = rede.ler_manuf("# comentário\n00:00:0C\tCisco\tCisco Systems, Inc\nD8:36:5F\tIntelbr\tIntelbras\n00:1B:C5:00:00/36\tX\tY\n")
    assert t == {"00000c": "Cisco Systems, Inc", "d8365f": "Intelbras"}


def test_desconhecido_so_quem_e_novo_ou_sem_nome():
    agora = 1_000_000_000
    velho = agora - 30 * 86400
    assert not rede.desconhecido({"nome": "ADM-PAULA", "primeira_vez": velho}, agora)
    assert rede.desconhecido({"nome": None, "primeira_vez": velho}, agora)
    assert rede.desconhecido({"nome": "CELULAR-X", "primeira_vez": agora - 3600}, agora)
    assert not rede.desconhecido({"primeira_vez": agora, "apelido": "Câmera"}, agora)
    assert rede.achados_de({"mac": "m"}, [23], "impressora")[0]["nivel"] == "medio"
    assert rede.achados_de({"mac": "m"}, [23], "roteador")[0]["nivel"] == "alto"


def test_nome_padrao_da_brother_e_impressora():
    assert rede.tipo_aparelho({"nome": "BRN001BA97D367C", "ip": "1.1.1.9"}) == "impressora"


def test_alerta_fora_do_horario_e_suspeito():
    from datetime import datetime
    ev = {"evento": "entrou", "nome": "aparelho sem nome", "ip": "10.0.0.9", "desconhecido": True, "suspeito": False,
          "fabricante": "Tenda"}
    assert rede.alerta_presenca([ev], datetime(2026, 12, 9, 10, 0)) is None          # quarta, expediente
    assert "fora do horário" in rede.alerta_presenca([ev], datetime(2026, 12, 9, 22, 5))
    assert rede.alerta_presenca([ev], datetime(2026, 12, 13, 10, 0))                  # domingo
    sus = dict(ev, desconhecido=False, suspeito=True)
    assert "SUSPEITO" in rede.alerta_presenca([sus], datetime(2026, 12, 9, 10, 0))
    assert rede.alerta_presenca([dict(ev, evento="saiu")], datetime(2026, 12, 9, 22, 0)) is None


def test_briefing_resume_o_que_importa():
    from datetime import datetime
    dt = datetime(2026, 12, 10, 7, 40)
    d = {"resumo": {"ligados": 40, "desconhecidos_ligados": 2, "suspeitos": 0},
         "aparelhos": [{"nome": "novo", "ip": "10.0.0.7", "primeira_vez": dt.timestamp() - 3600}],
         "auditoria": {"achados": [{"nivel": "alto", "nome": "TI-Ivan", "servico": "RDP"}]}}
    pres = [{"evento": "entrou", "desconhecido": True, "nome": "x", "t": datetime(2026, 12, 9, 23, 10).timestamp()}]
    t = rede.texto_briefing(d, pres, dt)
    assert "40 aparelhos" in t and "Novos" in t and "23:10" in t and "TI-Ivan: RDP" in t
    assert rede.briefing_vencido("2026-12-09", dt) and not rede.briefing_vencido("2026-12-10", dt)
    assert not rede.briefing_vencido(None, datetime(2026, 12, 10, 6, 0))
