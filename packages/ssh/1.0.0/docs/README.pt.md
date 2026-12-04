# SSH

Eventos de autenticação do sshd do auth.log / secure como eventos de segurança OCSF 1.10.0.

## Streams

| Stream | Sinal | Padrão | Data stream | O que coleta |
| --- | --- | --- | --- | --- |
| `auth` | logs | ligado | `ocsf-ssh.auth-default` | entradas do sshd em `/var/log/auth.log`, `/var/log/secure` |

O agente separa o cabeçalho syslog e a mensagem do sshd com os parsers do pacote, e mantém só as linhas de `sshd` / `sshd-session` (OpenSSH 9.8+); o ingest pipeline monta o evento OCSF.

## Eventos

- **Authentication (3002)**, atividade `Logon` (aceito, falha, usuário inválido, limite de tentativas) ou `Logoff` (desconexões). `status_id` / `status`: `Success` ou `Failure` (desconexão antes de autenticar, `[preauth]`, é falha); `status_detail` diz o motivo.
- **Base Event (0)** para outras linhas do sshd (por exemplo `Server listening`).

## Campos

`time` (epoch ms, campo de tempo do data stream), `class_uid`, `class_name`, `category_uid`, `activity_id`, `activity_name`, `type_uid`, `severity_id` / `severity` (1 sucesso, 2 falha, 3 limite de tentativas), `status_id`, `status`, `status_detail`, `user.name`, `src_endpoint.ip`, `src_endpoint.port`, `dst_endpoint.hostname` (host da linha), `auth_protocol` (`password`, `publickey`...) com `auth_protocol_id` 99, `service.name` (`sshd`), `actor.process.name` / `pid`, `is_remote`, `message`, `raw_data` (a linha original), `device.hostname` (host do agente), `metadata.product.name` (`velox.ssh`) e `metadata.version`.

Busque entre integrações com os aliases `user.name`, `host.name` e `client.address` em `ocsf-*-default` e `logs-*.*-*`.

## Requisitos

- Linux. O usuário do agente precisa ler `/var/log/auth.log` ou `/var/log/secure` (normalmente grupo `adm`).
- A hora syslog tradicional não traz fuso: vale o fuso do agente (o `TZ` dele, o do host).
- Não ligue junto com o stream `auth` do pacote `system` sobre os mesmos arquivos: os dois indexariam as linhas do sshd.
- Retenção padrão de 90 dias.

## Dashboard

*SSH — authentication overview*: eventos de autenticação, IPs de origem únicos, logins com falha ao longo do tempo, sucesso vs falha ao longo do tempo, resultados, principais IPs de origem, principais usuários e métodos de autenticação.
