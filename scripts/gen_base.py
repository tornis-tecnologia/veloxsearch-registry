#!/usr/bin/env python3
"""Generate the per-family base artifacts from vocab/ (decision 20).

The core installs these once per deployment; packages only add their own
`@package` component template and ingest pipeline on top.

  base/component-templates/velox-otel-logs@base.json
      OTel log envelope in the Data Prepper "standard" shape, attribute
      dynamic templates, and the correlation aliases (decision 22).
  base/component-templates/velox-ocsf-<class_uid>@base.json
      Mappings for one OCSF class, resolved through its objects.
  base/ingest-pipelines/velox-otel-logs@final.json
  base/ingest-pipelines/velox-ocsf@final.json
      Run last on every document (`index.final_pipeline`): guarantee the
      envelope whatever the package and the operator's @custom hook did.
  base/correlation.json
      The correlation keys and where each family keeps them.
  base/index.json
      Versions of the sources and sha256 of every generated file.

Usage: scripts/gen_base.py [--check]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import vocab as V  # noqa: E402

ROOT = V.ROOT
BASE = ROOT / "base"
SEMCONV = V.VOCAB / f"semconv-{V.SEMCONV_VERSION}.json"
OCSF = V.VOCAB / f"ocsf-{V.OCSF_VERSION}.json"
DATAPREPPER = V.VOCAB / f"dataprepper-{V.DATAPREPPER_VERSION}-logs-otel-v1-standard.json"

KEYWORD = {"type": "keyword", "ignore_above": 1024}

# Root keys of an OTel log document (OTel log data model, Data Prepper names).
OTEL_ENVELOPE = ["@timestamp", "time", "observedTime", "severity", "body", "attributes", "resource",
                 "instrumentationScope", "traceId", "spanId", "flags", "eventName",
                 "droppedAttributesCount", "schemaUrl"]

# Correlation keys (decision 22): same name in logs-*.*-* and ocsf-*-default indices.
# otel: concrete path in the OTel document; ocsf: candidate paths, first that
# the stream's primary class has wins. A key concrete in any class of the
# stream is used natively (no alias).
CORRELATION = {
    "host.name": {"otel": "resource.attributes.host.name", "semconv": "host.name", "ocsf": ["device.hostname"]},
    "user.name": {"otel": "attributes.user.name", "semconv": "user.name", "ocsf": ["user.name", "actor.user.name"]},
    "client.address": {"otel": "attributes.client.address", "semconv": "client.address", "ocsf": ["src_endpoint.ip"]},
    "process.pid": {"otel": "attributes.process.pid", "semconv": "process.pid", "ocsf": ["process.pid", "actor.process.pid"]},
    "trace_id": {"otel": "traceId", "semconv": None, "ocsf": []},
}

# OTel SeverityNumber from common severity words (OTel log data model,
# "Mapping of SeverityNumber" and appendix B for syslog levels).
SEVERITY = {
    "trace": 1, "debug": 5, "info": 9, "information": 9, "informational": 9, "notice": 10,
    "warn": 13, "warning": 13, "error": 17, "err": 17, "crit": 18, "critical": 18,
    "alert": 19, "fatal": 21, "emerg": 21, "emergency": 21, "panic": 21,
}

OCSF_MAX_DEPTH = 2          # typed object levels below the event root; deeper = flat_object
OCSF_TEXT = {"raw_data": {"type": "text"},
             "message": {"type": "text", "fields": {"keyword": KEYWORD}}}


def load(p: pathlib.Path):
    return json.loads(p.read_text())


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

def semconv_mapping(t: str) -> dict:
    """OpenSearch mapping for a semconv attribute type."""
    base = t[:-2] if t.endswith("[]") else t
    return {"string": dict(KEYWORD), "int": {"type": "long"}, "double": {"type": "double"},
            "boolean": {"type": "boolean"}}.get(base, {"type": "flat_object"})


def semconv_family(t: str) -> set[str]:
    """OpenSearch types a package may use for a semconv attribute (R29)."""
    base = t[:-2] if t.endswith("[]") else t
    return {"string": {"keyword", "text", "match_only_text", "wildcard"},
            "int": {"long", "integer", "short", "byte"},
            "double": {"double", "float", "half_float", "scaled_float"},
            "boolean": {"boolean"}}.get(base, {"flat_object", "object"})


def ocsf_base_type(types: dict, t: str) -> str:
    seen = set()
    while t in types and types[t].get("type") and types[t]["type"] != t and t not in seen:
        seen.add(t)
        t = types[t]["type"]
    return t


def ocsf_leaf(types: dict, name: str, t: str) -> dict:
    if name in OCSF_TEXT:
        return copy.deepcopy(OCSF_TEXT[name])
    if t in ("timestamp_t",):
        return {"type": "date", "format": "epoch_millis"}
    if t in ("datetime_t",):
        return {"type": "date"}
    if t in ("ip_t",):
        return {"type": "ip"}
    if t in ("port_t",):
        return {"type": "integer"}
    if t == "json_t":
        return {"type": "flat_object"}
    b = ocsf_base_type(types, t)
    return {"integer_t": {"type": "integer"}, "long_t": {"type": "long"}, "float_t": {"type": "float"},
            "boolean_t": {"type": "boolean"}, "json_t": {"type": "flat_object"}}.get(b, dict(KEYWORD))


def ocsf_props(voc: dict, attrs: dict, depth: int, stack: tuple[str, ...]) -> dict:
    out = {}
    for name, a in attrs.items():
        if a.get("deprecated"):
            continue
        if a["type"] == "object_t":
            obj = a.get("object_type")
            if obj in ("object",) or obj not in voc["objects"]:
                out[name] = {"type": "flat_object"}
            elif depth >= OCSF_MAX_DEPTH or obj in stack:
                # beyond the depth limit or a cycle: still searchable (as
                # keywords, by dotted path) without exploding the mapping
                out[name] = {"type": "flat_object"}
            else:
                out[name] = {"properties": ocsf_props(voc, voc["objects"][obj]["attributes"], depth + 1, stack + (obj,))}
        else:
            out[name] = ocsf_leaf(voc["types"], name, a["type"])
    return dict(sorted(out.items()))


def count_fields(props: dict) -> int:
    n = 0
    for v in props.values():
        n += 1
        if "properties" in v:
            n += count_fields(v["properties"])
    return n


# ---------------------------------------------------------------------------
# Artifacts
# ---------------------------------------------------------------------------

def otel_base(sc: dict, dp: dict) -> dict:
    m = copy.deepcopy(dp["template"]["mappings"])
    props = m["properties"]
    # Corrections to Data Prepper 2.17.1's standard template:
    props["observedTime"] = {"type": "date_nanos"}             # shipped as {"path": "date_nanos"}
    props["severity"]["properties"]["text"]["ignore_above"] = 32  # shipped as the string "32"
    # OTel log data model fields the template lacks
    props["eventName"] = {"type": "keyword", "ignore_above": 256}
    props["schemaUrl"] = {"type": "keyword", "ignore_above": 256}
    # Unknown root keys stay in _source but are not indexed; the final
    # pipeline moves them under `attributes` (OTel: record fields are attributes).
    m["dynamic"] = False
    props.setdefault("attributes", {"type": "object"})["dynamic"] = True
    props["resource"].setdefault("properties", {}).setdefault("attributes", {"type": "object"})["dynamic"] = True
    props["instrumentationScope"].setdefault("properties", {}).setdefault("attributes", {"type": "object"})["dynamic"] = True
    # Correlation: concrete target with the semconv type, then a root alias.
    for alias, c in CORRELATION.items():
        target = c["otel"]
        if c["semconv"]:
            leaf = semconv_mapping(sc["attributes"][c["semconv"]]["type"])
            node = props
            parts = target.split(".")
            for p in parts[:-1]:
                node = node.setdefault(p, {}).setdefault("properties", {})
            node[parts[-1]] = leaf
        if alias != target:
            node = props
            parts = alias.split(".")
            for p in parts[:-1]:
                node = node.setdefault(p, {}).setdefault("properties", {})
            node[parts[-1]] = {"type": "alias", "path": target}
    m["properties"] = dict(sorted(props.items()))
    return {"_meta": {"generated_by": "scripts/gen_base.py", "semconv": sc["version"],
                      "dataprepper_template": dp["version"]},
            "template": {"mappings": m}}


def ocsf_base(voc: dict, uid: str) -> dict:
    c = voc["classes"][uid]
    props = ocsf_props(voc, c["attributes"], 0, ())
    return {"_meta": {"generated_by": "scripts/gen_base.py", "ocsf": voc["version"], "class_uid": int(uid),
                      "class_name": c["name"]},
            "template": {"settings": {"index.mapping.total_fields.limit": max(2000, count_fields(props) + 500)},
                         "mappings": {"dynamic": False, "date_detection": False, "properties": props}}}


def painless_str(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def painless_map(d: dict) -> str:
    def lit(x):
        return str(x) if isinstance(x, int) else painless_str(str(x))
    return "[" + ", ".join(f"{lit(k)}: {lit(v)}" for k, v in d.items()) + "]" if d else "[:]"


def otel_final() -> dict:
    allowed = "[" + ", ".join(painless_str(k) for k in OTEL_ENVELOPE) + "]"
    # Root keys outside the envelope: dotted envelope paths stamped by the
    # agent (resource.attributes.host.name, ...) go to their place; any other
    # record field becomes a log attribute (OTel: record fields are attributes).
    move = f"""
Set allowed = new HashSet({allowed});
List stray = new ArrayList();
for (String k : ctx.keySet()) {{ if (!k.startsWith('_') && !allowed.contains(k)) {{ stray.add(k); }} }}
for (String k : stray) {{
  Map dest; String key;
  if (k.startsWith('resource.attributes.')) {{
    if (ctx.resource == null) {{ ctx.resource = new HashMap(); }}
    if (ctx.resource.attributes == null) {{ ctx.resource.attributes = new HashMap(); }}
    dest = ctx.resource.attributes; key = k.substring(20);
  }} else if (k.startsWith('instrumentationScope.')) {{
    if (ctx.instrumentationScope == null) {{ ctx.instrumentationScope = new HashMap(); }}
    dest = ctx.instrumentationScope; key = k.substring(21);
  }} else {{
    if (ctx.attributes == null) {{ ctx.attributes = new HashMap(); }}
    dest = ctx.attributes; key = k;
  }}
  if (!dest.containsKey(key)) {{ dest.put(key, ctx.remove(k)); }}
}}""".strip()
    sev = f"""
if (ctx.severity == null) {{ return; }}
if (ctx.severity.number == null && ctx.severity.text != null) {{
  Map m = {painless_map(SEVERITY)};
  def n = m.get(ctx.severity.text.toString().toLowerCase());
  if (n != null) {{ ctx.severity.number = n; }}
}}""".strip()
    return {
        "description": "Velox OTel log envelope (generated; runs last via index.final_pipeline).",
        "_meta": {"generated_by": "scripts/gen_base.py"},
        "processors": [
            {"script": {"tag": "timestamps", "lang": "painless", "source": (
                "if (ctx.time == null && ctx['@timestamp'] != null) { ctx.time = ctx['@timestamp']; }\n"
                "if (ctx['@timestamp'] == null && ctx.time != null) { ctx['@timestamp'] = ctx.time; }")}},
            {"set": {"tag": "timestamp_default", "if": "ctx['@timestamp'] == null", "field": "@timestamp",
                     "value": "{{_ingest.timestamp}}"}},
            {"set": {"tag": "time_default", "if": "ctx.time == null", "field": "time", "value": "{{_ingest.timestamp}}"}},
            {"set": {"tag": "observed_time", "field": "observedTime", "value": "{{_ingest.timestamp}}", "override": False}},
            {"script": {"tag": "severity_number", "lang": "painless", "source": sev}},
            {"script": {"tag": "stray_root_to_attributes", "lang": "painless", "source": move}},
        ],
    }


def ocsf_final(voc: dict) -> dict:
    live = {u: c for u, c in voc["classes"].items() if not c.get("deprecated")}
    allowed = sorted({k for c in live.values() for k in c["attributes"]})
    classes = {int(u): c["caption"] for u, c in sorted(live.items(), key=lambda kv: int(kv[0]))}
    categories = {1: "System Activity", 2: "Findings", 3: "Identity & Access Management", 4: "Network Activity",
                  5: "Discovery", 6: "Application Activity", 7: "Remediation", 8: "Unmanned Systems"}
    severities = {0: "Unknown", 1: "Informational", 2: "Low", 3: "Medium", 4: "High", 5: "Critical", 6: "Fatal", 99: "Other"}
    src = f"""
ctx.metadata = ctx.metadata == null ? new HashMap() : ctx.metadata;
ctx.metadata.version = '{voc['version']}';
if (ctx.time == null && ctx['@timestamp'] != null) {{
  ctx.time = ZonedDateTime.parse(ctx['@timestamp'].toString()).toInstant().toEpochMilli();
}}
ctx.remove('@timestamp');
if (ctx.activity_id == null) {{ ctx.activity_id = 0; }}
if (ctx.severity_id == null) {{ ctx.severity_id = 0; }}
if (ctx.class_uid != null) {{
  long cu = ((Number) ctx.class_uid).longValue();
  ctx.category_uid = (int) ((cu % 100000) / 1000);
  ctx.type_uid = cu * 100 + ((Number) ctx.activity_id).longValue();
  Map cn = {painless_map(classes)};
  if (ctx.class_name == null && cn.containsKey((int) cu)) {{ ctx.class_name = cn.get((int) cu); }}
  Map gn = {painless_map(categories)};
  if (ctx.category_name == null && gn.containsKey(ctx.category_uid)) {{ ctx.category_name = gn.get(ctx.category_uid); }}
}}
Map sn = {painless_map(severities)};
if (ctx.severity == null && sn.containsKey(((Number) ctx.severity_id).intValue())) {{ ctx.severity = sn.get(((Number) ctx.severity_id).intValue()); }}
for (String k : new ArrayList(ctx.keySet())) {{
  if (k.startsWith('_') || k.indexOf('.') < 0) {{ continue; }}
  String[] parts = k.splitOnToken('.');
  Map cur = ctx; boolean ok = true;
  for (int i = 0; i < parts.length - 1; i++) {{
    def next = cur.get(parts[i]);
    if (next == null) {{ next = new HashMap(); cur.put(parts[i], next); }}
    if (!(next instanceof Map)) {{ ok = false; break; }}
    cur = (Map) next;
  }}
  if (ok && !cur.containsKey(parts[parts.length - 1])) {{ cur.put(parts[parts.length - 1], ctx.remove(k)); }}
}}
Set allowed = new HashSet([{", ".join(painless_str(k) for k in allowed)}]);
List stray = new ArrayList();
for (String k : ctx.keySet()) {{ if (!k.startsWith('_') && !allowed.contains(k)) {{ stray.add(k); }} }}
if (!stray.isEmpty()) {{
  if (ctx.unmapped == null) {{ ctx.unmapped = new HashMap(); }}
  for (String k : stray) {{ ctx.unmapped.put(k, ctx.remove(k)); }}
}}""".strip()
    if len(src) > 60000:
        sys.exit(f"velox-ocsf@final script is {len(src)} bytes; over OpenSearch's script size limit")
    return {
        "description": f"Velox OCSF {voc['version']} envelope (generated; runs last via index.final_pipeline).",
        "_meta": {"generated_by": "scripts/gen_base.py", "ocsf": voc["version"]},
        "processors": [
            # the ingest timestamp is not visible inside a script
            {"set": {"tag": "time_default", "if": "ctx.time == null && ctx['@timestamp'] == null",
                     "field": "@timestamp", "value": "{{_ingest.timestamp}}"}},
            {"script": {"tag": "ocsf_envelope", "lang": "painless", "source": src}},
        ],
    }


def build() -> dict[str, str]:
    sc, oc, dp = load(SEMCONV), load(OCSF), load(DATAPREPPER)
    files: dict[str, object] = {}
    files["component-templates/velox-otel-logs@base.json"] = otel_base(sc, dp)
    for uid, c in sorted(oc["classes"].items(), key=lambda kv: int(kv[0])):
        if not c.get("deprecated"):
            files[f"component-templates/velox-ocsf-{uid}@base.json"] = ocsf_base(oc, uid)
    files["ingest-pipelines/velox-otel-logs@final.json"] = otel_final()
    files["ingest-pipelines/velox-ocsf@final.json"] = ocsf_final(oc)
    files["correlation.json"] = CORRELATION
    text = {p: json.dumps(d, indent=1, ensure_ascii=False) + "\n" for p, d in files.items()}
    index = {"semconv": sc["version"], "ocsf": oc["version"], "dataprepper_template": dp["version"],
             "files": [{"path": p, "sha256": hashlib.sha256(t.encode()).hexdigest()} for p, t in sorted(text.items())]}
    text["index.json"] = json.dumps(index, indent=1) + "\n"
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    out = build()
    if args.check:
        on_disk = {p.relative_to(BASE).as_posix() for p in BASE.rglob("*.json")} if BASE.exists() else set()
        bad = sorted(p for p, t in out.items() if not (BASE / p).exists() or (BASE / p).read_text() != t)
        bad += sorted(on_disk - set(out))
        for p in bad:
            print(f"base/{p}: out of date; run scripts/gen_base.py", file=sys.stderr)
        sys.exit(1 if bad else 0)
    for p, t in out.items():
        (BASE / p).parent.mkdir(parents=True, exist_ok=True)
        (BASE / p).write_text(t)
    print(f"wrote {len(out)} files under base/")


if __name__ == "__main__":
    main()
