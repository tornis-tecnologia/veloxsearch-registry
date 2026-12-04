# Nginx

Logs de acceso y de errores de nginx en el modelo de logs de OpenTelemetry (convenciones semánticas 1.45.0), y métricas opcionales de stub_status.

## Streams

| Stream | Señal | Por defecto | Data stream / destino | Qué recoge |
| --- | --- | --- | --- | --- |
| `access` | logs | activo | `logs-nginx.access-default` | `/var/log/nginx/access.log` y `*access*.log` (formato combined) |
| `error` | logs | activo | `logs-nginx.error-default` | `/var/log/nginx/error.log` |
| `metrics` | metrics | inactivo | endpoint OTLP de la policy | conexiones, accepted/handled y peticiones de `stub_status` |

El agente separa cada línea con los parsers del paquete (basados en el parser `nginx` de Fluent Bit) y conserva la línea original; el ingest pipeline mapea los campos a los nombres de OpenTelemetry.

## Campos

Todo registro: `@timestamp`, `time`, `observedTime`, `body` (la línea original), `severity.text` / `severity.number`, `resource.attributes.host.name`, `resource.attributes.os.type`, `instrumentationScope.name` (`velox.nginx`) e `instrumentationScope.version`, y `attributes.log.file.path`.

Atributos de `access`: `client.address`, `user.name`, `http.request.method`, `url.path`, `url.query`, `network.protocol.name`, `network.protocol.version`, `http.response.status_code`, `http.response.body.size`, `http.request.header.referer`, `user_agent.original`; con `parse_user_agent` activo, `user_agent.name`, `user_agent.version`, `user_agent.os.name`, `user_agent.os.version`. `nginx.ident` y `nginx.request` (una línea de petición que no es `MÉTODO ruta PROTOCOLO`) no tienen nombre OpenTelemetry. La severidad sigue al estado: 5xx `ERROR`, 4xx `WARN`, el resto `INFO`. Una línea que no coincide conserva solo `body`.

Atributos de `error`: `process.pid`, `thread.id`, `nginx.connection.id` y, cuando existen, `client.address`, `server.address`, `http.request.method`, `url.path`, `url.query`, `network.protocol.*`, `http.request.header.host`, `http.request.header.referer`, `nginx.upstream`. La severidad es el nivel de nginx (`notice`, `warn`, `error`, `crit`, `emerg`...).

Busque entre integraciones con los alias `host.name` y `client.address` en `logs-*.*-*`.

## Requisitos

- Linux. El usuario del agente debe leer `/var/log/nginx/` (normalmente grupo `adm`).
- `access` espera el formato `combined` por defecto.
- error.log no trae zona horaria: se aplica la del agente (su `TZ`, la del host).
- `metrics` necesita `stub_status` expuesto en una location (por ejemplo `location /status { stub_status; allow 127.0.0.1; deny all; }`) y un endpoint OTLP en la policy (deployment con la pila OTel).

## Dashboard

*Nginx — overview*: peticiones, clientes únicos, errores (4xx/5xx) y peticiones por estado en el tiempo, códigos de estado, tráfico en bytes, rutas más pedidas, principales clientes y user agents.
