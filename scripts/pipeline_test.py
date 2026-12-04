#!/usr/bin/env python3
"""R24: every stream's ingest pipeline reproduces its expected documents.

For each packages/<id>/<version>/streams/<stream>/test/<case>.log the
pipeline (as the core would install it: the package's processors; the
@custom hook is dropped) is run through OpenSearch `_ingest/pipeline/_simulate`
with one document per line `{"log": <line>, "@timestamp": "<fixed>"}`, and
the result is compared with <case>.expected.json (a list of documents, one
per line of the .log; keys absent from the expected document are ignored, so
an expectation can be partial; `null` means the field must be absent).
A <case>.in.json (a JSON list of documents) is the input for streams whose
records do not start as a `log` line (journald, kmsg); its expectation is
<case>.expected.json as well. For a normalized stream the agent parses the
line (decision 26), so a <case>.log is fed as <case>.fb.json: what Fluent Bit
sent for it (scripts/fb_capture.py).

A stream whose backend has no `ingest_pipeline` or no test/ directory is
reported as "no test" (a warning, not a failure) so coverage is visible.

Normalized streams (spec §16) run as the deployment runs them: the agent's
stamps are added to each input document, then the package pipeline (with the
identity processors the compiler prepends) and the family's @final pipeline
from base/. Their expectations are complete documents (exact match), and the
actual output must also pass the envelope and vocabulary rules (R26–R29).

Usage: OPENSEARCH_URL=https://admin:pw@localhost:9200 scripts/pipeline_test.py [package dirs...]
       --update   rewrite the .expected.json files from the simulate output
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import ssl
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import v2lib as L  # noqa: E402
import normlib as N  # noqa: E402
import render as R  # noqa: E402

FIXED_TS = "2026-01-01T00:00:00.000Z"
TEST_HOST = "test-host"
AGENT_STAMPS = {
    "otel": {"resource.attributes.host.name": TEST_HOST, "resource.attributes.os.type": "linux"},
    "ocsf": {"device.hostname": TEST_HOST},
}


def put(url: str, path: str, body: dict):
    req = urllib.request.Request(url.rstrip("/") + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="PUT")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60):
            pass
    except urllib.error.HTTPError as e:
        raise SystemExit(f"PUT {path} returned HTTP {e.code}: {e.read().decode(errors='replace')[:800]}")


def install_normalized(url: str, pkg: L.Package, st: L.Stream) -> dict:
    """Install the stream's pipelines as the core would; return the inline
    pipeline that chains them (package, then final)."""
    nm = N.names(pkg.id, pkg.version, st.id, st.doc)
    objs = R.compile_backend_normalized(pkg, st, None)
    for key, body in objs.items():
        path, _, note = key.partition(" ")
        if not path.startswith("_ingest/pipeline/"):
            continue
        if note == "(base)":
            body = json.loads((N.BASE / body["$base"]).read_text())
            body.pop("_meta", None)
        put(url, "/" + path, body)
    return {"processors": [{"pipeline": {"name": nm["pipeline"]}}, {"pipeline": {"name": nm["final_pipeline"]}}]}


def simulate(url: str, pipeline: dict, docs: list[dict]) -> list[dict]:
    body = json.dumps({"pipeline": pipeline, "docs": [{"_index": "t", "_id": str(i), "_source": d} for i, d in enumerate(docs)]}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/_ingest/pipeline/_simulate", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:800]
        raise SystemExit(f"_simulate returned HTTP {e.code}: {detail}")
    out = []
    for d in res["docs"]:
        if "error" in d:
            out.append({"__error__": d["error"]})
        else:
            out.append(d["doc"]["_source"])
    return out


def subset(expected, actual, path="") -> list[str]:
    diffs = []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path or '$'}: expected object, got {type(actual).__name__}"]
        for k, v in expected.items():
            p = f"{path}.{k}" if path else k
            if v is None:
                if k in actual:
                    diffs.append(f"{p}: expected absent, got {actual[k]!r}")
            elif k not in actual:
                diffs.append(f"{p}: missing")
            else:
                diffs += subset(v, actual[k], p)
    elif expected != actual:
        diffs.append(f"{path}: expected {expected!r}, got {actual!r}")
    return diffs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--update", action="store_true")
    args = ap.parse_args()
    url = os.environ.get("OPENSEARCH_URL")
    if not url:
        sys.exit("set OPENSEARCH_URL (e.g. https://admin:pw@localhost:9200)")
    # credentials in the URL -> basic auth header via an opener
    if "@" in url.split("//", 1)[1]:
        cred, host = url.split("//", 1)[1].rsplit("@", 1)
        scheme = url.split("//", 1)[0]
        url = f"{scheme}//{host}"
        import base64
        auth = base64.b64encode(cred.encode()).decode()
        opener = urllib.request.build_opener()
        opener.addheaders = [("Authorization", f"Basic {auth}")]
        urllib.request.install_opener(opener)

    dirs = [pathlib.Path(p).resolve() for p in args.paths] or list(L.iter_package_dirs(L.PACKAGES))
    failures, untested, passed = [], [], 0
    for vdir in dirs:
        pkg = L.load_package(vdir)
        for st in pkg.streams:
            be = (st.doc.get("backend") or {})
            label = f"{pkg.id}/{pkg.version}/{st.id}"
            if not be.get("ingest_pipeline"):
                continue
            tdir = st.dir / "test"
            cases = (sorted(tdir.glob("*.log")) + sorted(tdir.glob("*.in.json"))) if tdir.is_dir() else []
            if not cases:
                untested.append(label)
                continue
            fam = N.family(st.doc)
            normalized = fam in ("otel", "ocsf")
            pipeline = install_normalized(url, pkg, st) if normalized else L.load_json(st.dir / be["ingest_pipeline"])
            for case in cases:
                if case.name.endswith(".in.json"):
                    # already-structured input (a journal entry, a kmsg record)
                    docs = L.load_json(case)
                    exp_file = case.with_name(case.name[:-len(".in.json")] + ".expected.json")
                elif normalized:
                    # what the agent sends for these lines (scripts/fb_capture.py, decision 26)
                    fb = case.with_name(case.name[:-len(".log")] + ".fb.json")
                    if not fb.is_file():
                        failures.append(f"{label}/{case.name}: no {fb.name} (run scripts/fb_capture.py)")
                        continue
                    docs = L.load_json(fb)
                    exp_file = case.with_suffix(".expected.json")
                else:
                    lines = [ln for ln in case.read_text().splitlines() if ln.strip()]
                    docs = [{"log": ln, "@timestamp": FIXED_TS} for ln in lines]
                    exp_file = case.with_suffix(".expected.json")
                if normalized:
                    docs = [{"@timestamp": FIXED_TS, **AGENT_STAMPS[fam], **d} for d in docs]
                    if fam == "otel":
                        docs = [{**d, "observedTime": FIXED_TS} for d in docs]
                got = simulate(url, pipeline, docs)
                if args.update:
                    exp_file.write_text(json.dumps(got, indent=2, ensure_ascii=False) + "\n")
                    print(f"updated {exp_file.relative_to(L.ROOT)}")
                    continue
                if not exp_file.is_file():
                    failures.append(f"{label}/{case.name}: no expected file (run with --update to create)")
                    continue
                expected = L.load_json(exp_file)
                if len(expected) != len(got):
                    failures.append(f"{label}/{case.name}: {len(expected)} expected docs vs {len(got)} lines")
                    continue
                for i, (e, g) in enumerate(zip(expected, got)):
                    if "__error__" in g and "__error__" not in e:
                        failures.append(f"{label}/{case.name}#{i}: pipeline error: {g['__error__'].get('reason')}")
                        continue
                    if normalized:
                        if e != g:
                            failures.append(f"{label}/{case.name}#{i}: output differs from the expected document: "
                                            + "; ".join(subset(e, g) + [f"{k}: unexpected" for k in g if k not in e])[:600])
                        rules = (N.check_otel_doc(g, pkg.id, pkg.version) if fam == "otel"
                                 else N.check_ocsf_doc(g, N.ocsf_classes(st.doc), pkg.id, pkg.version))
                        failures += [f"{label}/{case.name}#{i}: {r}" for r in rules]
                        continue
                    for d in subset(e, g):
                        failures.append(f"{label}/{case.name}#{i}: {d}")
                passed += 1
    for u in untested:
        print(f"::warning::{u}: pipeline has no test/ cases (R24)")
    if failures:
        print(f"{len(failures)} problem(s):", file=sys.stderr)
        for f in failures:
            print(f"  {f}", file=sys.stderr)
        sys.exit(1)
    print(f"pipeline tests: {passed} case(s) passed, {len(untested)} stream(s) untested")


if __name__ == "__main__":
    main()
