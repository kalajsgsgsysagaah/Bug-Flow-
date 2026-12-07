"""BugFlow local application server: Python standard library + SQLite only."""
from __future__ import annotations

import base64
import calendar
from collections import Counter
from contextlib import contextmanager
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("BUGFLOW_DB", str(ROOT / "bugflow.sqlite3")))
MAX_BODY = 10 * 1024 * 1024
FLOW = {"Open": {"In Progress"}, "In Progress": {"Testing"}, "Testing": {"Resolved", "In Progress"}, "Resolved": {"Closed", "In Progress"}, "Closed": set()}
WORK_ITEM_KINDS = {"Issue", "Epic", "Story", "Task"}
ISSUE_TYPES = {"Bug", "Feature Request", "Enhancement", "Technical Debt", "Support Ticket"}
SEVERITIES = {"Critical", "High", "Medium", "Low"}
PRIORITIES = {"P1", "P2", "P3", "P4"}
DEMO_USERS = [
    ("gaurav", "admin123", "U1", "Admin"),
    ("maya", "manager123", "U2", "Project Manager"),
    ("arjun", "dev123", "U3", "Developer"),
    ("neha", "tester123", "U4", "Tester"),
]


@contextmanager
def connect():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def password_hash(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    return salt, hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)


def initialize():
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS app_state (id INTEGER PRIMARY KEY CHECK(id=1), json TEXT NOT NULL, updated_at TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS accounts (username TEXT PRIMARY KEY, salt BLOB NOT NULL, password_hash BLOB NOT NULL, user_id TEXT NOT NULL, role TEXT NOT NULL, display_name TEXT NOT NULL DEFAULT '')")
        account_columns = {row[1] for row in db.execute("PRAGMA table_info(accounts)")}
        if "display_name" not in account_columns:
            db.execute("ALTER TABLE accounts ADD COLUMN display_name TEXT NOT NULL DEFAULT ''")
        demo_names = {"gaurav": "Gaurav Kalyan", "maya": "Maya Sharma", "arjun": "Arjun Mehta", "neha": "Neha Patel"}
        for username, display_name in demo_names.items():
            db.execute("UPDATE accounts SET display_name=? WHERE username=? AND display_name=''", (display_name, username))
        db.execute("CREATE TABLE IF NOT EXISTS attachments (id TEXT PRIMARY KEY, issue_id TEXT NOT NULL, filename TEXT NOT NULL, content_type TEXT NOT NULL, size INTEGER NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_attachments_issue_created ON attachments(issue_id, created_at)")
        db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS issue_index (id TEXT PRIMARY KEY, position INTEGER NOT NULL, status TEXT NOT NULL, type TEXT NOT NULL, severity TEXT NOT NULL, priority TEXT NOT NULL, module TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL, created_at TEXT, resolution_at TEXT, issue_json TEXT NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_issue_index_status ON issue_index(status)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_issue_index_severity ON issue_index(severity)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_issue_index_module ON issue_index(module)")
        if not db.execute("SELECT 1 FROM settings WHERE key='token_secret'").fetchone():
            db.execute("INSERT INTO settings(key,value) VALUES('token_secret',?)", (secrets.token_urlsafe(48),))
        production = os.environ.get("BUGFLOW_ENV", "development").lower() == "production"
        if production:
            demo_names = [entry[0] for entry in DEMO_USERS]
            if db.execute("SELECT 1 FROM accounts WHERE username IN (" + ",".join("?" for _ in demo_names) + ") LIMIT 1", demo_names).fetchone():
                raise RuntimeError("Production mode found demo accounts. Use a fresh database and configure BUGFLOW_ADMIN_PASSWORD.")
            if not db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                username = os.environ.get("BUGFLOW_ADMIN_USERNAME", "admin").strip().lower()
                password = os.environ.get("BUGFLOW_ADMIN_PASSWORD", "")
                name = os.environ.get("BUGFLOW_ADMIN_NAME", "Project Admin").strip()
                if not re.fullmatch(r"[a-z0-9._-]{3,32}", username) or len(password) < 16 or not name:
                    raise RuntimeError("Production setup requires BUGFLOW_ADMIN_PASSWORD (16+ chars) and a valid BUGFLOW_ADMIN_USERNAME.")
                salt, digest = password_hash(password)
                db.execute("INSERT INTO accounts(username,salt,password_hash,user_id,role,display_name) VALUES(?,?,?,?,?,?)", (username, salt, digest, "U1", "Admin", name))
        else:
            for username, password, user_id, role in DEMO_USERS:
                if not db.execute("SELECT 1 FROM accounts WHERE username=?", (username,)).fetchone():
                    salt, digest = password_hash(password)
                    db.execute("INSERT INTO accounts(username,salt,password_hash,user_id,role,display_name) VALUES(?,?,?,?,?,?)", (username, salt, digest, user_id, role, demo_names[username]))
        row = db.execute("SELECT json FROM app_state WHERE id=1").fetchone()
        if row:
            refresh_issue_index(db, json.loads(row["json"]))


def sign_token(account: sqlite3.Row) -> str:
    with connect() as db:
        secret = db.execute("SELECT value FROM settings WHERE key='token_secret'").fetchone()["value"].encode()
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    issued_at = int(time.time())
    payload = {"sub": account["username"], "uid": account["user_id"], "role": account["role"], "iat": issued_at, "exp": issued_at + 8 * 60 * 60}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = base64.urlsafe_b64encode(hmac.new(secret, (header + "." + body).encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return header + "." + body + "." + signature


def verify_token(token: str) -> dict | None:
    try:
        header, body, signature = token.split(".")
        with connect() as db:
            secret = db.execute("SELECT value FROM settings WHERE key='token_secret'").fetchone()["value"].encode()
        expected = base64.urlsafe_b64encode(hmac.new(secret, (header + "." + body).encode(), hashlib.sha256).digest()).decode().rstrip("=")
        if not hmac.compare_digest(signature, expected):
            return None
        header_claims = json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if header_claims != {"alg": "HS256", "typ": "JWT"} or not isinstance(claims, dict):
            return None
        if any(not isinstance(claims.get(key), str) or not claims[key] for key in ("sub", "uid")):
            return None
        if claims.get("role") not in {"Admin", "Project Manager", "Developer", "Tester"}:
            return None
        if type(claims.get("iat")) is not int or type(claims.get("exp")) is not int:
            return None
        now = int(time.time())
        if claims["iat"] > now + 60 or claims["exp"] <= now or claims["exp"] <= claims["iat"] or claims["exp"] - claims["iat"] > 8 * 60 * 60:
            return None
        with connect() as db:
            account = db.execute("SELECT user_id,role FROM accounts WHERE username=?", (claims["sub"],)).fetchone()
        if not account or account["user_id"] != claims["uid"] or account["role"] != claims["role"]:
            return None
        return claims
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def stored_state():
    with connect() as db:
        row = db.execute("SELECT json FROM app_state WHERE id=1").fetchone()
        return json.loads(row["json"]) if row else None


def refresh_issue_index(db: sqlite3.Connection, state: dict):
    db.execute("DELETE FROM issue_index")
    rows = []
    for position, issue in enumerate(state.get("issues", [])):
        rows.append((issue.get("id", ""), position, issue.get("status", ""), issue.get("type", "Bug"), issue.get("severity", ""), issue.get("priority", ""), issue.get("module") or "Other", issue.get("title", ""), issue.get("description", ""), issue.get("createdAt"), issue.get("resolutionAt"), json.dumps(issue, ensure_ascii=False)))
    db.executemany("INSERT INTO issue_index VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)


def issue_analytics(module: str = "") -> tuple[dict, list[dict]]:
    where = " WHERE module=?" if module else ""
    params = (module,) if module else ()
    with connect() as db:
        total = db.execute("SELECT COUNT(*) FROM issue_index" + where, params).fetchone()[0]
        statuses = {row["status"]: row["n"] for row in db.execute("SELECT status,COUNT(*) AS n FROM issue_index" + where + " GROUP BY status", params)}
        severities = {row["severity"]: row["n"] for row in db.execute("SELECT severity,COUNT(*) AS n FROM issue_index" + where + " GROUP BY severity", params)}
        modules = {row["module"]: row["n"] for row in db.execute("SELECT module,COUNT(*) AS n FROM issue_index" + where + " GROUP BY module ORDER BY module", params)}
        resolved_rows = db.execute("SELECT issue_json FROM issue_index" + where + " AND status IN ('Resolved','Closed')" if where else "SELECT issue_json FROM issue_index WHERE status IN ('Resolved','Closed')", params).fetchall()
    resolved_issues = [json.loads(row["issue_json"]) for row in resolved_rows]
    resolved_count = len(resolved_issues)
    metrics = {"total": total, "byStatus": {key: statuses.get(key, 0) for key in FLOW}, "bySeverity": {key: severities.get(key, 0) for key in ("Critical", "High", "Medium", "Low")}, "byModule": modules, "resolved": resolved_count, "pending": total - resolved_count}
    return metrics, resolved_issues


def summarize_issues(issues: list[dict]) -> dict:
    """Aggregate issue metrics in one pass for summaries and quality reports."""
    statuses, severities, modules = Counter(), Counter(), Counter()
    resolved = 0
    for issue in issues:
        statuses[issue.get("status", "")] += 1
        severities[issue.get("severity", "")] += 1
        modules[issue.get("module") or "Other"] += 1
        resolved += issue.get("status") in ("Resolved", "Closed")
    return {
        "total": len(issues),
        "byStatus": {status: statuses[status] for status in FLOW},
        "bySeverity": {severity: severities[severity] for severity in ("Critical", "High", "Medium", "Low")},
        "byModule": {module: modules[module] for module in sorted(modules)},
        "resolved": resolved,
        "pending": len(issues) - resolved,
    }


def write_state(state: dict):
    with connect() as db:
        db.execute("INSERT INTO app_state(id,json,updated_at) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET json=excluded.json,updated_at=excluded.updated_at", (json.dumps(state, ensure_ascii=False), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
        refresh_issue_index(db, state)


def record_activity(state: dict, claims: dict, issue: dict, message: str):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    event = {"id": secrets.token_hex(5), "userId": claims["uid"], "text": message, "issueId": issue["id"], "createdAt": stamp}
    issue.setdefault("history", []).insert(0, event)
    issue["updatedAt"] = stamp
    state.setdefault("activity", []).insert(0, event)
    state["activity"] = state["activity"][:100]


def validate_state(old: dict | None, new: dict, claims: dict) -> str | None:
    if not isinstance(new, dict) or not isinstance(new.get("issues"), list) or not isinstance(new.get("users"), list):
        return "State payload must include users and issues arrays."
    if not isinstance(new.get("sprints", []), list) or not isinstance(new.get("releases", []), list):
        return "State sprints and releases must be arrays."
    if any(not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip() for item in new["issues"]):
        return "Every issue must have a unique id."
    role = claims["role"]
    old = old or {"issues": [], "users": [], "sprints": [], "releases": []}
    def indexed(state, key):
        return {item.get("id"): item for item in state.get(key, []) if isinstance(item, dict) and item.get("id")}
    old_issues, new_issues = indexed(old, "issues"), indexed(new, "issues")
    if len(new_issues) != len(new.get("issues", [])):
        return "Every issue must have a unique id."
    if role not in ("Admin", "Project Manager") and (old.get("users", []) != new.get("users", []) or old.get("sprints", []) != new.get("sprints", []) or old.get("releases", []) != new.get("releases", [])):
        return "Only admins and project managers can manage team, sprint, and release data."
    for issue_id, item in new_issues.items():
        if not isinstance(item.get("status"), str) or item["status"] not in FLOW:
            return "Unknown issue status."
        if not isinstance(item.get("type", "Bug"), str) or item.get("type", "Bug") not in ISSUE_TYPES:
            return "Unknown issue type."
        if not isinstance(item.get("severity"), str) or item["severity"] not in SEVERITIES:
            return "Unknown issue severity."
        if not isinstance(item.get("priority"), str) or item["priority"] not in PRIORITIES:
            return "Unknown issue priority."
        if not isinstance(item.get("module"), str) or not item["module"].strip():
            return "Issue module is required."
        kind = item.get("workItemKind", "Issue")
        if not isinstance(kind, str) or kind not in WORK_ITEM_KINDS:
            return "Unknown work item kind."
        parent_id = item.get("parentId")
        if parent_id:
            if not isinstance(parent_id, str):
                return "Parent must reference a different epic, story, or task in this workspace."
            parent = new_issues.get(parent_id)
            parent_kind = parent.get("workItemKind", "Issue") if parent else None
            if parent_id == issue_id or not parent or not isinstance(parent_kind, str) or parent_kind not in {"Epic", "Story", "Task"}:
                return "Parent must reference a different epic, story, or task in this workspace."
            seen = {issue_id}
            while parent_id:
                if parent_id in seen:
                    return "Work item relationships cannot contain a cycle."
                seen.add(parent_id)
                ancestor = new_issues.get(parent_id)
                parent_id = ancestor.get("parentId") if ancestor else None
        reference = item.get("referenceUrl")
        if reference:
            if not isinstance(reference, str):
                return "Code references must use an http or https URL."
            parsed = urlparse(reference)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                return "Code references must use an http or https URL."
        previous = old_issues.get(issue_id)
        if previous and previous.get("status") != item.get("status"):
            previous_status = previous.get("status")
            if not isinstance(previous_status, str) or item["status"] not in FLOW.get(previous_status, set()):
                return "Invalid status transition: " + str(previous_status) + " → " + item["status"] + "."
        if not previous and role not in ("Admin", "Project Manager") and (item.get("assigneeId") or item.get("sprintId")):
            return "Only admins and project managers can create assigned issues."
        if previous and role not in ("Admin", "Project Manager"):
            for field in ("assigneeId", "sprintId"):
                if previous.get(field) != item.get(field):
                    return "Only admins and project managers can change issue assignments."
    if role not in ("Admin", "Project Manager") and set(old_issues) - set(new_issues):
        return "Only admins and project managers can delete issues."
    valid_user_ids = {item.get("id") for item in new.get("users", []) if isinstance(item, dict)}
    valid_sprint_ids = {item.get("id") for item in new.get("sprints", []) if isinstance(item, dict)}
    for item in new_issues.values():
        assignee_id = item.get("assigneeId")
        if assignee_id and (not isinstance(assignee_id, str) or assignee_id not in valid_user_ids):
            return "Issue assignee must reference a user in this workspace."
        sprint_id = item.get("sprintId")
        if sprint_id and (not isinstance(sprint_id, str) or sprint_id not in valid_sprint_ids):
            return "Issue sprint must reference a sprint in this workspace."
    for sprint in new.get("sprints", []):
        if not isinstance(sprint, dict) or not sprint.get("id"):
            return "Every sprint must have an id."
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "BugFlow/1.0"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def send_json(self, status: int, payload: dict):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.security_headers()
        self.end_headers()
        self.wfile.write(data)

    def security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > MAX_BODY:
            raise ValueError("Request body is too large.")
        return self.rfile.read(length)

    def read_json(self):
        try:
            return json.loads(self.read_body() or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Invalid JSON request.") from exc

    def claims(self):
        auth = self.headers.get("Authorization", "")
        return verify_token(auth[7:]) if auth.startswith("Bearer ") else None

    def require_user(self):
        claims = self.claims()
        if not claims:
            self.send_json(401, {"error": "Sign in to continue."})
        return claims

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            self.send_json(200, {"ok": True, "service": "BugFlow", "storage": "SQLite", "mode": "production" if os.environ.get("BUGFLOW_ENV", "development").lower() == "production" else "development"})
            return
        if path == "/api/state":
            claims = self.require_user()
            if claims:
                with connect() as db:
                    account = db.execute("SELECT display_name FROM accounts WHERE username=?", (claims["sub"],)).fetchone()
                self.send_json(200, {"state": stored_state(), "user": {"id": claims["uid"], "username": claims["sub"], "role": claims["role"], "name": account["display_name"] if account else claims["sub"]}})
            return
        if path == "/api/issues":
            if not self.require_user(): return
            query = urlparse(self.path).query
            from urllib.parse import parse_qs
            args = parse_qs(query)
            clauses, params = [], []
            for key in ("status", "type", "severity", "priority", "module"):
                value = args.get(key, [""])[0]
                if value:
                    clauses.append({"status": "status", "type": "type", "severity": "severity", "priority": "priority", "module": "module"}[key] + "=?")
                    params.append(value)
            term = args.get("q", [""])[0].lower()
            if term:
                clauses.append("(lower(id) LIKE ? OR lower(title) LIKE ? OR lower(description) LIKE ? OR lower(module) LIKE ?)")
                params.extend(["%" + term + "%"] * 4)
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            with connect() as db:
                total = db.execute("SELECT COUNT(*) FROM issue_index" + where, params).fetchone()[0]
            if "limit" in args or "offset" in args:
                try:
                    requested_limit = int(args.get("limit", ["100"])[0])
                    offset = int(args.get("offset", ["0"])[0])
                except ValueError:
                    self.send_json(400, {"error": "limit and offset must be integers."}); return
                if requested_limit < 1 or offset < 0:
                    self.send_json(400, {"error": "limit must be at least 1 and offset cannot be negative."}); return
                limit = min(500, requested_limit)
                with connect() as db:
                    rows = db.execute("SELECT issue_json FROM issue_index" + where + " ORDER BY position LIMIT ? OFFSET ?", (*params, limit, offset)).fetchall()
                issues = [json.loads(row["issue_json"]) for row in rows]
                self.send_json(200, {"issues": issues, "count": len(issues), "totalCount": total, "limit": limit, "offset": offset, "nextOffset": offset + len(issues) if offset + len(issues) < total else None}); return
            with connect() as db:
                rows = db.execute("SELECT issue_json FROM issue_index" + where + " ORDER BY position", params).fetchall()
            issues = [json.loads(row["issue_json"]) for row in rows]
            self.send_json(200, {"issues": issues, "count": total}); return
        if path == "/api/sprints":
            if not self.require_user(): return
            state = stored_state() or {}
            self.send_json(200, {"sprints": state.get("sprints", [])}); return
        if path == "/api/analytics/summary":
            if not self.require_user(): return
            metrics, _ = issue_analytics()
            self.send_json(200, {"total": metrics["total"], "byStatus": metrics["byStatus"], "bySeverity": metrics["bySeverity"]}); return
        if path in ("/api/analytics/quality", "/api/reports/project"):
            if not self.require_user(): return
            from urllib.parse import parse_qs
            module = parse_qs(urlparse(self.path).query).get("module", [""])[0]
            metrics, resolved = issue_analytics(module)
            durations = []
            for issue in resolved:
                resolved_at = issue.get("resolutionAt")
                if not resolved_at:
                    events = [e.get("createdAt") for e in issue.get("history", []) if " to Resolved" in e.get("text", "") or " to Closed" in e.get("text", "")]
                    resolved_at = min(events) if events else None
                if issue.get("createdAt") and resolved_at:
                    try:
                        durations.append(max(0, (calendar.timegm(time.strptime(resolved_at[:19], "%Y-%m-%dT%H:%M:%S")) - calendar.timegm(time.strptime(issue["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))) / 3600))
                    except ValueError:
                        continue
            self.send_json(200, {"project": "BugFlow", "module": module or None, "total": metrics["total"], "byStatus": metrics["byStatus"], "bySeverity": metrics["bySeverity"], "byModule": metrics["byModule"], "resolved": metrics["resolved"], "pending": metrics["pending"], "averageResolutionHours": round(sum(durations) / len(durations), 2) if durations else None}); return
        issue_match = re.fullmatch(r"/api/issues/([^/]+)", path)
        if issue_match:
            if not self.require_user(): return
            item = next((i for i in (stored_state() or {}).get("issues", []) if i.get("id") == unquote(issue_match.group(1))), None)
            if not item: self.send_json(404, {"error": "Issue not found."})
            else: self.send_json(200, {"issue": item})
            return
        match = re.fullmatch(r"/api/issues/([^/]+)/attachments(?:/([^/]+))?", path)
        if match:
            if not self.require_user(): return
            issue_id, file_id = map(lambda x: unquote(x) if x else None, match.groups())
            issue_exists = any(i.get("id") == issue_id for i in (stored_state() or {}).get("issues", []))
            if not issue_exists:
                self.send_json(404, {"error": "Issue not found."}); return
            with connect() as db:
                if file_id:
                    row = db.execute("SELECT filename,content_type,size,data FROM attachments WHERE id=? AND issue_id=?", (file_id, issue_id)).fetchone()
                    if not row:
                        self.send_json(404, {"error": "Attachment not found."}); return
                    self.send_response(200)
                    self.send_header("Content-Type", row["content_type"])
                    self.send_header("Content-Length", str(row["size"]))
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + __import__("urllib.parse", fromlist=["quote"]).quote(row["filename"]))
                    self.security_headers()
                    self.end_headers(); self.wfile.write(row["data"]); return
                files = db.execute("SELECT id,filename,size,created_at FROM attachments WHERE issue_id=? ORDER BY created_at", (issue_id,)).fetchall()
            self.send_json(200, {"attachments": [dict(row) for row in files]}); return
        if path.startswith("/api/"):
            self.send_json(404, {"error": "API route not found."}); return
        self.serve_static(path)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/login":
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "Login payload must be a JSON object."}); return
            with connect() as db:
                account = db.execute("SELECT * FROM accounts WHERE username=?", (str(data.get("username", "")).strip().lower(),)).fetchone()
            if not account or not hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", str(data.get("password", "")).encode(), account["salt"], 240_000), account["password_hash"]):
                self.send_json(401, {"error": "Incorrect username or password."}); return
            self.send_json(200, {"token": sign_token(account), "user": {"id": account["user_id"], "username": account["username"], "role": account["role"], "name": account["display_name"]}}); return
        if path == "/api/integrations/github/status":
            secret = os.environ.get("BUGFLOW_WEBHOOK_SECRET", "")
            if not secret:
                self.send_json(503, {"error": "GitHub status sync is not configured."}); return
            try: raw = self.read_body()
            except ValueError as exc: self.send_json(413, {"error": str(exc)}); return
            supplied = self.headers.get("X-Hub-Signature-256", "")
            expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(supplied, expected):
                self.send_json(401, {"error": "Invalid GitHub webhook signature."}); return
            try: data = json.loads(raw or b"{}")
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "Invalid JSON request."}); return
            if not isinstance(data, dict):
                self.send_json(422, {"error": "Webhook payload must be a JSON object."}); return
            conclusion = data.get("conclusion")
            issue_ids = data.get("issueIds", [])
            if conclusion not in ("success", "failure") or not isinstance(issue_ids, list):
                self.send_json(422, {"error": "A success or failure conclusion and issueIds array are required."}); return
            state = stored_state() or {}
            updated = []
            for item in state.get("issues", []):
                if item.get("id") not in issue_ids: continue
                previous = item.get("status")
                item["ciStatus"] = conclusion
                item["ciUpdatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                if conclusion == "success" and previous == "In Progress": item["status"] = "Testing"
                elif conclusion == "failure" and previous == "Testing": item["status"] = "In Progress"
                event = {"id": secrets.token_hex(5), "userId": "github-actions", "text": "GitHub Actions " + conclusion + ("; moved issue from " + previous + " to " + item["status"] if previous != item["status"] else ""), "issueId": item["id"], "createdAt": item["ciUpdatedAt"]}
                item.setdefault("history", []).insert(0, event); item["updatedAt"] = event["createdAt"]
                state.setdefault("activity", []).insert(0, event); updated.append(item["id"])
            state["activity"] = state.get("activity", [])[:100]
            write_state(state)
            self.send_json(200, {"updated": updated, "conclusion": conclusion}); return
        if path == "/api/issues":
            claims = self.require_user()
            if not claims: return
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "Issue payload must be a JSON object."}); return
            title = str(data.get("title", "")).strip()
            description = str(data.get("description", "")).strip()
            if not title or not description:
                self.send_json(422, {"error": "Issue title and description are required."}); return
            state = stored_state() or {"users": [], "issues": [], "sprints": [], "releases": [], "activity": []}
            state.setdefault("users", []); state.setdefault("issues", []); state.setdefault("sprints", []); state.setdefault("releases", []); state.setdefault("activity", [])
            if claims["role"] not in ("Admin", "Project Manager") and (data.get("assigneeId") or data.get("sprintId")):
                self.send_json(403, {"error": "Only admins and project managers can create assigned issues."}); return
            number = max([1040] + [int(re.search(r"\d+", i.get("id", "0")).group()) for i in state["issues"] if re.search(r"\d+", i.get("id", ""))]) + 1
            item = {"id": "BF-" + str(number), "title": title, "description": description, "type": data.get("type", "Bug"), "severity": data.get("severity", "Medium"), "priority": data.get("priority", "P2"), "module": data.get("module", "Other"), "workItemKind": data.get("workItemKind", "Issue"), "parentId": data.get("parentId", ""), "referenceUrl": data.get("referenceUrl", ""), "businessImpact": data.get("businessImpact", ""), "assigneeId": data.get("assigneeId"), "sprintId": data.get("sprintId"), "status": "Open", "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "comments": [], "history": []}
            candidate = json.loads(json.dumps(state)); candidate["issues"].insert(0, item)
            error = validate_state(state, candidate, claims)
            if error: self.send_json(403 if "Only admins" in error else 422, {"error": error}); return
            state["issues"].insert(0, item); record_activity(state, claims, item, "created this " + str(item["type"]).lower()); write_state(state)
            self.send_json(201, {"issue": item}); return
        comment_match = re.fullmatch(r"/api/issues/([^/]+)/comments", path)
        if comment_match:
            claims = self.require_user()
            if not claims: return
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "Comment payload must be a JSON object."}); return
            state = stored_state() or {}; item = next((i for i in state.get("issues", []) if i.get("id") == unquote(comment_match.group(1))), None)
            body = str(data.get("body", "")).strip()
            if not item: self.send_json(404, {"error": "Issue not found."}); return
            if not body: self.send_json(422, {"error": "Comment cannot be empty."}); return
            comment = {"id": secrets.token_hex(6), "authorId": claims["uid"], "body": body, "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            item.setdefault("comments", []).append(comment); record_activity(state, claims, item, "added a comment"); write_state(state)
            self.send_json(201, {"comment": comment}); return
        if path == "/api/sprints":
            claims = self.require_user()
            if not claims: return
            if claims["role"] not in ("Admin", "Project Manager"):
                self.send_json(403, {"error": "Only admins and project managers can create sprints."}); return
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "Sprint payload must be a JSON object."}); return
            try:
                start_date = time.strptime(str(data.get("startDate", "")), "%Y-%m-%d")
                end_date = time.strptime(str(data.get("endDate", "")), "%Y-%m-%d")
            except ValueError:
                self.send_json(422, {"error": "Sprint dates must use YYYY-MM-DD."}); return
            if not str(data.get("name", "")).strip() or end_date < start_date:
                self.send_json(422, {"error": "Sprint name and valid start/end dates are required."}); return
            state = stored_state() or {"users": [], "issues": [], "sprints": [], "releases": [], "activity": []}
            sprint = {"id": "SP-" + secrets.token_hex(4).upper(), "name": str(data["name"]).strip(), "startDate": data["startDate"], "endDate": data["endDate"], "goal": data.get("goal", ""), "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            state.setdefault("sprints", []).insert(0, sprint); write_state(state); self.send_json(201, {"sprint": sprint}); return
        if path == "/api/users":
            claims = self.require_user()
            if not claims: return
            if claims["role"] != "Admin":
                self.send_json(403, {"error": "Only an admin can create login accounts."}); return
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "User payload must be a JSON object."}); return
            username = str(data.get("username", "")).strip().lower()
            password = str(data.get("password", ""))
            person = data.get("user") or {}
            if not isinstance(person, dict): self.send_json(422, {"error": "User details must be a JSON object."}); return
            if not re.fullmatch(r"[a-z0-9._-]{3,32}", username):
                self.send_json(422, {"error": "Username must be 3–32 letters, numbers, dots, underscores, or hyphens."}); return
            if len(password) < 8:
                self.send_json(422, {"error": "Password must contain at least 8 characters."}); return
            if not isinstance(person.get("id"), str) or not person["id"].strip() or not person.get("name") or person.get("role") not in {"Admin", "Project Manager", "Developer", "Tester"}:
                self.send_json(422, {"error": "A name and valid role are required."}); return
            salt, digest = password_hash(password)
            try:
                with connect() as db:
                    db.execute("INSERT INTO accounts(username,salt,password_hash,user_id,role,display_name) VALUES(?,?,?,?,?,?)", (username, salt, digest, person["id"], person["role"], str(person["name"]).strip()))
                    state_row = db.execute("SELECT json FROM app_state WHERE id=1").fetchone()
                    state = json.loads(state_row["json"]) if state_row else None
                    if state is not None:
                        state.setdefault("users", []).append(person)
                        db.execute("UPDATE app_state SET json=?,updated_at=? WHERE id=1", (json.dumps(state, ensure_ascii=False), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
            except sqlite3.IntegrityError:
                self.send_json(409, {"error": "That username already exists."}); return
            self.send_json(201, {"user": person, "username": username}); return
        match = re.fullmatch(r"/api/issues/([^/]+)/attachments", path)
        if match:
            claims = self.require_user()
            if not claims: return
            issue_id = unquote(match.group(1)); filename = unquote(self.headers.get("X-Filename", "attachment"))[:220]
            state = stored_state() or {}
            item = next((i for i in state.get("issues", []) if i.get("id") == issue_id), None)
            if not item:
                self.send_json(404, {"error": "Issue not found."}); return
            try: data = self.read_body()
            except ValueError as exc: self.send_json(413, {"error": str(exc)}); return
            if not data or len(data) > 8 * 1024 * 1024:
                self.send_json(413, {"error": "Choose a file between 1 byte and 8 MB."}); return
            file_id = secrets.token_urlsafe(12); content_type = self.headers.get("Content-Type", "application/octet-stream")
            with connect() as db:
                db.execute("INSERT INTO attachments VALUES(?,?,?,?,?,?,?)", (file_id, issue_id, filename, content_type, len(data), data, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
            record_activity(state, claims, item, "uploaded attachment " + filename); write_state(state)
            self.send_json(201, {"id": file_id, "filename": filename, "size": len(data)}); return
        self.send_json(404, {"error": "API route not found."})

    def do_PUT(self):
        path = urlparse(self.path).path
        issue_match = re.fullmatch(r"/api/issues/([^/]+)", path)
        if issue_match:
            claims = self.require_user()
            if not claims: return
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "Issue update must be a JSON object."}); return
            state = stored_state() or {}
            item = next((i for i in state.get("issues", []) if i.get("id") == unquote(issue_match.group(1))), None)
            if not item: self.send_json(404, {"error": "Issue not found."}); return
            original = json.loads(json.dumps(state))
            allowed = {"title", "description", "type", "severity", "priority", "module", "workItemKind", "parentId", "referenceUrl", "businessImpact", "assigneeId", "sprintId"}
            item.update({k: v for k, v in data.items() if k in allowed})
            if not str(item.get("title", "")).strip() or not str(item.get("description", "")).strip():
                self.send_json(422, {"error": "Issue title and description are required."}); return
            error = validate_state(original, state, claims)
            if error: self.send_json(403 if "Only admins" in error else 422, {"error": error}); return
            record_activity(state, claims, item, "updated issue details")
            write_state(state); self.send_json(200, {"issue": item}); return
        sprint_match = re.fullmatch(r"/api/sprints/([^/]+)/issues", path)
        if sprint_match:
            claims = self.require_user()
            if not claims: return
            if claims["role"] not in ("Admin", "Project Manager"):
                self.send_json(403, {"error": "Only admins and project managers can assign sprint issues."}); return
            try: data = self.read_json()
            except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
            if not isinstance(data, dict): self.send_json(422, {"error": "Sprint assignment payload must be a JSON object."}); return
            state = stored_state() or {}; sprint_id = unquote(sprint_match.group(1))
            if not any(s.get("id") == sprint_id for s in state.get("sprints", [])):
                self.send_json(404, {"error": "Sprint not found."}); return
            ids = data.get("issueIds", [])
            if not isinstance(ids, list): self.send_json(422, {"error": "issueIds must be an array."}); return
            known_ids = {item.get("id") for item in state.get("issues", [])}
            if any(not isinstance(issue_id, str) or issue_id not in known_ids for issue_id in ids):
                self.send_json(422, {"error": "Every assigned issue must exist."}); return
            changed = []
            for item in state.get("issues", []):
                if item.get("id") in ids and item.get("sprintId") != sprint_id:
                    item["sprintId"] = sprint_id; record_activity(state, claims, item, "added this issue to the sprint"); changed.append(item["id"])
            write_state(state); self.send_json(200, {"assigned": changed}); return
        if path != "/api/state":
            self.send_json(404, {"error": "API route not found."}); return
        claims = self.require_user()
        if not claims: return
        try: new = self.read_json()
        except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
        if not isinstance(new, dict): self.send_json(422, {"error": "State payload must be a JSON object."}); return
        old = stored_state(); error = validate_state(old, new, claims)
        if error:
            self.send_json(403 if "Only admins" in error else 422, {"error": error}); return
        write_state(new)
        self.send_json(200, {"ok": True})

    def do_DELETE(self):
        match = re.fullmatch(r"/api/issues/([^/]+)", urlparse(self.path).path)
        if not match:
            self.send_json(404, {"error": "API route not found."}); return
        claims = self.require_user()
        if not claims: return
        if claims["role"] not in ("Admin", "Project Manager"):
            self.send_json(403, {"error": "Only admins and project managers can delete issues."}); return
        issue_id = unquote(match.group(1))
        state = stored_state() or {}
        item = next((i for i in state.get("issues", []) if i.get("id") == issue_id), None)
        if not item:
            self.send_json(404, {"error": "Issue not found."}); return
        state["issues"] = [i for i in state.get("issues", []) if i.get("id") != issue_id]
        for issue in state["issues"]:
            if issue.get("parentId") == issue_id:
                issue["parentId"] = ""
        for release in state.get("releases", []):
            release["issueIds"] = [ref for ref in release.get("issueIds", []) if ref != issue_id]
        state.setdefault("activity", []).insert(0, {"id": secrets.token_hex(5), "userId": claims["uid"], "text": "deleted issue " + issue_id, "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        with connect() as db:
            db.execute("DELETE FROM attachments WHERE issue_id=?", (issue_id,))
        write_state(state)
        self.send_json(200, {"deleted": issue_id})

    def do_PATCH(self):
        match = re.fullmatch(r"/api/issues/([^/]+)/status", urlparse(self.path).path)
        if not match:
            self.send_json(404, {"error": "API route not found."}); return
        claims = self.require_user()
        if not claims: return
        try: data = self.read_json()
        except ValueError as exc: self.send_json(400, {"error": str(exc)}); return
        if not isinstance(data, dict): self.send_json(422, {"error": "Status payload must be a JSON object."}); return
        state = stored_state() or {}; item = next((i for i in state.get("issues", []) if i.get("id") == unquote(match.group(1))), None)
        if not item: self.send_json(404, {"error": "Issue not found."}); return
        destination = data.get("status")
        if destination not in FLOW.get(item.get("status"), set()):
            self.send_json(422, {"error": "Invalid status transition from " + str(item.get("status")) + " to " + str(destination) + "."}); return
        previous = item["status"]; item["status"] = destination
        if destination in ("Resolved", "Closed"):
            item["resolutionAt"] = item.get("resolutionAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        elif previous in ("Resolved", "Closed"):
            item.pop("resolutionAt", None)
        record_activity(state, claims, item, "moved this issue from " + previous + " to " + destination); write_state(state)
        self.send_json(200, {"issue": item})

    def do_OPTIONS(self):
        self.send_response(204); self.send_header("Allow", "GET, POST, PUT, PATCH, DELETE, OPTIONS"); self.end_headers()

    def serve_static(self, requested: str):
        target = (ROOT / ("index.html" if requested in ("", "/") else requested.lstrip("/"))).resolve()
        if ROOT not in target.parents and target != ROOT:
            self.send_json(403, {"error": "Forbidden."}); return
        if not target.is_file():
            self.send_json(404, {"error": "File not found."}); return
        body = target.read_bytes(); mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200); self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") or "javascript" in mime else "")); self.send_header("Content-Length", str(len(body))); self.security_headers(); self.end_headers(); self.wfile.write(body)


if __name__ == "__main__":
    initialize()
    host = os.environ.get("BUGFLOW_HOST", "127.0.0.1")
    port = int(os.environ.get("BUGFLOW_PORT", "8080"))
    server = ThreadingHTTPServer((host, port), Handler)
    print("BugFlow serving at http://%s:%s" % (host, port))
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

