# System

Logs and metrics of the Linux host itself, collected by Velox Agent: operating system logs in the OpenTelemetry log model (semantic conventions 1.45.0), the authentication log as OCSF 1.10.0 security events.

## Streams

| Stream | Signal | Default | Data stream / destination | What it collects |
| --- | --- | --- | --- | --- |
| `syslog` | logs | on | `logs-system.syslog-default` | `/var/log/syslog`, `/var/log/messages` |
| `auth` | logs | on | `ocsf-system.auth-default` | `/var/log/auth.log`, `/var/log/secure`: SSH logins, `sudo`, PAM |
| `journal` | logs | off | `logs-system.journal-default` | journald entries, optionally only chosen units |
| `kernel` | logs | off | `logs-system.kernel-default` | `/dev/kmsg` |
| `host_metrics` | metrics | off | OTLP endpoint of the policy → Cortex | node-exporter compatible metrics (needs the OTel stack) |

File streams: the agent splits the syslog header (ISO 8601 or traditional time) and the sshd and sudo messages with the package's parsers. `journal` and `kernel` arrive structured from their inputs. The ingest pipelines map everything to OpenTelemetry or OCSF names.

## Fields

OpenTelemetry streams (`syslog`, `journal`, `kernel`): `@timestamp`, `time`, `observedTime`, `body`, `severity.text` / `severity.number` (journal and kernel priority), `resource.attributes.host.name`, `resource.attributes.os.type`, `instrumentationScope.name` (`velox.system`), and attributes:

- `syslog`: `process.executable.name`, `process.pid`, `log.file.path`, `system.syslog.hostname` (host in the line); with `keep_original` on, `log.record.original`.
- `journal`: `process.pid`, `process.user.id`, `process.executable.name`, `process.executable.path`, `process.command_line`, `thread.id`, `code.file.path`, `code.line.number`, `code.function.name`, `system.journal.*` (`unit`, `user_unit`, `syslog_identifier`, `syslog_facility`, `transport`, `boot_id`, `message_id`, `invocation_id`); the machine id goes to `resource.attributes.host.id`. Other journald fields are dropped unless `drop_raw_fields` is off (then `system.journal.fields`).
- `kernel`: `system.kernel.sequence`.

OCSF stream (`auth`, time field `time`):

- **Authentication (3002)**: sshd logons and logoffs (`status` `Success` / `Failure`, `user.name`, `src_endpoint.ip` / `port`, `auth_protocol`), and failed `sudo` (activity `Account Switch`).
- **Process Activity (1007)**: a `sudo` command, activity `Launch`, with `actor.user.name` (who ran it), `process.cmd_line`, `process.user.name` (as whom) and `process.working_directory`.
- **Base Event (0)**: any other line (cron, PAM...), with `message` and `actor.process`.

Every OCSF event keeps the original line in `raw_data` and the agent's host in `device.hostname`.

Search across integrations with the aliases `host.name`, `user.name` and `process.pid` on `logs-*.*-*` and `ocsf-*-default`.

## Requirements

- Linux. The agent user must read the log files (usually group `adm`), `/dev/kmsg` for `kernel`, and the journal (group `systemd-journal`) for `journal`.
- Hosts that log only to journald (Debian 13, Fedora, Arch, recent RHEL-likes) have no `/var/log/syslog`, `/var/log/messages` or `/var/log/auth.log`: the `syslog` and `auth` streams read nothing and the agent still looks healthy. Turn on the `journal` stream, or install rsyslog (`apt install rsyslog` / `dnf install rsyslog`) to keep the file streams; `auth`'s OCSF parsing needs the file.
- Traditional syslog time has no zone: the agent's time zone (its `TZ`, the host's) applies.
- `host_metrics` needs an OTLP endpoint on the policy (deployment with the OTel stack).

## Dashboard

*System — overview*: syslog volume by host, top processes, SSH success vs failure, failed logins by source IP, kernel levels.
