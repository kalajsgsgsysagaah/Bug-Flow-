"""Exercise Milestone 3 response-time and analytics-consistency criteria."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request_json(url: str, token: str | None = None, body: dict | None = None) -> dict:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with urlopen(Request(url, data=data, headers=headers), timeout=10) as response:
            return json.loads(response.read())
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"Request failed for {url}: {exc}") from exc


def consistency_check(base_url: str, token: str) -> dict:
    base = base_url.rstrip("/")
    issues = request_json(base + "/api/issues", token)["issues"]
    summary = request_json(base + "/api/analytics/summary", token)
    quality = request_json(base + "/api/analytics/quality", token)
    statuses = ("Open", "In Progress", "Testing", "Resolved", "Closed")
    severities = ("Critical", "High", "Medium", "Low")
    expected_status = {key: sum(issue.get("status") == key for issue in issues) for key in statuses}
    expected_severity = {key: sum(issue.get("severity") == key for issue in issues) for key in severities}
    module_names = sorted({issue.get("module", "Other") for issue in issues})
    expected_modules = {key: sum(issue.get("module", "Other") == key for issue in issues) for key in module_names}
    resolved = sum(issue.get("status") in ("Resolved", "Closed") for issue in issues)
    checks = [
        ("issue count", len(issues), summary.get("total")),
        ("report issue count", len(issues), quality.get("total")),
        ("summary by status", expected_status, summary.get("byStatus")),
        ("report by status", expected_status, quality.get("byStatus")),
        ("summary by severity", expected_severity, summary.get("bySeverity")),
        ("report by severity", expected_severity, quality.get("bySeverity")),
        ("report by module", expected_modules, quality.get("byModule")),
        ("resolved count", resolved, quality.get("resolved")),
        ("pending count", len(issues) - resolved, quality.get("pending")),
    ]
    passed = sum(expected == actual for _, expected, actual in checks)
    mismatches = [
        {"check": name, "expected": expected, "actual": actual}
        for name, expected, actual in checks
        if expected != actual
    ]
    score = 100.0 * passed / len(checks)
    return {"consistency_percent": round(score, 2), "checks_passed": passed, "checks_total": len(checks), "issue_count": len(issues), "mismatches": mismatches}


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def benchmark(base_url: str, token: str, count: int, concurrency: int) -> dict:
    base = base_url.rstrip("/")
    endpoints = ("/api/issues?limit=100", "/api/analytics/summary", "/api/analytics/quality")
    urls = [base + endpoints[i % len(endpoints)] for i in range(count)]

    def timed(url: str) -> float:
        started = time.perf_counter()
        request_json(url, token)
        return (time.perf_counter() - started) * 1000

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        durations = list(pool.map(timed, urls))
    return {
        "request_count": count,
        "concurrency": concurrency,
        "p50_ms": round(percentile(durations, 0.50), 2),
        "p95_ms": round(percentile(durations, 0.95), 2),
        "max_ms": round(max(durations), 2),
        "target_ms": 300,
        "passed": percentile(durations, 0.95) <= 300,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--username", default="gaurav")
    parser.add_argument("--password", default="admin123")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=20)
    args = parser.parse_args()
    if args.requests < 20 or args.concurrency < 1:
        parser.error("use at least 20 requests and a concurrency of at least 1")
    login = request_json(args.base_url.rstrip("/") + "/api/login", body={"username": args.username, "password": args.password})
    token = login["token"]
    result = {
        "base_url": args.base_url,
        "analytics_consistency": consistency_check(args.base_url, token),
        "concurrent_api_latency": benchmark(args.base_url, token, args.requests, args.concurrency),
    }
    print(json.dumps(result, indent=2))
    return 0 if result["analytics_consistency"]["consistency_percent"] >= 99 and result["concurrent_api_latency"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
