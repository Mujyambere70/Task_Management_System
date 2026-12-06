"""
launch_views.py - pages and addresses of the launch part of TaskFlow 1.4.

    /share                          share links of the workspace: note, tags, end date, views; filter by tag
    /s/<token>                      what a visitor sees (read only, no account needed)
    /embed/<token>                  a shared board inside another site (<iframe>), only when the link allows it
    /qr                             dynamic QR codes: make, change where they lead, download (SVG / PNG), scans
    /q/<code>                       the address inside a printed code; counts the scan and sends the phone on
    /api/board/sync                 status moves made on the board without internet (sent when it is back)
    /calendar/connect/<provider>    write due dates into Google Calendar or Outlook (after the person agrees)
    /workspace/directory            SCIM keys for a company directory (Okta, Microsoft Entra ID ...)
    /scim/v2/...                    the SCIM 2.0 interface (Users, ServiceProviderConfig, ResourceTypes, Schemas)
    /api/openapi.json               machine-readable description of the REST API
    /developer/clients/<file>       small ready clients for Python and JavaScript
    /admin/report                   the weekly report of the site administrators (preview, send now)
    /admin/files/move               move files from the database to S3 storage
"""

import hashlib
import json
import os

from flask import Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for

import i18n
from core import TaskError
from launch_store import CALENDAR_APIS, CONDITIONS, QR_KINDS, SCHEDULES, SHARE_KINDS

HERE = os.path.dirname(os.path.abspath(__file__))
CLIENTS = {"taskflow_client.py": "text/x-python", "taskflow-client.js": "application/javascript"}
SCIM_JSON = "application/scim+json"
_asset_hashes = {}


def asset_version(path):
    """A short fingerprint of a static file: a new version of the file gets a new address, so the browser may keep
    every version for a year (Cache-Control: immutable) and still never shows an old one."""
    full = os.path.join(HERE, "static", path)
    try:
        mtime = os.path.getmtime(full)
    except OSError:
        return ""
    key = (path, mtime)
    if key not in _asset_hashes:
        with open(full, "rb") as f:
            _asset_hashes[key] = hashlib.sha1(f.read(), usedforsecurity=False).hexdigest()[:10]
    return _asset_hashes[key]


def openapi(base):
    """The REST API v1 as an OpenAPI 3.0 document (for Swagger UI, Postman, code generators)."""
    task = {"type": "object", "properties": {
        "id": {"type": "integer"}, "title": {"type": "string"}, "description": {"type": "string"},
        "status": {"type": "string", "enum": ["todo", "in_progress", "review", "done"]},
        "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
        "assignee_id": {"type": "integer", "nullable": True}, "project_id": {"type": "integer", "nullable": True},
        "due_date": {"type": "string", "format": "date", "nullable": True},
        "estimate_minutes": {"type": "integer", "nullable": True},
        "labels": {"type": "array", "items": {"type": "string"}}, "updated_at": {"type": "string"}}}
    new_task = {"type": "object", "required": ["title"], "properties": {
        k: v for k, v in task["properties"].items() if k not in ("id", "labels", "updated_at")}}
    err = {"description": "Error", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}
    ok = lambda desc, ref: {"description": desc, "content": {"application/json": {"schema": ref}}}   # noqa: E731
    one = {"type": "object", "properties": {"ok": {"type": "boolean"}, "task": {"$ref": "#/components/schemas/Task"}}}
    tid = [{"name": "task_id", "in": "path", "required": True, "schema": {"type": "integer"}}]
    return {
        "openapi": "3.0.3",
        "info": {"title": "TaskFlow REST API", "version": "1.4",
                 "description": "Personal keys are made on the API keys page. Send them as Authorization: Bearer tf_... "
                                "A key works for one workspace; at most 120 requests per minute."},
        "servers": [{"url": base + "/api/v1"}],
        "security": [{"bearer": []}],
        "components": {
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "schemas": {"Task": task, "NewTask": new_task,
                        "Error": {"type": "object", "properties": {"ok": {"type": "boolean"}, "error": {"type": "string"}}}}},
        "paths": {
            "/me": {"get": {"summary": "Who the key belongs to", "operationId": "me",
                            "responses": {"200": ok("You and the workspace of the key", {"type": "object"}), "401": err}}},
            "/projects": {"get": {"summary": "Projects of the workspace", "operationId": "listProjects",
                                  "responses": {"200": ok("Projects", {"type": "object"}), "401": err}}},
            "/tasks": {
                "get": {"summary": "List tasks", "operationId": "listTasks",
                        "parameters": [{"name": n, "in": "query", "schema": {"type": "string"}}
                                       for n in ("status", "priority", "assignee", "project", "q", "limit")],
                        "responses": {"200": ok("Tasks", {"type": "object", "properties": {
                            "tasks": {"type": "array", "items": {"$ref": "#/components/schemas/Task"}}}}), "401": err}},
                "post": {"summary": "Create a task", "operationId": "createTask",
                         "requestBody": {"required": True, "content": {"application/json": {
                             "schema": {"$ref": "#/components/schemas/NewTask"}}}},
                         "responses": {"201": ok("The new task", one), "400": err, "403": err}}},
            "/tasks/{task_id}": {
                "get": {"summary": "One task", "operationId": "getTask", "parameters": tid,
                        "responses": {"200": ok("The task", one), "404": err}},
                "patch": {"summary": "Change a task (only the fields you send)", "operationId": "updateTask",
                          "parameters": tid, "requestBody": {"required": True, "content": {"application/json": {
                              "schema": {"$ref": "#/components/schemas/NewTask"}}}},
                          "responses": {"200": ok("The changed task", one), "400": err, "403": err, "404": err}},
                "delete": {"summary": "Put a task in the trash", "operationId": "deleteTask", "parameters": tid,
                           "responses": {"200": ok("Done", {"type": "object"}), "403": err, "404": err}}},
            "/tasks/{task_id}/comments": {
                "post": {"summary": "Write a comment", "operationId": "addComment", "parameters": tid,
                         "requestBody": {"required": True, "content": {"application/json": {"schema": {
                             "type": "object", "required": ["body"], "properties": {"body": {"type": "string"}}}}}},
                         "responses": {"201": ok("The comment", {"type": "object"}), "400": err, "404": err}}},
        },
    }


def register(app, store, login_required, admin_required, site_admin_required, base_url, env):
    def tr(text):
        return i18n.translate_text(text)

    def num(name):
        v = request.form.get(name, "")
        return int(v) if str(v).isdigit() else 0

    # ------------------------------------------------------------ long browser caching of static files
    @app.context_processor
    def launch_globals():
        def asset(filename):
            v = asset_version(filename)
            return url_for("static", filename=filename, v=v) if v else url_for("static", filename=filename)
        return dict(asset=asset, CALENDAR_APIS=CALENDAR_APIS)

    @app.after_request
    def cache_static(resp):
        if request.path.startswith("/static/") and resp.status_code == 200:
            if request.args.get("v"):
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                resp.headers["Cache-Control"] = "public, max-age=3600"
        return resp

    # ------------------------------------------------------------ share links
    @app.route("/share", methods=["GET", "POST"])
    @login_required
    def share_links():
        me = g.user["id"]
        if request.method == "POST":
            a = request.form.get("action", "create")
            try:
                if a == "revoke":
                    store.revoke_share(me, g.ws, num("share_id"))
                    flash(tr("The link does not work any more."), "success")
                elif a == "update":
                    store.update_share(me, g.ws, num("share_id"), request.form.get("note"), request.form.get("tags"))
                    flash(tr("Saved."), "success")
                else:
                    kind = request.form.get("kind", "task")
                    target = request.form.get("task_id") if kind == "task" else request.form.get("project_id")
                    _sid, token = store.create_share(me, g.ws, kind, target, request.form.get("note"),
                                                     request.form.get("tags"), request.form.get("days"),
                                                     request.form.get("embed") == "1")
                    session["new_share"] = token
                    flash(tr("The link is ready. Copy it below."), "success")
            except TaskError as e:
                flash(tr(str(e)), "error")
            back = request.form.get("back", "")
            return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("share_links"))
        tag = request.args.get("tag", "")
        new = session.pop("new_share", None)
        return render_template("share.html", links=store.shares(g.ws, tag), tags=store.share_tags(g.ws), tag=tag,
                               new_link=(base_url().rstrip("/") + url_for("share_public", token=new)) if new else "",
                               base=base_url().rstrip("/"), projects=store.projects(g.ws),
                               tasks=store.tasks(g.ws, sort="due")[:200],
                               SHARE_KINDS=SHARE_KINDS)

    def public_page(token, embed):
        s = store.open_share(token, embed=embed)
        if not s:
            return render_template("share_public.html", missing=True, embed=embed), 404
        from store import PRIORITY_NAMES, STATUS_NAMES
        columns = [(k, n, [t for t in s.get("tasks", []) if t["status"] == k]) for k, n in STATUS_NAMES.items()]
        resp = app.make_response(render_template("share_public.html", s=s, columns=columns, embed=embed,
                                                 STATUS_NAMES=STATUS_NAMES, PRIORITY_NAMES=PRIORITY_NAMES))
        resp.headers["X-Robots-Tag"] = "noindex"
        resp.headers["Cache-Control"] = "no-store"
        if embed:
            g.frameable = True                         # app.py then lets other sites show this page in a frame
        return resp

    @app.route("/s/<token>")
    def share_public(token):
        return public_page(token, False)

    @app.route("/embed/<token>")
    def share_embed(token):
        return public_page(token, True)

    # ------------------------------------------------------------ dynamic QR codes
    @app.route("/qr", methods=["GET", "POST"])
    @login_required
    def qr_page():
        me = g.user["id"]
        if request.method == "POST":
            a = request.form.get("action", "create")
            kind = request.form.get("kind", "board")
            target = request.form.get(f"target_{kind}", "")
            try:
                if a == "delete":
                    store.delete_qr(me, g.ws, num("qr_id"))
                elif a == "change":
                    store.change_qr(me, g.ws, num("qr_id"), kind, target, request.form.get("label"),
                                    request.form.get("active") == "1")
                elif a == "toggle":
                    q = store.qr_code(g.ws, num("qr_id"))
                    store.change_qr(me, g.ws, q["id"], q["kind"], q["target_url"] or q["target_id"], q["label"],
                                    not q["active"])
                else:
                    store.create_qr(me, g.ws, request.form.get("label"), kind, target)
                flash(tr("Saved."), "success")
            except TaskError as e:
                flash(tr(str(e)), "error")
            return redirect(url_for("qr_page"))
        return render_template("qr.html", codes=store.qr_codes(g.ws), base=base_url().rstrip("/"), QR_KINDS=QR_KINDS,
                               projects=store.projects(g.ws), links=store.shares(g.ws),
                               tasks=store.tasks(g.ws, sort="due")[:200])

    @app.route("/qr/<int:qid>.<fmt>")
    @login_required
    def qr_image(qid, fmt):
        if fmt not in ("svg", "png"):
            abort(404)
        try:
            q = store.qr_code(g.ws, qid)
        except TaskError:
            abort(404)
        data = store.qr_image(base_url().rstrip("/") + url_for("qr_scan", code=q["code"]), fmt)
        name = "".join(c if c.isalnum() else "-" for c in q["label"]).strip("-")[:40] or "qr"
        return Response(data, mimetype="image/svg+xml" if fmt == "svg" else "image/png", headers={
            "Content-Disposition": f'{"attachment" if request.args.get("download") else "inline"}; '
                                   f'filename="taskflow-{name}.{fmt}"'})

    @app.route("/q/<code>")
    def qr_scan(code):
        found = store.scan_qr(code)
        if not found:
            abort(404)
        url, ws = found
        if url.startswith("/") and g.user and store.member_role(ws, g.user["id"]):
            session["ws"] = ws                            # open the workspace of the code
        if url.startswith("/") and not g.user and not url.startswith(("/s/", "/join/")):
            return redirect(url_for("login", next=url))
        return redirect(url)

    # ------------------------------------------------------------ board changes made without internet
    @app.route("/api/board/sync", methods=["POST"])
    @login_required
    def board_sync():
        data = request.get_json(silent=True) or {}
        results = store.apply_offline_changes(g.user["id"], g.ws, data.get("changes") or [])
        for r in results:
            if r.get("message"):
                r["message"] = tr(r["message"])
        return jsonify(ok=True, results=results)

    # ------------------------------------------------------------ due dates into Google Calendar / Outlook
    def calendar_redirect(provider):
        return base_url().rstrip("/") + url_for("calendar_connected", provider=provider)

    @app.route("/calendar/connect/<provider>")
    @login_required
    def calendar_connect(provider):
        try:
            url, state = store.calendar_consent_url(provider, calendar_redirect(provider))
        except TaskError:
            abort(404)
        session["cal_state"] = {"provider": provider, "state": state}
        return redirect(url)

    @app.route("/calendar/connect/<provider>/callback")
    @login_required
    def calendar_connected(provider):
        saved = session.pop("cal_state", None) or {}
        if request.args.get("error") or saved.get("provider") != provider or not request.args.get("state") \
                or saved.get("state") != request.args.get("state"):
            flash(tr("The calendar was not connected."), "error")
            return redirect(url_for("calendar_import"))
        try:
            store.calendar_connect(g.user["id"], provider, request.args.get("code", ""), calendar_redirect(provider))
            res = store.push_calendar(g.user["id"], provider)
            flash(tr("Connected. Your due dates are now written into the calendar.") if isinstance(res, dict)
                  else tr("Connected, but the first sending failed. It will be tried again."), "success")
        except Exception:
            flash(tr("The calendar was not connected."), "error")
        return redirect(url_for("calendar_import"))

    @app.route("/calendar/push/<provider>", methods=["POST"])
    @login_required
    def calendar_push(provider):
        res = store.push_calendar(g.user["id"], provider)
        if isinstance(res, dict):
            flash(tr("Sent: {0} new, {1} changed, {2} removed.").replace("{0}", str(res["created"]))
                  .replace("{1}", str(res["updated"])).replace("{2}", str(res["removed"])), "success")
        else:
            flash(tr("Sending to the calendar failed. It will be tried again."), "error")
        return redirect(url_for("calendar_import"))

    @app.route("/calendar/disconnect/<provider>", methods=["POST"])
    @login_required
    def calendar_disconnect(provider):
        store.calendar_disconnect(g.user["id"], provider)
        flash(tr("The calendar is not connected any more. Events already written stay in it."), "success")
        return redirect(url_for("calendar_import"))

    # ------------------------------------------------------------ SCIM keys (workspace administrators)
    @app.route("/workspace/directory", methods=["GET", "POST"])
    @admin_required
    def workspace_directory():
        new = None
        if request.method == "POST":
            try:
                if request.form.get("action") == "delete":
                    store.delete_scim_key(g.user["id"], g.ws, num("key_id"))
                    flash(tr("The key was deleted."), "success")
                else:
                    new = store.create_scim_key(g.user["id"], g.ws)
            except TaskError as e:
                flash(tr(str(e)), "error")
            if not new:
                return redirect(url_for("workspace_directory"))
        return render_template("directory.html", keys=store.scim_keys(g.ws), new_key=new,
                               scim_url=base_url().rstrip("/") + "/scim/v2")

    # ------------------------------------------------------------ SCIM 2.0
    def scim(body, code=200, location=None):
        resp = Response(json.dumps(body), status=code, mimetype=SCIM_JSON)
        if location:
            resp.headers["Location"] = location
        return resp

    def scim_error(code, detail, kind=None):
        body = {"schemas": ["urn:ietf:params:scim:api:messages:2.0:Error"], "status": str(code), "detail": detail}
        if kind:
            body["scimType"] = kind
        return scim(body, code)

    @app.before_request
    def scim_sign_in():
        if not request.path.startswith("/scim/v2/"):
            return None
        ws = store.scim_auth(request.headers.get("Authorization", ""))
        if not ws:
            return scim_error(401, "Send a valid directory key: Authorization: Bearer scim_...")
        g.scim_ws = ws
        return None

    @app.route("/scim/v2/ServiceProviderConfig")
    def scim_config():
        return scim({"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
                     "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
                     "filter": {"supported": True, "maxResults": 200}, "changePassword": {"supported": False},
                     "sort": {"supported": False}, "etag": {"supported": False},
                     "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer key",
                                                "description": "A key made on Workspace -> Directory (SCIM)."}]})

    @app.route("/scim/v2/ResourceTypes")
    def scim_types():
        return scim({"schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"], "totalResults": 1,
                     "Resources": [{"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "User",
                                    "name": "User", "endpoint": "/Users",
                                    "schema": "urn:ietf:params:scim:schemas:core:2.0:User"}]})

    @app.route("/scim/v2/Schemas")
    def scim_schemas():
        attrs = [{"name": n, "type": t, "multiValued": m, "required": r, "mutability": "readWrite"}
                 for n, t, m, r in (("userName", "string", False, True), ("name", "complex", False, False),
                                    ("displayName", "string", False, False), ("emails", "complex", True, False),
                                    ("active", "boolean", False, False), ("externalId", "string", False, False))]
        return scim({"schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"], "totalResults": 1,
                     "Resources": [{"id": "urn:ietf:params:scim:schemas:core:2.0:User", "name": "User",
                                    "attributes": attrs}]})

    @app.route("/scim/v2/Users", methods=["GET", "POST"])
    def scim_users():
        try:
            if request.method == "GET":
                return scim(store.scim_list(g.scim_ws, request.args.get("filter", ""), request.args.get("startIndex", 1),
                                            request.args.get("count", 100)))
            p = request.get_json(silent=True, force=True) or {}
            u = store.scim_create(g.scim_ws, p)
            return scim(u, 201, location=base_url().rstrip("/") + f"/scim/v2/Users/{u['id']}")
        except KeyError:
            return scim_error(409, "This person is already in the directory of the workspace.", "uniqueness")
        except (TaskError, ValueError) as e:
            return scim_error(400, str(e), "invalidValue")

    @app.route("/scim/v2/Users/<int:uid>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def scim_user(uid):
        try:
            if request.method == "GET":
                u = store.scim_get(g.scim_ws, uid)
            elif request.method == "DELETE":
                return ("", 204) if store.scim_delete(g.scim_ws, uid) else scim_error(404, "User not found.")
            else:
                p = request.get_json(silent=True, force=True) or {}
                u = (store.scim_patch if request.method == "PATCH" else store.scim_replace)(g.scim_ws, uid, p)
        except TaskError as e:
            return scim_error(400, str(e), "invalidValue")
        return scim(u) if u else scim_error(404, "User not found.")

    # ------------------------------------------------------------ API description and clients
    @app.route("/api/openapi.json")
    def openapi_json():
        resp = jsonify(openapi(base_url().rstrip("/")))
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp

    @app.route("/developer/clients/<name>")
    def api_client(name):
        if name not in CLIENTS:
            abort(404)
        with open(os.path.join(HERE, "clients", name), encoding="utf-8") as f:
            return Response(f.read(), mimetype=CLIENTS[name],
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ------------------------------------------------------------ site administrator
    @app.route("/admin/report", methods=["GET", "POST"])
    @site_admin_required
    def admin_report():
        if request.method == "POST":
            n = store.send_admin_report(force=True)
            flash(tr("The report was sent ({0} messages). Demo and test addresses are skipped.").replace("{0}", str(n))
                  if n else tr("Nobody to send to: the administrators only have demo or test addresses."),
                  "success" if n else "error")
            return redirect(url_for("admin_report"))
        subject, text = store.admin_report_text()
        return render_template("admin/report.html", section="report", rep=store.admin_report(), text=text, subject=subject,
                               telegram=bool(env.get("ADMIN_TELEGRAM_CHAT")))

    @app.route("/admin/files/move", methods=["POST"])
    @site_admin_required
    def admin_move_files():
        try:
            r = store.move_files_to_storage(g.user["id"], limit=50)
            flash(tr("{0} files moved, {1} failed, {2} still in the database.").replace("{0}", str(r["moved"]))
                  .replace("{1}", str(r["failed"])).replace("{2}", str(r["left"])), "success")
        except TaskError as e:
            flash(tr(str(e)), "error")
        return redirect(url_for("admin_system"))

    # the variables the new templates use
    @app.context_processor
    def launch_names():
        return dict(CONDITIONS=CONDITIONS, SCHEDULES=SCHEDULES, rule_conditions=store.rule_conditions,
                    rule_actions=store.rule_actions)
