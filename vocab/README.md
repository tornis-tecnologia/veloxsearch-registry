# vocab/ — generated, do not edit

The normalization vocabulary (spec §16.5), read from the upstream sources by
`scripts/vocab.py`:

| File | Source |
| --- | --- |
| `semconv-1.45.0.json` | OpenTelemetry semantic conventions, tag `v1.45.0` (every registry attribute: type, stability, enum, deprecation) |
| `ocsf-1.10.0.json` | OCSF schema server API for 1.10.0 (data types, classes, objects; attributes a profile adds carry `profile`) |
| `dataprepper-2.17.1-logs-otel-v1-standard.json` | Data Prepper 2.17.1 `logs-otel-v1` standard template (the OTel log envelope as OpenSearch stores it) |

To move to a new version: bump the constant in `scripts/vocab.py`, run it,
then `scripts/gen_base.py`, and review the diff. `base/` is derived from here.
