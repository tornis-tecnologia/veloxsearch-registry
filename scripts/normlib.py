"""Normalization contract (decisions 18–22, spec §16): names per family and the
checks of rules R25–R29 against the generated vocabulary (vocab/, base/).

Shared by validate_v2.py, render.py and pipeline_test.py. No network.
"""
from __future__ import annotations

import functools
import ipaddress
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
VOCAB = ROOT / "vocab"
BASE = ROOT / "base"
PENDING = ROOT / "tests" / "normalization-pending.txt"

SEMCONV_VERSION = "1.45.0"
OCSF_VERSION = "1.10.0"
NAMESPACE = "default"

# Fluent Bit collects logs and metrics only (decision 27): no traces family.
FAMILIES = {"otel": "logs", "ocsf": "ocsf"}
FAMILY_EVENT_TYPE = {"otel": "logs", "ocsf": "logs"}
DATASET_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
RESERVED_DATASET_PREFIXES = ("otel.",)          # logs-otel-v1-* belongs to Data Prepper

OTEL_ENVELOPE = {"@timestamp", "time", "observedTime", "severity", "body", "attributes", "resource",
                 "instrumentationScope", "traceId", "spanId", "flags", "eventName",
                 "droppedAttributesCount", "schemaUrl"}
OTEL_REQUIRED = ["@timestamp", "time", "observedTime", "body", "instrumentationScope.name",
                 "instrumentationScope.version", "resource.attributes.host.name"]
# Root keys a package's @package template may map for an OTel stream.
OTEL_TEMPLATE_ROOTS = {"attributes", "resource", "body"}

# ECS names with no OTel equivalent under the same name, for a clearer R28
# message (everything outside the vocabulary already fails R26).
ECS_HINTS = {
    "message": "body", "event.original": "body", "log.level": "severity.text",
    "client.ip": "attributes.client.address", "source.ip": "attributes.source.address",
    "destination.ip": "attributes.destination.address", "url.original": "attributes.url.full / url.path",
    "http.response.body.bytes": "attributes.http.response.body.size",
    "http.request.body.bytes": "attributes.http.request.body.size",
    "http.version": "attributes.network.protocol.version", "event.category": "(OCSF class, or drop)",
    "event.outcome": "(OCSF status_id, or drop)", "event.action": "(OCSF activity_id, or drop)",
    "event.duration": "(semconv duration attribute of the domain)", "host.hostname": "resource.attributes.host.name",
}


# ---------------------------------------------------------------------------
# Names (decision 19)
# ---------------------------------------------------------------------------

def family(stream_doc: dict) -> str | None:
    return (stream_doc.get("schema") or {}).get("family")


def ocsf_classes(stream_doc: dict) -> list[int]:
    return [int(c) for c in (stream_doc.get("schema") or {}).get("ocsf_classes") or []]


def dataset(package_id: str, stream_id: str) -> str:
    return f"{package_id.replace('-', '_')}.{stream_id.replace('-', '_')}"


def scope_name(package_id: str) -> str:
    return f"velox.{package_id}"


def names(package_id: str, version: str, stream_id: str, stream_doc: dict) -> dict:
    fam = family(stream_doc)
    typ = FAMILIES[fam]
    ds = dataset(package_id, stream_id)
    base = f"{typ}-{ds}"
    # OCSF: the primary class (first declared) is composed last, so its
    # mapping wins where classes disagree on a field
    bases = (["velox-otel-logs@base"] if fam == "otel"
             else [f"velox-ocsf-{c}@base" for c in reversed(ocsf_classes(stream_doc))] if fam == "ocsf"
             else [])
    final = {"otel": "velox-otel-logs@final", "ocsf": "velox-ocsf@final"}.get(fam)
    return {
        "family": fam, "type": typ, "dataset": ds,
        "data_stream": f"{base}-{NAMESPACE}",
        "index_template": base, "index_patterns": [f"{base}-*"],
        "package_template": f"{base}@package", "custom_template": f"{base}@custom",
        "base_templates": bases,
        "pipeline": f"{base}-{version}", "custom_pipeline": f"{base}@custom", "final_pipeline": final,
        "ism_policy": base, "index_pattern": base,
        "timestamp_field": "time" if fam == "ocsf" else "@timestamp",
    }


def pending() -> set[str]:
    if not PENDING.is_file():
        return set()
    return {ln.split("#", 1)[0].strip() for ln in PENDING.read_text().splitlines() if ln.split("#", 1)[0].strip()}


# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

@functools.cache
def semconv() -> dict:
    return json.loads((VOCAB / f"semconv-{SEMCONV_VERSION}.json").read_text())["attributes"]


@functools.cache
def ocsf() -> dict:
    return json.loads((VOCAB / f"ocsf-{OCSF_VERSION}.json").read_text())


@functools.cache
def _semconv_prefixes() -> list[str]:
    """Attributes whose value is a map or a template: anything below is theirs."""
    return sorted(k for k, v in semconv().items()
                  if "deprecated" not in v and (v.get("template") or v["type"] == "any"))


def semconv_lookup(key: str, pkgns: str) -> tuple[str, str | None]:
    """('ok'|'custom'|'deprecated'|'unknown', detail)."""
    sc = semconv()
    if key == pkgns or key.startswith(pkgns + "."):
        return "custom", None
    a = sc.get(key)
    if a is not None:
        if "deprecated" in a:
            return "deprecated", a["deprecated"].get("renamed_to")
        return "ok", a["type"]
    for p in _semconv_prefixes():
        if key.startswith(p + "."):
            # a template's keys take its type (http.request.header.<key>: string[])
            return "ok", sc[p]["type"] if sc[p].get("template") else None
    return "unknown", None


def ocsf_resolve(classes: list[int], path: str):
    """The OCSF attribute at `path` in one of `classes`; ('free', None) below a
    free-form object (unmapped, json_t, object_t of `object`); None if absent."""
    voc = ocsf()
    parts = path.split(".")
    if parts[0] == "unmapped":
        return ("free", None)
    for c in classes:
        attrs = voc["classes"][str(c)]["attributes"]
        for i, seg in enumerate(parts):
            a = attrs.get(seg)
            if a is None or a.get("deprecated"):
                break
            if i == len(parts) - 1:
                return ("attr", a)
            if a["type"] == "json_t" or (a["type"] == "object_t" and a.get("object_type") == "object"):
                return ("free", None)
            if a["type"] != "object_t" or a.get("object_type") not in voc["objects"]:
                break
            attrs = voc["objects"][a["object_type"]]["attributes"]
    return None


def ocsf_base_type(t: str) -> str:
    types = ocsf()["types"]
    seen = set()
    while t in types and types[t].get("type") and types[t]["type"] != t and t not in seen:
        seen.add(t)
        t = types[t]["type"]
    return t


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def leaves(obj, prefix=""):
    """(dotted path, value) of every leaf; lists of objects are walked."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
        for x in obj:
            yield from leaves(x, prefix)
    else:
        yield prefix, obj


def get_path(doc: dict, dotted: str):
    """Value at `dotted`, accepting both nested objects and dotted keys."""
    if dotted in doc:
        return doc[dotted]
    parts = dotted.split(".")
    for i in range(len(parts), 0, -1):
        head = ".".join(parts[:i])
        if head in doc:
            rest = ".".join(parts[i:])
            if not rest:
                return doc[head]
            if isinstance(doc[head], dict):
                return get_path(doc[head], rest)
    return None


def mapping_leaves(props: dict, prefix=""):
    """(dotted path, mapping) of every leaf field in a mappings `properties`."""
    for k, v in (props or {}).items():
        p = f"{prefix}.{k}" if prefix else k
        if "properties" in v and v.get("type", "object") in ("object", "nested"):
            yield from mapping_leaves(v["properties"], p)
        else:
            yield p, v


AGGREGATABLE = {"keyword", "long", "integer", "short", "byte", "double", "float", "half_float", "scaled_float",
                "date", "date_nanos", "ip", "boolean", "unsigned_long"}


def composed_fields(package_id: str, version: str, stream_id: str, stream_doc: dict, package_props: dict) -> dict[str, str]:
    """Field path -> OpenSearch type of a normalized stream's index: the base
    templates from base/, then the package template; aliases resolve to their
    target's type. What dashboards may use."""
    nm = names(package_id, version, stream_id, stream_doc)
    out, aliases = {}, {}
    sources = [json.loads((BASE / "component-templates" / f"{b}.json").read_text())["template"]["mappings"].get("properties") or {}
               for b in nm["base_templates"]]
    for props in sources + [package_props or {}]:
        for path, m in mapping_leaves(props):
            if m.get("type") == "alias":
                aliases[path] = m.get("path")
            else:
                out[path] = m.get("type", "object")
    if nm["family"] == "ocsf":
        aliases.update(correlation_aliases(ocsf_classes(stream_doc)))
    for a, target in aliases.items():
        if target in out:
            out[a] = out[target]
    return out

# ---------------------------------------------------------------------------
# Rule checks — each returns a list of "Rnn message" strings
# ---------------------------------------------------------------------------

def _semconv_value_ok(t: str | None, v) -> bool:
    if t is None or v is None:
        return True
    if t.endswith("[]"):
        return isinstance(v, list) and all(_semconv_value_ok(t[:-2], x) for x in v)
    return {"string": isinstance(v, str), "int": isinstance(v, int) and not isinstance(v, bool),
            "double": isinstance(v, (int, float)) and not isinstance(v, bool),
            "boolean": isinstance(v, bool)}.get(t, True)


def _check_attr_key(key: str, where: str, pkgns: str, value=None, typed=True) -> list[str]:
    status, detail = semconv_lookup(key, pkgns)
    if status == "deprecated":
        return [f"R28 {where}{key}: deprecated in semconv {SEMCONV_VERSION}" + (f"; use {detail}" if detail else "")]
    if status == "unknown":
        hint = ECS_HINTS.get(key)
        if hint:
            return [f"R28 {where}{key}: ECS name; use {hint}"]
        return [f"R26 {where}{key}: not a semconv {SEMCONV_VERSION} attribute; use one, or {pkgns}.<name>"]
    if typed and status == "ok" and not _semconv_value_ok(detail, value):
        return [f"R29 {where}{key}: value {value!r} is not a semconv {detail}"]
    return []


def _attr_keys(m: dict, prefix=""):
    """Attribute keys of an attributes map: dotted keys as written, nested
    objects joined with dots down to a leaf or a known attribute."""
    for k, v in m.items():
        key = f"{prefix}.{k}" if prefix else str(k)
        a = semconv().get(key)
        # descend into objects: an object below a scalar attribute is nesting
        # (code.function -> .name), below a template its keys (http.request.header -> .referer);
        # only a map-valued attribute (`any`) is a leaf
        if isinstance(v, dict) and (a is None or a.get("template") or a.get("type") != "any"):
            yield from _attr_keys(v, key)
        else:
            yield key, v


def check_otel_doc(doc: dict, package_id: str, version: str) -> list[str]:
    pkgns = package_id.replace("-", "_")
    errs = []
    for k in doc:
        if k not in OTEL_ENVELOPE:
            hint = ECS_HINTS.get(k)
            errs.append(f"R28 root key {k!r} is not in the OTel log envelope" + (f"; use {hint}" if hint else
                        f" (record fields belong under attributes)"))
    for path in OTEL_REQUIRED:
        if get_path(doc, path) in (None, ""):
            errs.append(f"R27 envelope field {path} missing")
    sc = get_path(doc, "instrumentationScope.name")
    if sc is not None and sc != scope_name(package_id):
        errs.append(f"R27 instrumentationScope.name is {sc!r}, expected {scope_name(package_id)!r}")
    sv = get_path(doc, "instrumentationScope.version")
    if sv is not None and sv != version:
        errs.append(f"R27 instrumentationScope.version is {sv!r}, expected {version!r}")
    sev = doc.get("severity")
    if isinstance(sev, dict) and sev.get("number") is not None:
        n = sev["number"]
        if not isinstance(n, int) or not 0 <= n <= 24:
            errs.append(f"R27 severity.number {n!r} outside 0..24")
    for where, m in (("attributes.", doc.get("attributes")),
                     ("resource.attributes.", (doc.get("resource") or {}).get("attributes"))):
        if isinstance(m, dict):
            for key, v in _attr_keys(m):
                errs += _check_attr_key(key, where, pkgns, v)
    return errs


def check_otel_mapping(props: dict, package_id: str) -> list[str]:
    pkgns = package_id.replace("-", "_")
    errs = []
    for k in props or {}:
        if k not in OTEL_TEMPLATE_ROOTS:
            errs.append(f"R28 @package template maps root field {k!r}; OTel streams map only "
                        f"{sorted(OTEL_TEMPLATE_ROOTS)}")
    for path, m in mapping_leaves({k: v for k, v in (props or {}).items() if k in ("attributes", "resource")}):
        if path.startswith("attributes."):
            key, where = path[len("attributes."):], "attributes."
        elif path.startswith("resource.attributes."):
            key, where = path[len("resource.attributes."):], "resource.attributes."
        else:
            errs.append(f"R26 @package template maps {path}; only attributes.* and resource.attributes.*")
            continue
        errs += _check_attr_key(key, where, pkgns, typed=False)
        status, t = semconv_lookup(key, pkgns)
        if status == "ok" and t and m.get("type"):
            import gen_base  # noqa: PLC0415 — only for the type families
            if m["type"] not in gen_base.semconv_family(t):
                errs.append(f"R29 {where}{key}: mapped as {m['type']}, semconv type is {t} "
                            f"(allowed: {sorted(gen_base.semconv_family(t))})")
    return errs


def _ocsf_value_ok(a: dict, v) -> bool:
    if v is None:
        return True
    if a.get("is_array") and isinstance(v, list):
        return all(_ocsf_value_ok({**a, "is_array": False}, x) for x in v)
    t = a["type"]
    b = ocsf_base_type(t)
    if t == "object_t":
        return isinstance(v, dict)
    if t == "ip_t":
        try:
            ipaddress.ip_address(str(v))
            return True
        except ValueError:
            return False
    if t in ("timestamp_t",) or b in ("integer_t", "long_t"):
        return isinstance(v, int) and not isinstance(v, bool)
    if b == "float_t":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if b == "boolean_t":
        return isinstance(v, bool)
    if b == "string_t":
        return isinstance(v, str)
    return True


def check_ocsf_doc(doc: dict, classes: list[int], package_id: str, version: str) -> list[str]:
    voc = ocsf()
    errs = []
    cu = doc.get("class_uid")
    if cu not in classes:
        errs.append(f"R27 class_uid {cu!r} is not one of the stream's ocsf_classes {classes}")
        return errs
    cls = voc["classes"][str(cu)]
    attrs = cls["attributes"]
    aid = doc.get("activity_id")
    if str(aid) not in (attrs.get("activity_id", {}).get("enum") or {}):
        errs.append(f"R27 activity_id {aid!r} not in {cls['name']} activities")
    if isinstance(aid, int) and doc.get("type_uid") != cu * 100 + aid:
        errs.append(f"R27 type_uid {doc.get('type_uid')!r} != class_uid*100+activity_id ({cu * 100 + aid})")
    if doc.get("category_uid") != (cu % 100000) // 1000:
        errs.append(f"R27 category_uid {doc.get('category_uid')!r} does not match class {cu}")
    for enum_field in ("severity_id", "status_id"):
        if enum_field in doc and str(doc[enum_field]) not in (attrs.get(enum_field, {}).get("enum") or {}):
            errs.append(f"R27 {enum_field} {doc[enum_field]!r} not in the OCSF enum")
    if get_path(doc, "metadata.version") != OCSF_VERSION:
        errs.append(f"R27 metadata.version must be {OCSF_VERSION!r}")
    if get_path(doc, "metadata.product.name") != scope_name(package_id):
        errs.append(f"R27 metadata.product.name must be {scope_name(package_id)!r}")
    if get_path(doc, "metadata.product.version") != version:
        errs.append(f"R27 metadata.product.version must be {version!r}")
    if not isinstance(doc.get("raw_data"), str) or not doc.get("raw_data"):
        errs.append("R27 raw_data missing (OCSF streams always keep the original event)")
    for name, a in attrs.items():
        # profile attributes are required only when the profile applies
        if (a.get("requirement") == "required" and not a.get("deprecated") and not a.get("profile")
                and doc.get(name) in (None, "", {})):
            errs.append(f"R27 {cls['name']} requires {name}")
    for path, v in leaves(doc):
        r = ocsf_resolve([cu], path)
        if r is None:
            errs.append(f"R26 {path}: not an attribute of OCSF {cls['name']} ({cu}); use one, or unmapped.<name>")
        elif r[0] == "attr" and not _ocsf_value_ok(r[1], v):
            errs.append(f"R29 {path}: value {v!r} is not an OCSF {r[1]['type']}")
    return errs


def check_ocsf_mapping(props: dict, classes: list[int]) -> list[str]:
    import gen_base  # noqa: PLC0415
    voc = ocsf()
    errs = []
    for path, m in mapping_leaves(props or {}):
        r = ocsf_resolve(classes, path)
        if r is None:
            errs.append(f"R26 @package template maps {path}, not an attribute of classes {classes}")
        elif r[0] == "attr" and m.get("type") and m.get("type") != "alias":
            want = gen_base.ocsf_leaf(voc["types"], path.rsplit(".", 1)[-1], r[1]["type"]).get("type")
            if r[1]["type"] == "object_t":
                want = "object"
            if m["type"] != want:
                errs.append(f"R29 {path}: mapped as {m['type']}, OCSF {r[1]['type']} maps to {want}")
    return errs


def check_stream_decl(package_id: str, stream_id: str, stream_doc: dict) -> list[str]:
    """R25: family, dataset and classes."""
    errs = []
    fam = family(stream_doc)
    if fam is None:
        return errs
    et = stream_doc.get("event_type")
    if FAMILY_EVENT_TYPE[fam] != et:
        errs.append(f"R25 family {fam} needs event_type {FAMILY_EVENT_TYPE[fam]}, stream has {et}")
    ds = dataset(package_id, stream_id)
    if not DATASET_RE.match(ds):
        errs.append(f"R25 dataset {ds!r} must match {DATASET_RE.pattern}")
    if ds.startswith(RESERVED_DATASET_PREFIXES):
        errs.append(f"R25 dataset {ds!r} is reserved (Data Prepper owns logs-otel-v1-*)")
    if fam == "ocsf":
        voc = ocsf()
        for c in ocsf_classes(stream_doc):
            cl = voc["classes"].get(str(c))
            if cl is None:
                errs.append(f"R25 OCSF class {c} does not exist in {OCSF_VERSION}")
            elif cl.get("deprecated"):
                errs.append(f"R25 OCSF class {c} ({cl['name']}) is deprecated in {OCSF_VERSION}")
    return errs


def otel_aliases() -> dict[str, str]:
    """alias -> target in an OTel index (decision 22)."""
    corr = json.loads((BASE / "correlation.json").read_text())
    return {a: c["otel"] for a, c in corr.items() if c.get("otel")}


def correlation_aliases(classes: list[int]) -> dict[str, str]:
    """alias -> target for an OCSF index (decision 22): a key concrete in any of
    the stream's classes is native; otherwise the primary class's candidate."""
    corr = json.loads((BASE / "correlation.json").read_text())
    out = {}
    for alias, c in corr.items():
        if any(ocsf_resolve([k], alias) for k in classes):
            continue
        for cand in c["ocsf"]:
            r = ocsf_resolve(classes[:1], cand)
            if r and r[0] == "attr":
                out[alias] = cand
                break
    return out
