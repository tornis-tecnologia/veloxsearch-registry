#!/usr/bin/env python3
"""Self-test of the normalization rules (spec §16, R25–R29): known-good
documents pass, and each known-bad variant fails with the rule it breaks.
Also checks that vocab/ and base/ are what gen_base.py produces. Offline.

Usage: scripts/check_normalization.py
"""
from __future__ import annotations

import copy
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import normlib as N  # noqa: E402

PKG, VER = "nginx", "1.0.0"
OTEL_OK = {
    "@timestamp": "2026-01-01T00:00:00.000Z", "time": "2026-01-01T00:00:00.000Z",
    "observedTime": "2026-01-01T00:00:00.000Z", "severity": {"text": "INFO", "number": 9},
    "body": "GET / 200", "attributes": {"http.request.method": "GET", "http.response.status_code": 200,
                                         "client.address": "10.0.0.5", "nginx.upstream": "a"},
    "resource": {"attributes": {"host.name": "web-01", "os.type": "linux"}},
    "instrumentationScope": {"name": "velox.nginx", "version": VER},
}
OCSF_OK = {
    "time": 1767225600000, "class_uid": 3002, "category_uid": 3, "activity_id": 1, "type_uid": 300201,
    "severity_id": 1, "status_id": 2, "user": {"name": "root"},
    "src_endpoint": {"ip": "203.0.113.7", "port": 52144},
    "metadata": {"version": N.OCSF_VERSION, "product": {"name": "velox.ssh", "version": VER}},
    "raw_data": "Failed password for root", "unmapped": {"anything": 1},
}


def variant(doc, path, value):
    d = copy.deepcopy(doc)
    cur = d
    parts = path.split("/")
    for p in parts[:-1]:
        cur = cur[p]
    if value is DELETE:
        del cur[parts[-1]]
    else:
        cur[parts[-1]] = value
    return d


DELETE = object()
failures = []


def expect(name, errs, rule):
    if rule is None and errs:
        failures.append(f"{name}: expected valid, got {errs}")
    elif rule and not any(e.startswith(rule) for e in errs):
        failures.append(f"{name}: expected {rule}, got {errs or 'no error'}")


expect("otel ok", N.check_otel_doc(OTEL_OK, PKG, VER), None)
expect("otel ECS root message", N.check_otel_doc(variant(OTEL_OK, "message", "x"), PKG, VER), "R28")
expect("otel velox root", N.check_otel_doc(variant(OTEL_OK, "velox", {"integration": "nginx"}), PKG, VER), "R28")
expect("otel deprecated attr", N.check_otel_doc(variant(OTEL_OK, "attributes/http.method", "GET"), PKG, VER), "R28")
expect("otel ECS attr", N.check_otel_doc(variant(OTEL_OK, "attributes/client.ip", "1.2.3.4"), PKG, VER), "R28")
expect("otel unknown attr", N.check_otel_doc(variant(OTEL_OK, "attributes/foo.bar", 1), PKG, VER), "R26")
expect("otel wrong type", N.check_otel_doc(variant(OTEL_OK, "attributes/http.response.status_code", "200"), PKG, VER), "R29")
expect("otel no body", N.check_otel_doc(variant(OTEL_OK, "body", DELETE), PKG, VER), "R27")
expect("otel no host", N.check_otel_doc(variant(OTEL_OK, "resource", {"attributes": {}}), PKG, VER), "R27")
expect("otel wrong scope", N.check_otel_doc(variant(OTEL_OK, "instrumentationScope/name", "nginx"), PKG, VER), "R27")
expect("otel severity range", N.check_otel_doc(variant(OTEL_OK, "severity/number", 99), PKG, VER), "R27")
expect("otel nested attrs ok", N.check_otel_doc(variant(OTEL_OK, "attributes", {"http": {"request": {"method": "GET"}}}), PKG, VER), None)
expect("otel template header ok", N.check_otel_doc(variant(OTEL_OK, "attributes/http.request.header.x-id", ["1"]), PKG, VER), None)
expect("otel nested template header ok", N.check_otel_doc(variant(OTEL_OK, "attributes", {"http": {"request": {"header": {"referer": ["https://a/"]}}}}), PKG, VER), None)
expect("otel nested template header type", N.check_otel_doc(variant(OTEL_OK, "attributes", {"http": {"request": {"header": {"referer": "https://a/"}}}}), PKG, VER), "R29")
expect("otel nested below deprecated scalar ok", N.check_otel_doc(variant(OTEL_OK, "attributes", {"code": {"function": {"name": "f"}}}), PKG, VER), None)
expect("otel nested deprecated scalar", N.check_otel_doc(variant(OTEL_OK, "attributes", {"http": {"method": "GET"}}), PKG, VER), "R28")

C = [3002]
expect("ocsf ok", N.check_ocsf_doc(OCSF_OK, C, "ssh", VER), None)
expect("ocsf no raw_data", N.check_ocsf_doc(variant(OCSF_OK, "raw_data", DELETE), C, "ssh", VER), "R27")
expect("ocsf bad type_uid", N.check_ocsf_doc(variant(OCSF_OK, "type_uid", 300299), C, "ssh", VER), "R27")
expect("ocsf undeclared class", N.check_ocsf_doc(variant(OCSF_OK, "class_uid", 1007), C, "ssh", VER), "R27")
expect("ocsf bad activity", N.check_ocsf_doc(variant(OCSF_OK, "activity_id", 42), C, "ssh", VER), "R27")
expect("ocsf missing required", N.check_ocsf_doc(variant(OCSF_OK, "user", DELETE), C, "ssh", VER), "R27")
expect("ocsf wrong version", N.check_ocsf_doc(variant(OCSF_OK, "metadata/version", "1.1.0"), C, "ssh", VER), "R27")
expect("ocsf unknown attr", N.check_ocsf_doc(variant(OCSF_OK, "source", {"ip": "1.2.3.4"}), C, "ssh", VER), "R26")
expect("ocsf bad ip", N.check_ocsf_doc(variant(OCSF_OK, "src_endpoint/ip", "not-an-ip"), C, "ssh", VER), "R29")
expect("ocsf bad int", N.check_ocsf_doc(variant(OCSF_OK, "src_endpoint/port", "22"), C, "ssh", VER), "R29")

expect("mapping otel ok", N.check_otel_mapping({"attributes": {"properties": {"http.response.status_code": {"type": "long"}}}}, PKG), None)
expect("mapping otel root", N.check_otel_mapping({"message": {"type": "text"}}, PKG), "R28")
expect("mapping otel type", N.check_otel_mapping({"attributes": {"properties": {"http.response.status_code": {"type": "keyword"}}}}, PKG), "R29")
expect("mapping ocsf ok", N.check_ocsf_mapping({"src_endpoint": {"properties": {"ip": {"type": "ip"}}}}, C), None)
expect("mapping ocsf type", N.check_ocsf_mapping({"src_endpoint": {"properties": {"ip": {"type": "keyword"}}}}, C), "R29")
expect("mapping ocsf unknown", N.check_ocsf_mapping({"source": {"properties": {"ip": {"type": "ip"}}}}, C), "R26")

expect("decl ok", N.check_stream_decl("ssh", "auth", {"event_type": "logs", "schema": {"family": "ocsf", "ocsf_classes": [3002]}}), None)
expect("decl event_type", N.check_stream_decl("ssh", "auth", {"event_type": "metrics", "schema": {"family": "otel"}}), "R25")
expect("decl reserved", N.check_stream_decl("otel", "v1", {"event_type": "logs", "schema": {"family": "otel"}}), "R25")
expect("decl deprecated class", N.check_stream_decl("x", "y", {"event_type": "logs", "schema": {"family": "ocsf", "ocsf_classes": [5017]}}), "R25")
expect("decl unknown class", N.check_stream_decl("x", "y", {"event_type": "logs", "schema": {"family": "ocsf", "ocsf_classes": [9999]}}), "R25")

nm = N.names("custom-logs", "1.2.0", "log", {"schema": {"family": "otel"}})
if (nm["data_stream"], nm["pipeline"]) != ("logs-custom_logs.log-default", "logs-custom_logs.log-1.2.0"):
    failures.append(f"names: {nm}")

nm = N.names("system", "1.0.0", "auth", {"schema": {"family": "ocsf", "ocsf_classes": [3002, 1007, 0]}})
if nm["base_templates"][-1] != "velox-ocsf-3002@base":
    failures.append(f"primary OCSF class must compose last: {nm['base_templates']}")

gen = subprocess.run([sys.executable, str(N.ROOT / "scripts" / "gen_base.py"), "--check"], capture_output=True, text=True)
if gen.returncode:
    failures.append("base/ is out of date:\n" + gen.stderr)

if failures:
    print(f"{len(failures)} problem(s):", file=sys.stderr)
    for f in failures:
        print(f"  {f}", file=sys.stderr)
    sys.exit(1)
print("normalization rules: known-good pass, every known-bad variant fails with its rule; base/ current")
