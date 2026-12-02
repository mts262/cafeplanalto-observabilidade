# Café Planalto: monitoramento e observabilidade

Laboratório virtual de uma torrefação fictícia (matriz e filial ligadas por WAN, com loja virtual), monitorado com **Zabbix** e com **Prometheus + Grafana + Loki + Alertmanager**. Trabalho prático da disciplina de Projeto e Administração de Redes (IFBA, campus Vitória da Conquista).

Autores: Matheus Pereira Rodrigues e Vinícius Ribeiro.

> **Versão parcial.** A versão final deste README será escrita ao concluir o trabalho. A seção "Estado atual", no fim, lista o que está pronto e o que falta.

## Visão geral

O ambiente inteiro roda em contêineres (24 no total), orquestrados pelo Containerlab a partir de um único arquivo, `topologia/cafeplanalto.clab.yml`, e sobe com um comando (`make up`).

| Grupo | Contêineres |
|---|---|
| Rede (2) | r-matriz e r-filial (FRR com rotas estáticas e SNMP) |
| Loja (4) | web, api, db, dns |
| Filial (2) | cliente-carga (gerador de carga) e blackbox (sonda) |
| Zabbix (7) | zabbix-server, zabbix-web, zabbix-db, agent-dns, agent-web, agent-api, agent-db |
| Prometheus e afins (9) | prometheus, alertmanager, grafana, loki, alloy, node-exporter, cadvisor, postgres-exporter, nginx-exporter |

Os switches são três bridges Linux criadas no host: `br-servicos`, `br-gestao` e `br-filial`.

## Topologia

```
                         WAN 10.0.0.0/30
      r-matriz (.1) ============================ (.2) r-filial
       |         |                                      |
    eth2|      eth3|                                  eth2|
       |         |                                      |
 LAN Serviços   LAN Gerência                       LAN Filial
 172.20.10.0/24 172.20.99.0/24                     172.20.20.0/24
 dns  .10       zabbix-server .10  prometheus .20  cliente-carga .20
 web  .20       zabbix-web    .11  alertmanager .21 blackbox      .30
 api  .21       zabbix-db     .12  grafana      .22
 db   .22       loki .23   node-exporter .24   cadvisor .25
                postgres-exporter .26  nginx-exporter .27  alloy .28
```

Gerência fora de banda do Containerlab: `172.30.0.0/24` (eth0 de todos os nós). Serve só para administração. **A coleta de monitoramento nunca passa por ela**, e é por isso que a queda do enlace WAN fica visível.

## Plano de endereçamento

| Segmento | Rede | Equipamentos |
|---|---|---|
| WAN matriz-filial | 10.0.0.0/30 | r-matriz .1, r-filial .2 |
| LAN Serviços | 172.20.10.0/24 | gateway .1 (r-matriz), dns .10, web .20, api .21, db .22 |
| LAN Gerência | 172.20.99.0/24 | gateway .1 (r-matriz), zabbix-server .10, zabbix-web .11, zabbix-db .12, prometheus .20, alertmanager .21, grafana .22, loki .23, node-exporter .24, cadvisor .25, postgres-exporter .26, nginx-exporter .27, alloy .28 |
| LAN Filial | 172.20.20.0/24 | gateway .1 (r-filial), cliente-carga .20, blackbox .30 |
| Gerência fora de banda | 172.30.0.0/24 | eth0 de todos os nós |

Os agentes do Zabbix (`agent-dns`, `agent-web`, `agent-api`, `agent-db`) usam a mesma pilha de rede do host que monitoram, então respondem no IP dele.

## Rotas estáticas

Definidas nos arquivos `topologia/configs/*/frr.conf` (roteadores) e nos `exec` da topologia (hosts). Não há roteamento dinâmico.

| Equipamento | Destino | Próximo salto |
|---|---|---|
| r-matriz | 172.20.20.0/24 | 10.0.0.2 |
| r-filial | 172.20.10.0/24 e 172.20.99.0/24 | 10.0.0.1 |
| Hosts de cada LAN | 172.20.0.0/16 e 10.0.0.0/30 | gateway .1 da própria LAN |

## Requisitos

- Linux (Ubuntu/Debian) com 4 GB de RAM livres ou mais, ou Windows 11 com WSL2 e Ubuntu 24.04. Medido no WSL2 com 8 GB: o ambiente completo (24 contêineres) usa cerca de 1,6 GiB.
- Docker Engine, Docker Compose plugin, Containerlab, Git e Make.
- Acesso à internet na primeira subida (baixa as imagens).
- `python3` (o Ubuntu já traz; o `make zabbix` usa).
- Portas livres no host: 8080 (Zabbix), 3000 (Grafana), 9090 (Prometheus) e 9093 (Alertmanager).

### Instalação no Ubuntu/Debian

```bash
sudo apt update && sudo apt install -y ca-certificates curl git make
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker $USER
sudo systemctl enable --now docker
curl -sL https://containerlab.dev/setup | sudo -E bash -s "all"
```

Depois, **feche e abra o terminal** (para o grupo `docker` valer) e confira:

```bash
docker run --rm hello-world
containerlab version
```

### Windows 11 (WSL2)

No PowerShell: `wsl --install -d Ubuntu-24.04`. Para limitar a memória, crie `C:\Users\SEU_USUARIO\.wslconfig` com:

```
[wsl2]
memory=8GB
processors=4
swap=4GB
```

Aplique com `wsl --shutdown` e siga a instalação do Ubuntu acima, **dentro do WSL**. Clone o repositório em `~/`, nunca em `/mnt/c/`.

## Subir e derrubar o ambiente

```bash
git clone https://github.com/mts262/cafeplanalto-observabilidade.git
cd cafeplanalto-observabilidade
make up
```

O `make up` pede a senha do `sudo` e faz, em ordem: constrói as imagens próprias, cria a pasta `dados/` e as bridges, gera o arquivo de senha do Alertmanager, sobe a topologia, aplica o IP dos nós que não têm o comando `ip` (`make ips-extra`) e configura o Zabbix pela API (`make zabbix`). Leva de 3 a 5 minutos.

| Comando | O que faz |
|---|---|
| `make up` | Sobe o laboratório completo |
| `make down` | Destrói o laboratório, remove as bridges e apaga a pasta `dados/` |
| `make redeploy` | `down` + `up` (use sempre que o computador reiniciar) |
| `make status` | Lista os contêineres e seus IPs |
| `make check` | `traceroute` da filial até a LAN Serviços |
| `make dns` | Resolve `loja.cafeplanalto.lab` a partir da filial |
| `make zabbix` | Cadastra grupo, hosts, triggers, mapa e notificação no Zabbix pela API (o `make up` já chama) |
| `make zabbix-status` | Mostra disponibilidade, itens e problemas ativos no Zabbix |
| `make ips-extra` | Aplica o IP de loki, alloy e nginx-exporter (o `make up` já chama) |

## Notificações por e-mail

Dois caminhos independentes enviam e-mail: o **Zabbix** (ação de notificação) e o **Alertmanager** (alertas do Prometheus). Os dois usam o SMTP do Gmail. As credenciais ficam **fora do Git**, em `zabbix/notificacao.env` (listado no `.gitignore`). Crie o arquivo antes do `make up`:

```
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=seu-email@gmail.com
SMTP_SENHA=senha-de-app-de-16-letras
EMAIL_DESTINO=seu-email@gmail.com
```

Gere a senha em Conta Google, Segurança, Senhas de app (exige verificação em duas etapas). Nunca use a senha normal da conta e nunca commite esse arquivo.

O Alertmanager lê a senha de `alertmanager/smtp_password`, arquivo gerado pelo `make up` a partir do `notificacao.env`, removido pelo `make down` e também ignorado pelo Git. O remetente e o destinatário dele estão em `alertmanager/alertmanager.yml` (`smtp_from`, `smtp_auth_username` e `to`); para usar outra conta, troque esses três campos. Sem o `notificacao.env`, o Zabbix pula a etapa do e-mail e o Alertmanager não consegue autenticar, mas o restante do ambiente sobe.

## Como verificar que funcionou

Os testes de rede partem da **filial** (`cliente-carga`), atravessando a WAN:

```bash
# 24 contêineres de pé
docker ps --format '{{.Names}}' | wc -l

# Roteamento: deve passar por 172.20.20.1 e 10.0.0.1
make check

# DNS interno
docker exec clab-cafeplanalto-cliente-carga dig +short loja.cafeplanalto.lab

# Loja em três camadas: cria um pedido pelo nome
docker exec clab-cafeplanalto-cliente-carga wget -qO- --header='Content-Type: application/json' --post-data='{"produto_id":1,"quantidade":2}' http://loja.cafeplanalto.lab/pedidos

# Métricas e carga contínua (deve mostrar cerca de 10 req/s)
docker exec clab-cafeplanalto-cliente-carga wget -qO- http://api.cafeplanalto.lab:8000/metrics | grep http_requests_total

# Prometheus: esperado "13 alvos; 13 up"
curl -s http://localhost:9090/api/v1/targets | python3 -c "import sys,json; a=json.load(sys.stdin)['data']['activeTargets']; print(len(a),'alvos;',sum(t['health']=='up' for t in a),'up')"

# Zabbix: esperado todos os hosts DISPONIVEL
make zabbix-status

# Grafana: esperado "database": "ok"
curl -s -u admin:admin http://localhost:3000/api/health
```

## Acessos

| Serviço | Endereço | Login |
|---|---|---|
| Zabbix | http://localhost:8080 | Admin / zabbix |
| Grafana | http://localhost:3000 | admin / admin |
| Prometheus | http://localhost:9090 | sem login |
| Alertmanager | http://localhost:9093 | sem login |

São senhas padrão de um ambiente local e descartável.

## A loja

| Componente | IP | Tecnologia |
|---|---|---|
| web | 172.20.10.20 | Nginx (proxy reverso, `stub_status` restrito à LAN Gerência) |
| api | 172.20.10.21 | Python + FastAPI |
| db | 172.20.10.22 | PostgreSQL 16 |
| dns | 172.20.10.10 | CoreDNS, zona `cafeplanalto.lab` |
| cliente-carga | 172.20.20.20 | k6, 10 req/s contínuos (80% catálogo, 20% pedidos) |

Endpoints da API: `GET /produtos`, `POST /pedidos`, `GET /health`, `GET /metrics`, `GET/POST /admin/caos`.

Métricas expostas pela API: `http_requests_total` (rota, método, status), `http_request_duration_seconds` (histograma por rota), `pedidos_criados_total`, `pedidos_valor_reais_total` e `db_pool_conexoes_em_uso`. Os logs saem em JSON na saída padrão, com `timestamp`, `nivel`, `rota`, `status`, `duracao_ms` e `trace_id`.

### Injeção de falhas na aplicação

```bash
# API lenta (800 ms)
docker exec clab-cafeplanalto-cliente-carga wget -qO- --header='Content-Type: application/json' --post-data='{"latencia_ms":800}' http://api.cafeplanalto.lab:8000/admin/caos

# 20% de erros 500
docker exec clab-cafeplanalto-cliente-carga wget -qO- --header='Content-Type: application/json' --post-data='{"taxa_erro":0.2}' http://api.cafeplanalto.lab:8000/admin/caos

# Desligar o caos
docker exec clab-cafeplanalto-cliente-carga wget -qO- --header='Content-Type: application/json' --post-data='{"latencia_ms":0,"taxa_erro":0}' http://api.cafeplanalto.lab:8000/admin/caos
```

O `/health`, o `/metrics` e o `/admin/caos` não sofrem caos.

### Catálogo de falhas

| # | Falha | Injetar | Recuperar |
|---|---|---|---|
| 1 | Queda do enlace WAN | `docker exec clab-cafeplanalto-r-filial ip link set eth1 down` | `docker exec clab-cafeplanalto-r-filial ip link set eth1 up` |
| 2 | Rota estática removida | `docker exec clab-cafeplanalto-r-matriz ip route del 172.20.20.0/24` | `docker exec clab-cafeplanalto-r-matriz ip route add 172.20.20.0/24 via 10.0.0.2` |
| 3 | Latência e perda na WAN | `docker exec clab-cafeplanalto-r-filial tc qdisc add dev eth1 root netem delay 300ms loss 5%` | `docker exec clab-cafeplanalto-r-filial tc qdisc del dev eth1 root` |
| 4 | Banco parado | `docker stop clab-cafeplanalto-db` | `docker start clab-cafeplanalto-db` |
| 5 | API lenta | `/admin/caos` com `latencia_ms=800` | `/admin/caos` com `latencia_ms=0` |
| 6 | Erros na API | `/admin/caos` com `taxa_erro=0.2` | `/admin/caos` com `taxa_erro=0` |
| 7 | DNS fora | `docker stop clab-cafeplanalto-dns` | `docker start clab-cafeplanalto-dns` |

Depois de `docker stop` e `docker start` (falhas 4 e 7), confira se o IP do nó voltou (veja "Problemas comuns").

## Zabbix (rede e infraestrutura)

Versão **Zabbix 8.0 LTS** (imagens `alpine-8.0-latest`), em três contêineres na LAN Gerência:

| Contêiner | IP | Função |
|---|---|---|
| zabbix-server | 172.20.99.10 | Servidor |
| zabbix-web | 172.20.99.11 | Frontend, publicado em `http://localhost:8080` |
| zabbix-db | 172.20.99.12 | PostgreSQL do Zabbix |

**Agentes.** Cada host da matriz (dns, web, api, db) tem um contêiner `agent-<host>` com o Zabbix Agent 2 oficial, na mesma pilha de rede do host (`network-mode: container:<host>`). O agente responde no IP do próprio host, e o servidor coleta pela rede de dados (eth1), atravessando o r-matriz, nunca pela gerência fora de banda. Limitação: a CPU e a memória lidas pelo agente são as da VM inteira, e não as de cada contêiner (as métricas por contêiner vêm do cAdvisor, no Prometheus).

**O que é monitorado:**

| Alvo | Como | O que coleta |
|---|---|---|
| dns, web, api, db | Agent 2 e templates Linux (Nginx no web, PostgreSQL no db) | CPU, memória, disco, rede, Nginx, PostgreSQL |
| r-matriz, r-filial | SNMP v2c com descoberta automática de interfaces (LLD) e ICMP | Tráfego, erros e estado de cada interface; ping, perda e latência |
| cliente-carga | ICMP | Disponibilidade da filial |
| web, api, db, dns | Itens de porta (`net.tcp.service`) | Serviço no ar (portas 80, 8000, 5432 e 53) |
| Loja | Cenário web "Loja", com 2 passos | Catálogo (código 200) e criação de pedido (código 201), com verificação de conteúdo |

O r-matriz é consultado pelo gateway da LAN Gerência (172.20.99.1) e o r-filial pelo IP da WAN (10.0.0.2), então a queda do enlace é visível.

**Triggers e dependências.** São 17 triggers: roteador, enlace WAN fora (Disaster), enlace WAN degradado (latência acima de 150 ms ou perda acima de 2%, só com o enlace respondendo), host indisponível, serviço parado, CPU alta e loja fora. Há dependências em cadeia: o enlace WAN depende do r-matriz, o host da filial depende do enlace WAN, e os serviços dependem do host. Assim, uma queda da WAN gera um problema principal e não uma cascata. O script desativa triggers padrão dos templates que duplicavam alertas (`Unavailable by ICMP ping` do r-filial e do cliente-carga, e os avisos `has been restarted`).

**Mapa de rede.** `Cafe Planalto - Topologia`, com os hosts e os enlaces. A API do Zabbix 8.0 recusou `linktriggers` nos enlaces, então o enlace WAN é representado por um elemento do tipo trigger, que fica vermelho na queda.

**Notificação e dashboard.** Uma ação envia e-mail na abertura e na recuperação dos problemas. O dashboard `Cafe Planalto - Infraestrutura` é criado pelo script.

**Configuração como código.** Tudo isso está em `zabbix/configurar.py`, que usa a API do Zabbix. Ele é idempotente e roda no final do `make up` (ou sozinho, com `make zabbix`). **O banco do Zabbix é recriado a cada `make up`**, então o que for configurado só pela interface se perde: mudanças permanentes devem ir para o `configurar.py`.

Os itens "não suportados" `Number of installed packages` e `r_await`/`w_await` dos discos são esperados em contêineres e podem ser ignorados.

## Prometheus, Grafana, Loki e Alertmanager

| Contêiner | IP | Porta | Função |
|---|---|---|---|
| prometheus | 172.20.99.20 | 9090 | Coleta a cada 15 s, retenção de 3 dias |
| alertmanager | 172.20.99.21 | 9093 | Agrupa e envia os alertas por e-mail |
| grafana | 172.20.99.22 | 3000 | Dashboards provisionados a partir do repositório |
| loki | 172.20.99.23 | 3100 | Armazena os logs |
| node-exporter | 172.20.99.24 | 9100 | Métricas do host |
| cadvisor | 172.20.99.25 | 8080 | Métricas dos contêineres |
| postgres-exporter | 172.20.99.26 | 9187 | Métricas do PostgreSQL |
| nginx-exporter | 172.20.99.27 | 9113 | Métricas do Nginx (lê o `stub_status`) |
| alloy | 172.20.99.28 | 12345 | Lê os logs dos contêineres pelo Docker e envia ao Loki |
| blackbox | 172.20.20.30 | 9115 | Sonda na filial: mede a loja e o DNS como um cliente remoto |

As imagens oficiais de loki, alloy e nginx-exporter não têm o comando `ip`, então o IP desses três é aplicado depois do deploy pelo `make ips-extra`.

**Alvos de coleta (`prometheus/prometheus.yml`).** Treze alvos: o próprio Prometheus, a API (`/metrics`), node-exporter, cAdvisor, postgres-exporter, nginx-exporter, o blackbox e as sondas feitas por ele a partir da filial: HTTP (`/health` e `/produtos` de `loja.cafeplanalto.lab`), DNS (módulo `dns_loja` contra o 172.20.10.10) e ICMP (api, db e cliente-carga).

**Regras de alerta (`prometheus/rules.yml`).**

| Alerta | Condição | Severidade |
|---|---|---|
| APIIndisponivel | `up{job="api"} == 0` por 1 min | critical |
| LojaIndisponivel | sonda HTTP da loja falhando por 1 min | critical |
| SondaDNSFalhando | sonda DNS falhando por 1 min | critical |
| SondaICMPFalhando | sonda ICMP falhando por 1 min | warning |
| ViolacaoSLOLatenciaP95 | p95 da latência acima de 300 ms por 2 min | warning |
| TaxaErrosHTTPAlta | taxa de respostas 5xx acima do limite do arquivo, por 2 min | critical |
| ExporterOuBancoIndisponivel | exporters ou banco com `up == 0` por 2 min | warning |
| SondaFilialInacessivel | `up{job="blackbox-exporter"} == 0` por 1 min | critical |

A `SondaFilialInacessivel` cobre a queda do enlace: quando a WAN cai, o Prometheus perde a sonda (as séries `probe_success` somem em vez de valer 0, por isso a regra olha o `up`).

**Alertmanager.** Agrupa por `alertname`, `job` e `severity` (espera 10 s, intervalo de 30 s, repetição a cada 2 h) e envia e-mail na abertura e na recuperação.

**Grafana.** Datasources (Prometheus e Loki) e o dashboard `Cafe Planalto - Observabilidade (USE, RED, Negocio e SLO)` são provisionados por `grafana/provisioning/` e `grafana/dashboards/`. O dashboard tem 8 painéis: requisições por segundo, latência p95 (meta de 300 ms), taxa de erro 5xx, pedidos e faturamento, sondas da filial, CPU e memória, conexões do PostgreSQL e do Nginx, e logs.

**Loki e Alloy.** O Alloy lê os logs de todos os contêineres pelo socket do Docker e os envia ao Loki, com o rótulo `job="docker"`. A API escreve logs em JSON, que ficam consultáveis em LogQL.

## Estrutura do repositório

```
topologia/    topologia Containerlab e configs dos roteadores (FRR)
imagens/      Dockerfiles (dns, api, carga, roteador) e config do Nginx
app/          código da API (FastAPI) e SQL do banco
dns/          Corefile e zona cafeplanalto.lab
carga/        script k6 e entrypoint
zabbix/       configurar.py (configuração do Zabbix pela API)
prometheus/   prometheus.yml e regras de alerta
alertmanager/ alertmanager.yml (a senha SMTP nunca é versionada)
blackbox/     módulos do blackbox exporter (http, dns e icmp)
alloy/        coleta de logs dos contêineres para o Loki
loki/         configuração do Loki
grafana/      provisionamento e JSON do dashboard
scripts/      utilitários                                (em construção)
docs/         diagrama, endereçamento e relatório        (em construção)
```

## Problemas comuns

- **Roteadores não aparecem em `docker ps`:** o WSL ou o Docker foi reiniciado. Rode `make redeploy`.
- **`permission denied` no Docker:** abra um terminal novo depois do `usermod`.
- **Pasta `topologia/clab-cafeplanalto/`:** é gerada a cada deploy e está no `.gitignore`. Não versione.
- **Mac com Apple Silicon:** as imagens usadas têm versão arm64.
- **Porta ocupada (8080, 3000, 9090 ou 9093):** confira com `ss -ltn | grep -E '8080|3000|9090|9093'` antes do `make up`.
- **`make zabbix` falhou por tempo esgotado:** o Zabbix leva alguns minutos para inicializar o banco na primeira subida. Rode `make zabbix` de novo; ele é idempotente.
- **Hosts do Zabbix com interface "desconhecida" logo após o `make up`:** aguarde de 1 a 2 minutos pela primeira coleta.
- **Loki responde 503 logo depois do `make up`:** ele leva cerca de 15 segundos para ficar pronto.
- **Loki, Alloy ou nginx-exporter sem IP depois de `docker restart`:** rode `make ips-extra`.
- **IP de um nó some depois de `docker stop` e `docker start`:** o IP é configurado no deploy. Confira com `docker exec clab-cafeplanalto-<nó> ip -4 -o addr show eth1`; se vier vazio, rode `make redeploy`.
- **E-mails não chegam:** confira se `zabbix/notificacao.env` existe e se a senha é uma senha de app do Gmail.
- **`make down` apagou a pasta `dados/`:** é de propósito, para cada subida começar limpa.

## Estado atual (será removido na versão final)

**Pronto:** topologia com rotas estáticas, DNS, loja em três camadas com métricas, logs JSON e injeção de falhas, carga contínua, Zabbix completo (agentes, SNMP com LLD, ICMP, cenário web, triggers com dependências, mapa, e-mail e dashboard), Prometheus com 13 alvos e regras, Alertmanager enviando e-mail, Grafana e Loki provisionados.

**Pendente:**
- Logs no Loki: rótulo `container` no Alloy e consulta do painel de logs (O1).
- Link do painel de erros até os logs do intervalo (O2).
- Painel de SLO com SLI, meta e orçamento de erro restante (O3).
- Dividir o dashboard em três (infraestrutura USE, aplicação RED e negócio).
- ICMP do blackbox cobrindo os roteadores.
- Conferir os itens do cenário web do Zabbix.
- Ensaiar as falhas 2 a 7 (a 1 foi ensaiada; a rota da falha 2 é gerenciada pelo FRR, e o efeito do `ip route del` precisa ser confirmado).
- Testar o `make up` em Linux nativo (notebook do Vinícius).
- Pasta `docs/` (diagrama, endereçamento e rotas) e relatório em PDF.
