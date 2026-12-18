"""
launch_store.py - the data rules of the launch part of TaskFlow 1.4.

The first part of 1.4 (v4_store.py) left a list of limitations and future ideas. This part closes them and adds what a
team needs before it can rely on the site every day:

  rules             several conditions (all must be true) and up to five actions in one rule; rules that run on a
                    schedule (every day or on one weekday) over the open tasks
  chat delivery     Slack and Telegram messages go through the outbox with automatic retries (1, 5, 30, 120 minutes)
  weekly report     every Monday the site administrators get a short report of the past week (email, and Telegram
                    when ADMIN_TELEGRAM_CHAT is set)
  share links       a read-only link to a task or a board, with a note, tags, an end date and a view counter;
                    a board link can also be embedded in another site
  QR codes          dynamic codes: the printed code stays the same, the address behind it can be changed; scans are counted
  offline changes   status moves made without internet are sent later; a task changed by somebody else in the
                    meantime is not overwritten (the person is told)
  calendar push     due dates written into Google Calendar or Outlook through their APIs, after the person agrees
  SCIM 2.0          a company directory (Okta, Microsoft Entra ID ...) adds and removes the members of a workspace
  estimates         the suggestion also learns how fast each person really works (logged time / estimate)
  file move         a tool that moves old files from the database to S3 storage
  calendars         "check now" button and a site setting for the hours between checks
"""

import base64
import hashlib
import json
import re
import secrets
import statistics
import urllib.parse
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

from core import TaskError, is_example_email, now
from v4_store import ACTIONS, BACKOFF_MINUTES, MAX_TRIES, TRIGGERS, _auto_guard, ago, later

LAUNCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS share_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT NOT NULL UNIQUE,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    target_id INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    embed INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    views INTEGER NOT NULL DEFAULT 0,
    last_view TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS qr_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    kind TEXT NOT NULL,
    target_id INTEGER NOT NULL DEFAULT 0,
    target_url TEXT NOT NULL DEFAULT '',
    scans INTEGER NOT NULL DEFAULT 0,
    last_scan TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calendar_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    access_token TEXT NOT NULL DEFAULT '',
    refresh_token TEXT NOT NULL DEFAULT '',
    expires_at TEXT,
    last_push TEXT,
    last_status TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (user_id, provider)
);
CREATE TABLE IF NOT EXISTS calendar_events (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    task_id INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, provider, task_id)
);
CREATE TABLE IF NOT EXISTS scim_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL,
    last_used TEXT
);
CREATE TABLE IF NOT EXISTS scim_links (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    external_id TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_share_ws ON share_links(workspace_id);
CREATE INDEX IF NOT EXISTS idx_qr_ws ON qr_codes(workspace_id);
"""

LAUNCH_MIGRATIONS = {
    "automations": [("conditions", "TEXT NOT NULL DEFAULT ''"), ("actions", "TEXT NOT NULL DEFAULT ''"),
                    ("last_run", "TEXT NOT NULL DEFAULT ''")],
}

CONDITIONS = {"priority": "Priority is", "status": "State is", "assignee": "Assigned to", "unassigned": "Nobody is assigned",
              "label": "Has the label", "title_has": "Title contains", "due_within": "Due within (days)",
              "overdue": "Is overdue"}
SCHEDULES = {"daily": "Every day", "mon": "Every Monday", "tue": "Every Tuesday", "wed": "Every Wednesday",
             "thu": "Every Thursday", "fri": "Every Friday", "sat": "Every Saturday", "sun": "Every Sunday"}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_CONDITIONS, MAX_ACTIONS, SCHEDULED_TASKS = 5, 5, 200
SHARE_KINDS = {"task": "Task", "board": "Board"}
QR_KINDS = {"board": "Board", "task": "Task", "share": "Share link", "join": "Invite link", "url": "Web address"}
CALENDAR_APIS = {
    "google": {"name": "Google Calendar", "env": "GOOGLE",
               "auth": "https://accounts.google.com/o/oauth2/v2/auth", "exchange_url": "https://oauth2.googleapis.com/token",
               "scope": "https://www.googleapis.com/auth/calendar.events",
               "events": "https://www.googleapis.com/calendar/v3/calendars/primary/events"},
    "microsoft": {"name": "Outlook", "env": "MICROSOFT",
                  "auth": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
                  "exchange_url": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                  "scope": "offline_access Calendars.ReadWrite",
                  "events": "https://graph.microsoft.com/v1.0/me/events"},
}
PUSH_HOURS, PUSH_MAX = 1, 50


def _many(f, key):
    """All values of a form field (a Flask MultiDict) or of a dict (one value or a list)."""
    if hasattr(f, "getlist"):
        return f.getlist(key)
    v = f.get(key)
    if isinstance(v, (list, tuple)):
        return list(v)
    return [] if v in (None, "") else [v]


def clean_tags(text):
    tags = []
    for t in re.split(r"[,#]", text or ""):
        t = re.sub(r"[^\w\- ]", "", " ".join(t.split()).lower(), flags=re.U)[:20].strip()
        if t and t not in tags:
            tags.append(t)
    if len(tags) > 5:
        raise TaskError("Use at most 5 tags.")
    return ",".join(tags)


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class LaunchMixin:
    # ================================================================ start
    def _launch_init(self):
        with self.db() as con:
            for table, cols in LAUNCH_MIGRATIONS.items():
                have = set(con.columns(table))
                for col, sql in cols:
                    if col not in have:
                        con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {sql}")

    # ================================================================ rules: several conditions and actions
    @staticmethod
    def rule_actions(r):
        try:
            acts = json.loads(r["actions"] or "[]")
        except (ValueError, KeyError, IndexError, TypeError):
            acts = []
        return [tuple(a) for a in acts] or [(r["action_kind"], r["action_value"])]

    @staticmethod
    def rule_conditions(r):
        try:
            return [tuple(c) for c in json.loads(r["conditions"] or "[]")]
        except (ValueError, KeyError, IndexError, TypeError):
            return []

    def _check_action(self, con, ws, act, val, trig):
        from store import PRIORITY_NAMES, STATUS_NAMES
        if act not in ACTIONS:
            raise TaskError("Choose when the rule runs and what it does.")
        if act in ("assign", "notify"):
            if not (val.isdigit() and con.execute("SELECT 1 FROM memberships WHERE workspace_id = ? AND user_id = ?",
                                                   (ws, int(val))).fetchone()):
                raise TaskError("Choose a member of the workspace.")
        elif act == "priority" and val not in PRIORITY_NAMES:
            raise TaskError("Choose a priority.")
        elif act == "status" and val not in STATUS_NAMES:
            raise TaskError("Choose the state.")
        elif act == "label" and not (val.isdigit() and con.execute(
                "SELECT 1 FROM labels WHERE id = ? AND workspace_id = ?", (int(val), ws)).fetchone()):
            raise TaskError("Choose a label.")
        elif act == "due_in" and not (val.isdigit() and 0 <= int(val) <= 365):
            raise TaskError("The number of days is 0 to 365.")
        if trig == "moved_to" and act == "status":
            raise TaskError("A rule cannot move a task when it is moved (it would never stop).")

    def _check_condition(self, con, ws, field, val):
        from store import PRIORITY_NAMES, STATUS_NAMES
        if field not in CONDITIONS:
            raise TaskError("Unknown condition.")
        if field == "priority" and val not in PRIORITY_NAMES:
            raise TaskError("Choose a priority.")
        if field == "status" and val not in STATUS_NAMES:
            raise TaskError("Choose the state.")
        if field == "assignee" and not (val.isdigit() and con.execute(
                "SELECT 1 FROM memberships WHERE workspace_id = ? AND user_id = ?", (ws, int(val))).fetchone()):
            raise TaskError("Choose a member of the workspace.")
        if field == "label" and not (val.isdigit() and con.execute(
                "SELECT 1 FROM labels WHERE id = ? AND workspace_id = ?", (int(val), ws)).fetchone()):
            raise TaskError("Choose a label.")
        if field == "title_has" and not 2 <= len(val) <= 40:
            raise TaskError("The words to look for are 2 to 40 characters long.")
        if field == "due_within" and not (val.isdigit() and 0 <= int(val) <= 365):
            raise TaskError("The number of days is 0 to 365.")
        return "" if field in ("unassigned", "overdue") else val

    def save_automation(self, admin_id, ws, f):
        from store import STATUS_NAMES
        name = " ".join((f.get("name") or "").split())[:60]
        trig, tval = f.get("trigger_kind", ""), (f.get("trigger_value") or "").strip()
        if trig not in TRIGGERS:
            raise TaskError("Choose when the rule runs and what it does.")
        if trig == "moved_to" and tval not in STATUS_NAMES:
            raise TaskError("Choose the state.")
        if trig == "scheduled":
            tval = (f.get("schedule") or tval or "daily").strip()
            if tval not in SCHEDULES:
                raise TaskError("Choose when the rule runs.")
        elif trig != "moved_to":
            tval = ""
        kinds, values = _many(f, "action_kind"), _many(f, "action_value")
        acts = [(k, (v or "").strip()) for k, v in zip(kinds, values + [""] * len(kinds)) if k]
        fields, cvalues = _many(f, "cond_field"), _many(f, "cond_value")
        conds = [(k, (v or "").strip()) for k, v in zip(fields, cvalues + [""] * len(fields)) if k]
        if not acts:
            raise TaskError("Choose when the rule runs and what it does.")
        if len(acts) > MAX_ACTIONS or len(conds) > MAX_CONDITIONS:
            raise TaskError("A rule has at most 5 conditions and 5 actions.")
        project = int(f["project_id"]) if str(f.get("project_id") or "").isdigit() else None
        with self.db() as con:
            if project and not con.execute("SELECT 1 FROM projects WHERE id = ? AND workspace_id = ?",
                                           (project, ws)).fetchone():
                raise TaskError("The selected project does not exist.")
            for act, val in acts:
                self._check_action(con, ws, act, val, trig)
            conds = [(c, self._check_condition(con, ws, c, v)) for c, v in conds]
            if con.execute("SELECT COUNT(*) FROM automations WHERE workspace_id = ?", (ws,)).fetchone()[0] >= 30:
                raise TaskError("A workspace can have at most 30 rules.")
            first = acts[0]
            default = f"{TRIGGERS[trig]} → {ACTIONS[first[0]]}" + (f" (+{len(acts) - 1})" if len(acts) > 1 else "")
            rid = con.execute("INSERT INTO automations (workspace_id, name, trigger_kind, trigger_value, project_id, "
                              "action_kind, action_value, active, runs, created_by, created_at, conditions, actions) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (ws, name or default, trig, tval, project, first[0], first[1], 1, 0, admin_id, now(),
                               json.dumps(conds) if conds else "", json.dumps(acts) if len(acts) > 1 else "")).lastrowid
            self.log(con, admin_id, "settings_updated", f"automation {name}", ws=ws)
            return rid

    def _rule_matches(self, con, r, t):
        if r["project_id"] and r["project_id"] != t["project_id"]:
            return False
        today = date.today().isoformat()
        for field, val in self.rule_conditions(r):
            if field == "priority" and t["priority"] != val:
                return False
            if field == "status" and t["status"] != val:
                return False
            if field == "assignee" and str(t["assignee_id"] or "") != val:
                return False
            if field == "unassigned" and t["assignee_id"]:
                return False
            if field == "label" and not con.execute("SELECT 1 FROM task_labels WHERE task_id = ? AND label_id = ?",
                                                    (t["id"], int(val))).fetchone():
                return False
            if field == "title_has" and val.lower() not in (t["title"] or "").lower():
                return False
            if field == "due_within" and not (t["due_date"] and t["due_date"] <= (
                    date.today() + timedelta(days=int(val))).isoformat()):
                return False
            if field == "overdue" and not (t["due_date"] and t["due_date"] < today and t["status"] != "done"):
                return False
        return True

    def _apply_action(self, con, ws, t, act, val, user_id, rule_name):
        from store import PRIORITY_NAMES, STATUS_NAMES
        task_id = t["id"]
        if act == "assign" and val.isdigit() and t["assignee_id"] != int(val):
            con.execute("UPDATE tasks SET assignee_id = ?, updated_at = ? WHERE id = ?", (int(val), now(), task_id))
            if int(val) != user_id:
                self._notify_assigned(con, user_id, int(val), task_id, t["title"], ws)
        elif act == "priority" and val in PRIORITY_NAMES and t["priority"] != val:
            con.execute("UPDATE tasks SET priority = ?, updated_at = ? WHERE id = ?", (val, now(), task_id))
        elif act == "label" and val.isdigit():
            if con.execute("SELECT 1 FROM task_labels WHERE task_id = ? AND label_id = ?", (task_id, int(val))).fetchone():
                return False
            con.execute("INSERT INTO task_labels (task_id, label_id) VALUES (?, ?)", (task_id, int(val)))
        elif act == "status" and val in STATUS_NAMES and t["status"] != val:
            con.execute("UPDATE tasks SET status = ?, updated_at = ?, completed_at = ?, column_id = NULL "
                        "WHERE id = ?", (val, now(), now() if val == "done" else None, task_id))
        elif act == "due_in" and val.isdigit():
            due = (date.today() + timedelta(days=int(val))).isoformat()
            if t["due_date"] == due:
                return False
            con.execute("UPDATE tasks SET due_date = ?, reminded_for = '', updated_at = ? WHERE id = ?",
                        (due, now(), task_id))
        elif act == "notify" and val.isdigit():
            self.notify(con, int(val), "automation", f"{t['title']}: {rule_name}", ws=ws, task_id=task_id)
        else:
            return False
        return True

    def _run_rule(self, con, ws, r, task_id, user_id):
        t = con.execute("SELECT id, title, status, priority, project_id, assignee_id, due_date FROM tasks "
                        "WHERE id = ? AND workspace_id = ? AND deleted_at IS NULL", (task_id, ws)).fetchone()
        if not t or not self._rule_matches(con, r, t):
            return False
        t = dict(t)
        did = False
        for act, val in self.rule_actions(r):
            if self._apply_action(con, ws, t, act, val, user_id, r["name"]):
                did = True
                fresh = con.execute("SELECT id, title, status, priority, project_id, assignee_id, due_date FROM tasks "
                                    "WHERE id = ?", (task_id,)).fetchone()
                t = dict(fresh)
        if did:
            con.execute("UPDATE automations SET runs = runs + 1 WHERE id = ?", (r["id"],))
            self.log(con, user_id, "task_updated", f"rule “{r['name']}”", task_id, ws=ws, title=t["title"])
        return did

    def run_automations(self, con, ws, trigger, task_id, user_id):
        """Run the active rules for one task: every condition must be true, then every action is done. Changes made by a
        rule do not start other rules (no endless loops)."""
        if getattr(_auto_guard, "on", False):
            return 0
        t = con.execute("SELECT status FROM tasks WHERE id = ? AND workspace_id = ?", (task_id, ws)).fetchone()
        if not t:
            return 0
        rules = con.execute("SELECT * FROM automations WHERE workspace_id = ? AND active = 1 AND trigger_kind = ? "
                            "ORDER BY id", (ws, trigger)).fetchall()
        done = 0
        _auto_guard.on = True
        try:
            for r in rules:
                if trigger == "moved_to" and r["trigger_value"] != t["status"]:
                    continue
                done += self._run_rule(con, ws, r, task_id, user_id)
        finally:
            _auto_guard.on = False
        return done

    def run_scheduled_rules(self, today=None):
        """Rules "on a schedule": once on the chosen day, over the open tasks of the workspace that match."""
        today = today or date.today()
        day = WEEKDAYS[today.weekday()]
        with self.db() as con:
            rules = [dict(r) for r in con.execute(
                "SELECT * FROM automations WHERE active = 1 AND trigger_kind = 'scheduled' AND last_run < ? ORDER BY id",
                (today.isoformat(),))]
        done = 0
        for r in rules:
            if r["trigger_value"] not in ("daily", day):
                continue
            with self.db() as con:                              # marked first: a crash never runs a rule twice a day
                con.execute("UPDATE automations SET last_run = ? WHERE id = ?", (today.isoformat(), r["id"]))
            with self.db() as con:
                ids = [x[0] for x in con.execute(
                    "SELECT id FROM tasks WHERE workspace_id = ? AND deleted_at IS NULL AND status != 'done' "
                    "ORDER BY id LIMIT ?", (r["workspace_id"], SCHEDULED_TASKS))]
                _auto_guard.on = True
                try:
                    for tid in ids:
                        done += self._run_rule(con, r["workspace_id"], r, tid, r["created_by"])
                finally:
                    _auto_guard.on = False
        return done

    def run_rule_now(self, admin_id, ws, rid):
        with self.db() as con:
            r = con.execute("SELECT * FROM automations WHERE id = ? AND workspace_id = ? AND trigger_kind = 'scheduled'",
                            (rid, ws)).fetchone()
            if not r:
                raise TaskError("Rule not found.")
            ids = [x[0] for x in con.execute("SELECT id FROM tasks WHERE workspace_id = ? AND deleted_at IS NULL AND "
                                             "status != 'done' ORDER BY id LIMIT ?", (ws, SCHEDULED_TASKS))]
            _auto_guard.on = True
            try:
                return sum(self._run_rule(con, ws, r, tid, admin_id) for tid in ids)
            finally:
                _auto_guard.on = False

    # ================================================================ Slack and Telegram through the outbox
    def chat_post(self, con, ws, kind, text):
        """Queue a message to the Slack / Telegram of the workspace. It is sent after the commit; a failure is tried
        again later like an email (1, 5, 30 and 120 minutes)."""
        from integrations import CHAT_EVENTS
        if kind not in CHAT_EVENTS or not ws or ws < 0:
            return
        w = con.execute("SELECT name, slack_url, telegram_chat FROM workspaces WHERE id = ?", (ws,)).fetchone()
        if not w:
            return
        text = f"[{w['name']}] {text}"
        ids = []
        if w["slack_url"]:
            ids.append(self.outbox_add(con, "slack", f"slack:{ws}", kind, text))
        if w["telegram_chat"]:
            ids.append(self.outbox_add(con, "telegram", w["telegram_chat"], kind, text))
        if ids:
            con.after_commit.append(lambda: self._send_outbox_later(ids))

    def _post_json(self, url, payload, ua):
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": ua})
        with (self.http or urllib.request.urlopen)(req, timeout=10) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"answered {resp.status}")

    def send_outbox_item(self, outbox_id):
        with self.db() as con:
            row = con.execute("SELECT * FROM outbox WHERE id = ?", (outbox_id,)).fetchone()
            row = dict(row) if row else None
        if not row or row["channel"] not in ("slack", "telegram"):
            return super().send_outbox_item(outbox_id)
        try:
            if row["channel"] == "slack":
                ws = row["to_addr"].split(":", 1)[1] if row["to_addr"].startswith("slack:") else ""
                with self.db() as con:
                    w = con.execute("SELECT slack_url FROM workspaces WHERE id = ?", (int(ws),)).fetchone() if ws.isdigit() else None
                if not (w and w["slack_url"]):
                    raise RuntimeError("Slack is not connected any more")
                self._post_json(w["slack_url"], {"text": row["body"]}, "TaskFlow-Slack/1.4")
            else:
                token = self.env.get("TELEGRAM_BOT_TOKEN", "")
                if not token:
                    raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
                self._post_json(f"https://api.telegram.org/bot{token}/sendMessage",
                                {"chat_id": row["to_addr"], "text": row["body"][:4000],
                                 "disable_web_page_preview": True}, "TaskFlow-Telegram/1.4")
            status, nxt = "sent", None
        except Exception as e:
            msg = str(e).replace(self.env.get("TELEGRAM_BOT_TOKEN", "") or "\0", "***")[:120]
            tries = (row["attempts"] or 0) + 1
            if tries >= MAX_TRIES:
                status, nxt = f"failed: {msg} (gave up after {tries} tries)", None
            else:
                status, nxt = f"failed: {msg} (try {tries} of {MAX_TRIES})", later(BACKOFF_MINUTES[tries - 1])
        with self.db() as con:
            con.execute("UPDATE outbox SET status = ?, attempts = attempts + 1, next_try = ? WHERE id = ?",
                        (status[:200], nxt, outbox_id))
        return status

    def retry_outbox(self, limit=25):
        """Try again the emails, webhooks, Slack and Telegram messages that failed (or were never sent)."""
        with self.db() as con:
            ids = [r[0] for r in con.execute(
                "SELECT id FROM outbox WHERE channel IN ('email', 'webhook', 'slack', 'telegram') AND attempts < ? AND "
                "((lower(status) LIKE 'failed%' AND status NOT LIKE '%gave up%' AND (next_try IS NULL OR next_try <= ?)) "
                "OR (status = 'waiting' AND created_at < ?)) ORDER BY id LIMIT ?",
                (MAX_TRIES, now(), ago(minutes=5), limit))]
        return [self.send_outbox_item(i) for i in ids]

    # ================================================================ weekly report for the administrators
    def admin_report(self, today=None, days=7):
        today = today or date.today()
        since = (today - timedelta(days=days)).isoformat()
        with self.db() as con:
            one = lambda sql, *a: con.execute(sql, a).fetchone()[0] or 0           # noqa: E731
            rep = {
                "since": since, "until": today.isoformat(),
                "new_people": one("SELECT COUNT(*) FROM users WHERE created_at >= ?", since),
                "people": one("SELECT COUNT(*) FROM users WHERE active = 1"),
                "new_workspaces": one("SELECT COUNT(*) FROM workspaces WHERE created_at >= ?", since),
                "active_workspaces": one("SELECT COUNT(DISTINCT workspace_id) FROM activity WHERE created_at >= ? "
                                         "AND workspace_id IS NOT NULL", since),
                "tasks_created": one("SELECT COUNT(*) FROM tasks WHERE created_at >= ?", since),
                "tasks_done": one("SELECT COUNT(*) FROM tasks WHERE completed_at >= ?", since),
                "overdue": one("SELECT COUNT(*) FROM tasks WHERE deleted_at IS NULL AND status != 'done' AND "
                               "due_date IS NOT NULL AND due_date < ?", today.isoformat()),
                "hours_logged": round(one("SELECT COALESCE(SUM(minutes), 0) FROM time_entries WHERE created_at >= ?",
                                          since) / 60, 1),
                "sent": one("SELECT COUNT(*) FROM outbox WHERE created_at >= ? AND status = 'sent'", since),
                "failed": one("SELECT COUNT(*) FROM outbox WHERE created_at >= ? AND lower(status) LIKE 'failed%'", since),
                "wrong_passwords": one("SELECT COUNT(*) FROM login_attempts WHERE created_at >= ?", since),
                "share_views": one("SELECT COALESCE(SUM(views), 0) FROM share_links"),
                "qr_scans": one("SELECT COALESCE(SUM(scans), 0) FROM qr_codes"),
            }
            rep["busiest"] = [dict(r) for r in con.execute(
                "SELECT w.name, COUNT(*) AS changes FROM activity a JOIN workspaces w ON w.id = a.workspace_id "
                "WHERE a.created_at >= ? GROUP BY w.name ORDER BY changes DESC, w.name LIMIT 5", (since,))]
        rep["files"] = self.storage_summary()
        return rep

    def admin_report_text(self, today=None):
        r = self.admin_report(today)
        lines = [f"TaskFlow - week {r['since']} to {r['until']}", "",
                 f"People: {r['people']} ({r['new_people']} new)",
                 f"Workspaces: {r['new_workspaces']} new, {r['active_workspaces']} active",
                 f"Tasks: {r['tasks_created']} created, {r['tasks_done']} done, {r['overdue']} overdue now",
                 f"Time logged: {r['hours_logged']} h",
                 f"Messages: {r['sent']} sent, {r['failed']} failed",
                 f"Wrong passwords: {r['wrong_passwords']}",
                 f"Share link views: {r['share_views']}, QR scans: {r['qr_scans']}", ""]
        if r["busiest"]:
            lines.append("Busiest workspaces:")
            lines += [f"  - {b['name']}: {b['changes']} changes" for b in r["busiest"]]
            lines.append("")
        lines.append(self.site("mail_signature"))
        return "TaskFlow weekly report", "\n".join(lines)

    def send_admin_report(self, today=None, force=False):
        """Monday (or the first run after it), once a week: email to every site administrator with a real address,
        and to the Telegram chat ADMIN_TELEGRAM_CHAT when it is set. Returns how many messages were queued."""
        today = today or date.today()
        if not force:
            if today.weekday() != 0 or self.site("admin_report") != "1":
                return 0
            with self.db() as con:
                row = con.execute("SELECT value FROM settings WHERE key = 'admin_report_at'").fetchone()
                if row and row[0] >= today.isoformat():
                    return 0
                if row:
                    con.execute("UPDATE settings SET value = ? WHERE key = 'admin_report_at'", (today.isoformat(),))
                else:
                    con.execute("INSERT INTO settings (key, value) VALUES ('admin_report_at', ?)", (today.isoformat(),))
        subject, body = self.admin_report_text(today)
        ids = []
        with self.db() as con:
            admins = [r["email"] for r in con.execute("SELECT email FROM users WHERE role = 'admin' AND active = 1")]
            for email in admins:
                if is_example_email(email):
                    continue
                ids.append(self.outbox_add(con, "email", email, subject, body))
            chat = self.env.get("ADMIN_TELEGRAM_CHAT", "")
            if chat:
                ids.append(self.outbox_add(con, "telegram", chat, "admin_report", f"{subject}\n\n{body}"))
        for i in ids:
            self.send_outbox_item(i)
        return len(ids)

    # ================================================================ share links (and embeds)
    def _share_target(self, con, ws, kind, target_id):
        if kind == "task":
            t = con.execute("SELECT id, title FROM tasks WHERE id = ? AND workspace_id = ? AND deleted_at IS NULL",
                            (target_id, ws)).fetchone()
            if not t:
                raise TaskError("Task not found.")
            return t["title"]
        if kind == "board":
            if not target_id:
                return con.execute("SELECT name FROM workspaces WHERE id = ?", (ws,)).fetchone()[0]
            p = con.execute("SELECT name FROM projects WHERE id = ? AND workspace_id = ?", (target_id, ws)).fetchone()
            if not p:
                raise TaskError("The selected project does not exist.")
            return p["name"]
        raise TaskError("Choose what to share.")

    def create_share(self, user_id, ws, kind, target_id, note="", tags="", days=None, embed=False):
        note = (note or "").strip()[:500]
        tags = clean_tags(tags)
        target_id = int(target_id) if str(target_id or "").isdigit() else 0
        days = int(days) if str(days or "").isdigit() else 0
        if days > 365:
            raise TaskError("A link can work for at most 365 days.")
        with self.db() as con:
            self._share_target(con, ws, kind, target_id)
            if con.execute("SELECT COUNT(*) FROM share_links WHERE workspace_id = ? AND revoked_at IS NULL",
                           (ws,)).fetchone()[0] >= 200:
                raise TaskError("A workspace can have at most 200 share links.")
            token = secrets.token_urlsafe(16)
            expires = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S") if days else None
            sid = con.execute("INSERT INTO share_links (token, workspace_id, kind, target_id, note, tags, embed, "
                              "expires_at, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (token, ws, kind, target_id, note, tags, 1 if embed and kind == "board" else 0, expires,
                               user_id, now())).lastrowid
            self.log(con, user_id, "share_created", f"{kind} {target_id}", task_id=target_id if kind == "task" else None,
                     ws=ws)
        return sid, token

    def shares(self, ws, tag=""):
        with self.db() as con:
            rows = [dict(r) for r in con.execute(
                "SELECT s.*, u.name AS by_name FROM share_links s LEFT JOIN users u ON u.id = s.created_by "
                "WHERE s.workspace_id = ? AND s.revoked_at IS NULL ORDER BY s.id DESC", (ws,))]
            for r in rows:
                try:
                    r["title"] = self._share_target(con, ws, r["kind"], r["target_id"])
                except TaskError:
                    r["title"] = "-"
                r["tag_list"] = [t for t in r["tags"].split(",") if t]
                r["expired"] = bool(r["expires_at"] and r["expires_at"] < now())
        if tag:
            rows = [r for r in rows if tag in r["tag_list"]]
        return rows

    def share_tags(self, ws):
        with self.db() as con:
            tags = set()
            for (t,) in con.execute("SELECT tags FROM share_links WHERE workspace_id = ? AND revoked_at IS NULL", (ws,)):
                tags.update(x for x in t.split(",") if x)
        return sorted(tags)

    def update_share(self, user_id, ws, sid, note, tags):
        with self.db() as con:
            n = con.execute("UPDATE share_links SET note = ?, tags = ? WHERE id = ? AND workspace_id = ? AND "
                            "revoked_at IS NULL", ((note or "").strip()[:500], clean_tags(tags), sid, ws)).rowcount
            if not n:
                raise TaskError("Link not found.")

    def revoke_share(self, user_id, ws, sid):
        with self.db() as con:
            if not con.execute("UPDATE share_links SET revoked_at = ? WHERE id = ? AND workspace_id = ? AND "
                               "revoked_at IS NULL", (now(), sid, ws)).rowcount:
                raise TaskError("Link not found.")
            self.log(con, user_id, "share_revoked", str(sid), ws=ws)

    def open_share(self, token, embed=False, count=True):
        """What a visitor of a share link sees (read only). None when the link is wrong, stopped or too old."""
        with self.db() as con:
            s = con.execute("SELECT * FROM share_links WHERE token = ? AND revoked_at IS NULL", (token or "",)).fetchone()
            if not s or (s["expires_at"] and s["expires_at"] < now()) or (embed and not s["embed"]):
                return None
            s = dict(s)
            w = con.execute("SELECT name FROM workspaces WHERE id = ?", (s["workspace_id"],)).fetchone()
            s["workspace"] = w["name"] if w else ""
            if s["kind"] == "task":
                t = con.execute("SELECT t.id, t.title, t.description, t.status, t.priority, t.due_date, t.updated_at, "
                                "u.name AS assignee FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id "
                                "WHERE t.id = ? AND t.workspace_id = ? AND t.deleted_at IS NULL",
                                (s["target_id"], s["workspace_id"])).fetchone()
                if not t:
                    return None
                s["task"] = dict(t)
                s["task"]["assignee"] = (t["assignee"] or "").split(" ")[0]
                s["checklist"] = [dict(r) for r in con.execute(
                    "SELECT title, done FROM subtasks WHERE task_id = ? ORDER BY id", (t["id"],))]
                s["title"] = t["title"]
            else:
                sql = ("SELECT t.id, t.title, t.status, t.priority, t.due_date, u.name AS assignee FROM tasks t "
                       "LEFT JOIN users u ON u.id = t.assignee_id WHERE t.workspace_id = ? AND t.deleted_at IS NULL")
                args = [s["workspace_id"]]
                if s["target_id"]:
                    sql += " AND t.project_id = ?"
                    args.append(s["target_id"])
                tasks = [dict(r) for r in con.execute(sql + " ORDER BY t.id LIMIT 300", args)]
                for t in tasks:
                    t["assignee"] = (t["assignee"] or "").split(" ")[0]
                s["tasks"] = tasks
                s["title"] = self._share_target(con, s["workspace_id"], "board", s["target_id"])
            if count:
                con.execute("UPDATE share_links SET views = views + 1, last_view = ? WHERE id = ?", (now(), s["id"]))
        return s

    # ================================================================ dynamic QR codes
    def create_qr(self, user_id, ws, label, kind, target, base_url=""):
        label = " ".join((label or "").split())[:60]
        if len(label) < 2:
            raise TaskError("Give the code a name of 2 to 60 characters.")
        tid, url = self._qr_target(ws, kind, target)
        with self.db() as con:
            if con.execute("SELECT COUNT(*) FROM qr_codes WHERE workspace_id = ?", (ws,)).fetchone()[0] >= 100:
                raise TaskError("A workspace can have at most 100 QR codes.")
            code = secrets.token_urlsafe(6).replace("-", "x").replace("_", "y")
            qid = con.execute("INSERT INTO qr_codes (code, workspace_id, label, kind, target_id, target_url, created_by, "
                              "created_at) VALUES (?,?,?,?,?,?,?,?)", (code, ws, label, kind, tid, url, user_id, now())
                              ).lastrowid
            self.log(con, user_id, "qr_created", label, ws=ws)
        return qid, code

    def _qr_target(self, ws, kind, target):
        target = (str(target or "")).strip()
        with self.db() as con:
            if kind == "task":
                if not (target.isdigit() and con.execute("SELECT 1 FROM tasks WHERE id = ? AND workspace_id = ? AND "
                                                         "deleted_at IS NULL", (int(target), ws)).fetchone()):
                    raise TaskError("Task not found.")
                return int(target), ""
            if kind == "board":
                if target and target != "0" and not (target.isdigit() and con.execute(
                        "SELECT 1 FROM projects WHERE id = ? AND workspace_id = ?", (int(target), ws)).fetchone()):
                    raise TaskError("The selected project does not exist.")
                return int(target or 0), ""
            if kind == "share":
                s = con.execute("SELECT id FROM share_links WHERE id = ? AND workspace_id = ? AND revoked_at IS NULL",
                                (int(target) if target.isdigit() else 0, ws)).fetchone()
                if not s:
                    raise TaskError("Link not found.")
                return s["id"], ""
            if kind == "join":
                return 0, ""
            if kind == "url":
                u = urllib.parse.urlsplit(target)
                if u.scheme != "https" or not u.hostname or len(target) > 500:
                    raise TaskError("Use an https:// address.")
                return 0, target
        raise TaskError("Choose where the code leads.")

    def qr_codes(self, ws):
        with self.db() as con:
            return [dict(r) for r in con.execute("SELECT * FROM qr_codes WHERE workspace_id = ? ORDER BY id DESC", (ws,))]

    def qr_code(self, ws, qid):
        with self.db() as con:
            r = con.execute("SELECT * FROM qr_codes WHERE id = ? AND workspace_id = ?", (qid, ws)).fetchone()
        if not r:
            raise TaskError("QR code not found.")
        return dict(r)

    def change_qr(self, user_id, ws, qid, kind, target, label=None, active=None):
        """The printed code stays the same: only the address behind it changes."""
        q = self.qr_code(ws, qid)
        tid, url = self._qr_target(ws, kind, target)
        label = " ".join((label or q["label"]).split())[:60]
        with self.db() as con:
            con.execute("UPDATE qr_codes SET kind = ?, target_id = ?, target_url = ?, label = ?, active = ? WHERE id = ?",
                        (kind, tid, url, label, q["active"] if active is None else (1 if active else 0), qid))
            self.log(con, user_id, "qr_changed", label, ws=ws)

    def delete_qr(self, user_id, ws, qid):
        with self.db() as con:
            con.execute("DELETE FROM qr_codes WHERE id = ? AND workspace_id = ?", (qid, ws))

    def scan_qr(self, code):
        """(address the scanned code leads to now, workspace), counting the scan. The address is relative for TaskFlow
        pages. None = unknown or switched off."""
        with self.db() as con:
            q = con.execute("SELECT * FROM qr_codes WHERE code = ?", (code or "",)).fetchone()
            if not q or not q["active"]:
                return None
            con.execute("UPDATE qr_codes SET scans = scans + 1, last_scan = ? WHERE id = ?", (now(), q["id"]))
            kind, tid, ws = q["kind"], q["target_id"], q["workspace_id"]
            url = None
            if kind == "url":
                url = q["target_url"]
            elif kind == "task":
                url = f"/tasks/{tid}"
            elif kind == "board":
                url = "/board" + (f"?project={tid}" if tid else "")
            elif kind == "share":
                s = con.execute("SELECT token FROM share_links WHERE id = ? AND revoked_at IS NULL", (tid,)).fetchone()
                url = f"/s/{s['token']}" if s else None
            elif kind == "join":
                w = con.execute("SELECT invite_code FROM workspaces WHERE id = ?", (ws,)).fetchone()
                url = f"/join/{w['invite_code']}" if w and w["invite_code"] else None
        return (url, ws) if url else None

    @staticmethod
    def qr_image(text, kind="svg", scale=8, dark="#111827"):
        import io
        import segno
        q = segno.make(text, error="m")
        buf = io.BytesIO()
        if kind == "png":
            q.save(buf, kind="png", scale=scale, border=2, dark=dark)
        else:
            q.save(buf, kind="svg", scale=scale, border=2, dark=dark, xmldecl=False, svgns=True)
        return buf.getvalue()

    # ================================================================ changes made without internet
    def apply_offline_changes(self, user_id, ws, changes):
        """Status moves that the board kept while there was no internet: [{task, status, at}] with "at" the time of
        the move on the phone. A task that somebody else changed after that time is not overwritten."""
        from store import STATUS_NAMES
        out = []
        for ch in list(changes or [])[:100]:
            tid = ch.get("task") if isinstance(ch, dict) else None
            status = ch.get("status") if isinstance(ch, dict) else None
            at = str(ch.get("at") or "") if isinstance(ch, dict) else ""
            if not isinstance(tid, int) or status not in STATUS_NAMES:
                out.append({"task": tid, "result": "error", "message": "Wrong change."})
                continue
            with self.db() as con:
                t = con.execute("SELECT status, updated_at, title, created_by, assignee_id FROM tasks WHERE id = ? AND workspace_id = ? AND "
                                "deleted_at IS NULL", (tid, ws)).fetchone()
            if not t:
                out.append({"task": tid, "result": "error", "message": "Task not found."})
                continue
            actor = {"id":user_id,"role":self.member_role(ws,user_id)}
            if not self.can_edit(actor,t):
                out.append({"task":tid,"result":"error","message":"You can only move tasks you created or that are assigned to you."})
                continue
            if t["status"] == status:
                out.append({"task": tid, "result": "same", "status": status})
                continue
            try:                                        # the phone sends UTC ("...Z"); the database keeps server time
                at_db = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone().replace(tzinfo=None) \
                    .strftime("%Y-%m-%d %H:%M:%S") if at.endswith("Z") else at.replace("T", " ")[:19]
            except ValueError:
                at_db = ""
            if at_db and t["updated_at"] and t["updated_at"] > at_db:
                out.append({"task": tid, "result": "conflict", "status": t["status"], "title": t["title"],
                            "message": "Somebody changed this task while you were offline. Your move was not used."})
                continue
            try:
                self.set_status(user_id, ws, tid, status)
                out.append({"task": tid, "result": "saved", "status": status})
            except TaskError as e:
                out.append({"task": tid, "result": "error", "message": str(e)})
        return out

    # ================================================================ due dates into Google Calendar / Outlook
    def _fernet(self):
        from cryptography.fernet import Fernet
        key = (self.env.get("SECRET_KEY") or self.env.get("TASKFLOW_SECRET") or self.secret_key()).encode()
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"calendar-tokens:" + key).digest()))

    def _seal(self, text):
        return self._fernet().encrypt(text.encode()).decode() if text else ""

    def _open(self, text):
        try:
            return self._fernet().decrypt(text.encode()).decode() if text else ""
        except Exception:
            return ""

    def calendar_api(self, provider):
        p = CALENDAR_APIS.get(provider)
        if not p:
            return None
        cid, secret = self.env.get(f"{p['env']}_CLIENT_ID", ""), self.env.get(f"{p['env']}_CLIENT_SECRET", "")
        if not (cid and secret):
            return None
        tenant = self.env.get("MICROSOFT_TENANT", "common") or "common"
        return dict(p, id=provider, client_id=cid, client_secret=secret, auth=p["auth"].replace("{tenant}", tenant),
                    token=p["exchange_url"].replace("{tenant}", tenant))

    def calendar_apis(self):
        return [c for c in (self.calendar_api(n) for n in CALENDAR_APIS) if c]

    def calendar_consent_url(self, provider, redirect_uri):
        cfg = self.calendar_api(provider)
        if not cfg:
            raise TaskError("This calendar is not set up on the server.")
        state = secrets.token_urlsafe(24)
        q = {"client_id": cfg["client_id"], "redirect_uri": redirect_uri, "response_type": "code", "scope": cfg["scope"],
             "state": state}
        if provider == "google":
            q.update(access_type="offline", prompt="consent", include_granted_scopes="true")
        return cfg["auth"] + "?" + urllib.parse.urlencode(q), state

    def _token_call(self, cfg, data):
        body = urllib.parse.urlencode(dict(data, client_id=cfg["client_id"], client_secret=cfg["client_secret"])).encode()
        req = urllib.request.Request(cfg["token"], data=body, method="POST", headers={
            "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
        with (self.http or urllib.request.urlopen)(req, timeout=15) as resp:
            got = json.loads(resp.read().decode())
        if "access_token" not in got:
            raise TaskError("The calendar did not give access.")
        return got

    def calendar_connect(self, user_id, provider, code, redirect_uri):
        cfg = self.calendar_api(provider)
        if not cfg or not code:
            raise TaskError("The calendar did not give access.")
        got = self._token_call(cfg, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri})
        expires = (datetime.now() + timedelta(seconds=int(got.get("expires_in", 3600)) - 60)).strftime("%Y-%m-%d %H:%M:%S")
        with self.db() as con:
            old = con.execute("SELECT id, refresh_token FROM calendar_links WHERE user_id = ? AND provider = ?",
                              (user_id, provider)).fetchone()
            refresh = self._seal(got.get("refresh_token", "")) or (old["refresh_token"] if old else "")
            if old:
                con.execute("UPDATE calendar_links SET access_token = ?, refresh_token = ?, expires_at = ?, "
                            "last_status = '' WHERE id = ?", (self._seal(got["access_token"]), refresh, expires, old["id"]))
            else:
                con.execute("INSERT INTO calendar_links (user_id, provider, access_token, refresh_token, expires_at, "
                            "created_at) VALUES (?,?,?,?,?,?)",
                            (user_id, provider, self._seal(got["access_token"]), refresh, expires, now()))
            self.log(con, user_id, "calendar_linked", provider)

    def calendar_links(self, user_id):
        with self.db() as con:
            rows = [dict(r) for r in con.execute(
                "SELECT l.id, l.provider, l.last_push, l.last_status, l.created_at, "
                "(SELECT COUNT(*) FROM calendar_events e WHERE e.user_id = l.user_id AND e.provider = l.provider) AS events "
                "FROM calendar_links l WHERE l.user_id = ? ORDER BY l.provider", (user_id,))]
        for r in rows:
            r["name"] = CALENDAR_APIS.get(r["provider"], {}).get("name", r["provider"])
        return rows

    def calendar_disconnect(self, user_id, provider):
        with self.db() as con:
            con.execute("DELETE FROM calendar_links WHERE user_id = ? AND provider = ?", (user_id, provider))
            con.execute("DELETE FROM calendar_events WHERE user_id = ? AND provider = ?", (user_id, provider))

    def _calendar_token(self, link, cfg):
        if link["expires_at"] and link["expires_at"] > now() and link["access_token"]:
            return self._open(link["access_token"])
        refresh = self._open(link["refresh_token"])
        if not refresh:
            raise TaskError("Access to the calendar ended. Connect it again.")
        got = self._token_call(cfg, {"grant_type": "refresh_token", "refresh_token": refresh})
        expires = (datetime.now() + timedelta(seconds=int(got.get("expires_in", 3600)) - 60)).strftime("%Y-%m-%d %H:%M:%S")
        with self.db() as con:
            con.execute("UPDATE calendar_links SET access_token = ?, expires_at = ?, refresh_token = ? WHERE id = ?",
                        (self._seal(got["access_token"]), expires,
                         self._seal(got["refresh_token"]) if got.get("refresh_token") else link["refresh_token"],
                         link["id"]))
        return got["access_token"]

    def _event_body(self, provider, t, base):
        due = date.fromisoformat(t["due_date"])
        link = f"{base}/tasks/{t['id']}" if base else ""
        text = (f"{t['ws']} · TaskFlow\n{link}").strip()
        if provider == "google":
            return {"summary": t["title"], "description": text, "start": {"date": due.isoformat()},
                    "end": {"date": (due + timedelta(days=1)).isoformat()}, "transparency": "transparent"}
        return {"subject": t["title"], "body": {"contentType": "text", "content": text}, "isAllDay": True,
                "showAs": "free", "start": {"dateTime": f"{due.isoformat()}T00:00:00", "timeZone": "UTC"},
                "end": {"dateTime": f"{(due + timedelta(days=1)).isoformat()}T00:00:00", "timeZone": "UTC"}}

    def _calendar_call(self, method, url, token, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"})
        with (self.http or urllib.request.urlopen)(req, timeout=15) as resp:
            raw = resp.read()
            return json.loads(raw.decode()) if raw else {}

    def push_calendar(self, user_id, provider):
        """Write the open tasks of the person that have a due date into the calendar; change the events of tasks
        that changed; remove the events of tasks that are done, deleted or have no due date any more."""
        cfg = self.calendar_api(provider)
        with self.db() as con:
            link = con.execute("SELECT * FROM calendar_links WHERE user_id = ? AND provider = ?",
                               (user_id, provider)).fetchone()
        if not cfg or not link:
            return None
        link = dict(link)
        base = self.env.get("APP_URL", "").rstrip("/")
        out = {"created": 0, "updated": 0, "removed": 0}
        try:
            token = self._calendar_token(link, cfg)
            with self.db() as con:
                tasks = {r["id"]: dict(r) for r in con.execute(
                    "SELECT t.id, t.title, t.due_date, w.name AS ws FROM tasks t JOIN workspaces w ON w.id = t.workspace_id "
                    "JOIN memberships m ON m.workspace_id = t.workspace_id AND m.user_id = t.assignee_id "
                    "WHERE t.assignee_id = ? AND t.deleted_at IS NULL AND t.status != 'done' AND t.due_date IS NOT NULL "
                    "ORDER BY t.due_date LIMIT ?", (user_id, PUSH_MAX))}
                have = {r["task_id"]: dict(r) for r in con.execute(
                    "SELECT * FROM calendar_events WHERE user_id = ? AND provider = ?", (user_id, provider))}
            for tid, t in tasks.items():
                fp = hashlib.sha1(f"{t['title']}|{t['due_date']}|{t['ws']}".encode(), usedforsecurity=False).hexdigest()[:16]
                ev = have.get(tid)
                if ev and ev["fingerprint"] == fp:
                    continue
                body = self._event_body(provider, t, base)
                if ev:
                    self._calendar_call("PATCH", f"{cfg['events']}/{ev['event_id']}", token, body)
                    with self.db() as con:
                        con.execute("UPDATE calendar_events SET fingerprint = ? WHERE user_id = ? AND provider = ? AND "
                                    "task_id = ?", (fp, user_id, provider, tid))
                    out["updated"] += 1
                else:
                    got = self._calendar_call("POST", cfg["events"], token, body)
                    with self.db() as con:
                        con.execute("INSERT INTO calendar_events (user_id, provider, task_id, event_id, fingerprint) "
                                    "VALUES (?,?,?,?,?)", (user_id, provider, tid, str(got.get("id", "")), fp))
                    out["created"] += 1
            for tid, ev in have.items():
                if tid in tasks:
                    continue
                try:
                    self._calendar_call("DELETE", f"{cfg['events']}/{ev['event_id']}", token)
                except urllib.error.HTTPError as e:
                    if e.code not in (404, 410):                 # already gone in the calendar: fine
                        raise
                with self.db() as con:
                    con.execute("DELETE FROM calendar_events WHERE user_id = ? AND provider = ? AND task_id = ?",
                                (user_id, provider, tid))
                out["removed"] += 1
            status = f"{out['created']} new, {out['updated']} changed, {out['removed']} removed"
        except Exception as e:
            status = f"failed: {str(e)[:120]}"
            out = None
        with self.db() as con:
            con.execute("UPDATE calendar_links SET last_push = ?, last_status = ? WHERE id = ?", (now(), status, link["id"]))
        return out if out is not None else status

    def push_due_calendars(self):
        with self.db() as con:
            rows = [(r[0], r[1]) for r in con.execute(
                "SELECT user_id, provider FROM calendar_links WHERE last_push IS NULL OR last_push < ? ORDER BY id LIMIT 20",
                (ago(hours=PUSH_HOURS),))]
        return [self.push_calendar(u, p) for u, p in rows]

    # ================================================================ SCIM 2.0 (company directories)
    def create_scim_key(self, admin_id, ws):
        token = "scim_" + secrets.token_urlsafe(32)
        with self.db() as con:
            if con.execute("SELECT COUNT(*) FROM scim_keys WHERE workspace_id = ?", (ws,)).fetchone()[0] >= 3:
                raise TaskError("A workspace can have at most 3 directory keys.")
            con.execute("INSERT INTO scim_keys (workspace_id, token_hash, prefix, created_by, created_at) VALUES (?,?,?,?,?)",
                        (ws, _hash(token), token[:10], admin_id, now()))
            self.log(con, admin_id, "scim_key_created", "", ws=ws)
        return token

    def scim_keys(self, ws):
        with self.db() as con:
            return [dict(r) for r in con.execute("SELECT id, prefix, created_at, last_used FROM scim_keys "
                                                 "WHERE workspace_id = ? ORDER BY id", (ws,))]

    def delete_scim_key(self, admin_id, ws, kid):
        with self.db() as con:
            con.execute("DELETE FROM scim_keys WHERE id = ? AND workspace_id = ?", (kid, ws))

    def scim_auth(self, header):
        token = (header or "")[7:].strip() if (header or "").startswith("Bearer ") else ""
        if not token.startswith("scim_"):
            return None
        with self.db() as con:
            k = con.execute("SELECT id, workspace_id FROM scim_keys WHERE token_hash = ?", (_hash(token),)).fetchone()
            if not k:
                return None
            con.execute("UPDATE scim_keys SET last_used = ? WHERE id = ?", (now(), k["id"]))
            return k["workspace_id"]

    def _scim_user(self, con, ws, uid):
        u = con.execute("SELECT id, name, email, created_at FROM users WHERE id = ?", (uid,)).fetchone()
        if not u:
            return None
        link = con.execute("SELECT external_id, active FROM scim_links WHERE workspace_id = ? AND user_id = ?",
                           (ws, uid)).fetchone()
        member = con.execute("SELECT 1 FROM memberships WHERE workspace_id = ? AND user_id = ?", (ws, uid)).fetchone()
        if not link and not member:
            return None
        parts = u["name"].split(" ", 1)
        return {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "id": str(u["id"]),
                "externalId": link["external_id"] if link else "", "userName": u["email"],
                "name": {"formatted": u["name"], "givenName": parts[0], "familyName": parts[1] if len(parts) > 1 else ""},
                "displayName": u["name"], "emails": [{"value": u["email"], "primary": True, "type": "work"}],
                "active": bool(member), "meta": {"resourceType": "User", "created": u["created_at"].replace(" ", "T") + "Z",
                                                  "location": f"/scim/v2/Users/{u['id']}"}}

    def scim_list(self, ws, filt="", start=1, count=100):
        start, count = max(1, int(start or 1)), max(0, min(200, int(count or 100)))
        with self.db() as con:
            ids = [r[0] for r in con.execute(
                "SELECT user_id FROM memberships WHERE workspace_id = ? UNION SELECT user_id FROM scim_links "
                "WHERE workspace_id = ? ORDER BY 1", (ws, ws))]
            users = [self._scim_user(con, ws, i) for i in ids]
        users = [u for u in users if u]
        m = re.match(r'\s*(userName|externalId|emails\.value)\s+eq\s+"([^"]*)"\s*$', filt or "", re.I)
        if filt and not m:
            raise TaskError("Only the filters userName eq, externalId eq and emails.value eq are supported.")
        if m:
            key, val = m.group(1).lower(), m.group(2).lower()
            users = [u for u in users if (u["userName"].lower() == val if key in ("username", "emails.value")
                                          else u["externalId"].lower() == val)]
        page = users[start - 1:start - 1 + count]
        return {"schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"], "totalResults": len(users),
                "startIndex": start, "itemsPerPage": len(page), "Resources": page}

    def scim_get(self, ws, uid):
        with self.db() as con:
            return self._scim_user(con, ws, uid)

    @staticmethod
    def _scim_fields(p):
        email = str(p.get("userName") or "").strip().lower()
        if not email:
            for e in p.get("emails") or []:
                if isinstance(e, dict) and e.get("value"):
                    email = str(e["value"]).strip().lower()
                    break
        n = p.get("name") or {}
        name = (n.get("formatted") or " ".join(x for x in (n.get("givenName"), n.get("familyName")) if x)
                or p.get("displayName") or email.split("@")[0])
        return email, " ".join(str(name).split())[:80], str(p.get("externalId") or "")[:120], p.get("active", True) is not False

    def scim_create(self, ws, p):
        email, name, ext, active = self._scim_fields(p)
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise TaskError("userName must be an email address.")
        with self.db() as con:
            u = con.execute("SELECT id FROM users WHERE lower(email) = ?", (email,)).fetchone()
            if u and con.execute("SELECT 1 FROM scim_links WHERE workspace_id = ? AND user_id = ?",
                                 (ws, u["id"])).fetchone():
                raise KeyError("exists")
        if u:
            uid = u["id"]
        else:
            uid = self.create_user(name if len(name) >= 2 else email.split("@")[0], email,
                                   "Dir!" + secrets.token_urlsafe(18) + "7a")
        with self.db() as con:
            con.execute("INSERT INTO scim_links (workspace_id, user_id, external_id, active, created_at) VALUES (?,?,?,?,?)",
                        (ws, uid, ext, 1 if active else 0, now()))
            self._scim_membership(con, ws, uid, active)
            self.log(con, None, "scim_user", f"{email} added", ws=ws)
            return self._scim_user(con, ws, uid)

    def _scim_membership(self, con, ws, uid, active):
        has = con.execute("SELECT 1 FROM memberships WHERE workspace_id = ? AND user_id = ?", (ws, uid)).fetchone()
        if active and not has:
            con.execute("INSERT INTO memberships (workspace_id, user_id, role, created_at) VALUES (?,?,?,?)",
                        (ws, uid, "member", now()))
        elif not active and has:
            if con.execute("SELECT role FROM memberships WHERE workspace_id = ? AND user_id = ?", (ws, uid)).fetchone()[0] \
                    == "admin" and con.execute("SELECT COUNT(*) FROM memberships WHERE workspace_id = ? AND role = 'admin'",
                                               (ws,)).fetchone()[0] <= 1:
                raise TaskError("The last administrator of a workspace cannot be removed.")
            con.execute("DELETE FROM memberships WHERE workspace_id = ? AND user_id = ?", (ws, uid))
            con.execute("UPDATE tasks SET assignee_id = NULL WHERE workspace_id = ? AND assignee_id = ?", (ws, uid))
        con.execute("UPDATE scim_links SET active = ? WHERE workspace_id = ? AND user_id = ?", (1 if active else 0, ws, uid))

    def scim_replace(self, ws, uid, p):
        email, name, ext, active = self._scim_fields(p)
        with self.db() as con:
            if not self._scim_user(con, ws, uid):
                return None
            if not con.execute("SELECT 1 FROM scim_links WHERE workspace_id = ? AND user_id = ?", (ws, uid)).fetchone():
                con.execute("INSERT INTO scim_links (workspace_id, user_id, external_id, active, created_at) "
                            "VALUES (?,?,?,?,?)", (ws, uid, ext, 1, now()))
            if ext:
                con.execute("UPDATE scim_links SET external_id = ? WHERE workspace_id = ? AND user_id = ?", (ext, ws, uid))
            if len(name) >= 2:
                con.execute("UPDATE users SET name = ? WHERE id = ?", (name, uid))
            self._scim_membership(con, ws, uid, active)
            self.log(con, None, "scim_user", f"{uid} {'active' if active else 'removed'}", ws=ws)
            return self._scim_user(con, ws, uid)

    def scim_patch(self, ws, uid, p):
        cur = self.scim_get(ws, uid)
        if not cur:
            return None
        for op in p.get("Operations") or []:
            kind, path, value = str(op.get("op", "")).lower(), str(op.get("path") or ""), op.get("value")
            if kind not in ("replace", "add"):
                continue
            items = value if isinstance(value, dict) and not path else {path: value}
            for k, v in items.items():
                if k == "active":
                    cur["active"] = v in (True, "true", "True")
                elif k in ("name.formatted", "displayName"):
                    cur["name"] = {"formatted": str(v)}
                elif k == "name" and isinstance(v, dict):
                    cur["name"] = v
                elif k == "externalId":
                    cur["externalId"] = str(v)
        return self.scim_replace(ws, uid, cur)

    def scim_delete(self, ws, uid):
        with self.db() as con:
            if not self._scim_user(con, ws, uid):
                return False
            self._scim_membership(con, ws, uid, False)
            con.execute("DELETE FROM scim_links WHERE workspace_id = ? AND user_id = ?", (ws, uid))
            return True

    # ================================================================ estimate that knows each person
    def person_speed(self, ws, rows=None, exclude=None):
        """For every person: the median of (logged time / estimate) over their finished tasks that have both.
        1.0 = works as estimated, 1.5 = needs half as much time again. Used from 3 tasks on."""
        rows = rows if rows is not None else self._estimate_rows(ws)
        ratios = {}
        for r in rows:
            if r["id"] == exclude or not (r["logged"] and r["estimate_minutes"] and r["assignee_id"]):
                continue
            ratios.setdefault(r["assignee_id"], []).append(r["logged"] / r["estimate_minutes"])
        return {uid: {"factor": round(min(3.0, max(0.5, statistics.median(v))), 2), "tasks": len(v)}
                for uid, v in ratios.items() if len(v) >= 3}

    @staticmethod
    def _personal(rows, s, speeds, assignee_id):
        """Turn the real minutes of the similar tasks into "estimate minutes" (divide by the speed of the person who
        did them), take the weighted mean, then multiply by the speed of the new assignee."""
        who = {r["id"]: r["assignee_id"] for r in rows}
        weight = sum(e["similarity"] for e in s["examples"]) or 1.0
        norm = sum(e["similarity"] * e["minutes"] / speeds.get(who.get(e["id"]), {"factor": 1.0})["factor"]
                   for e in s["examples"]) / weight
        mine = speeds.get(assignee_id, {"factor": 1.0})["factor"]
        return max(5, int(round(norm * mine / 5.0)) * 5)

    def suggest_estimate(self, ws, title, project_id=None, exclude=None, k=5, assignee_id=None, labels=None,
                         priority=None):
        """The suggestion of the first part of 1.4, corrected for the speed of the people: the time of each similar
        task is first brought back to "estimate minutes" of its own person, then turned into the time of the new
        assignee."""
        rows = self._estimate_rows(ws)
        q = {"title": title, "project_id": project_id, "assignee_id": assignee_id,
             "labels": [int(x) for x in labels or [] if str(x).isdigit()], "priority": priority}
        s = self._knn(rows, q, exclude, k, "v4")
        if s:
            speeds = self.person_speed(ws, rows, exclude)
            minutes = self._personal(rows, s, speeds, assignee_id)
            if minutes != s["minutes"]:
                s["base_minutes"], s["minutes"] = s["minutes"], minutes
                if assignee_id in speeds:
                    s["speed"] = speeds[assignee_id]
        return s

    def estimate_accuracy(self, ws):
        out = super().estimate_accuracy(ws)
        rows = self._estimate_rows(ws)
        errs = []
        for r in rows:
            if not r["logged"]:
                continue
            q = {"title": r["title"], "project_id": r["project_id"], "assignee_id": r["assignee_id"],
                 "labels": list(r["labels"]), "priority": r["priority"]}
            s = self._knn(rows, q, r["id"], 5, "v4")
            if not s:
                continue
            m = self._personal(rows, s, self.person_speed(ws, rows, r["id"]), r["assignee_id"])
            errs.append(abs(m - r["logged"]) / r["logged"])
        out["personal"] = {"answered": len(errs), "error": round(100 * sum(errs) / len(errs)) if errs else None,
                           "close": round(100 * sum(1 for e in errs if e <= 0.25) / len(errs)) if errs else None}
        return out

    # ================================================================ old files from the database to S3
    def files_in_database(self):
        with self.db() as con:
            r = con.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM attachments WHERE storage != 's3'").fetchone()
        return {"files": r[0], "bytes": r[1]}

    def move_files_to_storage(self, admin_id=None, limit=50):
        """Move files that are still kept in the database into the S3 storage (needs S3_BUCKET). A file that cannot
        be uploaded simply stays where it is."""
        if self.objects is None or not self.objects.enabled:
            raise TaskError("Set S3_BUCKET (and the keys) first: there is no storage to move the files to.")
        with self.db() as con:
            rows = [dict(r) for r in con.execute("SELECT id, task_id, workspace_id, name, mime FROM attachments "
                                                 "WHERE storage != 's3' ORDER BY id LIMIT ?", (limit,))]
        out = {"moved": 0, "failed": 0}
        for a in rows:
            full = self.attachment(a["id"], with_data=True)
            data = full.get("bytes") if full else None
            if not data:
                out["failed"] += 1
                continue
            key = f"ws{a['workspace_id']}/task{a['task_id']}/{a['id']}-{secrets.token_hex(4)}-{a['name']}"
            try:
                self.objects.put(key, data, a["mime"])
            except Exception:
                out["failed"] += 1
                continue
            with self.db() as con:
                con.execute("UPDATE attachments SET data = '', storage = 's3', storage_key = ? WHERE id = ?", (key, a["id"]))
            out["moved"] += 1
        out["left"] = self.files_in_database()["files"]
        if admin_id:
            with self.db() as con:
                self.log(con, admin_id, "files_moved", f"{out['moved']} moved, {out['failed']} failed")
        return out

    # ================================================================ calendars: own interval, "check now"
    def sync_due_calendars(self):
        hours = int(self.site("calendar_hours") or 6)
        with self.db() as con:
            ids = [r[0] for r in con.execute("SELECT id FROM calendar_subs WHERE last_sync IS NULL OR last_sync < ? "
                                             "ORDER BY id LIMIT 10", (ago(hours=hours),))]
        return [self.sync_calendar_sub(i) for i in ids]

    def sync_calendar_now(self, user_id, sid):
        with self.db() as con:
            if not con.execute("SELECT 1 FROM calendar_subs WHERE id = ? AND user_id = ?", (sid, user_id)).fetchone():
                raise TaskError("Calendar not found.")
            con.execute("UPDATE calendar_subs SET last_sync = ? WHERE id = ?", (now(), sid))   # no double click
        return self.sync_calendar_sub(sid)

    # ================================================================ the background jobs of this part
    def v4_housekeeping(self):
        out = super().v4_housekeeping()
        for name, job in (("scheduled_rules", self.run_scheduled_rules), ("admin_report", self.send_admin_report),
                          ("calendar_push", lambda: len(self.push_due_calendars()))):
            try:
                out[name] = job()
            except Exception as e:                     # one broken job must not stop the others
                out[name] = f"failed: {str(e)[:80]}"
        return out
