"""Run a disposable 1,000+ issue load test without touching the demo database."""
from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
import json
import sys
import threading
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
from scripts.validate_milestone3 import benchmark, consistency_check, request_json


def synthetic_state(count: int) -> dict:
    users = [{"id": f"U{i}", "name": f"Load User {i}", "role": role} for i, role in enumerate(("Admin", "Project Manager", "Developer", "Tester"), 1)]
    statuses = ("Open", "In Progress", "Testing", "Resolved", "Closed")
    severities = ("Critical", "High", "Medium", "Low")
    modules = ("API", "Web", "Database", "Integrations", "Other")
    issues = []
    for number in range(count):
        status = statuses[number % len(statuses)]
        issues.append({
            "id": f"BF-{number + 1}", "title": f"Synthetic issue {number + 1}",
            "description": "Disposable performance fixture.", "type": "Bug",
            "severity": severities[number % len(severities)], "priority": ("P1", "P2", "P3", "P4")[number % 4],
            "module": modules[number % len(modules)], "status": status,
            "assigneeId": users[number % len(users)]["id"], "sprintId": None,
            "createdAt": "2026-11-01T00:00:00Z", "comments": [], "history": [],
        })
    return {"users": users, "issues": issues, "sprints": [], "releases": [], "activity": []}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issues", type=int, default=1000)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=20)
    args = parser.parse_args()
    if args.issues < 1000 or args.requests < 20 or args.concurrency < 1:
        parser.error("use at least 1,000 issues, 20 requests, and concurrency of at least 1")

    original_db = server.DB_PATH
    httpd = None
    try:
        with tempfile.TemporaryDirectory(prefix="bugflow-m4-load-") as directory:
            server.DB_PATH = Path(directory) / "load.sqlite3"
            server.initialize()
            server.write_state(synthetic_state(args.issues))
            class QuietHandler(server.Handler):
                def log_message(self, fmt: str, *args: object) -> None:
                    pass

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{httpd.server_port}"
            token = request_json(base + "/api/login", body={"username": "gaurav", "password": "admin123"})["token"]
            result = {
                "fixture": "temporary SQLite database",
                "synthetic_issues": args.issues,
                "analytics_consistency": consistency_check(base, token),
                "concurrent_api_latency": benchmark(base, token, args.requests, args.concurrency),
            }
            print(json.dumps(result, indent=2))
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=3)
            return 0 if result["analytics_consistency"]["consistency_percent"] == 100 and result["concurrent_api_latency"]["passed"] else 1
    finally:
        if httpd:
            httpd.server_close()
        server.DB_PATH = original_db


if __name__ == "__main__":
    raise SystemExit(main())
