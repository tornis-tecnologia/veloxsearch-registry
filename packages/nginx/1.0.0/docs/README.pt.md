# Nginx

Logs de acesso e de erros do nginx no modelo de logs do OpenTelemetry (convenções semânticas 1.45.0), e métricas opcionais do stub_status.

## Streams

| Stream | Sinal | Padrão | Data stream / destino | O que coleta |
| --- | --- | --- | --- | --- |
| `access` | logs | ligado | `logs-nginx.access-default` | `/var/log/nginx/access.log` e `*access*.log` (formato combined) |
| `error` | logs | ligado | `logs-nginx.error-default` | `/var/log/nginx/error.log` |
| `metrics` | metrics | desligado | endpoint OTLP da policy | conexões, accepted/handled e requisições do `stub_status` |

O agente separa cada linha com os parsers do pacote (baseados no parser `nginx` do Fluent Bit) e mantém a linha original; o ingest pipeline mapeia os campos para os nomes do OpenTelemetry.

## Campos

Todo registro: `@timestamp`, `time`, `observedTime`, `body` (a linha original), `severity.text` / `severity.number`, `resource.attributes.host.name`, `resource.attributes.os.type`, `instrumentationScope.name` (`velox.nginx`) e `instrumentationScope.version`, e `attributes.log.file.path`.

Atributos de `access`: `client.address`, `user.name`, `http.request.method`, `url.path`, `url.query`, `network.protocol.name`, `network.protocol.version`, `http.response.status_code`, `http.response.body.size`, `http.request.header.referer`, `user_agent.original`; com `parse_user_agent` ligado, `user_agent.name`, `user_agent.version`, `user_agent.os.name`, `user_agent.os.version`. `nginx.ident` e `nginx.request` (linha de requisição que não é `MÉTODO caminho PROTOCOLO`) não têm nome OpenTelemetry. A severidade segue o status: 5xx `ERROR`, 4xx `WARN`, o resto `INFO`. Linha que não casa mantém só o `body`.

Atributos de `error`: `process.pid`, `thread.id`, `nginx.connection.id` e, quando existem, `client.address`, `server.address`, `http.request.method`, `url.path`, `url.query`, `network.protocol.*`, `http.request.header.host`, `http.request.header.referer`, `nginx.upstream`. A severidade é o nível do nginx (`notice`, `warn`, `error`, `crit`, `emerg`...).

Busque entre integrações com os aliases `host.name` e `client.address` em `logs-*.*-*`.

## Requisitos

- Linux. O usuário do agente precisa ler `/var/log/nginx/` (normalmente grupo `adm`).
- `access` espera o formato `combined` padrão.
- O error.log não traz fuso: vale o fuso do agente (o `TZ` dele, o do host).
- `metrics` precisa do `stub_status` exposto numa location (por exemplo `location /status { stub_status; allow 127.0.0.1; deny all; }`) e de um endpoint OTLP na policy (deployment com a pilha OTel).

## Dashboard

*Nginx — overview*: requisições, clientes únicos, erros (4xx/5xx) e requisições por status ao longo do tempo, códigos de status, tráfego em bytes, caminhos mais pedidos, principais clientes e user agents.
