# BugFlow Milestone 3 Implementation Report

## Scope delivered

| Milestone area | BugFlow implementation |
| --- | --- |
| REST API development | Authenticated issue list/create/read/update/delete routes; status transition, comments, attachments, sprint assignment, and health routes. Data is persisted in SQLite. |
| API testing and reporting | Postman covers login, issue CRUD, sprint assignment, transition validation, analytics, module-filtered reports, and signed CI status callbacks. Automated route tests cover bearer auth, input validation, and webhook transitions. |
| Project analytics | Status and severity totals, module counts, pending/resolved counts, resolution duration where recorded, and release readiness. |
| Admin dashboard and defect charts | Workspace summary, status pie chart, severity bar chart, and monthly created/resolved trend. |
| GitHub integration | GitHub profile link, commit/PR URL fields in issue details, and a signed webhook for linked issue status synchronization. |
| CI/CD | GitHub Actions runs syntax checks and automated tests on pushes and pull requests; an optional signed webhook step syncs issue status from the workflow result. |
| Performance and data consistency | `scripts/validate_milestone3.py` runs concurrent API reads and compares issue-list records with analytics totals and breakdowns. A local 200-request/20-worker run recorded 72.38 ms p95 and 100% across 9 consistency comparisons on 15 demo issues. |
| Documentation | Setup, local presentation steps, API setup, benchmark instructions, and evaluation limits are in the project README. |

## API routes

- `GET /api/issues` and `GET /api/issues/{id}`
- `POST /api/issues`, `PUT /api/issues/{id}`, and `DELETE /api/issues/{id}`
- `PATCH /api/issues/{id}/status`
- `POST /api/issues/{id}/comments`
- `GET /api/analytics/summary`, `GET /api/analytics/quality`, and `GET /api/reports/project?module=API`
- `GET /api/sprints`, `POST /api/sprints`, and `PUT /api/sprints/{id}/issues`
- `POST /api/integrations/github/status` (HMAC SHA-256 signature required)

All workspace API routes require a bearer token. `POST /api/login` issues one, `GET /api/health` is public for readiness checks, and the GitHub status webhook uses an HMAC SHA-256 signature. Issue deletion and sprint assignment are restricted to admins and project managers. Issue creation and updates, sprint assignment, and workflow changes are validated on the server.

The REST API is part of Milestone 3 because it gives other tools a stable interface to BugFlow data and workflows. The Postman collection exercises the contract, and GitHub Actions uses the signed webhook to send CI outcomes to linked issues. The browser app also uses the same server API for authentication, workspace persistence, account creation, and attachments.

## Local presentation walkthrough

Start `run.bat`, open `http://localhost:8080`, then sign in as `gaurav` / `admin123`. Present the Dashboard and Analytics charts, create and classify a demo issue, show its detail view with a comment, attachment, and code link, demonstrate valid workflow movement, then show sprint planning, releases, and reports. Import `postman/BugFlow-Milestone-3.postman_collection.json` into Postman and run it to exercise the API contract, signed CI callbacks, and cleanup of a temporary issue.

To demonstrate CI signing locally, start the server from PowerShell with `BUGFLOW_WEBHOOK_SECRET` set and enter the same value in the Postman collection variable `webhookSecret`. To show the evaluation evidence, run `python scripts/validate_milestone3.py --base-url http://localhost:8080 --requests 200 --concurrency 20` while the app is running.

## GitHub status sync setup

Deploy BugFlow at a public HTTPS URL. Set `BUGFLOW_WEBHOOK_SECRET` in the server environment. In the GitHub repository settings, add a `BUGFLOW_WEBHOOK_URL` variable and a matching `BUGFLOW_WEBHOOK_SECRET` secret. Commit messages and pull-request title/body text must include issue identifiers such as `BF-1042`. Passing checks move linked `In Progress` issues to `Testing`; failed checks return linked `Testing` issues to `In Progress`.

## Evaluation notes

The measured local run passed the slide's 300 ms p95 target (72.38 ms p95) and 99% data consistency target (100% across 9 checks). These measurements used 15 demo issues, 20 concurrent workers, and a copy of the local SQLite database; rerun them on the presentation machine and with the final evaluation dataset. A single request reached 562.21 ms, so the reported result is specifically the slide's 95th-percentile measure. Defect totals are available by module, but normalized defect density needs module-size data such as source lines of code, which is not tracked; no denominator is fabricated. The remote GitHub callback still needs a public HTTPS deployment URL and repository secrets. The local Postman demo exercises the same signed route without exposing the local server publicly.
