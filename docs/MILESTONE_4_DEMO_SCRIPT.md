# Milestone 4 presentation script (7 minutes)

## Before presenting

1. Run `python server.py` from the project folder and open <http://localhost:8080>.
2. Sign in as local Admin `gaurav` / `admin123`.
3. Keep a small file ready for attachment upload. Avoid resetting the database during the demo.
4. Optionally run `python scripts/benchmark_milestone4.py` beforehand to show the load report from a disposable 1,000-issue database.

## Walkthrough

1. **0:00–0:45 — Dashboard:** describe the integrated issue, sprint, and activity views.
2. **0:45–2:15 — End-to-end issue:** create a defect, add a comment and attachment, then show that its activity and details persist after a page refresh.
3. **2:15–3:15 — Planning and roles:** create a sprint and assign the demo issue. Sign in as Developer `arjun` / `dev123` in a private browser window and show that sprint creation and deletion are denied; return to Admin.
4. **3:15–4:15 — Workflow and reporting:** move the issue through valid states. Show Analytics bug-fix rate, average resolution time, module counts, and fixes by owner; explain that resolution time uses recorded resolution events.
5. **4:15–5:15 — REST and integrations:** open REST APIs & CI/CD; explain that the browser and Postman use the same authenticated server routes. The signed webhook accepts only a matching HMAC secret.
6. **5:15–6:15 — Quality evidence:** report backend integration/security test results and synthetic-load benchmark p95 from `docs/MILESTONE_4_TEST_REPORT.md`. Distinguish local results from target-machine measurements.
7. **6:15–7:00 — Deployment:** show `docs/DEPLOYMENT.md`, persistent Docker volume, production admin secret, health check, and API reference.

## Local benchmark command

```powershell
python scripts\benchmark_milestone4.py --issues 1000 --requests 200 --concurrency 20
```

The script uses a temporary database and removes it on exit; it does not alter the local demo database.
