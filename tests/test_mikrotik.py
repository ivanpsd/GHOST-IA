"""Protocolo da API do MikroTik e regras de segurança do bloqueio (sem roteador de verdade)."""
import io

from ghost.servicos import mikrotik


def test_tamanho_ida_e_volta():
    for n in (0, 1, 0x7F, 0x80, 0x3FFF, 0x4000, 0x1FFFFF, 0x200000, 0xFFFFFFF):
        b = io.BytesIO(mikrotik.codificar_tamanho(n))
        assert mikrotik._ler_tamanho(b.read) == n


def test_sentenca_e_atributos():
    bruto = mikrotik.codificar_sentenca(["!re", "=.id=*A1", "=comment=ghost-bloqueio AA:BB", "=src-mac-address=AA:BB"])
    palavras = mikrotik.ler_sentenca(io.BytesIO(bruto).read)
    assert palavras[0] == "!re"
    assert mikrotik.atributos(palavras) == {".id": "*A1", "comment": "ghost-bloqueio AA:BB", "src-mac-address": "AA:BB"}


def test_mac_e_protecao():
    assert mikrotik.normalizar_mac("aa-bb-cc-00-11-22") == "AA:BB:CC:00:11:22"
    assert mikrotik.normalizar_mac("xx") is None
    assert mikrotik.protegido("m", {"ip": "192.168.50.1"}, "192.168.50.1", "192.168.50.37")
    assert mikrotik.protegido("m", {"ip": "192.168.50.37"}, "192.168.50.1", "192.168.50.37")
    assert mikrotik.protegido("m", {"ip": "192.168.50.9", "critico": True}, "192.168.50.1", "192.168.50.37")
    assert not mikrotik.protegido("m", {"ip": "192.168.50.9"}, "192.168.50.1", "192.168.50.37")


def test_sem_configuracao_fica_desligado(monkeypatch):
    for k in ("MIKROTIK_HOST", "MIKROTIK_USUARIO", "MIKROTIK_SENHA"):
        monkeypatch.delenv(k, raising=False)
    assert mikrotik.bloqueados() == {"configurado": False, "macs": [], "erro": None}


class _RoteadorFalso:
    """Responde como o RouterOS: guarda as regras e devolve !re/!done."""
    def __init__(self):
        self.regras, self.enviado, self.buf = [{".id": "*1", "comment": "regra do senhor"}], [], b""

    def comando(self, *p):
        self.enviado.append(p)
        if p[0] == "/ip/firewall/filter/print":
            return [dict(r) for r in self.regras]
        if p[0] == "/ip/firewall/filter/add":
            a = {k: v for k, _, v in (x[1:].partition("=") for x in p[1:])}
            self.regras.insert(0, {".id": f"*{len(self.regras) + 1}", "comment": a["comment"],
                                   "src-mac-address": a["src-mac-address"]})
            return []
        if p[0] == "/ip/firewall/filter/remove":
            self.regras = [r for r in self.regras if r[".id"] != p[1].split("=")[-1]]
            return []
        raise AssertionError(p)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def test_bloquear_e_desbloquear_so_mexem_nas_regras_do_ghost(monkeypatch, tmp_path):
    r = _RoteadorFalso()
    monkeypatch.setattr(mikrotik, "_conectar", lambda: r)
    monkeypatch.setattr(mikrotik, "ARQ_LOG", str(tmp_path / "log.jsonl"))
    assert mikrotik.bloquear("aa-bb-cc-00-11-22", "celular x") == "bloqueado"
    add = [p for p in r.enviado if p[0].endswith("/add")][0]
    assert "=place-before=*1" in add and "=action=drop" in add and "=chain=forward" in add
    assert mikrotik.bloquear("AA:BB:CC:00:11:22") == "já estava bloqueado"
    assert mikrotik.desbloquear("aa-bb-cc-00-11-22") == "desbloqueado"
    assert r.regras == [{".id": "*1", "comment": "regra do senhor"}]           # a regra dele ficou intacta
