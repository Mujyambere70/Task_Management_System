"""Tests of the launch part of TaskFlow 1.4: rules with several conditions and actions, scheduled rules, Slack and
Telegram retries, the weekly administrator report, sign-in with six providers, share links and embeds, dynamic QR
codes, board changes made offline, due dates pushed into Google Calendar / Outlook, SCIM 2.0, the OpenAPI file and
clients, the estimate that knows each person, the file move tool, the live-update poller and browser caching."""

import json
import os
import re
import sys
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from support import Base
from test_v4 import ADMIN, FakeWeb, Resp, V4, day, jwks, jwt, make_key

TODAY = date.today()
MONDAY = TODAY - timedelta(days=TODAY.weekday())


class Launch(V4):
    def member(self, email="anna@taskflow.demo"):
        return self.uid(email)

    def label(self, name="urgent-fix"):
        with self.store.db() as con:
            return con.execute("INSERT INTO labels (workspace_id, name, color, created_at) VALUES (?,?,?,?)",
                               (self.ws, name, "#e5484d", "2026-01-01 00:00:00")).lastrowid

    def late(self, title, days):
        """A task that was due some days ago (the form does not allow a past date)."""
        tid = self.task(title)
        with self.store.db() as con:
            con.execute("UPDATE tasks SET due_date = ? WHERE id = ?", (day(-days), tid))
        return tid

    def t(self, tid):
        return self.store.task(tid, ws=self.ws)


# ====================================================================== rules
class TestRules(Launch):
    def test_two_conditions_and_three_actions(self):
        anna, lb = self.member(), self.label()
        self.post("/workspace/tools/automations", {
            "name": "Urgent bugs", "trigger_kind": "task_created", "project_id": "",
            "cond_field": ["priority", "title_has"], "cond_value": ["urgent", "bug"],
            "action_kind": ["assign", "label", "due_in"], "action_value": [str(anna), str(lb), "1"]})
        rule = [r for r in self.store.automations(self.ws) if r["name"] == "Urgent bugs"][0]
        self.assertEqual(len(self.store.rule_actions(rule)), 3)
        self.assertEqual(self.store.rule_conditions(rule), [("priority", "urgent"), ("title_has", "bug")])
        hit = self.task("Login bug on phones", priority="urgent")
        miss1 = self.task("Login bug on tablets", priority="low")             # priority does not match
        miss2 = self.task("New login page", priority="urgent")                # title does not match
        t = self.t(hit)
        self.assertEqual(t["assignee_id"], anna)
        self.assertEqual(t["due_date"], day(1))
        self.assertIn(lb, [x["id"] for x in self.store.task_labels([hit])[hit]])
        self.assertIsNone(self.t(miss1)["assignee_id"])
        self.assertIsNone(self.t(miss2)["assignee_id"])
        self.assertEqual([r for r in self.store.automations(self.ws) if r["name"] == "Urgent bugs"][0]["runs"], 1)

    def test_old_single_action_rules_still_work(self):
        anna = self.member()
        self.post("/workspace/tools/automations", {"name": "Old style", "trigger_kind": "task_created",
                                                   "action_kind": "assign", "action_value": str(anna)})
        self.assertEqual(self.t(self.task("Anything at all"))["assignee_id"], anna)

    def test_bad_condition_and_too_many_actions(self):
        with self.assertRaisesRegex(Exception, "priority"):
            self.store.save_automation(self.me, self.ws, {"trigger_kind": "task_created", "cond_field": ["priority"],
                                                          "cond_value": ["giant"], "action_kind": ["priority"],
                                                          "action_value": ["high"]})
        with self.assertRaisesRegex(Exception, "at most 5"):
            self.store.save_automation(self.me, self.ws, {"trigger_kind": "task_created",
                                                          "action_kind": ["priority"] * 6, "action_value": ["high"] * 6})

    def test_moved_rule_cannot_move(self):
        with self.assertRaisesRegex(Exception, "never stop"):
            self.store.save_automation(self.me, self.ws, {"trigger_kind": "moved_to", "trigger_value": "review",
                                                          "action_kind": ["priority", "status"],
                                                          "action_value": ["high", "done"]})

    def test_scheduled_rule_runs_once_on_its_day(self):
        old = self.late("Forgotten report", 3)
        fresh = self.task("Fresh report", due_date=day(9))
        rid = self.store.save_automation(self.me, self.ws, {"name": "Overdue up", "trigger_kind": "scheduled",
                                                            "schedule": "daily", "cond_field": ["overdue"],
                                                            "cond_value": [""], "action_kind": ["priority"],
                                                            "action_value": ["urgent"]})
        n = self.store.run_scheduled_rules(TODAY)
        self.assertGreaterEqual(n, 1)
        self.assertEqual(self.t(old)["priority"], "urgent")
        self.assertEqual(self.t(fresh)["priority"], "medium")
        with self.store.db() as con:
            con.execute("UPDATE tasks SET priority = 'low' WHERE id = ?", (old,))
        self.assertEqual(self.store.run_scheduled_rules(TODAY), 0)                # already ran today
        self.assertEqual(self.t(old)["priority"], "low")
        r = [x for x in self.store.automations(self.ws) if x["id"] == rid][0]
        self.assertEqual(r["last_run"], TODAY.isoformat())

    def test_weekday_rule_waits_for_its_day(self):
        other = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[(TODAY.weekday() + 1) % 7]
        tid = self.late("Wait for the day", 1)
        self.store.save_automation(self.me, self.ws, {"trigger_kind": "scheduled", "schedule": other,
                                                      "cond_field": ["overdue"], "action_kind": ["priority"],
                                                      "action_value": ["urgent"]})
        self.store.run_scheduled_rules(TODAY)
        self.assertEqual(self.t(tid)["priority"], "medium")

    def test_run_now_button(self):
        tid = self.task("Nobody has this", due_date=day(1))
        rid = self.store.save_automation(self.me, self.ws, {"trigger_kind": "scheduled", "schedule": "mon",
                                                            "cond_field": ["unassigned", "due_within"],
                                                            "cond_value": ["", "2"], "action_kind": ["assign"],
                                                            "action_value": [str(self.me)]})
        r = self.post("/workspace/tools/automations", {"action": "run", "rule_id": rid})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.t(tid)["assignee_id"], self.me)

    def test_rules_page_shows_new_form(self):
        html = self.html("/workspace/tools/automations")
        for text in ("On a schedule", "Add a condition", "Add an action", "cond_field"):
            self.assertIn(text, html)


# ====================================================================== Slack and Telegram with retries
class TestChatRetries(Launch):
    def setUp(self):
        super().setUp()
        self.store.env["TELEGRAM_BOT_TOKEN"] = "123:secret-token"
        self.store.save_chat_settings(self.me, self.ws, "https://hooks.slack.com/services/T0001/B0001/abcdefghijklmnop",
                                      "-1001234567890")

    def chat_rows(self):
        return [o for o in self.store.outbox(50) if o["channel"] in ("slack", "telegram")]

    def test_failure_is_tried_again_later(self):
        self.web.routes = [("https://api.telegram.org", 502, b""), ("https://hooks.slack.com", 200, b"ok")]
        self.task("Chat with retries")
        rows = {o["channel"]: o for o in self.chat_rows()}
        self.assertEqual(rows["slack"]["status"], "sent")
        tg = rows["telegram"]
        self.assertIn("try 1 of 5", tg["status"])
        self.assertNotIn("secret-token", tg["status"])                      # the bot key never lands in the log
        self.web.routes = [("https://api.telegram.org", 200, b"{}")]
        with self.store.db() as con:
            con.execute("UPDATE outbox SET next_try = ? WHERE id = ?", ("2000-01-01 00:00:00", tg["id"]))
        self.store.retry_outbox()
        self.assertEqual([o for o in self.chat_rows() if o["id"] == tg["id"]][0]["status"], "sent")

    def test_gives_up_after_five_tries(self):
        self.web.routes = [("https://api.telegram.org", 500, b""), ("https://hooks.slack.com", 200, b"ok")]
        self.task("Never arrives")
        tg = [o for o in self.chat_rows() if o["channel"] == "telegram"][0]
        for _ in range(6):
            with self.store.db() as con:
                con.execute("UPDATE outbox SET next_try = NULL WHERE id = ?", (tg["id"],))
            self.store.retry_outbox()
        row = [o for o in self.chat_rows() if o["id"] == tg["id"]][0]
        self.assertIn("gave up after 5 tries", row["status"])
        self.assertEqual(row["attempts"], 5)

    def test_without_bot_key_it_waits(self):
        self.store.env.pop("TELEGRAM_BOT_TOKEN")
        self.task("No key yet")
        tg = [o for o in self.chat_rows() if o["channel"] == "telegram"][0]
        self.assertIn("TELEGRAM_BOT_TOKEN is not set", tg["status"])


# ====================================================================== weekly report
class TestAdminReport(Launch):
    def test_report_numbers_and_text(self):
        self.task("Counted in the report")
        rep = self.store.admin_report()
        self.assertGreaterEqual(rep["tasks_created"], 1)
        self.assertGreater(rep["people"], 3)
        subject, text = self.store.admin_report_text()
        self.assertEqual(subject, "TaskFlow weekly report")
        self.assertIn("Busiest workspaces", text)

    def test_demo_admins_get_nothing(self):
        self.assertEqual(self.store.send_admin_report(MONDAY, force=True), 0)
        self.assertEqual(self.mail.sent, [])

    def test_monday_once_to_real_admin(self):
        with self.store.db() as con:
            con.execute("UPDATE users SET email = 'boss@company.com' WHERE email = ?", (ADMIN,))
        self.assertEqual(self.store.send_admin_report(MONDAY + timedelta(days=1)), 0)      # not Monday
        self.assertEqual(self.store.send_admin_report(MONDAY), 1)
        self.assertEqual(self.store.send_admin_report(MONDAY), 0)                          # once a week
        self.assertEqual(self.mail.sent[-1][0], "boss@company.com")

    def test_can_be_switched_off(self):
        with self.store.db() as con:
            con.execute("UPDATE users SET email = 'boss@company.com' WHERE email = ?", (ADMIN,))
        self.store.save_site(self.me, dict(self.store.site(), admin_report=""))
        self.assertEqual(self.store.send_admin_report(MONDAY), 0)

    def test_telegram_copy(self):
        self.store.env.update({"TELEGRAM_BOT_TOKEN": "1:x", "ADMIN_TELEGRAM_CHAT": "-100777"})
        self.assertEqual(self.store.send_admin_report(MONDAY, force=True), 1)
        self.assertTrue(any("api.telegram.org" in r.full_url for r in self.web.calls))

    def test_page(self):
        html = self.html("/admin/report")
        self.assertIn("Busiest workspaces", html)
        r = self.post("/admin/report")
        self.assertEqual(r.status_code, 302)


# ====================================================================== sign-in with six providers
class TestMoreProviders(Base):
    env = {"GITHUB_CLIENT_ID": "gh-id", "GITHUB_CLIENT_SECRET": "gh-secret", "YANDEX_CLIENT_ID": "ya-id",
           "YANDEX_CLIENT_SECRET": "ya-secret", "FACEBOOK_CLIENT_ID": "fb", "FACEBOOK_CLIENT_SECRET": "fbs"}

    def go(self, provider, routes):
        self.store.http = FakeWeb(routes)
        r = self.c.get(f"/auth/sso/{provider}")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["Location"]).query))
        return self.c.get(f"/auth/sso/{provider}/callback?code=abc&state={q['state']}")

    def test_buttons(self):
        html = self.c.get("/login").get_data(as_text=True)
        for name in ("GitHub", "Yandex", "Facebook"):
            self.assertIn(name, html)

    def test_github_verified_email(self):
        r = self.go("github", [("https://github.com/login/oauth", 200, b'{"access_token": "t"}'),
                               ("https://api.github.com/user/emails", 200,
                                b'[{"email": "dev@company.example", "primary": true, "verified": true}]'),
                               ("https://api.github.com/user", 200, b'{"id": 42, "login": "devname", "name": "Dev Person"}')])
        self.assertEqual(r.status_code, 302)
        u = self.store.user_by_email("dev@company.example")
        self.assertEqual((u["sso_provider"], u["sso_subject"], u["name"]), ("github", "42", "Dev Person"))

    def test_github_unverified_email_refused(self):
        r = self.go("github", [("https://github.com/login/oauth", 200, b'{"access_token": "t"}'),
                               ("https://api.github.com/user/emails", 200,
                                b'[{"email": "anna@taskflow.demo", "primary": true, "verified": false}]'),
                               ("https://api.github.com/user", 200, b'{"id": 7, "login": "x"}')])
        self.assertEqual(r.headers["Location"], "/login")
        self.assertEqual(self.store.user_by_email("anna@taskflow.demo")["sso_provider"], "")

    def test_yandex(self):
        self.go("yandex", [("https://oauth.yandex.ru/token", 200, b'{"access_token": "t"}'),
                           ("https://login.yandex.ru/info", 200,
                            b'{"id": "9", "default_email": "ivan@company.example", "real_name": "Ivan Petrov"}')])
        self.assertEqual(self.store.user_by_email("ivan@company.example")["sso_provider"], "yandex")

    def test_apple_state_cookie_and_post(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        self.store.env.update({"APPLE_CLIENT_ID": "app.taskflow.web", "APPLE_TEAM_ID": "TEAM1", "APPLE_KEY_ID": "K1",
                               "APPLE_PRIVATE_KEY": pem})
        r = self.c.get("/auth/sso/apple")
        self.assertIn("tf_sso=", r.headers.get("Set-Cookie", ""))
        self.assertIn("SameSite=None", r.headers.get("Set-Cookie", ""))
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["Location"]).query))
        self.assertEqual(q["response_mode"], "form_post")
        # Apple posts back from its own site: no CSRF token, and the session cookie may be missing
        rsa = make_key()
        claims = {"iss": "https://appleid.apple.com", "aud": "app.taskflow.web", "sub": "apple-1",
                  "email": "maria@company.example", "email_verified": "true", "exp": time.time() + 600,
                  "nonce": q["nonce"]}
        self.store.http = FakeWeb([("https://appleid.apple.com/auth/token", 200,
                                    json.dumps({"id_token": jwt(rsa, claims)}).encode()),
                                   ("https://appleid.apple.com/auth/keys", 200, json.dumps(jwks(rsa)).encode())])
        with self.c.session_transaction() as s:
            s.pop("sso", None)
        r = self.c.post("/auth/sso/apple/callback", data={"code": "abc", "state": q["state"],
                                                          "user": '{"name": {"firstName": "Maria", "lastName": "Lopez"}}'})
        self.assertEqual(r.status_code, 302)
        self.assertNotEqual(r.headers["Location"], "/login")
        self.assertEqual(self.store.user_by_email("maria@company.example")["name"], "Maria Lopez")

    def test_post_only_for_apple(self):
        self.assertEqual(self.c.post("/auth/sso/github/callback", data={"code": "x"}).status_code, 404)


# ====================================================================== share links and embeds
class TestShareLinks(Launch):
    def test_task_link_shows_safe_fields(self):
        tid = self.task("Shared task title", description="Plan for the client")
        self.store.add_comment(self.me, self.ws, tid, "A private comment") if hasattr(self.store, "add_comment") else None
        sid, token = self.store.create_share(self.me, self.ws, "task", tid, "Hello client", "Client, Weekly ,client")
        visitor = self.app.test_client()
        r = visitor.get(f"/s/{token}")
        page = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Shared task title", page)
        self.assertIn("Hello client", page)
        self.assertNotIn("A private comment", page)
        self.assertNotIn("@taskflow.demo", page)
        self.assertEqual(r.headers["X-Robots-Tag"], "noindex")
        self.assertEqual(r.headers["X-Frame-Options"], "SAMEORIGIN")
        links = self.store.shares(self.ws)
        self.assertEqual(links[0]["tags"], "client,weekly")
        self.assertEqual(links[0]["views"], 1)

    def test_board_link_and_embed(self):
        _sid, token = self.store.create_share(self.me, self.ws, "board", 0, embed=True)
        _sid2, plain = self.store.create_share(self.me, self.ws, "board", 0)
        r = self.app.test_client().get(f"/embed/{token}")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("X-Frame-Options", r.headers)
        self.assertIn("frame-ancestors *", r.headers["Content-Security-Policy"])
        self.assertIn("In Progress", r.get_data(as_text=True))
        self.assertEqual(self.app.test_client().get(f"/embed/{plain}").status_code, 404)     # not allowed to embed

    def test_revoke_and_expiry(self):
        tid = self.task("Short lived")
        sid, token = self.store.create_share(self.me, self.ws, "task", tid, days=1)
        with self.store.db() as con:
            con.execute("UPDATE share_links SET expires_at = '2000-01-01 00:00:00' WHERE id = ?", (sid,))
        self.assertEqual(self.app.test_client().get(f"/s/{token}").status_code, 404)
        sid2, token2 = self.store.create_share(self.me, self.ws, "task", tid)
        self.post("/share", {"action": "revoke", "share_id": sid2})
        self.assertEqual(self.app.test_client().get(f"/s/{token2}").status_code, 404)

    def test_other_workspace_task_refused(self):
        other = self.store.tasks(self.second_ws())[0]["id"]
        with self.assertRaisesRegex(Exception, "not found"):
            self.store.create_share(self.me, self.ws, "task", other)

    def test_page_tag_filter_and_create(self):
        tid = self.task("Filter me")
        r = self.post("/share", {"kind": "task", "task_id": tid, "note": "n", "tags": "alpha", "days": "7"})
        self.assertEqual(r.status_code, 302)
        self.store.create_share(self.me, self.ws, "board", 0, tags="beta")
        html = self.html("/share?tag=alpha")
        self.assertIn("Filter me", html)
        self.assertIn("/s/", html)
        self.assertEqual(len(self.store.shares(self.ws, "beta")), 1)

    def test_too_many_tags(self):
        with self.assertRaisesRegex(Exception, "5 tags"):
            self.store.create_share(self.me, self.ws, "board", 0, tags="a,b,c,d,e,f")


# ====================================================================== dynamic QR codes
class TestQRCodes(Launch):
    def test_scan_counts_and_target_can_change(self):
        tid = self.task("Wall poster task")
        qid, code = self.store.create_qr(self.me, self.ws, "Office wall", "board", "0")
        r = self.c.get(f"/q/{code}")
        self.assertEqual((r.status_code, r.headers["Location"]), (302, "/board"))
        self.store.change_qr(self.me, self.ws, qid, "task", str(tid))
        self.assertEqual(self.c.get(f"/q/{code}").headers["Location"], f"/tasks/{tid}")
        q = self.store.qr_code(self.ws, qid)
        self.assertEqual((q["scans"], q["code"]), (2, code))                    # the printed code stays the same

    def test_visitor_and_share_code(self):
        _sid, token = self.store.create_share(self.me, self.ws, "board", 0)
        link = self.store.shares(self.ws)[0]["id"]
        _qid, code = self.store.create_qr(self.me, self.ws, "For the client", "share", str(link))
        visitor = self.app.test_client()
        self.assertEqual(visitor.get(f"/q/{code}").headers["Location"], f"/s/{token}")
        _q2, code2 = self.store.create_qr(self.me, self.ws, "Board only", "board", "0")
        self.assertIn("/login", visitor.get(f"/q/{code2}").headers["Location"])

    def test_switched_off_and_unknown(self):
        qid, code = self.store.create_qr(self.me, self.ws, "Old poster", "url", "https://example.com/menu")
        self.assertEqual(self.c.get(f"/q/{code}").headers["Location"], "https://example.com/menu")
        self.post("/qr", {"action": "toggle", "qr_id": qid})
        self.assertEqual(self.c.get(f"/q/{code}").status_code, 404)
        self.assertEqual(self.c.get("/q/nothing").status_code, 404)

    def test_only_https_addresses(self):
        for bad in ("http://example.com", "javascript:alert(1)", "ftp://x"):
            with self.assertRaises(Exception):
                self.store.create_qr(self.me, self.ws, "Bad", "url", bad)

    def test_images_and_page(self):
        qid, _code = self.store.create_qr(self.me, self.ws, "Poster", "join", "")
        svg = self.c.get(f"/qr/{qid}.svg")
        self.assertEqual(svg.mimetype, "image/svg+xml")
        self.assertIn(b"<svg", svg.data)
        png = self.c.get(f"/qr/{qid}.png?download=1")
        self.assertTrue(png.data.startswith(b"\x89PNG"))
        self.assertIn("attachment", png.headers["Content-Disposition"])
        self.assertIn("Poster", self.html("/qr"))
        self.assertEqual(self.app.test_client().get(f"/qr/{qid}.svg").status_code, 302)      # members only


# ====================================================================== offline board changes
class TestOfflineSync(Launch):
    def test_saved_and_conflict(self):
        a, b = self.task("Moved offline"), self.task("Changed by a teammate")
        before = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.store.set_status(self.me, self.ws, b, "review")                    # somebody else, after "before"
        r = self.post_json("/api/board/sync", {"changes": [
            {"task": a, "status": "in_progress", "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")},
            {"task": b, "status": "done", "at": before},
            {"task": 999999, "status": "done", "at": before},
            {"task": a, "status": "nonsense"}]})
        res = r.get_json()["results"]
        self.assertEqual([x["result"] for x in res], ["saved", "conflict", "error", "error"])
        self.assertEqual(self.t(a)["status"], "in_progress")
        self.assertEqual(self.t(b)["status"], "review")

    def test_needs_sign_in_and_token(self):
        self.assertIn(self.app.test_client().post("/api/board/sync", json={"changes": []}).status_code, (302, 400))
        self.assertEqual(self.c.post("/api/board/sync", json={"changes": []}).status_code, 400)       # no CSRF

    def test_service_worker_keeps_board(self):
        with self.c.get("/sw.js") as response:
            sw = response.get_data(as_text=True)
        self.assertIn("taskflow-board", sw)
        self.assertIn("'/board'", sw)
        self.assertIn("offlineBadge", self.html("/board"))


# ====================================================================== Google Calendar / Outlook
class TestCalendarPush(Launch):
    env = {"GOOGLE_CLIENT_ID": "g-id", "GOOGLE_CLIENT_SECRET": "g-secret", "MICROSOFT_CLIENT_ID": "m-id",
           "MICROSOFT_CLIENT_SECRET": "m-secret", "SECRET_KEY": "test-secret"}

    def connect(self, provider="google"):
        r = self.c.get(f"/calendar/connect/{provider}")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["Location"]).query))
        self.web.routes = [("https://oauth2.googleapis.com/token", 200,
                            b'{"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600}'),
                           ("https://login.microsoftonline.com", 200,
                            b'{"access_token": "at-m", "refresh_token": "rt-m", "expires_in": 3600}'),
                           ("https://www.googleapis.com/calendar", 200, b'{"id": "ev-1"}'),
                           ("https://graph.microsoft.com", 200, b'{"id": "ev-m"}')]
        return q, self.c.get(f"/calendar/connect/{provider}/callback?code=c0de&state={q['state']}")

    def test_consent_and_first_push(self):
        mine = self.task("Pushed to Google", assignee_id=self.me, due_date=day(3))
        q, r = self.connect()
        self.assertEqual(q["scope"], "https://www.googleapis.com/auth/calendar.events")
        self.assertEqual(q["access_type"], "offline")
        self.assertEqual(r.status_code, 302)
        posts = [x for x in self.web.calls if x.get_method() == "POST" and "calendar/v3" in x.full_url]
        bodies = [json.loads(x.data) for x in posts]
        ev = [b for b in bodies if b["summary"] == "Pushed to Google"][0]
        self.assertEqual(ev["start"], {"date": day(3)})
        self.assertEqual(ev["end"], {"date": day(4)})
        self.assertEqual(posts[0].get_header("Authorization"), "Bearer at-1")
        with self.store.db() as con:
            row = con.execute("SELECT access_token, refresh_token FROM calendar_links").fetchone()
        self.assertNotIn("at-1", row[0])                                     # tokens are kept encrypted
        self.assertNotIn("rt-1", row[1])
        self.assertTrue(any(e["task_id"] == mine for e in self.events()))

    def events(self):
        with self.store.db() as con:
            return [dict(r) for r in con.execute("SELECT * FROM calendar_events")]

    def test_change_and_remove(self):
        mine = self.task("Will move", assignee_id=self.me, due_date=day(2))
        self.connect()
        self.web.calls.clear()
        with self.store.db() as con:
            con.execute("UPDATE tasks SET due_date = ? WHERE id = ?", (day(6), mine))
        self.store.push_calendar(self.me, "google")
        self.assertTrue(any(x.get_method() == "PATCH" for x in self.web.calls))
        self.web.calls.clear()
        self.store.set_status(self.me, self.ws, mine, "done")
        res = self.store.push_calendar(self.me, "google")
        self.assertGreaterEqual(res["removed"], 1)
        self.assertTrue(any(x.get_method() == "DELETE" and x.full_url.endswith("/ev-1") for x in self.web.calls))
        self.assertFalse(any(e["task_id"] == mine for e in self.events()))

    def test_refresh_when_expired(self):
        self.task("Needs a new token", assignee_id=self.me, due_date=day(2))
        self.connect()
        with self.store.db() as con:
            con.execute("UPDATE calendar_links SET expires_at = '2000-01-01 00:00:00'")
        self.web.calls.clear()
        self.task("Another one", assignee_id=self.me, due_date=day(1))
        self.store.push_calendar(self.me, "google")
        token_calls = [x for x in self.web.calls if "oauth2.googleapis.com/token" in x.full_url]
        self.assertIn("grant_type=refresh_token", token_calls[0].data.decode())
        self.assertIn("refresh_token=rt-1", token_calls[0].data.decode())

    def test_outlook_all_day_event(self):
        self.task("For Outlook", assignee_id=self.me, due_date=day(5))
        q, _r = self.connect("microsoft")
        self.assertIn("Calendars.ReadWrite", q["scope"])
        body = [json.loads(x.data) for x in self.web.calls if "graph.microsoft.com" in x.full_url and x.data]
        ev = [b for b in body if b["subject"] == "For Outlook"][0]
        self.assertTrue(ev["isAllDay"])
        self.assertEqual(ev["start"]["dateTime"], f"{day(5)}T00:00:00")

    def test_wrong_state_and_page(self):
        self.c.get("/calendar/connect/google")
        r = self.c.get("/calendar/connect/google/callback?code=x&state=forged")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.store.calendar_links(self.me), [])
        html = self.html("/calendar/import")
        self.assertIn("Connect Google Calendar", html)
        self.assertIn("Connect Outlook", html)

    def test_disconnect(self):
        self.task("x" * 5, assignee_id=self.me, due_date=day(2))
        self.connect()
        self.post("/calendar/disconnect/google")
        self.assertEqual(self.store.calendar_links(self.me), [])
        self.assertEqual(self.events(), [])


# ====================================================================== SCIM 2.0
class TestSCIM(Launch):
    def setUp(self):
        super().setUp()
        self.key = self.store.create_scim_key(self.me, self.ws)
        self.h = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/scim+json"}

    def scim(self, method, path, body=None):
        return self.app.test_client().open("/scim/v2" + path, method=method, headers=self.h,
                                           data=json.dumps(body) if body is not None else None)

    def test_key_needed(self):
        r = self.app.test_client().get("/scim/v2/Users", headers={"Authorization": "Bearer scim_wrong"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["schemas"], ["urn:ietf:params:scim:api:messages:2.0:Error"])
        self.assertEqual(self.app.test_client().get("/scim/v2/Users").status_code, 401)

    def test_create_find_switch_off_and_delete(self):
        r = self.scim("POST", "/Users", {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
                                         "userName": "Lena.Novak@Company.example", "externalId": "okta-1",
                                         "name": {"givenName": "Lena", "familyName": "Novak"}, "active": True})
        self.assertEqual(r.status_code, 201)
        u = r.get_json()
        self.assertEqual((u["userName"], u["displayName"], u["active"]), ("lena.novak@company.example", "Lena Novak", True))
        uid = int(u["id"])
        self.assertEqual(self.store.member_role(self.ws, uid), "member")
        self.assertEqual(self.scim("POST", "/Users", {"userName": "lena.novak@company.example"}).status_code, 409)
        found = self.scim("GET", '/Users?filter=userName eq "lena.novak@company.example"').get_json()
        self.assertEqual(found["totalResults"], 1)
        self.assertEqual(self.scim("GET", '/Users?filter=externalId eq "okta-1"').get_json()["Resources"][0]["id"], str(uid))
        r = self.scim("PATCH", f"/Users/{uid}", {"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                                                  "Operations": [{"op": "replace", "value": {"active": False}}]})
        self.assertFalse(r.get_json()["active"])
        self.assertIsNone(self.store.member_role(self.ws, uid))
        self.assertTrue(self.store.user(uid)["active"])                       # the account itself stays
        r = self.scim("PATCH", f"/Users/{uid}", {"Operations": [{"op": "Replace", "path": "active", "value": "True"}]})
        self.assertTrue(r.get_json()["active"])
        self.assertEqual(self.scim("DELETE", f"/Users/{uid}").status_code, 204)
        self.assertIsNone(self.store.member_role(self.ws, uid))
        self.assertEqual(self.scim("GET", f"/Users/{uid}").status_code, 404)

    def test_existing_member_and_other_workspace(self):
        anna = self.uid("anna@taskflow.demo")
        r = self.scim("GET", f"/Users/{anna}")
        self.assertEqual(r.get_json()["userName"], "anna@taskflow.demo")
        outsider = [u for u in self.store.all_users() if not self.store.member_role(self.ws, u["id"])][0]
        self.assertEqual(self.scim("GET", f"/Users/{outsider['id']}").status_code, 404)
        self.assertEqual(self.scim("DELETE", f"/Users/{outsider['id']}").status_code, 404)

    def test_last_admin_stays(self):
        with self.store.db() as con:
            con.execute("UPDATE memberships SET role = 'member' WHERE workspace_id = ? AND user_id != ?", (self.ws, self.me))
        r = self.scim("PUT", f"/Users/{self.me}", {"userName": ADMIN, "active": False})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.store.member_role(self.ws, self.me), "admin")

    def test_bad_filter_and_config(self):
        self.assertEqual(self.scim("GET", '/Users?filter=name co "x"').status_code, 400)
        cfg = self.scim("GET", "/ServiceProviderConfig").get_json()
        self.assertTrue(cfg["patch"]["supported"])
        self.assertEqual(self.scim("GET", "/ResourceTypes").get_json()["Resources"][0]["id"], "User")

    def test_directory_page(self):
        html = self.html("/workspace/directory")
        self.assertIn("/scim/v2", html)
        self.post("/workspace/directory", {"action": "create"})
        self.assertEqual(len(self.store.scim_keys(self.ws)), 2)
        member = self.new_client("samuel@taskflow.demo", "Demo@1234")
        self.assertEqual(member.get("/workspace/directory").status_code, 403)


# ====================================================================== OpenAPI and clients
class TestOpenAPI(Launch):
    def test_every_api_route_is_described(self):
        spec = self.app.test_client().get("/api/openapi.json").get_json()
        self.assertEqual(spec["openapi"], "3.0.3")
        described = {("/api/v1" + p).replace("{task_id}", "<int:task_id>"): set(ops) for p, ops in spec["paths"].items()}
        for rule in self.app.url_map.iter_rules():
            if rule.rule.startswith("/api/v1/"):
                methods = {m.lower() for m in rule.methods - {"HEAD", "OPTIONS"}}
                self.assertIn(rule.rule, described)
                self.assertEqual(methods, described[rule.rule], rule.rule)

    def test_python_client_against_the_app(self):
        token = self.store.create_api_token(self.me, self.ws, "client test", "write")
        token = token[1] if isinstance(token, tuple) else token
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "clients"))
        import taskflow_client
        client = self.app.test_client()

        class Answer:
            def __init__(self, r):
                self.r = r

            def read(self):
                return self.r.data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=None):
            path = req.full_url.replace("http://localhost", "")
            r = client.open(path, method=req.get_method(), data=req.data, headers=dict(req.header_items()))
            if r.status_code >= 400:
                import urllib.error
                raise urllib.error.HTTPError(req.full_url, r.status_code, "x", r.headers, __import__("io").BytesIO(r.data))
            return Answer(r)

        real = taskflow_client.urllib.request.urlopen
        taskflow_client.urllib.request.urlopen = opener
        try:
            tf = taskflow_client.TaskFlow("http://localhost", token)
            self.assertEqual(tf.me()["workspace"]["id"], self.ws)
            new = tf.create_task("Made by the Python client", priority="high")
            self.assertEqual(tf.update_task(new["id"], status="review")["status"], "review")
            self.assertTrue(any(t["id"] == new["id"] for t in tf.tasks(status="review")))
            with self.assertRaises(taskflow_client.TaskFlowError) as e:
                tf.task(99999999)
            self.assertEqual(e.exception.status, 404)
        finally:
            taskflow_client.urllib.request.urlopen = real

    def test_downloads(self):
        r = self.c.get("/developer/clients/taskflow-client.js")
        self.assertIn(b"export class TaskFlow", r.data)
        self.assertEqual(self.c.get("/developer/clients/..%2Fapp.py").status_code, 404)
        self.assertIn("openapi.json", self.html("/developer"))


# ====================================================================== estimate that knows each person
class TestPersonalEstimate(Launch):
    def finished(self, title, who, estimate, logged):
        tid = self.task(title, assignee_id=who, estimate_minutes=estimate)
        with self.store.db() as con:
            con.execute("UPDATE tasks SET status = 'done', estimate_minutes = ? WHERE id = ?", (estimate, tid))
            con.execute("INSERT INTO time_entries (task_id, workspace_id, user_id, minutes, note, started_at, created_at) "
                        "VALUES (?,?,?,?,?,?,?)", (tid, self.ws, who, logged, "", "2026-01-01 09:00:00",
                                                   "2026-01-01 10:00:00"))
        return tid

    def test_slow_person_gets_more_time(self):
        anna = self.uid("elena@taskflow.demo")          # a QA engineer who writes slowly
        for i in range(4):
            self.finished(f"Write invoice parser part {i}", anna, 60, 120)
        sp = self.store.person_speed(self.ws)[anna]
        self.assertEqual(sp["factor"], 2.0)
        self.assertGreaterEqual(sp["tasks"], 4)
        s = self.store.suggest_estimate(self.ws, "Write invoice parser part 9", assignee_id=anna)
        self.assertGreaterEqual(s["minutes"], 120)                  # her own slow tasks: about 2 h, as she really needs
        samuel = self.uid("samuel@taskflow.demo")
        other = self.store.suggest_estimate(self.ws, "Write invoice parser part 9", assignee_id=samuel)
        self.assertLess(other["minutes"], s["minutes"] * 0.7)       # a person with a normal speed needs much less

    def test_needs_three_tasks(self):
        anna = self.uid("anna@taskflow.demo")
        with self.store.db() as con:
            con.execute("DELETE FROM time_entries WHERE user_id = ?", (anna,))
        self.finished("Only one example", anna, 60, 180)
        self.assertNotIn(anna, self.store.person_speed(self.ws))

    def test_report_has_third_method(self):
        acc = self.store.estimate_accuracy(self.ws)
        self.assertLess(acc["personal"]["error"], acc["v4"]["error"])          # the demo data: Maria slow, Anna fast
        html = self.html("/reports/estimates")
        self.assertIn("speed of each person", html)
        self.assertIn("× 1.4", html)

    def test_time_of_others_is_converted(self):
        """Similar tasks done by a slow person are not copied as they are for a fast person."""
        anna, maria = self.uid("anna@taskflow.demo"), self.uid("maria@taskflow.demo")
        for_maria = self.store.suggest_estimate(self.ws, "Design the embedded board page", assignee_id=maria)
        for_anna = self.store.suggest_estimate(self.ws, "Design the embedded board page", assignee_id=anna)
        self.assertGreater(for_maria["minutes"], for_anna["minutes"])
        self.assertEqual(for_maria["speed"]["factor"], 1.4)

    def test_demo_share_and_qr(self):
        self.assertEqual(len(self.store.shares(self.ws)), 2)
        self.assertEqual({q["label"] for q in self.store.qr_codes(self.ws)},
                         {"Board on the office wall", "Weekly report for the teacher"})


# ====================================================================== file move, calendars, live, caching
class TestFilesAndMore(Launch):
    def fake_s3(self):
        import s3
        stored = {}

        def web(req, timeout=None):
            if req.get_method() == "PUT":
                if b"BROKEN" in req.data:
                    raise OSError("storage refused")
                stored[req.full_url] = req.data
            return Resp(200, stored.get(req.full_url, b""))
        self.store.objects = s3.ObjectStore({"S3_BUCKET": "tf-files", "S3_ENDPOINT": "https://s3.storage.example",
                                             "S3_ACCESS_KEY": "AK", "S3_SECRET_KEY": "SK"}, http=web)
        return stored

    def test_move_old_files(self):
        tid = self.task()
        keep = self.store.add_attachment(self.me, tid, "old.txt", b"old file in the database")
        bad = self.store.add_attachment(self.me, tid, "bad.txt", b"BROKEN upload")
        stored = self.fake_s3()
        before = self.store.files_in_database()["files"]
        r = self.store.move_files_to_storage(self.me, limit=500)
        self.assertGreaterEqual(r["moved"], 1)
        self.assertEqual(r["failed"], 1)
        self.assertEqual(r["left"], 1)
        self.assertLess(r["left"], before)
        self.assertEqual(self.store.attachment(keep, with_data=True)["bytes"], b"old file in the database")
        self.assertEqual(self.store.attachment(bad, with_data=True)["storage"], "db")
        self.assertTrue(stored)

    def test_move_needs_bucket(self):
        with self.assertRaisesRegex(Exception, "S3_BUCKET"):
            self.store.move_files_to_storage()
        r = self.post("/admin/files/move")
        self.assertEqual(r.status_code, 302)

    def test_calendar_interval_setting(self):
        self.store.save_site(self.me, dict(self.store.site(), calendar_hours="2"))
        self.web.routes = [("https://calendar.example", 200, b"BEGIN:VCALENDAR\nEND:VCALENDAR")]
        sid = self.store.add_calendar_sub(self.me, self.ws, "Team", "https://calendar.example/a.ics")
        with self.store.db() as con:
            con.execute("UPDATE calendar_subs SET last_sync = ? WHERE id = ?",
                        ((datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"), sid))
        self.assertEqual(len(self.store.sync_due_calendars()), 1)
        self.assertEqual(len(self.store.sync_due_calendars()), 0)
        self.assertIn("every 2 hours", self.html("/calendar/import"))

    def test_poller_wakes_on_new_events(self):
        import livebus
        values, woke = [5], []
        p = livebus.Poller(lambda: values[0], lambda: woke.append(1))
        self.assertFalse(p.run_once())                        # first look: only remembers
        self.assertFalse(p.run_once())
        values[0] = 7
        self.assertTrue(p.run_once())
        self.assertEqual(woke, [1])

    def test_listener_falls_back_to_poller(self):
        import livebus

        class FakePoller:
            started = False

            def start(self):
                FakePoller.started = True
        modes = []

        def broken():
            raise OSError("no direct connection")
        lis = livebus.Listener(broken, lambda: None, retry_seconds=0, fallback=FakePoller(), on_mode=modes.append)
        self.assertTrue(lis.step())
        self.assertTrue(lis.step())
        self.assertFalse(lis.step())
        self.assertTrue(FakePoller.started)
        self.assertEqual((lis.mode, modes), ("poll", ["poll"]))

    def test_static_files_versioned_and_cached(self):
        page = self.html("/board")
        m = re.search(r'/static/style\.css\?v=([0-9a-f]{10})', page)
        self.assertTrue(m)
        r = self.c.get(f"/static/style.css?v={m.group(1)}")
        self.assertEqual(r.headers["Cache-Control"], "public, max-age=31536000, immutable")
        r.close()
        with self.c.get("/static/style.css") as style:
            self.assertIn("max-age=3600", style.headers["Cache-Control"])
        self.assertIn("launch.js?v=", page)

    def test_jobs_run_together(self):
        out = self.store.v4_housekeeping()
        for key in ("scheduled_rules", "admin_report", "calendar_push", "outbox_retried"):
            self.assertIn(key, out)

    def test_version_and_pages(self):
        import app as app_module
        self.assertEqual(app_module.VERSION, "1.5")
        self.assertEqual(self.app.test_client().get("/healthz").get_json()["version"], "1.5")
        for url in ("/share", "/qr", "/admin/report", "/workspace/directory", "/reports/estimates", "/admin/system"):
            self.html(url)
