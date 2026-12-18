"""Member-only TaskFlow 1.5 endpoints."""

from collections import defaultdict, deque
from functools import wraps
from threading import Lock
from time import monotonic
from flask import abort, request, g, jsonify, Response
from core import TaskError
from i18n import translate_text
from v5_store import action_items


def register(app, store, login_required):
    requests = defaultdict(deque)
    lock = Lock()

    def member(fn):
        @login_required
        @wraps(fn)
        def run(**kwargs):
            uid, ws = g.user["id"], g.ws
            if not store.member_role(ws, uid) and not g.user["site_admin"]:
                abort(403)
            with lock:
                times = requests[uid, fn.__name__]
                t = monotonic()
                while times and times[0] < t - 60:
                    times.popleft()
                if len(times) >= (10 if fn.__name__ in ("pdf", "batch") else 90):
                    abort(429)
                times.append(t)
            data = {}
            if request.method == "POST":
                if (request.content_length or 0) > 160000:
                    abort(413)
                data = request.get_json()
                if not isinstance(data, dict) or data.get("workspace_id") != ws:
                    abort(403)
            try:
                return fn(uid, ws, data, **kwargs)
            except TaskError as e:
                return jsonify(error=translate_text(str(e))), 400

        return run

    @app.get("/api/v5/tasks/similar")
    @member
    def similar(uid, ws, data):
        return jsonify(
            items=store.similar(
                ws,
                request.args.get("q", "")[:120],
                request.args.get("exclude", 0, type=int),
            )
        )

    @app.get("/api/v5/tasks/<int:tid>/summary")
    @member
    def summary(uid, ws, data, tid):
        if not store.task(tid, ws=ws):
            abort(404)
        return jsonify(items=store.thread_summary(ws, tid))

    @app.post("/api/v5/meeting")
    @member
    def meeting(uid, ws, data):
        text = data.get("text")
        if not isinstance(text, str) or len(text) > 40000 or "\x00" in text:
            abort(400)
        return jsonify(items=action_items(text, store.users(ws, active_only=True)))

    @app.post("/api/v5/tasks")
    @member
    def batch(uid, ws, data):
        return jsonify(
            ids=store.batch_tasks(uid, ws, data.get("items"), data.get("token"))
        )

    @app.post("/api/v5/tasks/<int:tid>/focus")
    @member
    def focus(uid, ws, data, tid):
        return jsonify(
            store.focus(
                uid, ws, tid, data.get("action"), data.get("minutes"), data.get("token")
            )
        )

    @app.get("/tasks/<int:tid>/attachments.pdf")
    @member
    def pdf(uid, ws, data, tid):
        if not store.task(tid, ws=ws):
            abort(404)
        return Response(
            store.attachment_pdf(uid, ws, tid),
            mimetype="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="task-{tid}.pdf"',
                "Cache-Control": "private, no-store",
            },
        )
