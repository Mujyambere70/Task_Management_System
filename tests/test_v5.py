from datetime import date
from io import BytesIO
from pypdf import PdfReader
from support import Base
from core import TaskError
from v5_store import action_items, highlights


class Release(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.t = self.store.create_task(1, 1, dict(title="Revision board sprint"))
        self.url = f"/api/v5/tasks/{self.t}/focus"

    def send(self, url, **data):
        return self.post_json(url, dict(workspace_id=1, **data))

    def test_batch(self):
        data = dict(items=[dict(title="Release candidate")], token="b" * 20)
        a = self.send("/api/v5/tasks", **data)
        self.assertEqual(len(a.json["ids"]), 1)
        self.assertEqual(self.send("/api/v5/tasks", **data).json, a.json)

    def test_rollback(self):
        with self.assertRaises(TaskError):
            self.store.batch_tasks(
                1, 1, [dict(title="Uniquequasar"), dict(title="x")], "a" * 16
            )
        self.assertFalse(self.store.similar(1, "Uniquequasar"))

    def test_boundary(self):
        self.assertEqual(
            self.post_json(
                self.url, dict(workspace_id=876, action="start")
            ).status_code,
            403,
        )
        self.assertGreaterEqual(self.c.post(self.url, json={}).status_code, 400)
        self.assertFalse(self.store.similar(999, "Revision board sprint"))
        self.assertRaises(TaskError, self.store.attachment_pdf, 1, 999, self.t)
        self.assertRaises(
            TaskError,
            self.store.batch_tasks,
            1,
            1,
            [dict(title="Hello", column_id=999)],
            "x" * 20,
        )

    def test_focus(self):
        start = self.send(self.url, action="start", minutes=1).json
        self.assertEqual(
            self.send(self.url, action="start", minutes=1).status_code, 400
        )
        self.assertEqual(
            self.send(self.url, action="finish", token=start["token"]).status_code, 400
        )
        with self.store.db() as c:
            c.execute(
                "UPDATE focus_sessions SET started_at=? WHERE token=?",
                ("2024-01-01 10:00:00", start["token"]),
            )
        for _ in range(2):
            self.assertEqual(
                self.send(self.url, action="finish", token=start["token"]).status_code,
                200,
            )
        self.assertEqual(
            [x["note"] for x in self.store.time_entries(self.t)], ["[Pomodoro]"]
        )

    def test_rotation(self):
        t = self.store.create_task(
            1,
            1,
            dict(
                title="Wash plates",
                assignee_id=1,
                repeat="daily",
                due_date="2099-01-01",
                rotate_assignees=[1, 2],
            ),
        )
        self.store.set_status(1, 1, t, "done")
        with self.store.db() as c:
            r = c.execute(
                "SELECT id,assignee_id FROM tasks WHERE repeat_parent=?", (t,)
            ).fetchone()
            self.assertEqual(r[1], 2)
        self.store.set_status(1, 1, r[0], "done")
        self.assertRaises(
            TaskError,
            self.store.create_task,
            1,
            1,
            dict(
                title="Bad pool",
                repeat="daily",
                due_date="2099-01-01",
                rotate_assignees=[999],
            ),
        )

    def test_actions(self):
        text = "WEBVTT\n00:01 --> 00:04\nAda will send urgent files tomorrow."
        rows = action_items(text, [dict(name="Ada Joy", id=4)], date(2026, 1, 31))
        self.assertEqual(
            (
                len(rows),
                rows[0]["due_date"],
                rows[0]["assignee_id"],
                rows[0]["priority"],
            ),
            (1, "2026-02-01", 4, "urgent"),
        )
        self.assertTrue(self.send("/api/v5/meeting", text=text).json["items"])

    def test_similarity(self):
        self.assertEqual(
            self.c.get("/api/v5/tasks/similar?q=Revision+board+sprint").json["items"][
                0
            ]["score"],
            100,
        )
        self.assertFalse(self.store.similar(1, "Revision board sprint", self.t))

    def test_summary(self):
        self.assertEqual(
            highlights(["One decision.", "One decision."]), ["One decision."]
        )
        for i in range(5):
            self.store.add_comment(1, 1, self.t, f"Agreed to send part {i}.")
        self.assertEqual(
            len(self.c.get(f"/api/v5/tasks/{self.t}/summary").json["items"]), 3
        )

    def test_document(self):
        self.store.add_attachment(
            1, self.t, "inventory.csv", b"quantity,item\n3,shirts"
        )
        r = self.c.get(f"/tasks/{self.t}/attachments.pdf")
        pdf = PdfReader(BytesIO(r.data))
        self.assertEqual(len(pdf.pages), 2)
        self.assertIn("shirts", pdf.pages[1].extract_text())

    def test_estimates(self):
        self.assertIn("v5", self.store.estimate_accuracy(1))
        self.assertIn(b"Version 1.5", self.c.get("/reports/estimates").data)

    def test_log_and_stop(self):
        session = self.send(self.url, action="start", minutes=2).json
        self.assertEqual(
            self.send(self.url, action="read").json["token"], session["token"]
        )
        self.assertRaises(TaskError, self.store.start_timer, 1, self.t)
        self.send(self.url, action="stop", token=session["token"])
        self.assertFalse(self.store.time_entries(self.t))
        self.store.start_timer(1, self.t)
        self.assertEqual(
            self.send(self.url, action="start", minutes=2).status_code, 400
        )

    def test_mixed_bundle(self):
        from PIL import Image
        from reportlab.pdfgen.canvas import Canvas

        pic = BytesIO()
        Image.new("RGB", (22, 20), "red").save(pic, "PNG")
        self.store.add_attachment(1, self.t, "tiny.png", pic.getvalue())
        source = BytesIO()
        pdf = Canvas(source)
        pdf.drawString(35, 400, "Page")
        pdf.save()
        self.store.add_attachment(1, self.t, "notes.pdf", source.getvalue())
        self.store.add_attachment(1, self.t, "readme.txt", b"Check this")
        self.assertEqual(
            len(PdfReader(BytesIO(self.store.attachment_pdf(1, 1, self.t))).pages), 4
        )

    def test_custom_board(self):
        self.store.start_custom_columns(1, 1)
        col = self.store.columns(1)[1]
        ids = self.store.batch_tasks(
            1, 1, [dict(title="From photo", column_id=col["id"])], "z" * 20
        )
        self.assertEqual(self.store.task(ids[0], ws=1)["status"], col["base_status"])

    def test_nonmember_and_guest(self):
        self.assertEqual(
            self.app.test_client().get("/api/v5/tasks/similar?q=abc").status_code, 302
        )
        self.assertEqual(self.c.get("/tasks/999999/attachments.pdf").status_code, 404)
        self.assertEqual(
            self.send("/api/v5/meeting", text="x" * 40001).status_code, 400
        )
        self.assertEqual(
            self.send("/api/v5/tasks", items=[], token="bad").status_code, 400
        )

    def test_offline_permission(self):
        result = self.store.apply_offline_changes(
            2, 1, [dict(task=self.t, status="done")]
        )
        self.assertEqual(result[0]["result"], "error")
        self.assertEqual(self.store.task(self.t, ws=1)["status"], "todo")

    def test_nonce_and_headers(self):
        a, b = self.c.get("/board"), self.c.get("/board")
        self.assertNotEqual(
            a.headers["Content-Security-Policy"], b.headers["Content-Security-Policy"]
        )
        self.assertIn(b'nonce="', a.data)
        self.assertIn("microphone=(self)", a.headers["Permissions-Policy"])
        self.assertIn(
            "microphone=()", self.c.get("/tasks").headers["Permissions-Policy"]
        )
