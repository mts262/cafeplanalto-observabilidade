
#!/usr/bin/env python3
"""Configura o Zabbix pela API: hosts, templates, cenario web e triggers."""

import json
import sys
import time
import urllib.request

URL = "http://localhost:8080/api_jsonrpc.php"
USUARIO = "Admin"
SENHA = "zabbix"
GRUPO = "Cafe Planalto"

NGINX = {
    "{$NGINX.STUB_STATUS.HOST}": "127.0.0.1",
    "{$NGINX.STUB_STATUS.PATH}": "stub_status",
}

PG = {
    "{$PG.USER}": "loja",
    "{$PG.PASSWORD}": "loja123",
    "{$PG.DATABASE}": "loja",
}

LINUX = "Linux by Zabbix agent"
NETDEV = "Network Generic Device by SNMP"
ICMP = "ICMP Ping"

SNMPM = {"{$SNMP_COMMUNITY}": "cafeplanalto"}

HOSTS = [
    {
        "host": "dns",
        "ip": "172.20.10.10",
        "templates": [LINUX],
        "macros": {},
    },
    {
        "host": "web",
        "ip": "172.20.10.20",
        "templates": [LINUX, "Nginx by Zabbix agent"],
        "macros": NGINX,
    },
    {
        "host": "api",
        "ip": "172.20.10.21",
        "templates": [LINUX],
        "macros": {},
    },
    {
        "host": "db",
        "ip": "172.20.10.22",
        "templates": [LINUX, "PostgreSQL by Zabbix agent 2"],
        "macros": PG,
    },
    {
        "host": "r-matriz",
        "ip": "172.20.99.1",
        "snmp": True,
        "templates": [NETDEV],
        "macros": SNMPM,
    },
    {
        "host": "r-filial",
        "ip": "10.0.0.2",
        "snmp": True,
        "templates": [NETDEV],
        "macros": SNMPM,
    },
    {
        "host": "cliente-carga",
        "ip": "172.20.20.20",
        "templates": [ICMP],
        "macros": {},
    },
]

token = None


# ---------------------------------------------------------------------
# API DO ZABBIX
# ---------------------------------------------------------------------

def api(metodo, params=None):
    corpo = {
        "jsonrpc": "2.0",
        "method": metodo,
        "params": params if params is not None else {},
        "id": 1,
    }

    cabecalho = {"Content-Type": "application/json-rpc"}

    if token:
        cabecalho["Authorization"] = "Bearer " + token

    requisicao = urllib.request.Request(
        URL,
        json.dumps(corpo).encode(),
        cabecalho,
    )

    with urllib.request.urlopen(requisicao, timeout=180) as resposta:
        resultado = json.load(resposta)

    if "error" in resultado:
        erro = resultado["error"]
        raise RuntimeError(
            f"{metodo}: {erro.get('message')} {erro.get('data')}"
        )

    return resultado["result"]


def esperar_login():
    global token

    ultimo_erro = ""
    limite = time.time() + 300

    while time.time() < limite:
        try:
            token = None
            token = api(
                "user.login",
                {
                    "username": USUARIO,
                    "password": SENHA,
                },
            )
            # o banco do Zabbix pode ainda estar importando os templates:
            # so considera pronto quando os templates usados ja existem
            nomes = [LINUX, NETDEV, ICMP, "Nginx by Zabbix agent",
                     "PostgreSQL by Zabbix agent 2"]
            achados = api("template.get", {"output": ["host"], "filter": {"host": nomes}})
            if len(achados) < len(nomes):
                raise RuntimeError("templates do Zabbix ainda sendo importados")
            return

        except Exception as erro:
            ultimo_erro = str(erro)
            print("Aguardando API do Zabbix:", ultimo_erro)
            time.sleep(5)

    sys.exit(f"Zabbix nao ficou pronto em 5 minutos: {ultimo_erro}")


def id_host(nome):
    resultado = api(
        "host.get",
        {
            "output": ["hostid"],
            "filter": {"host": [nome]},
        },
    )

    if not resultado:
        sys.exit(f"Host {nome} nao cadastrado")

    return resultado[0]["hostid"]


# ---------------------------------------------------------------------
# Z5 E Z6: CENARIO WEB E TRIGGERS
# ---------------------------------------------------------------------

LOJA = "Loja"
LOJA_URL = "http://loja.cafeplanalto.lab"

SERVICOS = [
    (
        "web",
        "Porta 80 (Nginx)",
        "net.tcp.service[tcp,127.0.0.1,80]",
        "Nginx",
    ),
    (
        "api",
        "Porta 8000 (API)",
        "net.tcp.service[tcp,127.0.0.1,8000]",
        "API",
    ),
    (
        "db",
        "Porta 5432 (PostgreSQL)",
        "net.tcp.service[tcp,127.0.0.1,5432]",
        "PostgreSQL",
    ),
    (
        "dns",
        "Porta 53 (CoreDNS)",
        "net.tcp.service[tcp,127.0.0.1,53]",
        "CoreDNS",
    ),
]

ICMP_PING = "icmpping[,3,100,,1000]"
ICMP_SEC = "icmppingsec[,3,100,,1000]"
ICMP_LOSS = "icmppingloss[,10,50,,1000]"

ICMP_RAPIDO = [
    ("ICMP rapido: ping", ICMP_PING, 3, ""),
    ("ICMP rapido: latencia", ICMP_SEC, 0, "s"),
    ("ICMP rapido: perda", ICMP_LOSS, 0, "%"),
]


def itens_icmp_rapido():
    """ICMP a cada 10 s no r-filial (os itens do template sao de 1 min):
    a queda e a degradacao da WAN aparecem em cerca de 30 s."""
    hid = id_host("r-filial")
    interfaces = api("hostinterface.get", {"hostids": hid, "output": ["interfaceid"]})
    if not interfaces:
        print("ERRO: r-filial sem interface para os itens ICMP rapidos")
        return
    for nome, chave, tipo_valor, unidade in ICMP_RAPIDO:
        if api("item.get", {"hostids": hid, "filter": {"key_": chave}, "output": ["itemid"]}):
            continue
        api("item.create", {
            "name": nome, "key_": chave, "hostid": hid, "type": 3,
            "value_type": tipo_valor, "delay": "10s", "units": unidade,
            "interfaceid": interfaces[0]["interfaceid"],
        })
        print("Item criado: r-filial", chave)


T_MATRIZ = "Roteador r-matriz inacessivel (ICMP)"
T_WAN = "Enlace WAN fora: r-filial inacessivel (ICMP)"
T_WAN_RUIM = "Enlace WAN degradado (latencia > 150 ms ou perda > 2%)"
T_HOST = "Host indisponivel (agente sem resposta)"
T_LOJA = "Loja fora do ar (cenario web falhou)"
T_CARGA = "Host cliente-carga inacessivel (ICMP)"
CPU = "CPU alta (media > 80% em 5 min)"

# (host, nome, expressao, severidade, dependencias)
# A ordem e importante: a dependencia deve existir primeiro.

TRIGGERS = [
    (
        "r-matriz",
        T_MATRIZ,
        "max(/r-matriz/icmpping,#3)=0",
        4,
        [],
    ),
    (
        "r-filial",
        T_WAN,
        f"max(/r-filial/{ICMP_PING},#3)=0",
        5,
        [("r-matriz", T_MATRIZ)],
    ),
    (
        "r-filial",
        T_WAN_RUIM,
        f"min(/r-filial/{ICMP_PING},#3)=1 and (avg(/r-filial/{ICMP_SEC},#3)>0.15 or avg(/r-filial/{ICMP_LOSS},#3)>2)",
        3,
        [("r-filial", T_WAN)],
    ),
    (
        "cliente-carga",
        T_CARGA,
        "max(/cliente-carga/icmpping,#3)=0",
        4,
        [("r-filial", T_WAN)],
    ),
]

TRIGGERS += [
    (
        host,
        T_HOST,
        f"nodata(/{host}/agent.ping,3m)=1",
        4,
        [("r-matriz", T_MATRIZ)],
    )
    for host in ("dns", "web", "api", "db")
]

TRIGGERS += [
    (
        host,
        f"Servico parado: {nome}",
        f"max(/{host}/{chave},#2)=0",
        4,
        [(host, T_HOST)],
    )
    for host, _, chave, nome in SERVICOS
]

TRIGGERS += [
    (
        host,
        CPU,
        f"avg(/{host}/system.cpu.util,5m)>80",
        2,
        [(host, T_HOST)],
    )
    for host in ("dns", "web", "api", "db")
]

TRIGGERS += [
    (
        "web",
        T_LOJA,
        f"last(/web/web.test.fail[{LOJA}])<>0",
        5,
        [("r-matriz", T_MATRIZ)],
    )
]


def itens_de_servico():
    """Cria itens que verificam se as portas dos servicos respondem."""

    for host, nome, chave, _ in SERVICOS:
        hid = id_host(host)

        existentes = api(
            "item.get",
            {
                "hostids": hid,
                "filter": {"key_": chave},
                "output": ["itemid"],
            },
        )

        if existentes:
            continue

        interfaces = api(
            "hostinterface.get",
            {
                "hostids": hid,
                "filter": {"type": 1},
            },
        )

        if not interfaces:
            print(f"ERRO: interface de agente nao encontrada em {host}")
            continue

        api(
            "item.create",
            {
                "name": f"Servico: {nome}",
                "key_": chave,
                "hostid": hid,
                "type": 0,
                "value_type": 3,
                "delay": "30s",
                "interfaceid": interfaces[0]["interfaceid"],
            },
        )

        print("Item criado:", host, chave)


def cenario_web():
    """Z5: cenario com dois passos, catalogo e criacao de pedido."""

    hid = id_host("web")

    passos = [
        {
            "name": "Abrir catalogo",
            "no": 1,
            "url": f"{LOJA_URL}/produtos",
            "status_codes": "200",
            "required": "Cafe",
            "timeout": "10s",
        },
        {
            "name": "Criar pedido",
            "no": 2,
            "url": f"{LOJA_URL}/pedidos",
            "posts": '{"produto_id": 1, "quantidade": 1}',
            "headers": [
                {
                    "name": "Content-Type",
                    "value": "application/json",
                }
            ],
            "status_codes": "201",
            "required": "produto_id",
            "timeout": "10s",
        },
    ]

    existente = api(
        "httptest.get",
        {
            "hostids": hid,
            "filter": {"name": LOJA},
            "output": ["httptestid", "name"],
        },
    )

    dados = {
        "name": LOJA,
        "delay": "30s",
        "retries": 1,
        "steps": passos,
    }

    if existente:
        dados["httptestid"] = existente[0]["httptestid"]
        api("httptest.update", dados)
        print("Cenario web atualizado:", LOJA)
    else:
        dados["hostid"] = hid
        api("httptest.create", dados)
        print("Cenario web criado:", LOJA)


def triggers():
    """Z6: cria ou atualiza triggers com suas dependencias."""

    ids = {}
    configuradas = 0
    falhas = 0

    def achar(host, nome):
        chave = (host, nome)

        if chave not in ids:
            resultado = api(
                "trigger.get",
                {
                    "hostids": id_host(host),
                    "output": ["triggerid"],
                    "filter": {"description": nome},
                },
            )

            if not resultado:
                sys.exit(
                    f"Trigger '{nome}' de {host} nao existe "
                    "e e necessaria como dependencia"
                )

            ids[chave] = resultado[0]["triggerid"]

        return ids[chave]

    for host, nome, expressao, prioridade, dependencias in TRIGGERS:
        try:
            deps = [
                {"triggerid": achar(host_dep, nome_dep)}
                for host_dep, nome_dep in dependencias
            ]

            existente = api(
                "trigger.get",
                {
                    "hostids": id_host(host),
                    "output": ["triggerid"],
                    "filter": {"description": nome},
                },
            )

            if existente:
                trigger_id = existente[0]["triggerid"]

                api(
                    "trigger.update",
                    {
                        "triggerid": trigger_id,
                        "expression": expressao,
                        "priority": prioridade,
                        "dependencies": deps,
                    },
                )

                ids[(host, nome)] = trigger_id

            else:
                criada = api(
                    "trigger.create",
                    {
                        "description": nome,
                        "expression": expressao,
                        "priority": prioridade,
                        "dependencies": deps,
                    },
                )

                ids[(host, nome)] = criada["triggerids"][0]

            configuradas += 1

        except Exception as erro:
            falhas += 1
            print(f"ERRO na trigger '{nome}' ({host}): {erro}")

    print(
        f"Triggers configuradas: {configuradas}/{len(TRIGGERS)}"
    )

    if falhas:
        sys.exit(f"{falhas} trigger(s) apresentaram erro.")


# ---------------------------------------------------------------------
# CADASTRO E ATUALIZACAO DOS HOSTS
# ---------------------------------------------------------------------

def cadastrar_hosts(gid):
    nomes = sorted(
        {
            template
            for host in HOSTS
            for template in host["templates"]
        }
    )

    achados = api(
        "template.get",
        {
            "output": ["templateid", "host"],
            "filter": {"host": nomes},
        },
    )

    ids_templates = {
        template["host"]: template["templateid"]
        for template in achados
    }

    faltando = [
        nome for nome in nomes
        if nome not in ids_templates
    ]

    if faltando:
        print("Templates NAO encontrados:", faltando)

        parecidos = api(
            "template.get",
            {
                "output": ["host"],
                "searchByAny": True,
                "search": {
                    "host": [
                        "Linux",
                        "Nginx",
                        "PostgreSQL",
                        "Network",
                        "SNMP",
                        "ICMP",
                    ]
                },
            },
        )

        print("Templates parecidos disponiveis:")

        for template in sorted(
            item["host"] for item in parecidos
        ):
            print("  -", template)

        sys.exit(1)

    for host in HOSTS:
        nome = host["host"]

        interface = {
            "type": 1,
            "main": 1,
            "useip": 1,
            "ip": host["ip"],
            "dns": "",
            "port": "10050",
        }

        if host.get("snmp"):
            interface = {
                "type": 2,
                "main": 1,
                "useip": 1,
                "ip": host["ip"],
                "dns": "",
                "port": "161",
                "details": {
                    "version": 2,
                    "bulk": 1,
                    "community": "{$SNMP_COMMUNITY}",
                },
            }

        macros = [
            {"macro": chave, "value": valor}
            for chave, valor in host["macros"].items()
        ]

        templates = [
            {"templateid": ids_templates[nome_template]}
            for nome_template in host["templates"]
        ]

        existente = api(
            "host.get",
            {
                "output": ["hostid"],
                "filter": {"host": [nome]},
                "selectInterfaces": ["interfaceid"],
            },
        )

        if existente:
            interfaces = existente[0]["interfaces"]

            if interfaces:
                interface["interfaceid"] = interfaces[0]["interfaceid"]

            api(
                "host.update",
                {
                    "hostid": existente[0]["hostid"],
                    "groups": [{"groupid": gid}],
                    "templates": templates,
                    "macros": macros,
                    "interfaces": [interface],
                },
            )

            print("Host atualizado:", nome)

        else:
            api(
                "host.create",
                {
                    "host": nome,
                    "interfaces": [interface],
                    "groups": [{"groupid": gid}],
                    "templates": templates,
                    "macros": macros,
                },
            )

            print("Host criado:", nome)


# ---------------------------------------------------------------------
# GRAFICO ICMP
# ---------------------------------------------------------------------

def grafico(host, nome, itens):
    resultado = api(
        "host.get",
        {
            "output": ["hostid"],
            "filter": {"host": [host]},
        },
    )

    if not resultado:
        print("Aviso: host nao encontrado para o grafico:", host)
        return

    hid = resultado[0]["hostid"]

    todos = api(
        "item.get",
        {
            "hostids": hid,
            "output": ["itemid", "key_"],
        },
    )

    itens_grafico = []

    for chave, cor, lado in itens:
        encontrados = [
            item for item in todos
            if item["key_"] == chave
            or item["key_"].startswith(chave + "[")
        ]

        if not encontrados:
            print("Aviso: item", chave, "nao encontrado em", host)
            return

        itens_grafico.append(
            {
                "itemid": encontrados[0]["itemid"],
                "color": cor,
                "yaxisside": lado,
            }
        )

    existente = api(
        "graph.get",
        {
            "hostids": hid,
            "filter": {"name": nome},
            "output": ["graphid"],
        },
    )

    if existente:
        api(
            "graph.update",
            {
                "graphid": existente[0]["graphid"],
                "gitems": itens_grafico,
            },
        )

        print("Grafico atualizado:", nome)

    else:
        api(
            "graph.create",
            {
                "name": nome,
                "width": 900,
                "height": 200,
                "gitems": itens_grafico,
            },
        )

        print("Grafico criado:", nome)


# ---------------------------------------------------------------------
# CONFIGURACAO PRINCIPAL
# ---------------------------------------------------------------------

# ---------------------------------------------------------------------
# Z7 / Z8: MAPA DE REDE, NOTIFICACAO E DASHBOARD
# ---------------------------------------------------------------------

def _carregar_notificacao_env():
    env_path = "zabbix/notificacao.env"
    cfg = {}
    try:
        with open(env_path) as f:
            for linha in f:
                linha = linha.strip()
                if not linha or linha.startswith("#") or "=" not in linha:
                    continue
                k, v = linha.split("=", 1)
                cfg[k.strip()] = v.strip()
    except FileNotFoundError:
        return None
    if not cfg.get("SMTP_SERVER") or not cfg.get("SMTP_USER") or not cfg.get("SMTP_SENHA"):
        return None
    cfg.setdefault("SMTP_PORT", "587")
    cfg.setdefault("EMAIL_DESTINO", cfg["SMTP_USER"])
    return cfg


def notificacao_email(gid):
    cfg = _carregar_notificacao_env()
    if not cfg:
        print("Aviso: zabbix/notificacao.env nao encontrado ou incompleto; pulando Z8 e-mail.")
        return

    senha_limpa = cfg["SMTP_SENHA"].replace(" ", "")
    api(
        "mediatype.update",
        {
            "mediatypeid": "1",
            "type": "0",
            "name": "Email",
            "smtp_server": cfg["SMTP_SERVER"],
            "smtp_port": str(cfg["SMTP_PORT"]),
            "smtp_security": "1",
            "smtp_authentication": "1",
            "username": cfg["SMTP_USER"],
            "passwd": senha_limpa,
            "smtp_email": cfg["SMTP_USER"],
            "status": "0",
        },
    )

    users = api("user.get", {"filter": {"username": ["Admin"]}, "output": ["userid"]})
    if users:
        uid = users[0]["userid"]
        api(
            "user.update",
            {
                "userid": uid,
                "medias": [
                    {
                        "mediatypeid": "1",
                        "sendto": cfg["EMAIL_DESTINO"],
                        "active": "0",
                        "severity": "63",
                        "period": "1-7,00:00-24:00",
                    }
                ],
            },
        )

    nome_acao = "Cafe Planalto - Notificacao Email"
    acoes = api("action.get", {"filter": {"name": [nome_acao]}, "output": ["actionid"]})
    params_acao = {
        "name": nome_acao,
        "eventsource": "0",
        "status": "0",
        "esc_period": "60s",
        "filter": {
            "evaltype": "0",
            "conditions": [
                {
                    "conditiontype": "0",
                    "operator": "0",
                    "value": gid,
                }
            ],
        },
        "operations": [
            {
                "operationtype": "0",
                "esc_period": "0",
                "esc_step_from": "1",
                "esc_step_to": "1",
                "evaltype": "0",
                "opmessage_usr": [{"userid": uid}],
                "opmessage": {
                    "default_msg": "0",
                    "mediatypeid": "1",
                    "subject": "[{EVENT.SEVERITY}] {EVENT.NAME} ({HOST.HOST})",
                    "message": (
                        "Evento: {EVENT.NAME}\n"
                        "Host: {HOST.NAME} ({HOST.IP})\n"
                        "Severidade: {EVENT.SEVERITY}\n"
                        "Estado: {EVENT.VALUE}\n"
                        "Horario: {EVENT.DATE} {EVENT.TIME}"
                    ),
                },
            }
        ],
        "recovery_operations": [
            {
                "operationtype": "0",
                "opmessage_usr": [{"userid": uid}],
                "opmessage": {
                    "default_msg": "0",
                    "mediatypeid": "1",
                    "subject": "[RESOLVIDO] {EVENT.NAME} ({HOST.HOST})",
                    "message": (
                        "Recuperado: {EVENT.NAME}\n"
                        "Host: {HOST.NAME} ({HOST.IP})\n"
                        "Horario: {EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME}"
                    ),
                },
            }
        ],
    }

    if acoes:
        params_acao["actionid"] = acoes[0]["actionid"]
        api("action.update", params_acao)
    else:
        api("action.create", params_acao)
    print("Notificacao SMTP e acao Zabbix configuradas:", cfg["EMAIL_DESTINO"])


def mapa_rede():
    nome_mapa = "Cafe Planalto - Topologia"
    coords = {
        "r-matriz": (240, 70),
        "r-filial": (920, 70),
        "dns": (160, 260),
        "web": (360, 260),
        "api": (560, 260),
        "db": (760, 260),
        "cliente-carga": (920, 280),
    }

    selements = []
    selement_por_host = {}
    idx = 1
    for h_nome, (x, y) in coords.items():
        try:
            hid = id_host(h_nome)
        except RuntimeError:
            continue
        selem_id = str(idx)
        selements.append(
            {
                "selementid": selem_id,
                "elementtype": "0",
                "iconid_off": "185",
                "label": "{HOST.NAME}\n{HOST.CONN}",
                "label_location": "0",
                "x": str(x),
                "y": str(y),
                "elements": [{"hostid": hid}],
            }
        )
        selement_por_host[h_nome] = selem_id
        idx += 1

    def link_trafego(h1, h2, host_if, label_base, mostrar_rx=True):
        if h1 not in selement_por_host or h2 not in selement_por_host:
            return None
        lbl = label_base if mostrar_rx else ""
        if mostrar_rx:
            try:
                id_host(host_if)
                itens = api(
                    "item.get",
                    {
                        "hostids": id_host(host_if),
                        "search": {"key_": "net.if.in[ifInOctets"},
                        "output": ["key_"],
                    },
                )
                if itens:
                    chave_in = itens[0]["key_"]
                    lbl = f"{label_base}\nRX: {{?last(/{host_if}/{chave_in})}}"
            except RuntimeError:
                pass
        return {
            "selementid1": selement_por_host[h1],
            "selementid2": selement_por_host[h2],
            "label": lbl,
            "drawtype": "0",
            "color": "00CC00",
        }

    links = []
    for candidato in [
        link_trafego("r-matriz", "r-filial", "r-filial", "WAN 10.0.0.0/30", True),
        link_trafego("r-matriz", "dns", "r-matriz", "LAN Servicos", True),
        link_trafego("r-matriz", "web", "r-matriz", "LAN Servicos", False),
        link_trafego("r-matriz", "api", "r-matriz", "LAN Servicos", False),
        link_trafego("r-matriz", "db", "r-matriz", "LAN Servicos", False),
        link_trafego("r-filial", "cliente-carga", "r-filial", "LAN Filial", True),
    ]:
        if candidato:
            links.append(candidato)

    # Enlace WAN como elemento do tipo trigger (a API recusa linktriggers no Zabbix 8.0)
    try:
        wan_trig = api(
            "trigger.get",
            {
                "hostids": id_host("r-filial"),
                "filter": {"description": T_WAN},
                "output": ["triggerid"],
            },
        )
        direto = [e for e in links if e["label"].startswith("WAN")]
        if wan_trig and direto:
            antigo = direto[0]
            sid = str(len(selements) + 1)
            selements.append(
                {
                    "selementid": sid,
                    "elementtype": "2",
                    "iconid_off": "185",
                    "label": "Enlace WAN 10.0.0.0/30",
                    "label_location": "0",
                    "x": "580",
                    "y": "70",
                    "elements": [{"triggerid": wan_trig[0]["triggerid"]}],
                }
            )
            links.remove(antigo)
            for ponta in (antigo["selementid1"], antigo["selementid2"]):
                links.append(
                    {
                        "selementid1": ponta,
                        "selementid2": sid,
                        "label": "",
                        "drawtype": "0",
                        "color": "00CC00",
                    }
                )
    except RuntimeError as erro:
        print("Aviso: elemento do enlace WAN nao criado:", erro)

    existentes = api("map.get", {"filter": {"name": [nome_mapa]}, "output": ["sysmapid"]})
    params_mapa = {
        "name": nome_mapa,
        "width": "1160",
        "height": "480",
        "label_type": "0",
        "expandproblem": "1",
        "markelements": "1",
        "selements": selements,
        "links": links,
    }
    if existentes:
        sysmapid = existentes[0]["sysmapid"]
        params_mapa["sysmapid"] = sysmapid
        api("map.update", params_mapa)
    else:
        criado = api("map.create", params_mapa)
        sysmapid = criado["sysmapids"][0]
    print(f"Mapa de rede configurado: {nome_mapa} (id={sysmapid}, {len(selements)} elementos, {len(links)} enlaces)")
    return sysmapid


def _achar_grafico_id(host, nome_grafico):
    res = api("host.get", {"output": ["hostid"], "filter": {"host": [host]}})
    if not res:
        return None
    graficos = api(
        "graph.get",
        {
            "hostids": res[0]["hostid"],
            "filter": {"name": nome_grafico},
            "output": ["graphid"],
        },
    )
    return graficos[0]["graphid"] if graficos else None


def dashboard_infra(gid, sysmapid=None):
    nome_dash = "Cafe Planalto - Infraestrutura"
    if not sysmapid:
        mapas = api("map.get", {"filter": {"name": ["Cafe Planalto - Topologia"]}, "output": ["sysmapid"]})
        if mapas:
            sysmapid = mapas[0]["sysmapid"]

    widgets = [
        {
            "type": "problems",
            "name": "Problemas ativos (Cafe Planalto)",
            "x": "0",
            "y": "0",
            "width": "72",
            "height": "7",
            "fields": [
                {
                    "type": "2",
                    "name": "groupids.0",
                    "value": gid,
                }
            ],
        },
        {
            "type": "hostavail",
            "name": "Disponibilidade dos hosts",
            "x": "0",
            "y": "7",
            "width": "24",
            "height": "9",
            "fields": [
                {
                    "type": "2",
                    "name": "groupids.0",
                    "value": gid,
                }
            ],
        },
    ]

    if sysmapid:
        widgets.append(
            {
                "type": "map",
                "name": "Topologia Cafe Planalto",
                "x": "24",
                "y": "7",
                "width": "48",
                "height": "9",
                "fields": [
                    {
                        "type": "8",
                        "name": "sysmapid",
                        "value": str(sysmapid),
                    }
                ],
            }
        )

    graphid = _achar_grafico_id("r-filial", "Enlace WAN: latencia (s) e perda (%) por ICMP")
    if graphid:
        widgets.append(
            {
                "type": "graph",
                "name": "Enlace WAN: latencia (s) e perda (%) por ICMP",
                "x": "0",
                "y": "16",
                "width": "72",
                "height": "7",
                "fields": [
                    {
                        "type": "6",
                        "name": "graphid",
                        "value": str(graphid),
                    }
                ],
            }
        )

    existentes = api("dashboard.get", {"filter": {"name": [nome_dash]}, "output": ["dashboardid"]})
    params_dash = {
        "name": nome_dash,
        "pages": [{"widgets": widgets}],
    }
    if existentes:
        params_dash["dashboardid"] = existentes[0]["dashboardid"]
        api("dashboard.update", params_dash)
    else:
        api("dashboard.create", params_dash)
    print(f"Dashboard configurado: {nome_dash} ({len(widgets)} widgets)")
def desativar_triggers_redundantes():
    # Triggers padrao do template ICMP que duplicam a do enlace WAN ou fazem cascata sobre ela
    for host in ["r-filial", "cliente-carga"]:
        try:
            hid = id_host(host)
        except RuntimeError:
            continue
        achadas = api("trigger.get", {"hostids": hid,
                                      "output": ["triggerid", "description", "status"],
                                      "search": {"description": "Unavailable by ICMP ping"}})
        for t in achadas:
            if t["status"] != "0":
                continue
            try:
                api("trigger.update", {"triggerid": t["triggerid"], "status": 1})
                print(f"Trigger redundante desativada em {host}: {t['description']}")
            except RuntimeError as erro:
                print(f"Aviso: nao consegui desativar em {host}: {erro}")


def desativar_triggers_de_reinicio():
    # "has been restarted" gera alerta falso e e-mail a cada make up
    for host in ["dns", "web", "api", "db"]:
        try:
            hid = id_host(host)
        except RuntimeError:
            continue
        achadas = api("trigger.get", {"hostids": hid,
                                      "output": ["triggerid", "description", "status"],
                                      "search": {"description": "has been restarted"}})
        for t in achadas:
            if t["status"] != "0":
                continue
            try:
                api("trigger.update", {"triggerid": t["triggerid"], "status": 1})
                print(f"Trigger de reinicio desativada em {host}: {t['description']}")
            except RuntimeError as erro:
                print(f"Aviso: nao consegui desativar em {host}: {erro}")


def configurar():
    esperar_login()
    print("Login na API OK")

    grupos = api(
        "hostgroup.get",
        {"filter": {"name": [GRUPO]}},
    )

    if grupos:
        gid = grupos[0]["groupid"]
    else:
        gid = api(
            "hostgroup.create",
            {"name": GRUPO},
        )["groupids"][0]

    print("Grupo:", GRUPO)

    cadastrar_hosts(gid)
    itens_icmp_rapido()

    grafico(
        "r-filial",
        "Enlace WAN: latencia (s) e perda (%) por ICMP",
        [
            (ICMP_SEC, "1A7C11", 0),
            (ICMP_LOSS, "F63100", 1),
        ],
    )

    itens_de_servico()
    cenario_web()
    triggers()

    servidores = api(
        "host.get",
        {
            "output": ["hostid", "status"],
            "filter": {"host": ["Zabbix server"]},
        },
    )

    for servidor in servidores:
        if servidor["status"] == "0":
            api(
                "host.update",
                {
                    "hostid": servidor["hostid"],
                    "status": 1,
                },
            )
            print("Host padrao 'Zabbix server' desativado")

    for host in HOSTS:
        if not host.get("snmp"):
            continue

        resultado = api(
            "host.get",
            {
                "output": ["hostid"],
                "filter": {"host": [host["host"]]},
            },
        )

        regras = api(
            "discoveryrule.get",
            {
                "output": ["itemid"],
                "hostids": resultado[0]["hostid"],
            },
        )

        if not regras:
            continue

        try:
            api(
                "task.create",
                [
                    {
                        "type": 6,
                        "request": {"itemid": regra["itemid"]},
                    }
                    for regra in regras
                ],
            )

            print(
                f"Descoberta de interfaces disparada: "
                f"{host['host']} ({len(regras)} regras)"
            )

        except RuntimeError as erro:
            print("Aviso: descoberta nao iniciada:", erro)

    desativar_triggers_redundantes()
    desativar_triggers_de_reinicio()
    sysmapid = None
    try:
        sysmapid = mapa_rede()
    except RuntimeError as erro:
        print(f"Aviso: mapa_rede falhou e foi ignorada: {erro}")

    try:
        notificacao_email(gid)
    except RuntimeError as erro:
        print(f"Aviso: notificacao_email falhou e foi ignorada: {erro}")

    try:
        dashboard_infra(gid, sysmapid=sysmapid)
    except RuntimeError as erro:
        print(f"Aviso: dashboard_infra falhou e foi ignorada: {erro}")

    print("Configuracao concluida.")
    print("Aguarde cerca de 1 minuto e execute: make zabbix-status")


# ---------------------------------------------------------------------
# DIAGNOSTICO
# ---------------------------------------------------------------------

def status():
    esperar_login()

    nomes = {
        "0": "desconhecida",
        "1": "DISPONIVEL",
        "2": "INDISPONIVEL",
    }

    for host in HOSTS:
        resultado = api(
            "host.get",
            {
                "output": ["hostid"],
                "filter": {"host": [host["host"]]},
                "selectInterfaces": "extend",
            },
        )

        if not resultado:
            print(f"{host['host']}: nao cadastrado")
            continue

        hid = resultado[0]["hostid"]
        interfaces = resultado[0]["interfaces"]

        disponibilidade = "desconhecida"

        if interfaces:
            disponibilidade = nomes.get(
                interfaces[0].get("available"),
                "?",
            )

        total = api(
            "item.get",
            {
                "hostids": hid,
                "countOutput": True,
            },
        )

        ruins = api(
            "item.get",
            {
                "hostids": hid,
                "filter": {"state": "1"},
                "countOutput": True,
            },
        )

        print(
            f"{host['host']:14} interface: {disponibilidade:13} "
            f"itens: {int(total):3} nao suportados: {int(ruins)}"
        )

        if int(ruins) > 0:
            itens = api(
                "item.get",
                {
                    "hostids": hid,
                    "filter": {"state": "1"},
                    "output": ["name", "error"],
                    "limit": 50,
                },
            )

            for item in itens:
                if (
                    "installed packages" in item["name"]
                    or "waiting time" in item["name"]
                ):
                    continue

                print(
                    f"       - {item['name']}: "
                    f"{item['error'][:90]}"
                )


def status_icmp():
    print("--- ICMP (ping, perda e latencia) ---")

    for host in HOSTS:
        if (
            ICMP not in host["templates"]
            and NETDEV not in host["templates"]
        ):
            continue

        resultado = api(
            "host.get",
            {
                "output": ["hostid"],
                "filter": {"host": [host["host"]]},
            },
        )

        if not resultado:
            continue

        itens = api(
            "item.get",
            {
                "hostids": resultado[0]["hostid"],
                "search": {"key_": "icmpping"},
                "output": ["key_", "lastvalue"],
            },
        )

        valores = {
            item["key_"].split("[")[0]: item["lastvalue"]
            for item in itens
        }

        def numero(chave):
            try:
                return float(valores.get(chave, ""))
            except (ValueError, TypeError):
                return None

        ping = numero("icmpping")
        perda = numero("icmppingloss")
        segundos = numero("icmppingsec")

        if ping is None:
            resultado_ping = "sem dado"
        else:
            resultado_ping = "ok" if ping == 1 else "FALHOU"

        latencia = (
            "sem dado"
            if segundos is None
            else f"{segundos * 1000:.2f} ms"
        )

        percentual = "?" if perda is None else f"{perda:.0f}"

        print(
            f"{host['host']:14} {host['ip']:14} "
            f"ping={resultado_ping:8} "
            f"perda={percentual}% latencia={latencia}"
        )


def status_problemas():
    print("--- Problemas ativos (dependentes ocultos) ---")

    problemas = api(
        "trigger.get",
        {
            "output": ["description", "priority"],
            "filter": {"value": 1},
            "monitored": True,
            "skipDependent": True,
            "selectHosts": ["host"],
            "sortfield": "priority",
            "sortorder": "DESC",
        },
    )

    if not problemas:
        print("nenhum")
        return

    for trigger in problemas:
        host = (
            trigger["hosts"][0]["host"]
            if trigger.get("hosts")
            else "host desconhecido"
        )

        print(
            f"[sev {trigger['priority']}] "
            f"{host}: {trigger['description']}"
        )


# ---------------------------------------------------------------------
# EXECUCAO
# ---------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "status":
        esperar_login()
        status()
        status_icmp()
        status_problemas()
    else:
        for tentativa in range(1, 6):
            try:
                configurar()
                break
            except (OSError, RuntimeError) as erro:
                if isinstance(erro, RuntimeError) and "Database error" not in str(erro):
                    raise
                print(f'Zabbix ainda nao esta estavel ({erro}); tentativa {tentativa}/5')
                time.sleep(20)
        else:
            sys.exit('Zabbix nao respondeu a tempo')

