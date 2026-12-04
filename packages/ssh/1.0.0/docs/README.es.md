# SSH

Eventos de autenticación de sshd de auth.log / secure como eventos de seguridad OCSF 1.10.0.

## Streams

| Stream | Señal | Por defecto | Data stream | Qué recoge |
| --- | --- | --- | --- | --- |
| `auth` | logs | activo | `ocsf-ssh.auth-default` | entradas de sshd de `/var/log/auth.log`, `/var/log/secure` |

El agente separa la cabecera syslog y el mensaje de sshd con los parsers del paquete, y conserva solo las líneas de `sshd` / `sshd-session` (OpenSSH 9.8+); el ingest pipeline construye el evento OCSF.

## Eventos

- **Authentication (3002)**, actividad `Logon` (aceptado, fallido, usuario inválido, límite de intentos) o `Logoff` (desconexiones). `status_id` / `status`: `Success` o `Failure` (una desconexión antes de autenticar, `[preauth]`, es un fallo); `status_detail` dice el motivo.
- **Base Event (0)** para otras líneas de sshd (por ejemplo `Server listening`).

## Campos

`time` (epoch ms, campo de tiempo del data stream), `class_uid`, `class_name`, `category_uid`, `activity_id`, `activity_name`, `type_uid`, `severity_id` / `severity` (1 éxito, 2 fallo, 3 límite de intentos), `status_id`, `status`, `status_detail`, `user.name`, `src_endpoint.ip`, `src_endpoint.port`, `dst_endpoint.hostname` (host de la línea), `auth_protocol` (`password`, `publickey`...) con `auth_protocol_id` 99, `service.name` (`sshd`), `actor.process.name` / `pid`, `is_remote`, `message`, `raw_data` (la línea original), `device.hostname` (host del agente), `metadata.product.name` (`velox.ssh`) y `metadata.version`.

Busque entre integraciones con los alias `user.name`, `host.name` y `client.address` en `ocsf-*-default` y `logs-*.*-*`.

## Requisitos

- Linux. El usuario del agente debe leer `/var/log/auth.log` o `/var/log/secure` (normalmente grupo `adm`).
- La hora syslog tradicional no trae zona: se aplica la del agente (su `TZ`, la del host).
- No lo active junto con el stream `auth` del paquete `system` sobre los mismos archivos: ambos indexarían las líneas de sshd.
- La retención por defecto es de 90 días.

## Dashboard

*SSH — authentication overview*: eventos de autenticación, IPs de origen únicas, logins fallidos en el tiempo, éxito vs fallo en el tiempo, resultados, principales IPs de origen, principales usuarios y métodos de autenticación.
