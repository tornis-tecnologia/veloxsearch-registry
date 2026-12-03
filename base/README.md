# base/ — generated, do not edit

Shared backend artifacts the core installs before any normalized package
(spec §16.7, guide §14.2). Produced from `vocab/` by `scripts/gen_base.py`;
CI fails when they drift (`scripts/check_normalization.py`).

- `component-templates/velox-otel-logs@base.json` — OTel log envelope + correlation aliases
- `component-templates/velox-ocsf-<class_uid>@base.json` — one per OCSF 1.10.0 class
- `ingest-pipelines/velox-otel-logs@final.json`, `velox-ocsf@final.json` — `index.final_pipeline`
- `correlation.json` — correlation keys per family
- `index.json` — source versions and sha256 of every file
