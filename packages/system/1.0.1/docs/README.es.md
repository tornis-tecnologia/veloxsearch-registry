# System

Logs y métricas del propio host Linux, recogidos por Velox Agent: logs del sistema operativo en el modelo de logs de OpenTelemetry (convenciones semánticas 1.45.0) y el log de autenticación como eventos de seguridad OCSF 1.10.0.

## Streams

| Stream | Señal | Por defecto | Data stream / destino | Qué recoge |
| --- | --- | --- | --- | --- |
| `syslog` | logs | activo | `logs-system.syslog-default` | `/var/log/syslog`, `/var/log/messages` |
| `auth` | logs | activo | `ocsf-system.auth-default` | `/var/log/auth.log`, `/var/log/secure`: logins SSH, `sudo`, PAM |
| `journal` | logs | inactivo | `logs-system.journal-default` | entradas de journald, opcionalmente solo de units elegidas |
| `kernel` | logs | inactivo | `logs-system.kernel-default` | `/dev/kmsg` |
| `host_metrics` | metrics | inactivo | endpoint OTLP de la policy → Cortex | métricas compatibles con node-exporter (requiere la pila OTel) |

Streams de archivo: el agente separa la cabecera syslog (hora ISO 8601 o tradicional) y los mensajes de sshd y sudo con los parsers del paquete. `journal` y `kernel` llegan estructurados desde sus inputs. Los ingest pipelines mapean todo a nombres OpenTelemetry u OCSF.

## Campos

Streams OpenTelemetry (`syslog`, `journal`, `kernel`): `@timestamp`, `time`, `observedTime`, `body`, `severity.text` / `severity.number` (prioridad de journal y kernel), `resource.attributes.host.name`, `resource.attributes.os.type`, `instrumentationScope.name` (`velox.system`) y atributos:

- `syslog`: `process.executable.name`, `process.pid`, `log.file.path`, `system.syslog.hostname` (host de la línea); con `keep_original` activo, `log.record.original`.
- `journal`: `process.pid`, `process.user.id`, `process.executable.name`, `process.executable.path`, `process.command_line`, `thread.id`, `code.file.path`, `code.line.number`, `code.function.name`, `system.journal.*` (`unit`, `user_unit`, `syslog_identifier`, `syslog_facility`, `transport`, `boot_id`, `message_id`, `invocation_id`); el machine id va a `resource.attributes.host.id`. Los demás campos de journald se descartan salvo que `drop_raw_fields` esté desactivado (entonces `system.journal.fields`).
- `kernel`: `system.kernel.sequence`.

Stream OCSF (`auth`, campo de tiempo `time`):

- **Authentication (3002)**: logons y logoffs de sshd (`status` `Success` / `Failure`, `user.name`, `src_endpoint.ip` / `port`, `auth_protocol`) y `sudo` fallido (actividad `Account Switch`).
- **Process Activity (1007)**: un comando `sudo`, actividad `Launch`, con `actor.user.name` (quién lo ejecutó), `process.cmd_line`, `process.user.name` (como quién) y `process.working_directory`.
- **Base Event (0)**: cualquier otra línea (cron, PAM...), con `message` y `actor.process`.

Todo evento OCSF conserva la línea original en `raw_data` y el host del agente en `device.hostname`.

Busque entre integraciones con los alias `host.name`, `user.name` y `process.pid` en `logs-*.*-*` y `ocsf-*-default`.

## Requisitos

- Linux. El usuario del agente debe leer los archivos de log (normalmente grupo `adm`), `/dev/kmsg` para `kernel` y el journal (grupo `systemd-journal`) para `journal`.
- Los hosts que registran solo en journald (Debian 13, Fedora, Arch, derivados recientes de RHEL) no tienen `/var/log/syslog`, `/var/log/messages` ni `/var/log/auth.log`: los streams `syslog` y `auth` no leen nada y el agente igual aparece sano. Active el stream `journal`, o instale rsyslog (`apt install rsyslog` / `dnf install rsyslog`) para mantener los streams de archivo; el análisis OCSF de `auth` necesita el archivo.
- La hora syslog tradicional no trae zona: se aplica la del agente (su `TZ`, la del host).
- `host_metrics` necesita un endpoint OTLP en la policy (deployment con la pila OTel).

## Dashboard

*System — overview*: volumen de syslog por host, procesos principales, éxito vs fallo de SSH, logins fallidos por IP de origen, niveles del kernel.
