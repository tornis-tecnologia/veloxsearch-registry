#!/usr/bin/env python3
"""Generate the normalization vocabulary (decision 20): the official names and
types the packages may use, read from the upstream sources, never by hand.

  vocab/semconv-<v>.json   OpenTelemetry semantic conventions: every registry
                           attribute with type, stability, enum members and
                           deprecation (renamed_to).
  vocab/dataprepper-<v>-logs-otel-v1-standard.json
                           Data Prepper's OTel logs template (envelope source).
  vocab/ocsf-<v>.json      OCSF: data types, classes (uid, category, attributes,
                           activity enum) and objects, as resolved by the OCSF
                           schema server for that version, every profile
                           applied; attributes a profile adds carry `profile`.

Usage:
  scripts/vocab.py                      # regenerate both
  scripts/vocab.py --check              # regenerate in memory, fail if vocab/ differs
  scripts/vocab.py --semconv-dir DIR    # use an extracted semantic-conventions tree

Network: GitHub (semconv tarball at the tag) and schema.ocsf.io (OCSF API).
"""
from __future__ import annotations

import argparse
import io
import json
import pathlib
import sys
import tarfile
import time
import urllib.request

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
VOCAB = ROOT / "vocab"
SEMCONV_VERSION = "1.45.0"
OCSF_VERSION = "1.10.0"
SEMCONV_URL = f"https://codeload.github.com/open-telemetry/semantic-conventions/tar.gz/refs/tags/v{SEMCONV_VERSION}"
OCSF_API = f"https://schema.ocsf.io/api/{OCSF_VERSION}"
# The OTel log envelope as OpenSearch stores it: Data Prepper's "standard"
# logs-otel-v1 template, pinned to a release tag (decision 18).
DATAPREPPER_VERSION = "2.17.1"
DATAPREPPER_URL = ("https://raw.githubusercontent.com/opensearch-project/data-prepper/"
                   f"{DATAPREPPER_VERSION}/data-prepper-plugins/opensearch/src/main/resources/"
                   "logs-otel-v1-index-standard-template.json")
UA = {"User-Agent": "veloxsearch-registry-vocab"}


def fetch(url: str) -> bytes:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            if attempt == 3:
                print(f"fetch failed: {url}", file=sys.stderr)
                raise
            time.sleep(2 * (attempt + 1))
    raise AssertionError


# ---------------------------------------------------------------------------
# OpenTelemetry semantic conventions
# ---------------------------------------------------------------------------

def _semconv_type(t):
    """(type, enum members, template?) from a semconv attribute `type`."""
    if isinstance(t, dict):  # enum: members with values
        values = [m["value"] for m in t.get("members", [])]
        base = "int" if values and all(isinstance(v, int) for v in values) else "string"
        return base, values, False
    t = str(t)
    if t.startswith("template[") and t.endswith("]"):
        return t[len("template["):-1], None, True
    return t, None, False


def semconv_files(src: pathlib.Path | None):
    if src:
        for p in sorted((src / "model").rglob("*.yaml")):
            yield p.relative_to(src).as_posix(), p.read_text()
        return
    data = fetch(SEMCONV_URL)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = sorted((m for m in tar.getmembers() if m.isfile()), key=lambda m: m.name)
        for m in members:
            rel = m.name.split("/", 1)[1] if "/" in m.name else m.name
            if rel.startswith("model/") and rel.endswith(".yaml"):
                yield rel, tar.extractfile(m).read().decode()


def build_semconv(src: pathlib.Path | None) -> dict:
    attrs: dict[str, dict] = {}
    for rel, text in semconv_files(src):
        doc = yaml.safe_load(text) or {}
        # definition/1: registry attribute groups; definition/2 (weaver): a
        # top-level `attributes:` list keyed by `key`. 1.45.0 mixes both.
        defs = [a for g in doc.get("groups") or []
                if g.get("type") == "attribute_group" and str(g.get("id", "")).startswith("registry.")
                for a in g.get("attributes") or [] if "id" in a]
        defs += [{**a, "id": a["key"]} for a in doc.get("attributes") or [] if "key" in a]
        for a in defs:
            typ, enum, template = _semconv_type(a.get("type"))
            entry = {"type": typ, "stability": a.get("stability", "development")}
            if enum is not None:
                entry["enum"] = enum
            if template:
                entry["template"] = True
            dep = a.get("deprecated")
            if dep:
                entry["deprecated"] = {k: v for k, v in (dep if isinstance(dep, dict) else {"reason": str(dep)}).items()
                                       if k in ("reason", "renamed_to")}
            if a["id"] in attrs and attrs[a["id"]] != entry:
                sys.exit(f"semconv: {a['id']} defined twice with different shapes ({rel})")
            attrs[a["id"]] = entry
    if len(attrs) < 500:
        sys.exit(f"semconv: only {len(attrs)} attributes found; wrong source?")
    return {"version": SEMCONV_VERSION, "source": SEMCONV_URL, "attributes": dict(sorted(attrs.items()))}


# ---------------------------------------------------------------------------
# OCSF
# ---------------------------------------------------------------------------

def ocsf_get(path: str):
    return json.loads(fetch(OCSF_API + path), strict=False)


def _ocsf_attr(a: dict) -> dict:
    out = {"type": a.get("type")}
    for k in ("object_type", "requirement", "profile"):
        if a.get(k):
            out[k] = a[k]
    if a.get("is_array"):
        out["is_array"] = True
    if a.get("enum"):
        out["enum"] = {str(k): v.get("caption", "") for k, v in sorted(a["enum"].items(), key=lambda kv: int(kv[0]) if str(kv[0]).lstrip("-").isdigit() else 0)}
    if a.get("@deprecated"):
        out["deprecated"] = True
    return out


def build_ocsf() -> dict:
    types = {name: {k: v for k, v in t.items() if k in ("type", "type_name", "max_len", "regex")}
             for name, t in sorted(ocsf_get("/data_types").items())}
    classes = {}
    for c in sorted(ocsf_get("/classes"), key=lambda c: c["uid"]):
        name = f"{c['extension']}/{c['name']}" if c.get("extension") else c["name"]
        full = ocsf_get(f"/classes/{name}")
        core = ocsf_get(f"/classes/{name}?profiles=")["attributes"]
        for k, v in full["attributes"].items():
            if k not in core and not v.get("profile"):
                v["profile"] = True      # added by a profile; required only when it applies
        classes[str(c["uid"])] = {
            "name": name, "caption": c.get("caption"),
            "category_uid": c.get("category_uid"),
            **({"deprecated": True} if c.get("@deprecated") else {}),
            "attributes": {k: _ocsf_attr(v) for k, v in sorted(full["attributes"].items())},
        }
    objects = {}
    for o in sorted(ocsf_get("/objects"), key=lambda o: o["name"]):
        name = f"{o['extension']}/{o['name']}" if o.get("extension") else o["name"]
        full = ocsf_get(f"/objects/{name}")
        core = ocsf_get(f"/objects/{name}?profiles=")["attributes"]
        for k, v in full["attributes"].items():
            if k not in core and not v.get("profile"):
                v["profile"] = True
        objects[name] = {
            **({"deprecated": True} if o.get("@deprecated") else {}),
            "attributes": {k: _ocsf_attr(v) for k, v in sorted(full["attributes"].items())},
        }
    if len(classes) < 50 or len(objects) < 100:
        sys.exit(f"ocsf: {len(classes)} classes / {len(objects)} objects; wrong source?")
    return {"version": OCSF_VERSION, "source": OCSF_API, "types": types, "classes": classes, "objects": objects}


def dump(doc: dict) -> str:
    return json.dumps(doc, indent=1, sort_keys=False, ensure_ascii=False) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--semconv-dir", type=pathlib.Path)
    ap.add_argument("--only", choices=["semconv", "ocsf", "dataprepper"])
    args = ap.parse_args()
    outputs = {}
    if args.only in (None, "semconv"):
        outputs[VOCAB / f"semconv-{SEMCONV_VERSION}.json"] = dump(build_semconv(args.semconv_dir))
    if args.only in (None, "dataprepper"):
        doc = {"version": DATAPREPPER_VERSION, "source": DATAPREPPER_URL, "template": json.loads(fetch(DATAPREPPER_URL))}
        outputs[VOCAB / f"dataprepper-{DATAPREPPER_VERSION}-logs-otel-v1-standard.json"] = dump(doc)
    if args.only in (None, "ocsf"):
        outputs[VOCAB / f"ocsf-{OCSF_VERSION}.json"] = dump(build_ocsf())
    bad = 0
    for path, text in outputs.items():
        if args.check:
            if not path.exists() or path.read_text() != text:
                print(f"{path.relative_to(ROOT)}: out of date; run scripts/vocab.py", file=sys.stderr)
                bad = 1
            else:
                print(f"{path.relative_to(ROOT)}: current")
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
            print(f"wrote {path.relative_to(ROOT)} ({len(text) // 1024} KiB)")
    sys.exit(bad)


if __name__ == "__main__":
    main()
