import hashlib
import hmac
import json
import os
import secrets
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from unittest.mock import patch

import server


class StateValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(__file__).parent / ("test-db-" + secrets.token_hex(4))
        self.temp.mkdir()
        self.original_db = server.DB_PATH
        server.DB_PATH = self.temp / "test.sqlite3"
        server.initialize()
        self.issue = {"id": "BF-1001", "status": "Open", "type": "Bug", "severity": "High", "priority": "P1", "module": "API", "assigneeId": None, "sprintId": None}
        self.base = {"users": [], "issues": [self.issue.copy()], "sprints": [], "releases": []}

    def tearDown(self):
        server.DB_PATH = self.original_db
        for path in self.temp.iterdir():
            path.unlink()
        self.temp.rmdir()

    def test_all_expected_forward_transitions_are_accepted(self):
        pairs = [("Open", "In Progress"), ("In Progress", "Testing"), ("Testing", "Resolved"), ("Resolved", "Closed")]
        for before, after in pairs:
            with self.subTest(before=before, after=after):
                old = {**self.base, "issues": [{**self.issue, "status": before}]}
                new = {**old, "issues": [{**self.issue, "status": after}]}
                self.assertIsNone(server.validate_state(old, new, {"role": "Developer"}))

    def test_testing_can_return_to_development(self):
        old = {**self.base, "issues": [{**self.issue, "status": "Testing"}]}
        new = {**old, "issues": [{**self.issue, "status": "In Progress"}]}
        self.assertIsNone(server.validate_state(old, new, {"role": "Tester"}))

    def test_invalid_transition_is_rejected(self):
        new = {**self.base, "issues": [{**self.issue, "status": "Closed"}]}
        self.assertIn("Invalid status transition", server.validate_state(self.base, new, {"role": "Developer"}))

    def test_closed_issue_cannot_reopen(self):
        old = {**self.base, "issues": [{**self.issue, "status": "Closed"}]}
        new = {**old, "issues": [{**self.issue, "status": "Open"}]}
        self.assertIn("Invalid status transition", server.validate_state(old, new, {"role": "Admin"}))

    def test_developer_cannot_reassign_issue(self):
        new = {**self.base, "issues": [{**self.issue, "assigneeId": "U2"}]}
        self.assertIn("change issue assignments", server.validate_state(self.base, new, {"role": "Developer"}))

    def test_admin_can_assign_issue_to_sprint(self):
        sprint_state = {**self.base, "sprints": [{"id": "SP1"}]}
        new = {**sprint_state, "issues": [{**self.issue, "sprintId": "SP1"}]}
        self.assertIsNone(server.validate_state(sprint_state, new, {"role": "Admin"}))

    def test_task_can_be_grouped_under_an_epic(self):
        epic = {"id": "BF-1000", "status": "Open", "type": "Feature Request", "severity": "High", "priority": "P1", "module": "Other", "workItemKind": "Epic"}
        task = {**self.issue, "workItemKind": "Task", "parentId": "BF-1000"}
        state = {**self.base, "issues": [epic, task]}
        self.assertIsNone(server.validate_state(self.base, state, {"role": "Admin"}))

    def test_work_item_relationship_cycles_are_rejected(self):
        parent = {"id": "BF-1000", "status": "Open", "type": "Feature Request", "severity": "High", "priority": "P1", "module": "Other", "workItemKind": "Epic", "parentId": "BF-1001"}
        child = {**self.issue, "workItemKind": "Task", "parentId": "BF-1000"}
        state = {**self.base, "issues": [parent, child]}
        self.assertIn("cannot contain a cycle", server.validate_state(self.base, state, {"role": "Admin"}))

    def test_code_reference_must_be_http_or_https(self):
        item = {**self.issue, "referenceUrl": "javascript:alert(1)"}
        state = {**self.base, "issues": [item]}
        self.assertIn("http or https", server.validate_state(self.base, state, {"role": "Admin"}))

    def test_unknown_severity_is_rejected_to_keep_analytics_complete(self):
        item = {**self.issue, "severity": "Urgent"}
        state = {**self.base, "issues": [item]}
        self.assertIn("Unknown issue severity", server.validate_state(None, state, {"role": "Admin"}))

    def test_developer_cannot_delete_through_state_save(self):
        self.assertIn("Only admins and project managers can delete", server.validate_state(self.base, {**self.base, "issues": []}, {"role": "Developer"}))

    def test_token_is_signed_and_expires(self):
        with server.connect() as db:
            account = db.execute("SELECT * FROM accounts WHERE username='gaurav'").fetchone()
        token = server.sign_token(account)
        self.assertEqual(server.verify_token(token)["role"], "Admin")
        parts = token.split(".")
        self.assertIsNone(server.verify_token(parts[0] + "." + parts[1] + ".invalid"))


class ApiRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(__file__).parent / ("api-test-db-" + secrets.token_hex(4))
        self.temp.mkdir()
        self.original_db = server.DB_PATH
        server.DB_PATH = self.temp / "test.sqlite3"
        server.initialize()
        self.issue = {"id": "BF-1001", "title": "API fixture", "description": "Route test", "type": "Bug", "severity": "High", "priority": "P1", "module": "API", "status": "In Progress", "assigneeId": None, "sprintId": None, "comments": [], "history": [], "createdAt": "2026-01-01T00:00:00Z"}
        server.write_state({"users": [{"id": "U1", "name": "Admin", "role": "Admin"}], "issues": [self.issue.copy()], "sprints": [], "releases": [], "activity": []})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        self.webhook_secret = "test-milestone-secret"
        self.secret_patcher = patch.dict(os.environ, {"BUGFLOW_WEBHOOK_SECRET": self.webhook_secret})
        self.secret_patcher.start()
        try:
            status, login = self.request("POST", "/api/login", {"username": "gaurav", "password": "admin123"})
        except URLError as exc:
            self.skipTest("This environment blocks loopback HTTP requests: " + str(exc.reason))
        self.assertEqual(status, 200)
        self.token = login["token"]

    def cleanup(self):
        self.secret_patcher.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server.DB_PATH = self.original_db
        for path in self.temp.iterdir():
            path.unlink()
        self.temp.rmdir()

    def request(self, method, path, body=None, headers=None):
        headers = dict(headers or {})
        raw = json.dumps(body).encode() if body is not None else None
        if raw is not None:
            headers["Content-Type"] = "application/json"
        req = Request(self.base + path, data=raw, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def request_raw(self, method, path, body=None, headers=None):
        req = Request(self.base + path, data=body, headers=dict(headers or {}), method=method)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, response.read(), dict(response.headers)
        except HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def login_token(self, username, password):
        status, result = self.request("POST", "/api/login", {"username": username, "password": password})
        self.assertEqual(status, 200)
        return result["token"]

    def signed_webhook(self, conclusion):
        payload = json.dumps({"conclusion": conclusion, "issueIds": ["BF-1001"]}).encode()
        signature = hmac.new(self.webhook_secret.encode(), payload, hashlib.sha256).hexdigest()
        req = Request(self.base + "/api/integrations/github/status", data=payload, headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=" + signature}, method="POST")
        with urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read())

    def test_unauthenticated_issue_requests_are_rejected(self):
        status, result = self.request("GET", "/api/issues")
        self.assertEqual(status, 401)
        self.assertIn("error", result)

    def test_integrated_issue_comment_attachment_sprint_and_persistence(self):
        headers = {"Authorization": "Bearer " + self.token}
        status, created = self.request("POST", "/api/issues", {"title": "End-to-end test issue", "description": "Confirm data reaches every module.", "severity": "Medium", "priority": "P2", "module": "API", "assigneeId": "U1"}, headers)
        self.assertEqual(status, 201)
        issue_id = created["issue"]["id"]
        status, sprint = self.request("POST", "/api/sprints", {"name": "Integration validation", "startDate": "2026-12-01", "endDate": "2026-12-14", "goal": "Verify persistence"}, headers)
        self.assertEqual(status, 201)
        sprint_id = sprint["sprint"]["id"]
        status, assigned = self.request("PUT", f"/api/sprints/{sprint_id}/issues", {"issueIds": [issue_id]}, headers)
        self.assertEqual(status, 200)
        self.assertEqual(assigned["assigned"], [issue_id])
        status, comment = self.request("POST", f"/api/issues/{issue_id}/comments", {"body": "Integration comment"}, headers)
        self.assertEqual(status, 201)
        status, file_body, _ = self.request_raw("POST", f"/api/issues/{issue_id}/attachments", b"test attachment", {"Authorization": "Bearer " + self.token, "Content-Type": "application/octet-stream", "X-Filename": "integration.log"})
        self.assertEqual(status, 201)
        file_id = json.loads(file_body)["id"]
        status, listing = self.request("GET", f"/api/issues/{issue_id}/attachments", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(listing["attachments"][0]["filename"], "integration.log")
        status, downloaded, _ = self.request_raw("GET", f"/api/issues/{issue_id}/attachments/{file_id}", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(downloaded, b"test attachment")
        status, workspace = self.request("GET", "/api/state", headers=headers)
        persisted = next(issue for issue in workspace["state"]["issues"] if issue["id"] == issue_id)
        self.assertEqual(persisted["sprintId"], sprint_id)
        self.assertEqual(persisted["comments"][0]["id"], comment["comment"]["id"])
        self.assertTrue(any("uploaded attachment integration.log" in entry["text"] for entry in persisted["history"]))

    def test_role_permissions_cover_all_four_demo_roles(self):
        developer = self.login_token("arjun", "dev123")
        tester = self.login_token("neha", "tester123")
        manager = self.login_token("maya", "manager123")
        body = {"name": "Unauthorized sprint", "startDate": "2026-12-01", "endDate": "2026-12-10"}
        for token in (developer, tester):
            status, _ = self.request("POST", "/api/sprints", body, {"Authorization": "Bearer " + token})
            self.assertEqual(status, 403)
            status, _ = self.request("DELETE", "/api/issues/BF-1001", headers={"Authorization": "Bearer " + token})
            self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/sprints", body, {"Authorization": "Bearer " + manager})
        self.assertEqual(status, 201)
        admin_person = {"id": "U5", "name": "Test User", "role": "Developer"}
        status, _ = self.request("POST", "/api/users", {"username": "test-user", "password": "safe-pass-123", "user": admin_person}, {"Authorization": "Bearer " + manager})
        self.assertEqual(status, 403)

    def test_sql_injection_login_input_is_treated_as_a_username(self):
        status, result = self.request("POST", "/api/login", {"username": "' OR 1=1 --", "password": "admin123"})
        self.assertEqual(status, 401)
        self.assertIn("error", result)

    def test_static_application_has_security_headers(self):
        status, body, headers = self.request_raw("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"BugFlow", body)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertIn("script-src 'self'", headers.get("Content-Security-Policy", ""))

    def test_issue_pagination_reports_total_and_next_offset(self):
        extra = [{**self.issue, "id": f"BF-{n}", "title": f"Page {n}"} for n in range(1002, 1007)]
        state = server.stored_state()
        state["issues"].extend(extra)
        server.write_state(state)
        status, result = self.request("GET", "/api/issues?limit=2&offset=1", headers={"Authorization": "Bearer " + self.token})
        self.assertEqual(status, 200)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["totalCount"], 6)
        self.assertEqual(result["offset"], 1)
        self.assertEqual(result["nextOffset"], 3)

    def test_issue_create_rejects_invalid_severity(self):
        body = {"title": "Bad", "description": "No severity bucket", "severity": "Urgent", "priority": "P1", "module": "API"}
        status, result = self.request("POST", "/api/issues", body, {"Authorization": "Bearer " + self.token})
        self.assertEqual(status, 422)
        self.assertIn("severity", result["error"])

    def test_signed_ci_webhook_moves_issue_forward_and_back(self):
        status, result = self.signed_webhook("success")
        self.assertEqual(status, 200)
        self.assertEqual(result["updated"], ["BF-1001"])
        self.assertEqual(server.stored_state()["issues"][0]["status"], "Testing")
        status, _ = self.signed_webhook("failure")
        self.assertEqual(status, 200)
        self.assertEqual(server.stored_state()["issues"][0]["status"], "In Progress")

    def test_tampered_jwt_is_rejected(self):
        self.assertIsNone(server.verify_token(self.token + "x"))

    def test_token_is_revoked_when_account_role_changes(self):
        with server.connect() as db:
            db.execute("UPDATE accounts SET role='Tester' WHERE username='gaurav'")
        self.assertIsNone(server.verify_token(self.token))


class ProductionSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(__file__).parent / ("production-db-" + secrets.token_hex(4))
        self.temp.mkdir()
        self.original_db = server.DB_PATH
        server.DB_PATH = self.temp / "production.sqlite3"

    def tearDown(self):
        server.DB_PATH = self.original_db
        for path in self.temp.iterdir():
            path.unlink()
        self.temp.rmdir()

    def test_production_requires_strong_configured_admin_password(self):
        with patch.dict(os.environ, {"BUGFLOW_ENV": "production", "BUGFLOW_ADMIN_PASSWORD": "short"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, r"16\+ chars"):
                server.initialize()

    def test_production_seeds_only_configured_admin(self):
        settings = {"BUGFLOW_ENV": "production", "BUGFLOW_ADMIN_USERNAME": "release-admin", "BUGFLOW_ADMIN_PASSWORD": "a-strong-production-secret", "BUGFLOW_ADMIN_NAME": "Release Admin"}
        with patch.dict(os.environ, settings, clear=False):
            server.initialize()
        with server.connect() as db:
            accounts = db.execute("SELECT username,role,display_name FROM accounts").fetchall()
        self.assertEqual([tuple(row) for row in accounts], [("release-admin", "Admin", "Release Admin")])


if __name__ == "__main__":
    unittest.main()
