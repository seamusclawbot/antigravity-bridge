#!/usr/bin/env python3
"""Explicitly requested live OpenAPI drift check; offline tests do not call network."""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "docs/gateway-openapi-contract.json").read_text())
URL = "https://cloud-api.near.ai/api-docs/openapi.json"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _collect_schema_keys(obj, out: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            _collect_schema_keys(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_schema_keys(item, out)


def main() -> int:
    if not isinstance(CONTRACT, dict):
        print("Invalid gateway-openapi-contract.json: expected JSON object", file=sys.stderr)
        return 1
    expected_paths = CONTRACT.get("paths") or []
    expected_terms = CONTRACT.get("required_schema_terms") or []
    req = urllib.request.Request(URL, headers={"Accept": "application/json"})
    with _OPENER.open(req, timeout=20) as response:
        document = json.load(response)
    if not isinstance(document, dict):
        print("Invalid OpenAPI response: expected JSON object", file=sys.stderr)
        return 1
    paths = document.get("paths")
    if not isinstance(paths, dict):
        paths = {}
    missing = [path for path in expected_paths if path not in paths]
    keys_seen: set[str] = set()
    _collect_schema_keys(document.get("components") or document, keys_seen)
    haystack = json.dumps(document, sort_keys=True)
    missing_terms = [
        term for term in expected_terms
        if term not in keys_seen and term not in haystack
    ]
    if missing or missing_terms:
        print(json.dumps({"missing_paths": missing, "missing_terms": missing_terms}, indent=2))
        return 1
    print(f"Gateway OpenAPI contract OK: {len(expected_paths)} paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
