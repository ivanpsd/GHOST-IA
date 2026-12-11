"""Guardião: regras puras (sem PowerShell, sem rede)."""
from datetime import date, datetime

from ghost.servicos import guardiao


def test_certificado_vale_o_mais_novo_e_avisa_por_faixa():
    certs = [{"s": "CN=PEDACINHO DO SOL ALIMENTOS LTDA:07753772000143, OU=AC", "fim": "2026-02-03T17:27:39"},
             {"s": "CN=PEDACINHO DO SOL ALIMENTOS LTDA:07753772000143, OU=AC", "fim": "2027-01-30T15:58:26"},
             {"s": "CN=PEDACINHO DO SOL ALIMENTOS LTDA:07753772000305, OU=AC", "fim": "2027-08-17T15:28:37"}]
    assert guardiao.avaliar_certificados(certs, date(2026, 12, 11)) == []           # 50 dias: ainda não
    av = guardiao.avaliar_certificados(certs, date(2027, 1, 2))
    assert len(av) == 1 and av[0][0].endswith(":30") and "28 dia" in av[0][1] and "07753772000143" in av[0][1]
    assert guardiao.avaliar_certificados(certs, date(2027, 1, 24))[0][0].endswith(":7")
    assert "VENCEU" in guardiao.avaliar_certificados(certs, date(2027, 2, 1))[0][1]


def test_roteador_falso():
    arp = guardiao.ler_arp("  192.168.50.1          48-a9-8a-11-22-33     dinâmico\n"
                           "  192.168.50.77         48-a9-8a-11-22-33     dinâmico\n")
    assert arp["192.168.50.1"] == "48-a9-8a-11-22-33"
    _, alerta = guardiao.checar_gateway_puro("48-a9-8a-11-22-33", arp, "192.168.50.1")
    assert "192.168.50.77" in alerta
    salvo, alerta = guardiao.checar_gateway_puro(None, {"192.168.50.1": "aa-aa-aa-aa-aa-aa"}, "192.168.50.1")
    assert salvo == "aa-aa-aa-aa-aa-aa" and alerta is None
    _, alerta = guardiao.checar_gateway_puro("aa-aa-aa-aa-aa-aa", {"192.168.50.1": "bb-bb-bb-bb-bb-bb"}, "192.168.50.1")
    assert "mudou" in alerta


def test_avaliar_windows():
    r = {"av": {"on": True, "rt": True, "assinatura": "2026-10-12T17:55:14"},
         "fw": [{"n": "Domain", "on": False}, {"n": "Private", "on": True}, {"n": "Public", "on": False}],
         "admins": ["TI-IVAN\\Administrador", "TI-IVAN\\TI-Ivan", "TI-IVAN\\hacker"],
         "rdp": [{"t": "2026-12-11T03:12:00", "u": "adm", "ip": "45.1.2.3"}], "ameacas": []}
    chaves = {k: t for k, t, _ in guardiao.avaliar_windows(r, ["TI-IVAN\\Administrador", "TI-IVAN\\TI-Ivan"],
                                                           datetime(2026, 12, 11, 9, 0))}
    assert "pc:assinatura" in chaves and "59 dias" in chaves["pc:assinatura"]
    assert "Public" in chaves["pc:firewall"] and "Domain" not in chaves["pc:firewall"]
    assert any(k.startswith("pc:admin:") and "hacker" in k for k in chaves)
    assert any("45.1.2.3" in t for t in chaves.values())
    assert "pc:antivirus" not in chaves


def test_isca(tmp_path, monkeypatch):
    monkeypatch.setattr(guardiao, "ARQ_ESTADO", str(tmp_path / "g.json"))
    feitos = guardiao.plantar(str(tmp_path))
    imp = guardiao._estado()["iscas"][feitos[0]]
    assert guardiao.estado_isca(feitos[0], imp) == "ok"
    with open(feitos[0], "ab") as f:
        f.write(b"x")
    assert guardiao.estado_isca(feitos[0], imp) == "alterada"
    assert guardiao.estado_isca(feitos[0] + ".locked", imp) == "apagada"


def test_rdap():
    j = {"events": [{"eventAction": "registration", "eventDate": "2005-01-01T00:00:00Z"},
                    {"eventAction": "expiration", "eventDate": "2027-03-05T00:00:00Z"}]}
    assert guardiao.ler_rdap_expiracao(j) == date(2027, 3, 5)
    assert guardiao.avaliar_vencimento("o domínio x", date(2027, 3, 5), date(2027, 2, 27), "Renove.")[0].endswith(":7")
