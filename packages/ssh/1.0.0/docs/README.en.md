# SSH

sshd authentication events from auth.log / secure as OCSF 1.10.0 security events.

## Streams

| Stream | Signal | Default | Data stream | What it collects |
| --- | --- | --- | --- | --- |
| `auth` | logs | on | `ocsf-ssh.auth-default` | sshd entries of `/var/log/auth.log`, `/var/log/secure` |

The agent splits the syslog header and the sshd message with the package's parsers, and keeps only `sshd` / `sshd-session` (OpenSSH 9.8+) lines; the ingest pipeline builds the OCSF event.

## Events

- **Authentication (3002)**, activity `Logon` (accepted, failed, invalid user, attempt limit) or `Logoff` (disconnects). `status_id` / `status`: `Success` or `Failure` (a disconnect before authentication, `[preauth]`, is a failure); `status_detail` says why.
- **Base Event (0)** for other sshd lines (for example `Server listening`).

## Fields

`time` (epoch ms, the data stream's time field), `class_uid`, `class_name`, `category_uid`, `activity_id`, `activity_name`, `type_uid`, `severity_id` / `severity` (1 success, 2 failure, 3 attempt limit), `status_id`, `status`, `status_detail`, `user.name`, `src_endpoint.ip`, `src_endpoint.port`, `dst_endpoint.hostname` (host in the log line), `auth_protocol` (`password`, `publickey`...) with `auth_protocol_id` 99, `service.name` (`sshd`), `actor.process.name` / `pid`, `is_remote`, `message`, `raw_data` (the original line), `device.hostname` (the agent's host), `metadata.product.name` (`velox.ssh`) and `metadata.version`.

Search across integrations with the aliases `user.name`, `host.name` and `client.address` on `ocsf-*-default` and `logs-*.*-*`.

## Requirements

- Linux. The agent user must read `/var/log/auth.log` or `/var/log/secure` (usually group `adm`).
- Traditional syslog time has no zone: the agent's time zone (its `TZ`, the host's) applies.
- Do not enable this together with the `auth` stream of the `system` package on the same files: both would index the sshd lines.
- Retention defaults to 90 days.

## Dashboard

*SSH — authentication overview*: auth events, unique source IPs, failed logins over time, success vs failure over time, outcomes, top source IPs, top users and authentication methods.
