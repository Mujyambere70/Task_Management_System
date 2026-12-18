"""TaskFlow 1.5 workspace operations and deterministic local scoring."""

from collections import Counter
from datetime import date, datetime, timedelta
from math import sqrt, log
import json
import re
import secrets

from core import TaskError, now

V5_SCHEMA = """
CREATE TABLE IF NOT EXISTS task_imports (
 workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 token TEXT NOT NULL, ids TEXT NOT NULL, PRIMARY KEY(workspace_id,user_id,token)
);
CREATE TABLE IF NOT EXISTS focus_sessions (
 token TEXT PRIMARY KEY, workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
 task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 started_at TEXT NOT NULL, minutes INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_focus ON focus_sessions(user_id) WHERE state='running';
"""


def tokens(text):
    return re.findall(r"[^\W_]+", text.casefold())


def highlights(texts, limit=3):
    """Select informative sentences, retaining their original order."""
    parts = list(
        dict.fromkeys(
            s.strip()[:360]
            for text in texts
            for s in re.split(r"(?<=[.!?。！？])\s+|\n+", text)
            if len(s.strip()) >= 3
        )
    )
    freq = Counter(w for s in parts for w in set(tokens(s)) if len(w) > 2)

    def score(i):
        words = set(tokens(parts[i]))
        cue = bool(
            words.intersection(
                {
                    "agreed",
                    "due",
                    "blocked",
                    "decision",
                    "must",
                    "решили",
                    "срок",
                    "urgent",
                }
            )
        )
        return sum(freq[w] for w in words) / sqrt(max(len(words), 1)) + 3 * cue

    best = sorted(range(len(parts)), key=score, reverse=True)[:limit]
    return [parts[i] for i in sorted(best)]


def action_items(text, users, today=None):
    today = today or date.today()
    names = {}
    for u in users:
        if u["name"].strip():
            for n in {u["name"].casefold(), u["name"].split()[0].casefold()}:
                names.setdefault(n, set()).add(u["id"])
    found = {}
    for raw in re.split(r"\n|(?<=[.!?])\s+", text):
        line = re.sub(r"<[^>]{0,80}>", "", raw).strip(" \t-*•")
        if (
            not line
            or "-->" in line
            or line.isdigit()
            or line.startswith(("WEBVTT", "NOTE "))
        ):
            continue
        low = line.casefold()
        person = None
        for n in sorted(names, key=len, reverse=True):
            if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", low):
                person = next(iter(names[n])) if len(names[n]) == 1 else None
                break
        if not person and not re.search(
            r"\b(action|todo|to-do|will|must|should|please|need to|follow up|send|prepare|review|finish|"
            r"задача|нужно|завтра|сегодня|должен|demain|doit|mañana|debe|غدا|يجب|ejo)\b|明天|需要",
            low,
        ):
            continue
        due = ""
        for days, words in enumerate(
            (
                (
                    "today",
                    "сегодня",
                    "aujourd’hui",
                    "hoy",
                    "今天",
                    "اليوم",
                    "uyu munsi",
                ),
                ("tomorrow", "завтра", "demain", "mañana", "明天", "غدا", "ejo"),
            )
        ):
            if any(w in low for w in words):
                due = (today + timedelta(days=days)).isoformat()
        match = re.search(r"\bin (\d{1,3}) days?\b|\bnext week\b", low)
        if match:
            due = (today + timedelta(days=int(match[1] or 7))).isoformat()
        for i, name in enumerate(
            "monday tuesday wednesday thursday friday saturday sunday".split()
        ):
            if re.search(r"\b" + name + r"\b", low):
                due = (
                    today + timedelta(days=(i - today.weekday()) % 7 or 7)
                ).isoformat()
        explicit = re.search(r"\b\d{4}-\d\d-\d\d\b", low)
        priority = (
            "urgent"
            if re.search(r"urgent|asap|срочно|紧急|عاجل", low)
            else (
                "high"
                if re.search(r"important|high priority|важно", low)
                else "low" if "low priority" in low else "medium"
            )
        )
        found[low] = dict(
            title=line[:120],
            assignee_id=person,
            priority=priority,
            due_date=explicit[0] if explicit else due,
            status="todo",
        )
        if len(found) == 30:
            break
    return list(found.values())


class V5Mixin:
    def insert_task(self, con, user_id, ws, fields):
        f = self._check_task_fields(con, ws, fields)
        if (
            fields.get("column_id")
            and not con.execute(
                "SELECT 1 FROM board_columns WHERE id=? AND workspace_id=? AND base_status=?",
                (fields["column_id"], ws, f["status"]),
            ).fetchone()
        ):
            raise TaskError("Column not found.")
        if (
            f["due_date"]
            and f["due_date"] < date.today().isoformat()
            and not fields.get("_import")
        ):
            raise TaskError("Due date cannot be in the past.")
        ts = now()
        cur = con.execute(
            "INSERT INTO tasks (project_id, title, description, status, priority, assignee_id, created_by, "
            "due_date, created_at, updated_at, completed_at, workspace_id, estimate_minutes, start_date, sprint_id, "
            "repeat) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f["project_id"],
                f["title"],
                f["description"],
                f["status"],
                f["priority"],
                f["assignee_id"],
                user_id,
                f["due_date"],
                ts,
                ts,
                ts if f["status"] == "done" else None,
                ws,
                f["estimate_minutes"],
                f["start_date"],
                f["sprint_id"],
                f["repeat"],
            ),
        )
        tid = cur.lastrowid
        pool = self.rotation(con, ws, fields)
        if pool or fields.get("column_id"):
            con.execute(
                "UPDATE tasks SET rotate_assignees=?, column_id=? WHERE workspace_id=? AND id=?",
                (json.dumps(pool), fields.get("column_id"), ws, tid),
            )
        if "labels" in fields:
            self.set_task_labels(con, ws, tid, fields.get("labels"))
        self.log(con, user_id, "task_created", f["title"], tid, ws=ws, title=f["title"])
        if f["assignee_id"] and f["assignee_id"] != user_id:
            self._notify_assigned(con, user_id, f["assignee_id"], tid, f["title"], ws)
        self.notify_mentions(con, user_id, ws, tid, f["title"], f["description"])
        return tid

    def rotation(self, con, ws, fields):
        pool = fields.get("rotate_assignees", [])
        if not fields.get("repeat") or not pool:
            return []
        if not isinstance(pool, list) or not all(
            str(x).isdigit() and len(str(x)) <= 10 for x in pool
        ):
            raise TaskError("Choose active workspace members.")
        ids = list(dict.fromkeys(map(int, pool)))
        if not set(ids) <= self.active_ids(con, ws):
            raise TaskError("Choose active workspace members.")
        return ids

    def active_ids(self, con, ws):
        return {
            r[0]
            for r in con.execute(
                "SELECT u.id FROM users u JOIN memberships m ON m.user_id=u.id "
                "WHERE m.workspace_id=? AND u.active=1",
                (ws,),
            )
        }

    def next_rotation(self, con, task):
        pool = json.loads(task["rotate_assignees"] or "[]")
        current = task["assignee_id"]
        if not pool:
            return current, []
        active = self.active_ids(con, task["workspace_id"])
        start = pool.index(current) + 1 if current in pool else 0
        nxt = next((p for p in pool[start:] + pool[:start] if p in active), None)
        return nxt, [p for p in pool if p in active]

    def batch_tasks(self, uid, ws, rows, token):
        if (
            not isinstance(rows, list)
            or not 1 <= len(rows) <= 30
            or not isinstance(token, str)
            or not re.fullmatch(r"[a-zA-Z0-9-]{16,64}", token)
        ):
            raise TaskError("Check the preview.")
        with self.db() as con:
            # Serialize WIP checks and repeated submissions for this workspace.
            con.execute("UPDATE workspaces SET name=name WHERE id=?", (ws,))
            old = con.execute(
                "SELECT ids FROM task_imports WHERE workspace_id=? AND user_id=? AND token=?",
                (ws, uid, token),
            ).fetchone()
            if old:
                return json.loads(old[0])
            if con.execute(
                "SELECT 1 FROM custom_fields WHERE workspace_id=? AND required=1", (ws,)
            ).fetchone():
                raise TaskError("Use the full form for required custom fields.")
            ids = []
            for item in rows:
                if not isinstance(item, dict):
                    raise TaskError("Check the preview.")
                f = {
                    k: str(item.get(k) or "")
                    for k in ("title", "status", "assignee_id", "priority", "due_date")
                }
                if f["assignee_id"] and not re.fullmatch(
                    r"[1-9]\d{0,9}", f["assignee_id"]
                ):
                    raise TaskError("Choose active workspace members.")
                col = item.get("column_id")
                if not col:
                    default = con.execute(
                        "SELECT id FROM board_columns WHERE workspace_id=? AND base_status=? ORDER BY position,id LIMIT 1",
                        (ws, f["status"] or "todo"),
                    ).fetchone()
                    col = default[0] if default else None
                if col:
                    if not re.fullmatch(r"[1-9]\d{0,9}", str(col)):
                        raise TaskError("Column not found.")
                    columns = [
                        dict(r)
                        for r in con.execute(
                            "SELECT * FROM board_columns WHERE workspace_id=? ORDER BY position,id",
                            (ws,),
                        )
                    ]
                    target = next((c for c in columns if c["id"] == int(col)), None)
                    if not target:
                        raise TaskError("Column not found.")
                    if target["wip_limit"]:
                        tasks = [
                            dict(r)
                            for r in con.execute(
                                "SELECT id,status,column_id FROM tasks WHERE workspace_id=? AND deleted_at IS NULL",
                                (ws,),
                            )
                        ]
                        if (
                            len(self.place_in_columns(columns, tasks)[int(col)])
                            >= target["wip_limit"]
                        ):
                            raise TaskError("Column is full.")
                    f.update(status=target["base_status"], column_id=int(col))
                ids.append(self.insert_task(con, uid, ws, f))
            con.execute(
                "INSERT INTO task_imports(workspace_id,user_id,token,ids) VALUES (?,?,?,?)",
                (ws, uid, token, json.dumps(ids)),
            )
            return ids

    def similar(self, ws, title, exclude=0):
        q = Counter(tokens(title))
        if not q:
            return []
        with self.db() as con:
            docs = [
                (r[0], r[1], Counter(tokens(r[1])))
                for r in con.execute(
                    "SELECT id,title FROM tasks WHERE workspace_id=? AND id<>? AND deleted_at IS NULL ORDER BY id",
                    (ws, exclude),
                )
            ]
        df = Counter(w for _, _, d in docs for w in d)
        weights = {
            w: (1 + log((len(docs) + 1) / (1 + df[w]))) ** 2 for w in set(df) | set(q)
        }

        def dot(a, b):
            return sum(n * b[w] * weights[w] for w, n in a.items())

        hits = []
        for tid, name, d in docs:
            score = dot(q, d) / sqrt(max(1, dot(q, q) * dot(d, d)))
            if score >= 0.48:
                hits.append(dict(id=tid, title=name, score=round(score * 100)))
        return sorted(hits, key=lambda x: -x["score"])[:3]

    def thread_summary(self, ws, tid):
        with self.db() as con:
            comments = [
                r[0]
                for r in con.execute(
                    "SELECT c.body FROM comments c JOIN tasks t ON t.id=c.task_id "
                    "WHERE t.workspace_id=? AND t.id=? AND t.deleted_at IS NULL ORDER BY c.id DESC LIMIT 200",
                    (ws, tid),
                )
            ]
        return highlights(reversed(comments)) if len(comments) >= 5 else []

    def admin_report_text(self, today=None):
        subject, body = super().admin_report_text(today)
        return subject, body + "\n\nKey Highlights\n" + "\n".join(
            highlights(body.splitlines()[2:8])
        )

    def lock_timer(self, con, uid):
        con.execute("UPDATE users SET name=name WHERE id=?", (uid,))
        con.execute(
            "UPDATE focus_sessions SET state='stop' WHERE user_id=? AND state='running' AND NOT EXISTS "
            "(SELECT 1 FROM tasks t JOIN memberships m ON m.workspace_id=t.workspace_id "
            "WHERE t.id=focus_sessions.task_id AND t.workspace_id=focus_sessions.workspace_id "
            "AND m.user_id=? AND t.deleted_at IS NULL)",
            (uid, uid),
        )

    def focus(self, uid, ws, tid, action, minutes, token):
        with self.db() as con:
            if not con.execute(
                "SELECT id FROM tasks WHERE workspace_id=? AND id=? AND deleted_at IS NULL",
                (ws, tid),
            ).fetchone():
                raise TaskError("Task not found.")
            if action == "start":
                self.lock_timer(con, uid)
                if con.execute(
                    "SELECT 1 FROM time_entries WHERE user_id=? AND ended_at IS NULL",
                    (uid,),
                ).fetchone():
                    raise TaskError("A focus timer is already running.")
                if type(minutes) is not int or not 1 <= minutes <= 120:
                    raise TaskError("Check the duration.")
                token = secrets.token_hex(16)
                stamp = now()
                if not con.execute(
                    "INSERT INTO focus_sessions(token,workspace_id,task_id,user_id,started_at,minutes,state) "
                    "VALUES (?,?,?,?,?,?,'running') ON CONFLICT DO NOTHING",
                    (token, ws, tid, uid, stamp, minutes),
                ).rowcount:
                    raise TaskError("A focus timer is already running.")
                self.log(con, uid, "focus_started", str(minutes), tid, ws=ws)
                return dict(token=token, minutes=minutes, remaining=minutes * 60)
            row = con.execute(
                "SELECT * FROM focus_sessions WHERE workspace_id=? AND user_id=? AND task_id=? "
                "AND state='running'",
                (ws, uid, tid),
            ).fetchone()
            if not row:
                return {}
            elapsed = (
                datetime.fromisoformat(now())
                - datetime.fromisoformat(row["started_at"])
            ).total_seconds()
            left = max(0, int(60 * row["minutes"] - elapsed))
            if action == "read":
                return dict(token=row["token"], minutes=row["minutes"], remaining=left)
            if (
                action not in ("stop", "finish")
                or token != row["token"]
                or (action == "finish" and left)
            ):
                raise TaskError("Check the duration.")
            if con.execute(
                "UPDATE focus_sessions SET state=? WHERE token=? AND workspace_id=? AND user_id=? AND state='running'",
                (action, token, ws, uid),
            ).rowcount:
                if action == "finish":
                    self.log_focus(con, uid, ws, tid, row)
                else:
                    self.log(con, uid, "focus_cancelled", "", tid, ws=ws)
            return {}

    def attachment_pdf(self, uid, ws, tid):
        from v5_pdf import bundle

        task = self.task(tid, ws=ws)
        if not task:
            raise TaskError("Task not found.")
        with self.db() as con:
            files = list(
                con.execute(
                    "SELECT id,size FROM attachments WHERE task_id=? AND workspace_id=? ORDER BY id",
                    (tid, ws),
                )
            )
        if sum(r[1] for r in files) > 40 * 1024 * 1024:
            raise TaskError("Bundle exceeds 40 MB.")
        contents = []
        for row in files:
            item = self.attachment(row[0], with_data=True)
            if not item or item["workspace_id"] != ws or item["task_id"] != tid:
                raise TaskError("Check the attached files.")
            contents.append(item)
        result = bundle(task, contents)
        with self.db() as con:
            self.log(con, uid, "bundle_downloaded", str(len(files)), tid, ws=ws)
        return result

    def _estimate_rows(self, ws):
        rows = super()._estimate_rows(ws)
        with self.db() as con:
            meta = {
                r[0]: r
                for r in con.execute(
                    "SELECT t.id,COUNT(s.id),t.created_at FROM tasks t LEFT JOIN subtasks s "
                    "ON s.task_id=t.id WHERE t.workspace_id=? AND t.deleted_at IS NULL GROUP BY t.id,t.created_at",
                    (ws,),
                )
            }
        for r in rows:
            m = meta.get(r["id"])
            r.update(checks=m[1] if m else 0, hour=int(m[2][11:13]) // 6 if m else 0)
        return rows

    def _knn(self, rows, q, exclude=None, k=5, mode="v4"):
        if mode != "v5":
            return super()._knn(rows, q, exclude, k, mode)
        base = super()._knn(rows, q, exclude, len(rows), "v4")
        if not base:
            return None
        by_id = {r["id"]: r for r in rows}
        for e in base["examples"]:
            r = by_id[e["id"]]
            gap = abs(q["checks"] - r["checks"])
            complexity = lambda x: min(
                3, x["checks"] // 3 + int(x["priority"] in ("high", "urgent"))
            )
            factor = 1 / (1 + 0.06 * gap + 0.09 * abs(complexity(q) - complexity(r)))
            e["similarity"] = min(
                1, e["similarity"] * factor * (1.05 if q["hour"] == r["hour"] else 1)
            )
            # Small checklists are weak evidence. Shrink the correction toward one.
            e["scale"] = 1 + max(-0.1, min(0.1, (q["checks"] - r["checks"]) * 0.02))
        base["examples"] = sorted(base["examples"], key=lambda x: -x["similarity"])[:k]
        base["count"] = len(base["examples"])
        return base

    def _personal(self, rows, s, speeds, assignee_id):
        adjusted = [
            dict(e, minutes=e["minutes"] * e.get("scale", 1)) for e in s["examples"]
        ]
        return super()._personal(rows, dict(s, examples=adjusted), speeds, assignee_id)

    def suggest_estimate(
        self,
        ws,
        title,
        project_id=None,
        exclude=None,
        k=5,
        assignee_id=None,
        labels=None,
        priority=None,
    ):
        checks, hour = 0, datetime.now().hour // 6
        if exclude:
            with self.db() as con:
                r = con.execute(
                    "SELECT t.created_at,COUNT(s.id) FROM tasks t LEFT JOIN subtasks s ON s.task_id=t.id "
                    "WHERE t.workspace_id=? AND t.id=? GROUP BY t.created_at",
                    (ws, exclude),
                ).fetchone()
                if r:
                    checks, hour = r[1], int(r[0][11:13]) // 6
        rows = self._estimate_rows(ws)
        q = dict(
            title=title,
            project_id=project_id,
            assignee_id=assignee_id,
            priority=priority,
            labels=[int(x) for x in labels or [] if str(x).isdigit()],
            checks=checks,
            hour=hour,
        )
        s = self._knn(rows, q, exclude, k, "v5")
        if s:
            speeds = self.person_speed(ws, rows, exclude)
            s["base_minutes"] = super()._personal(rows, s, {}, None)
            s["minutes"] = self._personal(rows, s, speeds, assignee_id)
            if assignee_id in speeds:
                s["speed"] = speeds[assignee_id]
        return s

    def estimate_accuracy(self, ws):
        out = super().estimate_accuracy(ws)
        rows = self._estimate_rows(ws)
        errors = []
        for r in rows:
            if r["logged"]:
                s = self._knn(rows, r, r["id"], 5, "v5")
                if s:
                    value = self._personal(
                        rows, s, self.person_speed(ws, rows, r["id"]), r["assignee_id"]
                    )
                    errors.append(abs(value - r["logged"]) / r["logged"])
        out["v5"] = dict(
            answered=len(errors),
            error=round(100 * sum(errors) / len(errors)) if errors else None,
            close=(
                round(100 * sum(x <= 0.25 for x in errors) / len(errors))
                if errors
                else None
            ),
        )
        return out
