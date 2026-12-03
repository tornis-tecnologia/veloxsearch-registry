#!/usr/bin/env python3
"""Install a package version's backend into an OpenSearch cluster, the way the
core does it (guide §8): base artifacts from base/, then the package's
objects from `render.py --backend`. A reference for the Mesh and a test tool;
never part of a deployment.

`(create if absent)` objects are created only when missing; `(base)` objects
are read from base/. Saved objects are skipped (they go to Dashboards).

Usage: OPENSEARCH_URL=http://localhost:9200 scripts/install_backend.py packages/<id>/<version> [--activation f.json]
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import ssl
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import normlib as N  # noqa: E402
import render as R  # noqa: E402
import v2lib as L  # noqa: E402


def call(url: str, method: str, path: str, body=None, auth=None):
    req = urllib.request.Request(url.rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": auth} if auth else {})})
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("package")
    ap.add_argument("--activation")
    args = ap.parse_args()
    url = os.environ.get("OPENSEARCH_URL") or sys.exit("set OPENSEARCH_URL")
    auth = None
    if "@" in url.split("//", 1)[1]:
        cred, host = url.split("//", 1)[1].rsplit("@", 1)
        url = f"{url.split('//', 1)[0]}//{host}"
        auth = "Basic " + base64.b64encode(cred.encode()).decode()
    pkg = L.load_package(pathlib.Path(args.package))
    act = L.load_json(pathlib.Path(args.activation)) if args.activation else None
    objs = R.compile_backend(pkg, act)
    # order: base and hooks first, then templates that compose them
    order = lambda k: (0 if "(base)" in k else 1 if "(create if absent)" in k else  # noqa: E731
                       2 if k.startswith(("_component_template", "_ingest")) else 3)
    bad = 0
    for key in sorted(objs, key=order):
        path, _, note = key.partition(" ")
        body = objs[key]
        if path.startswith(("saved_object/", "index-pattern/")):
            continue
        if note == "(base)":
            body = json.loads((N.BASE / body["$base"]).read_text())
            body.pop("_meta", None)
        if note == "(create if absent)":
            st, _ = call(url, "GET", "/" + path, auth=auth)
            if st == 200:
                print(f"keep   {path}")
                continue
        st, res = call(url, "PUT", "/" + path, body, auth)
        if st == 409 and path.startswith("_plugins/_ism/policies/"):
            print(f"exists {path}")
            continue
        print(f"{'ok' if st < 300 else 'FAIL':6} {path}" + ("" if st < 300 else f"  HTTP {st}: {json.dumps(res)[:400]}"))
        bad |= st >= 300
    sys.exit(bad)


if __name__ == "__main__":
    main()
