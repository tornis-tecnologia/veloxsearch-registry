#!/usr/bin/env python3
"""Record what the agent sends for each test line: run the stream, as the
compiler renders it (the package's parsers and processors, the agent stamps),
on a real Fluent Bit in Docker, reading test/<case>.log, and write the records
to test/<case>.fb.json. pipeline_test.py feeds those records to the ingest
pipeline, so a test covers agent parsing (decision 26) and backend
normalization together.

Only normalized streams whose input is `tail` are captured. Inputs that cannot
be replayed in a container (systemd, kmsg, opentelemetry) keep a
<case>.in.json captured once from a real host.

Records the parser did not match carry the time Fluent Bit read them; that time
is replaced by a fixed one so the file is stable. Traditional syslog lines have
no year (Fluent Bit uses the current one), so --check ignores the year there.

Usage: scripts/fb_capture.py [package dirs...] [--examples] [--fb 5.0] [--check]
  --examples  also the spec examples (docs/spec/examples)
  --fb     Fluent Bit image tag(s), comma-separated (default 5.0); the first one writes
  --check  compare with the committed .fb.json files instead of writing them (CI)
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import normlib as N  # noqa: E402
import render as R  # noqa: E402
import v2lib as L  # noqa: E402

FIXED_TS = "2026-01-01T00:00:00.000Z"
TEST_HOST = "test-host"
NO_YEAR = re.compile(r"^[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d ")
TAIL_DROP = ("db", "ignore_older", "exclude_path")


def ms(ts: str) -> str:
    t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def capture_streams(dirs):
    for vdir in dirs:
        pkg = L.load_package(vdir)
        for st in pkg.streams:
            if not N.family(st.doc) or st.doc["input"]["plugin"] != "tail":
                continue
            tdir = st.dir / "test"
            cases = sorted(tdir.glob("*.log")) if tdir.is_dir() else []
            if cases:
                yield pkg, st, cases


def render_stream(pkg, st, fb_version: str, log_name: str) -> dict:
    ctx = copy.deepcopy(R.DEFAULT_CONTEXT)
    ctx["opensearch"] = {"host": "unused", "port": 9200}
    R.FB_VERSION = "999.0.0" if fb_version == "latest" else fb_version
    act = {"streams": {s.id: {"enabled": s.id == st.id} for s in pkg.streams}}
    doc = R.compile_policy(pkg, act, ctx, L.load_catalog(L.latest_catalog_dir()))
    doc["service"] = {"flush": 1, "log_level": "warn"}
    (node,) = doc["pipeline"]["inputs"]
    for k in TAIL_DROP:
        node.pop(k, None)
    node.update({"path": f"/cfg/{log_name}", "read_from_head": True, "inotify_watcher": False, "exit_on_eof": True})
    doc["pipeline"]["outputs"] = [{"name": "stdout", "match": "*", "format": "json_lines",
                                   "json_date_key": "@timestamp", "json_date_format": "iso8601"}]
    return doc


def run(doc: dict, log: pathlib.Path, image_tag: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "fb.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
        shutil.copy(log, tmp / log.name)
        tmp.chmod(0o755)
        start = dt.datetime.now(dt.timezone.utc)
        p = subprocess.run(["docker", "run", "--rm", "-e", f"VELOX_HOST_NAME={TEST_HOST}", "-e", "VELOX_OS_TYPE=linux",
                            "-v", f"{tmp}:/cfg:ro", f"fluent/fluent-bit:{image_tag}",
                            "/fluent-bit/bin/fluent-bit", "-c", "/cfg/fb.yaml"],
                           capture_output=True, text=True, timeout=120)
    recs = []
    for line in p.stdout.splitlines():
        if not line.startswith("{"):
            continue
        r = json.loads(line)
        ts = dt.datetime.fromisoformat(r["@timestamp"].replace("Z", "+00:00"))
        # the parser did not set the time: Fluent Bit used the read time
        r["@timestamp"] = FIXED_TS if abs((ts - start).total_seconds()) < 600 else ms(r["@timestamp"])
        recs.append(r)
    if p.returncode or not recs and log.read_text().strip():
        raise SystemExit(f"fluent-bit:{image_tag} failed on {log}:\n{p.stderr[-2000:]}")
    return recs


def masked(recs: list[dict]) -> list[dict]:
    out = []
    for r in recs:
        r = dict(r)
        if isinstance(r.get("log"), str) and NO_YEAR.match(r["log"]):
            r["@timestamp"] = "YYYY" + r["@timestamp"][4:]
        out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--fb", default="5.0")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--examples", action="store_true")
    args = ap.parse_args()
    versions = [v.strip() for v in args.fb.split(",") if v.strip()]
    dirs = [pathlib.Path(p).resolve() for p in args.paths] or list(L.iter_package_dirs(L.PACKAGES))
    if args.examples:
        dirs += list(L.iter_package_dirs(L.ROOT / "docs" / "spec" / "examples"))
    bad, n = [], 0
    for pkg, st, cases in capture_streams(dirs):
        for case in cases:
            out = case.with_name(case.name[:-len(".log")] + ".fb.json")
            for i, v in enumerate(versions):
                recs = run(render_stream(pkg, st, v, case.name), case, v)
                label = f"{pkg.id}/{pkg.version}/{st.id}/{case.name} fluent-bit:{v}"
                if args.check:
                    if not out.is_file():
                        bad.append(f"{label}: {out.name} missing (run scripts/fb_capture.py)")
                    elif masked(recs) != masked(L.load_json(out)):
                        bad.append(f"{label}: records differ from {out.name}")
                    else:
                        print(f"ok   {label}")
                elif i == 0:
                    out.write_text(json.dumps(recs, indent=2, ensure_ascii=False) + "\n")
                    print(f"wrote {out.relative_to(L.ROOT)} ({len(recs)} records, fluent-bit:{v})")
                n += 1
    if bad:
        print(f"{len(bad)} problem(s):", file=sys.stderr)
        for b in bad:
            print(f"  {b}", file=sys.stderr)
        sys.exit(1)
    print(f"fluent-bit capture: {n} run(s)")


if __name__ == "__main__":
    main()
