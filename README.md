# BugFlow · Issue tracking and resolution

This folder contains the BugFlow website and Python application server. It combines the core issue-tracking platform with workflow automation, collaboration, sprint planning, and quality reporting.

## Run locally

Double-click `run.bat`. It starts `server.py` and serves the site and API at:

```powershell
python server.py
```

Then open <http://localhost:8080>.

## Included workflows

- Dashboard with defect trends, project health, sprint progress, and activity.
- Issue creation with type, severity, priority, affected module, business impact, and assignee.
- Work item hierarchy for epics, stories, and tasks, plus optional code, commit, or pull request links.
- Issue escalation to Critical / P1 with a recorded activity event.
- Issue list with search and filters; CSV and JSON exports.
- Issue detail view with comments, timestamps, attachment upload/download, and activity history.
- Backlog selection, sprint creation, issue assignment, and a To Do / In Progress / Done board.
- Enforced lifecycle transitions: Open → In Progress → Testing → Resolved → Closed. Testing can return to In Progress, and Resolved can be reopened to In Progress.
- Release readiness, analytics, reports, role-based team access, and a REST/CI/CD integration reference.
- APIs for issue and comment management, workflow transitions, sprint planning, analytics, and attachments; Docker and GitHub Actions support packaging and CI checks.
- Milestone 3 charts: issue-status pie, severity bars, and a six-month created/resolved trend.
- Milestone 4 integration and role-security coverage, production-mode Docker bootstrap, API reference, user/deployment guides, and productivity analytics.

## Accounts for the local demo

The first sign-in bootstraps a local SQLite database (`bugflow.sqlite3`). Use any of these demo accounts:

| Role | Username | Password |
|---|---|---|
| Admin | `gaurav` | `admin123` |
| Project Manager | `maya` | `manager123` |
| Developer | `arjun` | `dev123` |
| Tester | `neha` | `tester123` |

## Persistence and security

Issues, comments, sprints, releases, users, and activity are persisted in SQLite. The server uses signed, expiring bearer tokens, password hashes, role checks, upload size limits, and server-side workflow validation. Attachments are stored in SQLite.

## API and deployment

The Python server exposes authenticated REST routes for issue creation, lookup, update (`PUT /api/issues/{id}`), deletion (`DELETE /api/issues/{id}`), comments, status transitions, sprint planning and assignment, analytics, and attachments. `GET /api/analytics/quality` and `GET /api/reports/project?module=API` return status, severity, module, pending-work, and average-resolution-time metrics. `GET /api/health` is available for readiness checks. The HTML client uses the same-origin API and saves workspace changes to SQLite.

REST APIs are included in Milestone 3 so BugFlow can exchange defect and quality data with tools beyond its own screens. In this project they let the Postman collection verify issue workflows, provide a contract for external integrations, and let GitHub Actions send signed CI results back to linked issues. Requests are handled by the same server that stores the workspace, so token authentication, role checks, workflow rules, validation, and SQLite persistence apply consistently.

The integrations page links to the project owner's [GitHub profile](https://github.com/kalajsgsgsysagaah). Add a commit or pull-request URL to an issue's Code reference field to associate development work with that issue. GitHub Actions runs the repository's automated checks on pushes and pull requests. Optional signed status synchronization is available at `POST /api/integrations/github/status`: set `BUGFLOW_WEBHOOK_SECRET` on the server, then configure the GitHub Actions `BUGFLOW_WEBHOOK_URL` repository variable and matching `BUGFLOW_WEBHOOK_SECRET` secret. Commit messages or pull-request text containing issue IDs such as `BF-1042` are synced: successful checks move `In Progress` issues to `Testing`, and failed checks move `Testing` issues back to `In Progress`. This local workspace has no public webhook URL configured.

## Milestone 3 walkthrough on localhost

1. Start the server with `run.bat`, then open <http://localhost:8080>.
2. Sign in as `gaurav` with password `admin123`. The first sign-in creates the local demo workspace and sample sprint data.
3. On **Dashboard**, show totals and the six-month trend. Open **Analytics** and point out the status pie, severity bars, module totals, and release readiness.
4. Open **Issues → New issue**. Create a small demo defect with a clear title, type, severity, priority, module, and impact. Open it, add a comment, attach a small file, and set an HTTPS code reference. This demonstrates classification and traceability.
5. Move the defect through **Open → In Progress → Testing → Resolved**. Explain that the server validates each transition. In the API collection, the invalid jump to **Closed** is rejected.
6. Show **Backlog** and **Sprint board**, then **Releases** and **Reports**. Export CSV or JSON if asked to show a report artifact.
7. To exercise the REST API, import [`postman/BugFlow-Milestone-3.postman_collection.json`](postman/BugFlow-Milestone-3.postman_collection.json) into Postman and run it against localhost. It logs in, creates and assigns a temporary issue, reads and updates it, checks a rejected transition, compares analytics, runs signed CI success/failure callbacks, and deletes the temporary issue.
8. Close with the **REST APIs & CI/CD** page: explain that Postman verifies the API contract and GitHub Actions can send signed build results to linked issues.

### Verify the Milestone 3 evaluation targets

Keep BugFlow running at `http://localhost:8080`, then open PowerShell in this project folder and run:

```powershell
python scripts\validate_milestone3.py --base-url http://localhost:8080 --requests 200 --concurrency 20
```

The validator checks API p95 latency under concurrent read traffic and compares issue-list data with summary and quality analytics. One run against a copy of the 15-issue local demo database recorded **72.38 ms p95** at **20 concurrent workers**, and **100% consistency** across all 9 comparisons. The p95 target is below 300 ms. Rerun the command on the presentation computer and report its output; latency depends on hardware and dataset size. The maximum single request in that run was 562.21 ms, while the acceptance criterion is the 95th percentile.

The evaluation slide also calls for successful CI status synchronization. This is tested by the signed success/failure webhook route and can be demonstrated in the Postman collection. To enable its webhook steps locally, stop the server and start it from PowerShell with a local demo secret:

```powershell
$env:BUGFLOW_WEBHOOK_SECRET = "bugflow-local-demo-secret"
python server.py
```

Set the Postman collection variable `webhookSecret` to the same value before running the collection. For a real GitHub Actions callback, the deployed server must have a public HTTPS URL and the repository must define the matching `BUGFLOW_WEBHOOK_URL` variable and `BUGFLOW_WEBHOOK_SECRET` secret.

Defect counts are reported by module. A normalized defects-per-KLOC metric still needs trustworthy module-size denominators; those are not included in the project data, so no denominator or density value is invented.

Run backend checks with `python -m unittest discover -s tests -v`, JavaScript syntax with `node --check app.js`, and dialog-control checks with `node --test tests/modal_controls.test.cjs`. Build and run the container with `docker build -t bugflow .` and `docker run --rm -p 8080:8080 -v bugflow-data:/data bugflow`. The GitHub Actions workflow checks Python and JavaScript syntax and runs the backend and dialog suites.

The manual acceptance scenarios for classification, collaboration, attachments, sprint and release planning, lifecycle rules, analytics, APIs, and role permissions are in [`tests/WORKFLOW_TEST_CASES.md`](tests/WORKFLOW_TEST_CASES.md). Milestone 4 deliverables are documented in [the API reference](docs/API_REFERENCE.md), [user guide](docs/USER_GUIDE.md), [deployment guide](docs/DEPLOYMENT.md), [demo script](docs/MILESTONE_4_DEMO_SCRIPT.md), and [test report](docs/MILESTONE_4_TEST_REPORT.md). Run the disposable load benchmark with `python scripts/benchmark_milestone4.py`; it uses a temporary database with 1,000 synthetic issues by default.

This is a local Python implementation of the brief’s authentication and REST requirements, using signed expiring bearer tokens instead of Spring Security/JWT. Change the demo passwords before exposing the server to a network. The Docker and GitHub Actions files provide packaging and CI; production deployment still needs environment-specific secret management, HTTPS, backups, and hosting configuration.

To start the demo from its original seeded state, clear this site's browser storage for `localhost:8080` (localStorage key `bugflow-milestone-suite-v1` and IndexedDB database `bugflow-attachments-v1`).
