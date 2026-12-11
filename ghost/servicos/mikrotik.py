"""
GHOST - Bloqueio de aparelhos no roteador MikroTik (RouterOS API).

SÓ MANUAL: chamado apenas pelos botões do painel (com confirmação na tela). A IA e a voz não têm ferramenta
para isso, de propósito.

Como bloqueia: uma regra de firewall por aparelho, no topo da chain "forward", descartando o tráfego que sai
do MAC dele (o aparelho continua no Wi-Fi/cabo, mas não chega na internet nem em outras redes). Cada regra
leva o comentário "ghost-bloqueio <MAC>", então desbloquear é só apagar essas regras. Nada mais do roteador
é alterado.

Configuração (no .env, preenchida pelo senhor):
  MIKROTIK_HOST=192.168.50.1
  MIKROTIK_USUARIO=ghost           (crie um usuário só para o Ghost, grupo com política api, read, write)
  MIKROTIK_SENHA=...
  MIKROTIK_PORTA=8729              (8729 = API com SSL; 8728 = sem SSL, a senha trafega aberta na rede)
Sem essas variáveis, o recurso fica desligado e os botões nem aparecem.
"""
import os
import socket
import ssl
import threading
import time

from ghost.nucleo import arquivo, caminhos

ARQ_LOG = caminhos.dado("rede_bloqueios.jsonl")
PREFIXO = "ghost-bloqueio "
CACHE_S = 60
_cache = {"t": 0.0, "macs": None, "erro": None}
_trava = threading.Lock()


# ---------------------------------------------------------------- protocolo (funções puras)
def codificar_tamanho(n):
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return (n | 0x8000).to_bytes(2, "big")
    if n < 0x200000:
        return (n | 0xC00000).to_bytes(3, "big")
    if n < 0x10000000:
        return (n | 0xE0000000).to_bytes(4, "big")
    return b"\xf0" + n.to_bytes(4, "big")


def codificar_sentenca(palavras):
    out = b""
    for p in palavras:
        b = p.encode("utf-8")
        out += codificar_tamanho(len(b)) + b
    return out + b"\x00"


def _ler_tamanho(ler):
    c = ler(1)[0]
    if c < 0x80:
        return c
    if c < 0xC0:
        return ((c & 0x3F) << 8) | ler(1)[0]
    if c < 0xE0:
        return ((c & 0x1F) << 16) | int.from_bytes(ler(2), "big")
    if c < 0xF0:
        return ((c & 0x0F) << 24) | int.from_bytes(ler(3), "big")
    return int.from_bytes(ler(4), "big")


def ler_sentenca(ler):
    palavras = []
    while True:
        n = _ler_tamanho(ler)
        if n == 0:
            return palavras
        palavras.append(ler(n).decode("utf-8", "replace"))


def atributos(palavras):
    """['!re', '=.id=*1', '=comment=x'] -> {'.id': '*1', 'comment': 'x'}"""
    d = {}
    for p in palavras[1:]:
        if p.startswith("="):
            k, _, v = p[1:].partition("=")
            d[k] = v
    return d


def normalizar_mac(mac):
    h = "".join(c for c in (mac or "").upper() if c in "0123456789ABCDEF")
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)) if len(h) == 12 else None


# ---------------------------------------------------------------- conexão
def configuracao():
    host, usuario = os.environ.get("MIKROTIK_HOST", "").strip(), os.environ.get("MIKROTIK_USUARIO", "").strip()
    if not host or not usuario or not os.environ.get("MIKROTIK_SENHA"):
        return None
    return {"host": host, "usuario": usuario, "senha": os.environ["MIKROTIK_SENHA"],
            "porta": int(os.environ.get("MIKROTIK_PORTA", "8729") or 8729)}


def configurado():
    return configuracao() is not None


class Conexao:
    def __init__(self, cfg, tempo=6):
        s = socket.create_connection((cfg["host"], cfg["porta"]), tempo)
        if cfg["porta"] == 8729:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False            # o MikroTik usa certificado próprio (rede interna)
            ctx.verify_mode = ssl.CERT_NONE
            try:
                ctx.set_ciphers("DEFAULT:@SECLEVEL=0")  # RouterOS antigo ainda negocia cifras fracas
            except ssl.SSLError:
                pass
            s = ctx.wrap_socket(s)
        s.settimeout(tempo)
        self.s = s
        self.comando("/login", f"=name={cfg['usuario']}", f"=password={cfg['senha']}")

    def _ler(self, n):
        b = b""
        while len(b) < n:
            parte = self.s.recv(n - len(b))
            if not parte:
                raise ConnectionError("o roteador fechou a conexão")
            b += parte
        return b

    def comando(self, *palavras):
        self.s.sendall(codificar_sentenca(palavras))
        linhas = []
        while True:
            sent = ler_sentenca(self._ler)
            if not sent:
                continue
            if sent[0] in ("!trap", "!fatal"):
                msg = atributos(sent).get("message", " ".join(sent))
                if sent[0] == "!trap":                # ainda vem um !done depois do !trap
                    while ler_sentenca(self._ler)[:1] != ["!done"]:
                        pass
                raise RuntimeError(f"roteador recusou: {msg}")
            if sent[0] == "!re":
                linhas.append(atributos(sent))
            if sent[0] == "!done":
                return linhas

    def __enter__(self):
        return self

    def __exit__(self, *a):
        try:
            self.s.close()
        except OSError:
            pass


def _conectar():
    cfg = configuracao()
    if not cfg:
        raise RuntimeError("roteador não configurado (MIKROTIK_* no .env)")
    return Conexao(cfg)


# ---------------------------------------------------------------- ações (só leitura + as 2 ações manuais)
def testar():
    """Só leitura: nome do roteador. Para conferir usuário/senha."""
    with _conectar() as c:
        r = c.comando("/system/identity/print")
    return (r[0] if r else {}).get("name", "?")


def _regras(c):
    return [r for r in c.comando("/ip/firewall/filter/print", "=.proplist=.id,comment,src-mac-address")
            if (r.get("comment") or "").startswith(PREFIXO)]


def bloqueados(forcar=False):
    """MACs bloqueados pelo Ghost (cache de 1 min para o painel não consultar o roteador a cada atualização)."""
    if not configurado():
        return {"configurado": False, "macs": [], "erro": None}
    with _trava:
        if forcar or time.time() - _cache["t"] > CACHE_S:
            try:
                with _conectar() as c:
                    _cache["macs"] = sorted({r.get("src-mac-address", "").upper() for r in _regras(c)} - {""})
                _cache["erro"] = None
            except Exception as e:
                _cache["erro"] = str(e)[:160]
            _cache["t"] = time.time()
        return {"configurado": True, "macs": _cache["macs"] or [], "erro": _cache["erro"]}


def protegido(mac, inventario_item, gateway_ip, meu_ip):
    """Aparelhos que o painel nunca deixa bloquear: o roteador e o próprio PC do Ghost (função pura)."""
    ip = (inventario_item or {}).get("ip")
    return ip in (gateway_ip, meu_ip) or (inventario_item or {}).get("critico") is True


def bloquear(mac, nome=""):
    mac_n = normalizar_mac(mac)
    if not mac_n:
        raise ValueError("MAC inválido")
    with _conectar() as c:
        if any(r.get("src-mac-address", "").upper() == mac_n for r in _regras(c)):
            return "já estava bloqueado"
        primeira = c.comando("/ip/firewall/filter/print", "=.proplist=.id")
        args = ["/ip/firewall/filter/add", "=chain=forward", "=action=drop", f"=src-mac-address={mac_n}",
                f"=comment={PREFIXO}{mac_n} {nome}"[:250]]
        if primeira:
            args.append(f"=place-before={primeira[0]['.id']}")
        c.comando(*args)
    _registrar("bloqueou", mac_n, nome)
    return "bloqueado"


def desbloquear(mac, nome=""):
    mac_n = normalizar_mac(mac)
    if not mac_n:
        raise ValueError("MAC inválido")
    with _conectar() as c:
        ids = [r[".id"] for r in _regras(c) if r.get("src-mac-address", "").upper() == mac_n]
        for i in ids:
            c.comando("/ip/firewall/filter/remove", f"=.id={i}")
    _registrar("desbloqueou", mac_n, nome)
    return "desbloqueado" if ids else "não estava bloqueado"


def _registrar(acao, mac, nome):
    _cache["t"] = 0
    arquivo.acrescentar_jsonl(ARQ_LOG, {"t": round(time.time()), "acao": acao, "mac": mac, "nome": nome})
