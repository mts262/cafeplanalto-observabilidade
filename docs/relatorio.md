---
title: "Infraestrutura Multisite, Monitoramento e Observabilidade — Café Planalto"
subtitle: "Relatório Técnico de Projeto e Administração de Redes"
author: "Matheus Pereira Rodrigues e Vinícius Alves Ribeiro Silva"
date: "03/Dezembro/2026 — IFBA Campus Vitória da Conquista"
---

# 1. Introdução e Escopo do Projeto

A **Café Planalto**, torrefação em expansão comercial, opera uma arquitetura distribuída composta por uma **Matriz** (onde estão hospedados os serviços críticos de e-commerce, banco de dados e a central de gerência) e uma **Filial** remota interligada por um enlace dedicado de longa distância (WAN). A operação depende diretamente da disponibilidade da loja virtual interna (`loja.cafeplanalto.lab`) para consulta de catálogo e registro de pedidos.

Este relatório documenta o projeto, a implementação e a validação experimental de um laboratório virtual completo em contêineres (**24 nós** orquestrados via **Containerlab** e **Docker**), contemplando duas abordagens complementares de visibilidade operacional:

1. **Monitoramento clássico de rede e infraestrutura** com **Zabbix 8.0 LTS** (coleta via Agent 2, SNMPv2c com Low-Level Discovery, ICMP, monitoramento de portas e cenários sintéticos web).
2. **Observabilidade moderna orientada a serviços e métricas de negócio** com a stack **Prometheus, Alertmanager, Grafana, Loki, Grafana Alloy e Blackbox Exporter**, apoiada pelos métodos **USE** (*Utilization, Saturation, Errors*) e **RED** (*Rate, Errors, Duration*).

---

# 2. Arquitetura, Topologia e Plano de Endereçamento

## 2.1 Topologia Lógica e Isolamento de Gerência

A topologia interconecta três domínios de broadcast isolados por meio de bridges Linux no host (`br-servicos`, `br-gestao` e `br-filial`), roteados em camada 3 por duas instâncias **FRRouting (FRR)** (`r-matriz` e `r-filial`) ligadas por um enlace ponto a ponto `/30`.

![Topologia Lógica da Rede Café Planalto](topologia.png)

Uma premissa fundamental de arquitetura é o **isolamento da interface `eth0` (`172.30.0.0/24`)**: essa rede é criada automaticamente pelo Containerlab exclusivamente para administração fora de banda (*out-of-band*) e exposição de portas web no host (`8080`, `3000`, `9090` e `9093`). **Nenhum fluxo de coleta do Zabbix, Prometheus ou Blackbox trafega pela rede `172.30.0.0/24`**. Todo o monitoramento ocorre exclusivamente através das interfaces de dados (`eth1`, `eth2` e `eth3`), garantindo que falhas no enlace WAN ou no roteamento interno reflitam fielmente a indisponibilidade real percebida pelos usuários.

## 2.2 Plano de Endereçamento IPv4

| Segmento | Sub-rede | Gateway | Equipamentos e Endereços IPv4 |
| :--- | :--- | :--- | :--- |
| **WAN Matriz–Filial** | `10.0.0.0/30` | Ponto a ponto | `r-matriz` (`10.0.0.1`), `r-filial` (`10.0.0.2`) |
| **LAN Serviços (Matriz)** | `172.20.10.0/24` | `172.20.10.1` (`r-matriz`) | `dns` (`.10`), `web` (`.20`), `api` (`.21`), `db` (`.22`) |
| **LAN Gerência (Matriz)** | `172.20.99.0/24` | `172.20.99.1` (`r-matriz`) | `zabbix-server` (`.10`), `zabbix-web` (`.11`), `zabbix-db` (`.12`), `prometheus` (`.20`), `alertmanager` (`.21`), `grafana` (`.22`), `loki` (`.23`), `node-exporter` (`.24`), `cadvisor` (`.25`), `postgres-exporter` (`.26`), `nginx-exporter` (`.27`), `alloy` (`.28`) |
| **LAN Filial** | `172.20.20.0/24` | `172.20.20.1` (`r-filial`) | `cliente-carga` (`.20`), `blackbox` (`.30`) |
| **Gerência Out-of-Band** | `172.30.0.0/24` | `172.30.0.1` (Docker) | Interface `eth0` de todos os 24 contêineres (apenas acesso administrativo) |

*Observação:* Os quatro contêineres de agentes do Zabbix (`agent-dns`, `agent-web`, `agent-api` e `agent-db`) compartilham o namespace de rede dos respectivos servidores monitorados, respondendo diretamente nos IPs da LAN Serviços (`172.20.10.10` a `.22`).

## 2.3 Tabela de Roteamento Estático

O roteamento entre sub-redes utiliza rotas estáticas configuradas nos arquivos `frr.conf` (`staticd`) dos roteadores e nos scripts de inicialização (`exec`) dos hosts finais.

| Nó / Grupo | Rede de Destino | Próximo Salto (*Next-Hop*) | Interface de Saída | Finalidade |
| :--- | :--- | :--- | :--- | :--- |
| **`r-matriz`** | `172.20.20.0/24` | `10.0.0.2` | `eth1` (WAN) | Alcançar a LAN da Filial via enlace WAN |
| **`r-filial`** | `172.20.10.0/24` | `10.0.0.1` | `eth1` (WAN) | Alcançar os servidores da loja na Matriz |
| **`r-filial`** | `172.20.99.0/24` | `10.0.0.1` | `eth1` (WAN) | Permitir resposta das sondas da Filial à Gerência |
| **Hosts LAN Serviços** | `172.20.0.0/16` e `10.0.0.0/30` | `172.20.10.1` | `eth1` | Comunicação com Gerência, WAN e Filial |
| **Hosts LAN Gerência** | `172.20.0.0/16` e `10.0.0.0/30` | `172.20.99.1` | `eth1` | Coleta de métricas/SNMP/ICMP na Serviços, WAN e Filial |
| **Hosts LAN Filial** | `172.20.0.0/16` e `10.0.0.0/30` | `172.20.20.1` | `eth1` | Tráfego de clientes e sondas Blackbox até a Matriz |

---

# 3. Decisões de Projeto e Arquitetura

Durante a construção do laboratório, cinco decisões técnicas nortearam a estabilidade, a reprodutibilidade e a fidelidade operacional do ambiente:

1. **Roteadores com FRRouting (FRR) e SNMPd em Imagens Próprias:** Em vez de utilizar roteadores Linux genéricos sem plano de controle padronizado, construiu-se uma imagem dedicada (`imagens/roteador`) combinando o daemon `staticd` do FRR e o serviço `snmpd` (SNMPv2c). Isso permite administrar rotas via CLI/configuração declarativa e expor tabelas padronizadas de interfaces (`IF-MIB`) para descoberta automática (LLD) no Zabbix.
2. **Construção de Imagens Próprias para Serviços da Loja e Carga:** Os nós `dns` (CoreDNS), `api` (Python/FastAPI instrumentado com `prometheus-client` e logs estruturados em JSON) e `cliente-carga` (k6 gerando 10 req/s contínuos em proporção 80% leitura / 20% escrita) foram empacotados localmente (`Makefile`). Isso elimina dependências externas instáveis e permite injetar falhas controladas via endpoint `/admin/caos`.
3. **Zabbix Agent 2 em `network-mode: container:<host>`:** Para evitar modificar imagens oficiais de terceiros (como PostgreSQL, Nginx e CoreDNS) instalando agentes dentro delas, cada servidor da Matriz possui um contêiner *sidecar* (`agent-dns`, `agent-web`, `agent-api`, `agent-db`) acoplado à sua pilha de rede. O agente enxerga a mesma interface `eth1`, portas locais e processos do serviço monitorado, mantendo o princípio de responsabilidade única por contêiner.
4. **Provisionamento Declarativo e Idempotente via API (`zabbix/configurar.py`):** Como o banco de dados do Zabbix é recriado limpo a cada execução de `make up`, toda a configuração (grupos, 7 hosts, templates, itens de porta, cenário web de 2 passos, 17 triggers com dependências hierárquicas, mapa de rede, dashboard e mídia SMTP) é aplicada automaticamente via API JSON-RPC do Zabbix. O script é idempotente e elimina configurações manuais não reproduzíveis.
5. **Sondas Ativas Posicionadas na Filial (`blackbox` em `172.20.20.30`):** Posicionar o Blackbox Exporter na LAN da Filial — e não na LAN Gerência — garante que os testes sintéticos de HTTP (`/health` e `/produtos`), DNS (`loja.cafeplanalto.lab`) e ICMP (`api`, `db`, `cliente-carga`, `10.0.0.1` e `10.0.0.2`) percorram exatamente o mesmo caminho de rede (LAN Filial $\rightarrow$ `r-filial` $\rightarrow$ WAN $\rightarrow$ `r-matriz` $\rightarrow$ LAN Serviços) que um usuário real da filial.

---

# 4. Objetivos de Nível de Serviço (SLOs) e Orçamento de Erros

Para alinhar o monitoramento técnico ao impacto no negócio da Café Planalto, foram estabelecidos dois *Service Level Objectives* (SLOs) principais para a loja virtual (`loja.cafeplanalto.lab`), avaliados sob uma janela operacional de referência de 30 dias (43.200 minutos):

| Indicador (SLI) | Meta (SLO) | Orçamento de Erro (*Error Budget*) | Justificativa Operacional e de Negócio |
| :--- | :--- | :--- | :--- |
| **Disponibilidade da Loja** (requisições HTTP válidas sem erro 5xx ou timeout, medidas pela sonda da Filial e pela API) | **99,5%** | **0,5%** ($\approx$ **216 minutos** ou 3h36min de indisponibilidade tolerada em 30 dias) | A loja atende pedidos B2B/internos da filial em horário comercial ampliado. Uma meta de 99,5% absorve janelas curtas de manutenção programada e reinicializações rápidas de contêineres sem exigir redundância ativa-ativa multi-região (custo inviável para o porte atual). |
| **Latência de Resposta (p95)** (95º percentil da duração das requisições `GET /produtos` e `POST /pedidos`) | **< 300 ms** | Máximo de **5%** das requisições acima de 300 ms | Em uma rede local/WAN dedicada com RTT nominal inferior a 2 ms, tempos acima de 300 ms indicam contenção no pool de conexões do PostgreSQL, degradação no enlace WAN ou saturação de CPU na API, degradando diretamente a produtividade do operador na filial. |

No Prometheus (`prometheus/rules.yml`), a regra `ViolacaoSLOLatenciaP95` dispara alerta de severidade `warning` sempre que `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[5m]))) > 0.3` por 2 minutos consecutivos, enquanto `TaxaErrosHTTPAlta` (`> 5%` de respostas `5xx` em janela de 5 min) sinaliza consumo acelerado do orçamento de disponibilidade.

---

# 5. Ensaio de Injeção de Falhas e Validação

Para validar a eficácia da detecção, o tempo de resposta dos alertas e o funcionamento das dependências entre triggers (supressão de tempestade de alertas), foram executados os sete cenários previstos no catálogo de falhas do laboratório.

| # | Cenário de Falha | Comando de Injeção | Detecção no Zabbix | Detecção no Prometheus / Grafana / Loki | Tempo de Detecção e Observações |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Queda do enlace WAN** | `docker exec clab-cafeplanalto-r-filial ip link set eth1 down` | Trigger **Disaster** (`Enlace WAN fora`) acionada em `r-filial`. As triggers dependentes (`cliente-carga` indisponível) foram **suprimidas automaticamente** pela árvore de dependências. | Alerta `SondaFilialInacessivel` (`up{job="blackbox-exporter"} == 0`) disparado após 1 min. Queda imediata da taxa de requisições (RPS) no painel RED da API. | Detectado em **~30–60 s**. Isolamento perfeito: apenas 1 problema raiz aberto no Zabbix, sem cascata de falsos positivos. |
| **2** | **Rota estática removida** | `docker exec clab-cafeplanalto-r-matriz ip route del 172.20.20.0/24` (e remoção via `vtysh`) | Trigger **High** (`Host cliente-carga inacessível (ICMP)`) acionada após ~3 min. A interface WAN (`eth1`) permaneceu *up* no `r-matriz`. | Alerta `SondaFilialInacessivel` (`up{job="blackbox-exporter"} == 0`) em estado *firing* após 1 min e queda a zero nas requisições da filial no Grafana. | **~1 min** (Prometheus) e **~3 min** (Zabbix). O daemon FRR (`staticd`) restaura a rota automaticamente se removida apenas do kernel, exigindo remoção via `vtysh` para simular falha persistente. |
| **3** | **Latência e perda na WAN** | `docker exec clab-cafeplanalto-r-filial tc qdisc add dev eth1 root netem delay 300ms loss 5%` | Trigger **Average** (`Enlace WAN degradado (latencia > 150 ms ou perda > 2%)`) acionada no host `r-filial` em estado **PROBLEM**. | Alerta `ViolacaoSLOLatenciaP95` disparado após ultrapassar 300 ms na janela de avaliação, acompanhado de aumento de retransmissões e queda de throughput no Grafana. | Detectado em **~1 min**. Impacto direto na experiência da filial mesmo sem queda física do enlace. |
| **4** | **Banco de dados parado** | `docker exec clab-cafeplanalto-db su - postgres -c "pg_ctl -D /var/lib/postgresql/data stop"` (ou parada do serviço PostgreSQL) | Trigger **High** (`PostgreSQL: Service is down`) no host `db` e propagação da falha para o cenário web com trigger **Disaster** (`Loja fora do ar (cenario web falhou)`) no host `web`. | Disparo de indisponibilidade do banco no `postgres-exporter`, aumento abrupto de erros HTTP 500 na API e registro de falhas de conexão no Loki. | Detectado em **~1 min**. Correlação clara entre indisponibilidade de banco e falha funcional da aplicação web. |
| **5** | **API lenta (Caos 800 ms)** | `POST /admin/caos` com `{"latencia_ms":800}` | Degradação no tempo de resposta do cenário sintético web `Loja`, mantendo disponibilidade HTTP ativa. | Alerta **warning** `ViolacaoSLOLatenciaP95` em estado **FIRING**, com latência p95 medida em **0,99 s** (989,8 ms, acima do limiar de 0,3 s). | Detectado após **2 min** (`for: 2m`). Valida o alerta preventivo de violação de SLO antes que ocorra indisponibilidade total. |
| **6** | **Erros HTTP 500 na API (20%)** | `POST /admin/caos` com `{"taxa_erro":0.2}` | Falhas intermitentes nas etapas de verificação do cenário web da loja virtual. | Alerta **critical** `TaxaErrosHTTPAlta` em estado **FIRING**, registrando taxa de erros `5xx` de **19,05%** (`0.19049`, acima do limite de 5%), com rastreamento por `trace_id` no Loki. | Detectado após **2 min** (`for: 2m`). Demonstra consumo rápido do *error budget* de 0,5% sob falhas parciais de aplicação. |
| **7** | **Servidor DNS fora do ar** | `docker exec clab-cafeplanalto-dns ip link set eth1 down` | Falha na verificação da porta UDP/TCP 53 no host `dns` e erro de resolução de nomes no cenário web da loja. | Alerta **critical** `SondaDNSFalhando` em estado **FIRING** (`probe_success{job="blackbox_dns"} == 0` para `172.20.10.10:53`). | Detectado em **1 min** (`for: 1m`). A sonda posicionada na Filial detectou imediatamente a quebra de resolução interna para `cafeplanalto.lab`. |

*(Nota metodológica: Nos ensaios envolvendo isolamento de rede ou parada de serviços no Containerlab, optou-se por atuar diretamente na interface `eth1` ou no processo interno do daemon em vez de `docker stop`/`docker restart`, preservando os pares `veth` e os endereços IP estáticos configurados pelo Containerlab.)*

## 5.1 Evidências Visuais dos Ensaios de Falha

![Falha 2 — Alerta de indisponibilidade do host cliente-carga no Zabbix após remoção da rota estática](prints/Falha2.png)

![Falha 3 — Trigger Average Enlace WAN degradado (latencia > 150 ms ou perda > 2%) ativa no host r-filial no Zabbix](prints/Falha3.png)

![Falha 4 — Triggers PostgreSQL: Service is down (High) e Loja fora do ar (Disaster) ativas no Zabbix](prints/Falha4.png)

![Falha 5 — Alerta ViolacaoSLOLatenciaP95 em estado FIRING no Prometheus com latência p95 em ~0,99 s](prints/Falha5.png)

![Falha 6 — Alerta TaxaErrosHTTPAlta em estado FIRING no Prometheus com taxa de erros 5xx em ~19,05%](prints/Falha6.png)

![Falha 7 — Alerta SondaDNSFalhando em estado FIRING no Prometheus (probe_success == 0 em 172.20.10.10:53)](prints/Falha7.png)

---

# 6. Comparação Crítica: Zabbix vs. Prometheus + Grafana

A operação simultânea das duas plataformas sobre a mesma infraestrutura permitiu avaliar empiricamente suas forças, limitações e custos operacionais:

| Critério de Análise | Zabbix 8.0 LTS | Prometheus + Grafana + Loki + Alertmanager |
| :--- | :--- | :--- |
| **Modelo de Coleta e Descoberta** | Híbrido (**Push e Pull**), centrado em **hosts** e interfaces. Excelente suporte nativo a **SNMPv2c/v3**, IPMI, agentes ativos/passivos e **LLD** (descoberta automática de interfaces de rede, discos e sistemas de arquivos). | **Pull** via HTTP (`/metrics`), centrado em **séries temporais multidimensionais** (rótulos/labels). Exige *exporters* específicos para protocolos legados (como SNMP ou Blackbox), mas escala naturalmente em ambientes dinâmicos e efêmeros. |
| **Visibilidade de Rede e Infraestrutura** | **Superior.** O mapa de rede nativo, a árvore de dependências entre triggers (impedindo cascata de alertas na queda da WAN) e o monitoramento SNMP das interfaces dos roteadores FRR exigem configuração mínima. | **Complementar.** Mede muito bem a experiência de ponta a ponta (via Blackbox ICMP/HTTP/DNS) e métricas de kernel/contêiner (`node-exporter`, `cAdvisor`), mas não possui topologia visual nativa nem supressão hierárquica simples sem regras complexas no Alertmanager (`inhibit_rules`). |
| **Visibilidade de Aplicação, Logs e Negócio** | **Limitada.** Cenários web sintéticos funcionam bem para disponibilidade básica, mas não suportam histogramas nativos para cálculo preciso de percentis (p95/p99) nem correlação fluida entre métricas e logs estruturados. | **Superior.** PromQL permite calcular taxas, histogramas de latência (p95), SLOs e orçamento de erros em tempo real. A integração nativa com **Loki/Alloy** permite saltar de um pico de erro HTTP 500 diretamente para o `trace_id` nos logs JSON da API. |
| **Curva de Aprendizado e Automação** | Interface web rica e intuitiva para operadores de NOC tradicionais, porém com modelo de dados relacional complexo. Exige scripts externos via API JSON-RPC (`zabbix/configurar.py`) para atingir infraestrutura como código (IaC). | **Nativamente declarativa (IaC).** Toda a configuração reside em arquivos YAML/JSON versionáveis diretamente no Git (`prometheus.yml`, `rules.yml`, provisioning do Grafana), facilitando revisões de código e CI/CD. |
| **Consumo de Recursos (Medido)** | Os 7 contêineres do Zabbix (`server`, `web`, `db` e 4 `agents`) consomem aproximadamente **~650 MiB** de RAM em regime estável, devido ao banco PostgreSQL dedicado e processos de *pollers*. | Os 9 contêineres da stack (`prometheus`, `grafana`, `loki`, `alloy`, `alertmanager` e 4 `exporters`) consomem aproximadamente **~550 MiB** de RAM, somando **~1,6 GiB** para todo o laboratório de 24 contêineres. |

---

# 7. Recomendação Técnica à Diretoria

Com base nos resultados obtidos nos ensaios de falha, na análise de consumo de recursos e na aderência aos objetivos de negócio da Café Planalto, recomenda-se à Diretoria a **adoção da arquitetura híbrida validada neste projeto**, com clara divisão de responsabilidades entre as equipes de Infraestrutura/Redes e Desenvolvimento/Aplicações:

1. **Manter o Zabbix 8.0 LTS como ferramenta oficial de Gerência de Redes e Infraestrutura Física/Virtual:** O Zabbix demonstrou superioridade incontestável no monitoramento SNMP dos roteadores de borda, na detecção de degradação de enlaces WAN (perda de pacotes e latência) e na supressão inteligente de alertas em cascata por meio de dependências topológicas.
2. **Consolidar a stack Prometheus + Grafana + Loki como plataforma padrão de Observabilidade de Aplicações e SLOs:** Para a loja virtual, APIs e bancos de dados, a combinação de métricas RED, cálculo contínuo de orçamento de erros (SLO de 99,5% e p95 < 300 ms) e correlação imediata com logs estruturados reduz drasticamente o tempo médio de diagnóstico (MTTR) em incidentes de software.
3. **Padronizar a Configuração como Código (IaC) e o Isolamento de Gerência:** Recomenda-se tornar obrigatório que toda alteração de regras de alerta, dashboards ou triggers seja versionada em repositório Git (via arquivos YAML e scripts de API), bem como manter a segregação estrita entre o tráfego de monitoramento e as redes de administração *out-of-band*, assegurando que os indicadores apresentados à gestão reflitam sempre a experiência real das filiais.