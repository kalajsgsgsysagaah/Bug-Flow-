# Milestone 4 implementation and verification report

## Delivered

- Integrated issue creation, sprint assignment, comments, attachment upload/download, activity history, and SQLite persistence through one end-to-end API workflow.
- Added indexed SQLite read models for issue search/list and summary/quality analytics. Added optional `limit`/`offset` pagination while preserving full-list behavior for older clients.
- Added tests for all four demo roles, unauthorized actions, SQL-injection-style login input, tampered/revoked JWTs, security response headers, production account bootstrap, pagination, and workflow validation.
- Strengthened JWT claim validation and current-account checks; added CSP, frame/content/referrer protections, and an attachment lookup index.
- Added production-mode Docker setup with a persistent volume, unprivileged runtime, health check, configured initial admin credentials, and clear refusal of demo credentials in production.
- Expanded analytics with bug-fix rate, average resolution time, monthly created/fixed trends, and fixes by owner. Production login hides demo credentials. Added API reference, user guide, deployment guide, and presentation script.
- Added CI branch-coverage reporting and a disposable synthetic-data load benchmark.

## Local verification

Environment: Windows, Python 3.13, local loopback server. Results are specific to this machine and should be rerun on the presentation computer.

- `python -m compileall -q server.py tests scripts` — passed.
- `node --check app.js` — passed.
- `node --test tests/modal_controls.test.cjs` — 2 passed.
- `python -m unittest discover -s tests -v` — 24 backend tests; includes end-to-end HTTP route integration, role checks, JWT checks, persistence, and production bootstrap. Loopback access is required for the HTTP tests.
- `python scripts/benchmark_milestone4.py --issues 1000 --requests 200 --concurrency 20` — 100% analytics consistency across 9 checks; 200 concurrent API reads; p50 69.10 ms, p95 203.39 ms (under the 300 ms target), max 752.44 ms. The max is a single outlier; p95 is the target metric.

The load benchmark creates and deletes a temporary database. It does not modify the demo database. The GitHub Actions workflow collects branch coverage when it installs the `coverage` package.

## Scope and limitations

The production container setup is for a single-instance, project-scale deployment using SQLite. Public deployment still needs a TLS reverse proxy, protected secret storage, and verified backup/restore procedures. Module defect density is not reported because trustworthy module-size (KLOC) denominators are not available in the project data.
