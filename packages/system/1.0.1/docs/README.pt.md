# System

Logs e métricas do próprio host Linux, coletados pelo Velox Agent: logs do sistema operacional no modelo de logs do OpenTelemetry (convenções semânticas 1.45.0) e o log de autenticação como eventos de segurança OCSF 1.10.0.

## Streams

| Stream | Sinal | Padrão | Data stream / destino | O que coleta |
| --- | --- | --- | --- | --- |
| `syslog` | logs | ligado | `logs-system.syslog-default` | `/var/log/syslog`, `/var/log/messages` |
| `auth` | logs | ligado | `ocsf-system.auth-default` | `/var/log/auth.log`, `/var/log/secure`: logins SSH, `sudo`, PAM |
| `journal` | logs | desligado | `logs-system.journal-default` | entradas do journald, opcionalmente só de units escolhidas |
| `kernel` | logs | desligado | `logs-system.kernel-default` | `/dev/kmsg` |
| `host_metrics` | metrics | desligado | endpoint OTLP da policy → Cortex | métricas compatíveis com node-exporter (precisa da pilha OTel) |

Streams de arquivo: o agente separa o cabeçalho syslog (hora ISO 8601 ou tradicional) e as mensagens do sshd e do sudo com os parsers do pacote. `journal` e `kernel` chegam estruturados dos seus inputs. Os ingest pipelines mapeiam tudo para nomes OpenTelemetry ou OCSF.

## Campos

Streams OpenTelemetry (`syslog`, `journal`, `kernel`): `@timestamp`, `time`, `observedTime`, `body`, `severity.text` / `severity.number` (prioridade do journal e do kernel), `resource.attributes.host.name`, `resource.attributes.os.type`, `instrumentationScope.name` (`velox.system`) e atributos:

- `syslog`: `process.executable.name`, `process.pid`, `log.file.path`, `system.syslog.hostname` (host da linha); com `keep_original` ligado, `log.record.original`.
- `journal`: `process.pid`, `process.user.id`, `process.executable.name`, `process.executable.path`, `process.command_line`, `thread.id`, `code.file.path`, `code.line.number`, `code.function.name`, `system.journal.*` (`unit`, `user_unit`, `syslog_identifier`, `syslog_facility`, `transport`, `boot_id`, `message_id`, `invocation_id`); o machine id vai para `resource.attributes.host.id`. Os demais campos do journald são descartados, a menos que `drop_raw_fields` esteja desligado (aí ficam em `system.journal.fields`).
- `kernel`: `system.kernel.sequence`.

Stream OCSF (`auth`, campo de tempo `time`):

- **Authentication (3002)**: logons e logoffs do sshd (`status` `Success` / `Failure`, `user.name`, `src_endpoint.ip` / `port`, `auth_protocol`) e `sudo` com falha (atividade `Account Switch`).
- **Process Activity (1007)**: um comando `sudo`, atividade `Launch`, com `actor.user.name` (quem executou), `process.cmd_line`, `process.user.name` (como quem) e `process.working_directory`.
- **Base Event (0)**: qualquer outra linha (cron, PAM...), com `message` e `actor.process`.

Todo evento OCSF mantém a linha original em `raw_data` e o host do agente em `device.hostname`.

Busque entre integrações com os aliases `host.name`, `user.name` e `process.pid` em `logs-*.*-*` e `ocsf-*-default`.

## Requisitos

- Linux. O usuário do agente precisa ler os arquivos de log (normalmente grupo `adm`), `/dev/kmsg` para `kernel` e o journal (grupo `systemd-journal`) para `journal`.
- Hosts que registram só no journald (Debian 13, Fedora, Arch, derivados recentes do RHEL) não têm `/var/log/syslog`, `/var/log/messages` nem `/var/log/auth.log`: os streams `syslog` e `auth` não leem nada e o agente continua parecendo saudável. Ligue o stream `journal`, ou instale o rsyslog (`apt install rsyslog` / `dnf install rsyslog`) para manter os streams de arquivo; o parsing OCSF do `auth` precisa do arquivo.
- A hora syslog tradicional não traz fuso: vale o fuso do agente (o `TZ` dele, o do host).
- `host_metrics` precisa de um endpoint OTLP na policy (deployment com a pilha OTel).

## Dashboard

*System — overview*: volume de syslog por host, principais processos, sucesso vs falha de SSH, logins com falha por IP de origem, níveis do kernel.
