# BugFlow REST API

Base URL: `http://localhost:8080`. JSON routes use UTF-8. Except for health, login, and the signed CI webhook, send `Authorization: Bearer <token>`. Login tokens expire after eight hours and are invalidated when an account role or identity changes. Responses include security headers; unknown API paths return JSON 404.

## Authentication and health

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/health` | Public | Readiness check: `{ "ok": true, "service": "BugFlow", "storage": "SQLite" }`. |
| `POST /api/login` | Public | Body `{ "username": "...", "password": "..." }`; returns `{ "token", "user": { "id", "username", "role", "name" } }`. Invalid credentials return 401. |
| `GET /api/state` | Authenticated | Workspace JSON and the current user profile. |
| `PUT /api/state` | Authenticated | Replace workspace state after server-side role, reference, and lifecycle validation. |

## Issues and collaboration

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/issues` | Authenticated | List issues; optional `status`, `type`, `severity`, `priority`, `module`, and text `q` filters. Add `limit` (1–500) and `offset` for pagination; paginated responses include `totalCount`, `nextOffset`, and paging metadata. Without these parameters, the full filtered list is returned for backwards compatibility. |
| `POST /api/issues` | Authenticated | Create issue. Requires `title` and `description`; classification defaults to Bug/Medium/P2/Other. Returns 201. |
| `GET /api/issues/{id}` | Authenticated | Read one issue. |
| `PUT /api/issues/{id}` | Authenticated | Update supported issue fields. Server validates role, values, references, and lifecycle. |
| `DELETE /api/issues/{id}` | Admin or Project Manager | Delete issue and its attachments; removes linked release/parent references. |
| `PATCH /api/issues/{id}/status` | Authenticated | Body `{ "status": "In Progress" }`; only valid forward transitions are accepted, with Testing → In Progress and Resolved → In Progress reopen paths. |
| `POST /api/issues/{id}/comments` | Authenticated | Body `{ "body": "..." }`; returns 201 and records activity. |
| `POST /api/issues/{id}/attachments` | Authenticated | Raw file bytes, `Content-Type`, and `X-Filename`; max 8 MB. Returns attachment id and size. |
| `GET /api/issues/{id}/attachments` | Authenticated | List metadata for issue attachments. |
| `GET /api/issues/{id}/attachments/{fileId}` | Authenticated | Download attachment bytes. |

## Planning, analytics, and integration

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/sprints` | Authenticated | List sprints. |
| `POST /api/sprints` | Admin or Project Manager | Create sprint with `name`, `startDate`, `endDate` (`YYYY-MM-DD`) and optional `goal`. |
| `PUT /api/sprints/{id}/issues` | Admin or Project Manager | Body `{ "issueIds": ["BF-1041"] }`; assign existing issues. |
| `POST /api/users` | Admin | Create a login account from `username`, `password` (8+ characters), and `user: { id, name, role }`. |
| `GET /api/analytics/summary` | Authenticated | Total, status counts, and severity counts. |
| `GET /api/analytics/quality` | Authenticated | Status, severity, module, resolved/pending, and average resolution hours. |
| `GET /api/reports/project?module=API` | Authenticated | Same quality metrics, optionally scoped to a module. |
| `POST /api/integrations/github/status` | HMAC signed | Signed JSON `{ "conclusion": "success"|"failure", "issueIds": ["BF-1041"] }`; signature header `X-Hub-Signature-256: sha256=<hex>` using `BUGFLOW_WEBHOOK_SECRET`. |

## Errors and limits

Errors have the form `{ "error": "..." }`. Common statuses: 400 malformed JSON, 401 missing/invalid credentials, 403 role restriction, 404 missing resource/route, 409 duplicate username, 413 oversized payload, 422 invalid fields or transition, and 503 unconfigured CI webhook. Request bodies are capped at 10 MB; individual attachments at 8 MB. Cross-origin access is not enabled; use the same origin or a reverse proxy.
