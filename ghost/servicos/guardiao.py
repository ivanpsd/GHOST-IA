"""
GHOST - Guardião: vigilância contínua, SÓ LEITURA, sem microfone e sem custo.

  1. ISCAS contra ransomware: arquivos escondidos nas pastas escolhidas pelo senhor. Ninguém tem motivo para
     mexer neles; se forem alterados/apagados, é sinal de vírus criptografando -> alerta crítico na hora.
  2. ROTEADOR FALSO: o MAC do roteador mudou, ou o MAC dele aparece em outro IP (sinal de interceptação).
  3. ESTE PC: antivírus desligado/desatualizado, firewall desligado, administrador novo, acesso remoto (RDP)
     recebido e ameaças detectadas pelo Defender. (O log de senhas erradas exige rodar como administrador:
     fica de fora de propósito.)
  4. CERTIFICADO A1 (ICP-Brasil): aviso a 30, 15, 7 e 1 dia do vencimento (vencido trava a NF-e).
  5. DOMÍNIO e SITE: vencimento do registro (registro.br) e do certificado HTTPS.
Avisos: chat do painel + app do celular; os críticos (1 e 2) também em voz.
"""
import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.request
from datetime import date, datetime

from ghost.nucleo import arquivo, caminhos, preferencias

ARQ_ESTADO = caminhos.dado("guardiao.json")
NOMES_ISCA = ("_controle_pagamentos_2026.xlsx", "_contratos_assinados.pdf")
CONTEUDO_ISCA = b"GHOST-ISCA: arquivo de vigilancia contra ransomware. Nao abra, nao mova, nao apague.\n" * 40
FAIXAS_DIAS = (30, 15, 7, 1, 0)
DOMINIO_PADRAO = "pedacinhodosol.com.br"
ASSINATURA_MAX_DIAS = 3
SEM_JANELA = 0x08000000
_trava = threading.Lock()
_pendencias = {}        # chave -> texto: o que está errado AGORA (painel, resumo e IA)


# ---------------------------------------------------------------- estado / avisos
def _estado():
    return arquivo.ler_json(ARQ_ESTADO, {}, tolerar_corrompido=True) or {}


def _salvar(e):
    arquivo.salvar_json(ARQ_ESTADO, e)


def _avisar(texto, critico=False, falar=None):
    from ghost.servicos import rede
    rede._avisar_celular(texto)
    if critico and falar:
        try:
            falar(texto)
        except Exception:
            pass


def _uma_vez(chave, texto, critico=False, falar=None, por_dia=True):
    """Avisa uma vez (por dia, ou uma vez só se por_dia=False) e registra como pendência atual."""
    _pendencias[chave] = texto
    with _trava:
        e = _estado()
        av = e.setdefault("avisados", {})
        marca = f"{date.today():%Y-%m-%d}" if por_dia else "sim"
        if av.get(chave) == marca:
            return False
        av[chave] = marca
        _salvar(e)
    _avisar(texto, critico, falar)
    return True


def _resolvido(prefixo):
    for k in [k for k in _pendencias if k.startswith(prefixo)]:
        _pendencias.pop(k, None)


def pendencias():
    return [{"chave": k, "texto": v} for k, v in sorted(_pendencias.items())]


def _ps(script, tempo=40):
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script],
                           capture_output=True, timeout=tempo, creationflags=SEM_JANELA if os.name == "nt" else 0)
        return json.loads(r.stdout.decode("utf-8", "replace").strip() or "null")
    except Exception as e:
        print(f"\n[GUARDIÃO]: PowerShell falhou ({e!r:.120}).")
        return None


# ---------------------------------------------------------------- 1. iscas
def _impressao(caminho):
    with open(caminho, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def pastas_isca():
    return [p for p in (preferencias.carregar().get("iscas_pastas") or []) if isinstance(p, str)]


def plantar(pasta):
    """Cria as iscas (escondidas) numa pasta e guarda a impressão digital delas."""
    feitos = {}
    for nome in NOMES_ISCA:
        c = os.path.join(pasta, nome)
        if not os.path.exists(c):
            with open(c, "wb") as f:
                f.write(CONTEUDO_ISCA)
            if os.name == "nt":
                subprocess.run(["attrib", "+h", c], capture_output=True, creationflags=SEM_JANELA)
        feitos[c] = _impressao(c)
    with _trava:
        e = _estado()
        e.setdefault("iscas", {}).update(feitos)
        _salvar(e)
    return list(feitos)


def estado_isca(caminho, impressao_salva):
    """'ok', 'apagada' ou 'alterada' (função pura sobre o disco)."""
    if not os.path.exists(caminho):
        return "apagada"
    try:
        return "ok" if _impressao(caminho) == impressao_salva else "alterada"
    except OSError:
        return "alterada"          # travado/sem permissão de leitura de repente também é suspeito


def checar_iscas(falar=None):
    pastas = pastas_isca()
    iscas = _estado().get("iscas", {})
    for pasta in pastas:
        if os.path.isdir(pasta) and not any(c.startswith(os.path.join(pasta, "")) for c in iscas):
            plantar(pasta)
            iscas = _estado().get("iscas", {})
    problemas = []
    for c, imp in iscas.items():
        if not any(c.startswith(os.path.join(p, "")) for p in pastas):
            continue
        if not os.path.isdir(os.path.dirname(c)):
            continue                 # pasta de rede fora do ar: é queda, não ataque
        st = estado_isca(c, imp)
        if st != "ok":
            problemas.append((c, st))
    if problemas:
        lista = "; ".join(f"{c} ({st})" for c, st in problemas[:4])
        _uma_vez("isca:" + problemas[0][0], "ALERTA CRÍTICO, senhor: arquivo-isca contra ransomware foi "
                 f"{problemas[0][1]}: {lista}. Pode ser vírus criptografando a rede. Desconecte da rede o PC "
                 "suspeito e não abra arquivos estranhos até conferir.", critico=True, falar=falar, por_dia=False)
    else:
        _resolvido("isca:")


# ---------------------------------------------------------------- 2. roteador falso
def ler_arp(texto):
    """Saída do 'arp -a' -> {ip: mac} (função pura)."""
    return {m.group(1): m.group(2).lower() for m in
            re.finditer(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+\w+", texto)}


def checar_gateway_puro(mac_salvo, arp, gw_ip):
    """-> (mac a guardar, alerta ou None). Função pura."""
    mac = arp.get(gw_ip)
    if not mac:
        return mac_salvo, None
    if mac_salvo and mac != mac_salvo:
        return mac_salvo, (f"ALERTA CRÍTICO, senhor: o endereço físico (MAC) do roteador {gw_ip} mudou de {mac_salvo} "
                           f"para {mac}. Se ninguém trocou o roteador, alguém pode estar interceptando a rede.")
    outros = [ip for ip, m in arp.items() if m == mac and ip != gw_ip and not ip.endswith(".255")]
    if outros:
        return mac_salvo or mac, (f"ALERTA CRÍTICO, senhor: o MAC do roteador ({mac}) também responde pelo IP "
                                  f"{', '.join(outros[:3])}. Isso é sinal de interceptação (ARP spoofing).")
    return mac_salvo or mac, None


def checar_gateway(falar=None):
    from ghost.servicos import rede
    gw = rede.gateway()
    if not gw:
        return
    e = _estado()
    salvo, alerta = checar_gateway_puro(e.get("gw_mac"), ler_arp(rede._rodar(["arp", "-a"], 8)), gw)
    if salvo != e.get("gw_mac"):
        with _trava:
            e = _estado()
            e["gw_mac"] = salvo
            _salvar(e)
    if alerta:
        _uma_vez("gateway", alerta, critico=True, falar=falar)
    else:
        _resolvido("gateway")


def aceitar_roteador_novo():
    """Botão do painel: o senhor confirmou que trocou o roteador -> esquece o MAC antigo."""
    with _trava:
        e = _estado()
        e.pop("gw_mac", None)
        _salvar(e)
    _resolvido("gateway")


# ---------------------------------------------------------------- 3. este PC
SCRIPT_WINDOWS = r"""
$r=@{}; $desde=(Get-Date).AddMinutes(-%d)
try{$m=Get-MpComputerStatus -EA Stop; $r.av=@{on=[bool]$m.AntivirusEnabled; rt=[bool]$m.RealTimeProtectionEnabled;
  assinatura=$m.AntivirusSignatureLastUpdated.ToString('s')}}catch{}
$r.fw=@(Get-NetFirewallProfile | ForEach-Object { @{n=$_.Name; on=[bool]$_.Enabled} })
try{$r.admins=@((Get-LocalGroupMember -SID S-1-5-32-544 -EA Stop).Name)}catch{}
try{$r.rdp=@(Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-TerminalServices-RemoteConnectionManager/Operational';
  Id=1149; StartTime=$desde} -EA Stop | ForEach-Object { @{t=$_.TimeCreated.ToString('s'); u="$($_.Properties[0].Value)";
  ip="$($_.Properties[2].Value)"} })}catch{$r.rdp=@()}
try{$r.ameacas=@(Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Windows Defender/Operational'; Id=1116;
  StartTime=$desde} -EA Stop | ForEach-Object { $m=$_.Message; @{t=$_.TimeCreated.ToString('s');
  msg=$m.Substring(0,[Math]::Min(220,$m.Length))} })}catch{$r.ameacas=@()}
ConvertTo-Json -InputObject $r -Depth 4 -Compress
"""


def avaliar_windows(r, admins_conhecidos, agora):
    """Resultado do script -> lista de (chave, texto, só_uma_vez). Função pura."""
    out = []
    av = r.get("av") or {}
    if av and not (av.get("on") and av.get("rt")):
        out.append(("pc:antivirus", "Senhor, o antivírus (Defender) deste PC está desligado ou sem proteção em tempo real.", False))
    if av.get("assinatura"):
        dias = (agora - datetime.fromisoformat(av["assinatura"])).days
        if dias > ASSINATURA_MAX_DIAS:
            out.append(("pc:assinatura", f"Senhor, o antivírus deste PC está há {dias} dias sem atualizar as "
                        "definições de vírus. Rode o Windows Update ou atualize pelo Defender.", False))
    desligados = [f["n"] for f in r.get("fw") or [] if f.get("n") != "Domain" and not f.get("on")]
    if desligados:
        out.append(("pc:firewall", f"Senhor, o firewall do Windows está desligado no perfil {', '.join(desligados)}.", False))
    novos = sorted(set(r.get("admins") or []) - set(admins_conhecidos)) if admins_conhecidos is not None else []
    if novos:
        out.append(("pc:admin:" + ",".join(novos), f"Senhor, apareceu administrador novo neste PC: {', '.join(novos)}. "
                    "Se não foi o senhor que criou, é sinal de invasão.", True))
    for x in r.get("rdp") or []:
        out.append((f"pc:rdp:{x['t']}", f"Senhor, acesso remoto (RDP) a este PC às {x['t'][11:16]}: usuário {x['u'] or '?'}, "
                    f"vindo de {x['ip'] or '?'}.", True))
    for x in r.get("ameacas") or []:
        out.append((f"pc:ameaca:{x['t']}", f"Senhor, o antivírus detectou uma ameaça às {x['t'][11:16]}: {x['msg'][:160]}", True))
    return out


def checar_windows(minutos=35):
    r = _ps(SCRIPT_WINDOWS % minutos)
    if not isinstance(r, dict):
        return
    e = _estado()
    conhecidos = e.get("admins")
    if conhecidos is None and r.get("admins"):                 # 1ª vez: aprende quem já é administrador
        with _trava:
            e = _estado()
            e["admins"] = sorted(r["admins"])
            _salvar(e)
        conhecidos = e["admins"]
    achados = avaliar_windows(r, conhecidos, datetime.now())
    chaves_fixas = {k for k, _, _ in achados if not k.startswith(("pc:rdp:", "pc:ameaca:", "pc:admin:"))}
    for k in [k for k in _pendencias if k.startswith("pc:") and k not in chaves_fixas
              and not k.startswith(("pc:rdp:", "pc:ameaca:"))]:
        _pendencias.pop(k, None)
    for k, texto, unica in achados:
        _uma_vez(k, texto, por_dia=not unica)
        if k.startswith(("pc:rdp:", "pc:ameaca:")):
            _pendencias.pop(k, None)                           # evento: avisa e pronto, não fica "pendente"


# ---------------------------------------------------------------- 4/5. vencimentos
SCRIPT_CERTS = r"""
$c=@(Get-ChildItem Cert:\CurrentUser\My, Cert:\LocalMachine\My -EA SilentlyContinue |
  Where-Object { $_.HasPrivateKey -and $_.Issuer -match 'ICP-Brasil' } |
  ForEach-Object { @{s=$_.Subject; fim=$_.NotAfter.ToString('s')} })
ConvertTo-Json -InputObject $c -Compress
"""


def faixa(dias):
    """Menor faixa de aviso que já foi alcançada (30/15/7/1/0) ou None (função pura)."""
    alcancadas = [f for f in FAIXAS_DIAS if dias <= f]
    return min(alcancadas) if alcancadas else None


def avaliar_certificados(certs, hoje):
    """Certificados ICP-Brasil -> avisos (chave, texto). Por titular vale o MAIS NOVO (o vencido que já foi
    renovado não conta). Função pura."""
    ultimo = {}
    for c in certs or []:
        m = re.search(r"CN=([^,]+)", c.get("s", ""))
        titular = (m.group(1) if m else c.get("s", "?")).strip()
        fim = datetime.fromisoformat(c["fim"]).date()
        if titular not in ultimo or fim > ultimo[titular]:
            ultimo[titular] = fim
    out = []
    for titular, fim in sorted(ultimo.items()):
        dias = (fim - hoje).days
        f = faixa(dias)
        if f is None:
            continue
        nome, _, doc = titular.partition(":")
        quem = f"{nome.strip()} (CNPJ {doc})" if doc else nome
        texto = (f"Senhor, o certificado digital A1 de {quem} VENCEU em {fim:%d/%m/%Y}. A emissão de NF-e com ele para."
                 if dias < 0 else
                 f"Senhor, o certificado digital A1 de {quem} vence em {dias} dia(s), em {fim:%d/%m/%Y}. "
                 "Providencie a renovação antes, senão a emissão de NF-e para.")
        out.append((f"cert:{titular}:{f}", texto))
    return out


def ler_rdap_expiracao(j):
    for ev in (j or {}).get("events", []):
        if ev.get("eventAction") == "expiration":
            return datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00")).date()
    return None


def _vencimento_dominio(dominio):
    req = urllib.request.Request(f"https://rdap.registro.br/domain/{dominio}", headers={"User-Agent": "Ghost/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return ler_rdap_expiracao(json.loads(r.read()))


def _vencimento_https(dominio):
    ctx = ssl.create_default_context()
    with socket.create_connection((dominio, 443), 10) as s, ctx.wrap_socket(s, server_hostname=dominio) as t:
        return datetime.fromtimestamp(ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])).date()


def avaliar_vencimento(rotulo, fim, hoje, acao):
    if not fim:
        return None
    dias = (fim - hoje).days
    f = faixa(dias)
    if f is None:
        return None
    texto = (f"Senhor, {rotulo} VENCEU em {fim:%d/%m/%Y}. {acao}" if dias < 0
             else f"Senhor, {rotulo} vence em {dias} dia(s), em {fim:%d/%m/%Y}. {acao}")
    return (f"venc:{rotulo}:{f}", texto)


def checar_vencimentos():
    hoje = date.today()
    achados = avaliar_certificados(_ps(SCRIPT_CERTS) or [], hoje)
    dominio = preferencias.carregar().get("dominio_empresa", DOMINIO_PADRAO)
    for rotulo, func, acao in (
            (f"o domínio {dominio}", _vencimento_dominio, "Renove no registro.br, senão site e e-mails param."),
            (f"o certificado HTTPS do site {dominio}", _vencimento_https,
             "Avise quem cuida da hospedagem: o site vai aparecer como inseguro.")):
        try:
            a = avaliar_vencimento(rotulo, func(dominio), hoje, acao)
            if a:
                achados.append(a)
        except Exception as e:
            print(f"\n[GUARDIÃO]: não consegui ler {rotulo} ({e!r:.100}).")
    _resolvido("cert:")
    _resolvido("venc:")
    for k, texto in achados:
        _uma_vez(k, texto, por_dia=False)          # 1 aviso por faixa (30, 15, 7, 1, vencido)
        _pendencias[k] = texto


def proximos_vencimentos():
    """Para o resumo e a IA: certificados A1 com data, mesmo os que ainda estão longe."""
    certs = _ps(SCRIPT_CERTS) or []
    ultimo = {}
    for c in certs:
        m = re.search(r"CN=([^,]+)", c.get("s", ""))
        t = (m.group(1) if m else "?").strip()
        fim = datetime.fromisoformat(c["fim"]).date()
        ultimo[t] = max(fim, ultimo.get(t, fim))
    return sorted(((fim, t) for t, fim in ultimo.items()))


# ---------------------------------------------------------------- laço
def texto_para_ia():
    p = pendencias()
    return ("Guardião, pendências atuais: " + " | ".join(x["texto"] for x in p)) if p else "Guardião: nada pendente."


def iniciar(falar=None):
    def laco():
        prox = {"iscas": 0, "gw": 0, "win": 0, "venc": 0}
        while True:
            agora = time.time()
            for nome, intervalo, func, args in (("iscas", 60, checar_iscas, (falar,)), ("gw", 300, checar_gateway, (falar,)),
                                                ("win", 1800, checar_windows, ()), ("venc", 6 * 3600, checar_vencimentos, ())):
                if agora >= prox[nome]:
                    prox[nome] = agora + intervalo
                    try:
                        func(*args)
                    except Exception as e:
                        print(f"\n[GUARDIÃO]: {nome} falhou ({e!r:.160}).")
            time.sleep(20)
    threading.Thread(target=laco, daemon=True, name="guardiao").start()
