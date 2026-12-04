# Nginx

Access and error logs of nginx in the OpenTelemetry log model (semantic conventions 1.45.0), and optional stub_status metrics.

## Streams

| Stream | Signal | Default | Data stream / destination | What it collects |
| --- | --- | --- | --- | --- |
| `access` | logs | on | `logs-nginx.access-default` | `/var/log/nginx/access.log` and `*access*.log` (combined format) |
| `error` | logs | on | `logs-nginx.error-default` | `/var/log/nginx/error.log` |
| `metrics` | metrics | off | OTLP endpoint of the policy | connections, accepted/handled and requests from `stub_status` |

The agent splits each line with the package's parsers (built from Fluent Bit's `nginx` parser) and keeps the original line; the ingest pipeline maps the fields to OpenTelemetry names.

## Fields

Every record: `@timestamp`, `time`, `observedTime`, `body` (the original line), `severity.text` / `severity.number`, `resource.attributes.host.name`, `resource.attributes.os.type`, `instrumentationScope.name` (`velox.nginx`) and `instrumentationScope.version`, and `attributes.log.file.path`.

`access` attributes: `client.address`, `user.name`, `http.request.method`, `url.path`, `url.query`, `network.protocol.name`, `network.protocol.version`, `http.response.status_code`, `http.response.body.size`, `http.request.header.referer`, `user_agent.original`; with `parse_user_agent` on, `user_agent.name`, `user_agent.version`, `user_agent.os.name`, `user_agent.os.version`. `nginx.ident` and `nginx.request` (a request line that is not `METHOD path PROTOCOL`) have no OpenTelemetry name. Severity follows the status: 5xx `ERROR`, 4xx `WARN`, otherwise `INFO`. A line that does not match keeps only `body`.

`error` attributes: `process.pid`, `thread.id`, `nginx.connection.id`, and when present `client.address`, `server.address`, `http.request.method`, `url.path`, `url.query`, `network.protocol.*`, `http.request.header.host`, `http.request.header.referer`, `nginx.upstream`. Severity is the nginx level (`notice`, `warn`, `error`, `crit`, `emerg`...).

Search across integrations with the aliases `host.name` and `client.address` on `logs-*.*-*`.

## Requirements

- Linux. The agent user must read `/var/log/nginx/` (usually group `adm`).
- `access` expects the default `combined` log format.
- error.log has no time zone: the agent's time zone (its `TZ`, the host's) applies.
- `metrics` needs `stub_status` exposed on a location (for example `location /status { stub_status; allow 127.0.0.1; deny all; }`) and an OTLP endpoint on the policy (deployment with the OTel stack).

## Dashboard

*Nginx — overview*: requests, unique clients, errors (4xx/5xx) and requests by status over time, status codes, traffic in bytes, top paths, top clients and top user agents.
