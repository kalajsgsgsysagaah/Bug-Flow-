# BugFlow user guide

## Start and sign in

For the local presentation, run `run.bat` (or `python server.py`) from the project folder and visit <http://localhost:8080>. The local development database is `bugflow.sqlite3`; it is created on first start and stores issues, comments, attachments, sprint data, accounts, and activity.

| Local demo role | Username | Password |
|---|---|---|
| Admin | `gaurav` | `admin123` |
| Project Manager | `maya` | `manager123` |
| Developer | `arjun` | `dev123` |
| Tester | `neha` | `tester123` |

These demo credentials are for an isolated local demo only. The Docker image starts in production mode and requires a configured admin password.

## Common workflows

1. **Dashboard:** review issue totals, recent activity, trend, and sprint progress.
2. **Create an issue:** choose a title and description, classify type/severity/priority/module, then optionally set impact, parent, assignee, sprint, or HTTPS code reference.
3. **Collaborate:** open an issue to add comments and upload or download an attachment (up to 8 MB). Use activity history to show edits and workflow events.
4. **Move through review:** advance Open → In Progress → Testing → Resolved → Closed. Testing may return to In Progress; Resolved may return to In Progress. Server-side validation enforces these rules.
5. **Plan work:** Admins and Project Managers create sprints and assign backlog issues. Developers and Testers can work with issues but cannot create sprints, reassign, or delete issues.
6. **Review results:** Analytics shows bug-fix rate, average resolution time, monthly created/fixed trends, issue volumes by module, and fixes by owner. Reports provide quality counts and module filters. CSV/JSON exports are available in the issue list.
7. **Use integrations:** import `postman/BugFlow-Milestone-3.postman_collection.json` into Postman to exercise the same REST routes used by the app. GitHub Actions can send signed success/failure results for issue IDs in commit or pull request text.

## Roles

- **Admin:** all workspace actions, including account creation and issue deletion.
- **Project Manager:** issue assignment/deletion and sprint management.
- **Developer:** issue collaboration and permitted lifecycle moves; cannot edit team/planning data.
- **Tester:** issue collaboration and testing/reopen lifecycle moves; cannot edit team/planning data.

The server validates each protected operation independently. Hiding or showing a control in the browser does not grant permission.

## Presentation walkthrough

Use [the Milestone 4 demo script](MILESTONE_4_DEMO_SCRIPT.md) for a timed 7-minute walkthrough. Keep the local server running in its terminal while presenting. Refresh the browser to recover if it was closed; local data persists in SQLite.
