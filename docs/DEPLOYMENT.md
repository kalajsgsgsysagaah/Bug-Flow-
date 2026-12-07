# BugFlow deployment

## Local presentation

Run `python server.py` or `run.bat` in development mode and open <http://localhost:8080>. To use the signed CI callback locally, set `BUGFLOW_WEBHOOK_SECRET` before starting the server. Keep the database file backed up if you want to retain demo work.

## Docker

The image runs as an unprivileged user, uses SQLite at `/data/bugflow.sqlite3`, enables production account setup, and exposes a `/api/health` container health check.

```powershell
docker build -t bugflow .
docker volume create bugflow-data
docker run --rm -p 8080:8080 -v bugflow-data:/data `
  -e BUGFLOW_ADMIN_USERNAME=admin `
  -e BUGFLOW_ADMIN_NAME="Project Admin" `
  -e BUGFLOW_ADMIN_PASSWORD="replace-with-a-random-secret-of-16-or-more-characters" `
  -e BUGFLOW_WEBHOOK_SECRET="optional-random-webhook-secret" `
  bugflow
```

The first boot on an empty production volume creates only the configured Admin account. Production startup refuses a weak/missing initial password and refuses a database containing the built-in demo accounts. For upgrades, remove demo accounts using an audited admin process before switching an existing development database to production. Protect environment secrets in the deployment platform; do not put them in source control.

## Operations

- Keep `/data` on persistent storage. Back up the SQLite database when the app is stopped, or use SQLite's online backup API for a live backup. Test restoring a copy before relying on it.
- Configure TLS at a trusted reverse proxy and expose only HTTPS to users. Keep the app port private to that proxy; configure request size and timeout limits consistently with the 10 MB request cap.
- Set `BUGFLOW_DB` only when not using the Docker default. `BUGFLOW_HOST` and `BUGFLOW_PORT` configure the bind address and port.
- Set `BUGFLOW_WEBHOOK_SECRET` only when CI callbacks are needed. Configure matching GitHub Actions variable `BUGFLOW_WEBHOOK_URL` and repository secret `BUGFLOW_WEBHOOK_SECRET`.
- Monitor `/api/health`, container health, disk usage, and database backup completion. Rotate credentials through a controlled account maintenance process.
- CI runs syntax checks, modal behavior checks, and backend integration/security tests on pushes and pull requests.

This milestone supplies a production-oriented single-instance container setup. Before a public production launch, perform infrastructure-specific threat review, TLS/proxy configuration, operational backup/restore verification, and load testing on the target hardware. SQLite and the Python standard-library server are intended for this project scale and a single instance.
