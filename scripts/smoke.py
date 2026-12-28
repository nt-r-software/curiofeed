"""Smoke test against a running instance: python scripts/smoke.py [base-url]"""

import json
import sys
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json"})
    with OPENER.open(request, timeout=10) as response:
        return response.status, response.read().decode()


def check(label, condition):
    print(f"{'ok  ' if condition else 'FAIL'} {label}")
    if not condition:
        sys.exit(1)


check("health", json.loads(call("/health")[1]) == {"status": "ok"})
for path in ("/", "/demo", "/how-it-works", "/fixtures/research.xml", "/static/style.css"):
    check(f"GET {path}", call(path)[0] == 200)
item = {"items": [{"url": "https://smoke.example.org/a", "title": "Smoke test item"}]}
call("/api/ingest", item)
check("ingest is idempotent", json.loads(call("/api/ingest", item)[1])["duplicates"] == 1)
check("search finds it", len(json.loads(call("/api/items?q=smoke+test")[1])) == 1)
