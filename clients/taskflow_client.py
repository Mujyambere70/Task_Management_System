"""
taskflow_client.py - a small Python client for the TaskFlow REST API (version 1.4). Only the standard library.

    from taskflow_client import TaskFlow
    tf = TaskFlow("https://michel-taskflow.fly.dev", "tf_...")      # a key from the "API keys" page
    print(tf.me()["workspace"]["name"])
    for t in tf.tasks(status="in_progress"):
        print(t["id"], t["title"])
    new = tf.create_task("Call the client", priority="high", due_date="2026-12-24")
    tf.update_task(new["id"], status="done")
    tf.comment(new["id"], "Done from a script")

Keep the key in an environment variable, not in the code:  TaskFlow(url, os.environ["TASKFLOW_KEY"]).
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request


class TaskFlowError(Exception):
    def __init__(self, status, message):
        super().__init__(f"{status}: {message}")
        self.status = status


class TaskFlow:
    def __init__(self, base_url, key, timeout=20, retries=2):
        target = urllib.parse.urlsplit(base_url)
        if not target.hostname or target.username or target.password or not (
                target.scheme == 'https' or (target.scheme == 'http' and target.hostname in ('localhost','127.0.0.1','::1'))):
            raise ValueError("Use HTTPS or a local test server")
        self.base = base_url.rstrip("/") + "/api/v1"
        self.key, self.timeout, self.retries = key, timeout, retries

    def _call(self, method, path, body=None, query=None):
        url = self.base + path + ("?" + urllib.parse.urlencode({k: v for k, v in (query or {}).items() if v not in (None, "")})
                                  if query else "")
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # nosec B310
                    return json.loads(resp.read().decode() or "{}")
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < self.retries:          # too many requests: wait as the server says
                    time.sleep(int(e.headers.get("Retry-After", "5")))
                    continue
                try:
                    msg = json.loads(e.read().decode()).get("error", e.reason)
                except ValueError:
                    msg = e.reason
                raise TaskFlowError(e.code, msg) from None

    def me(self):
        return self._call("GET", "/me")

    def projects(self):
        return self._call("GET", "/projects")["projects"]

    def tasks(self, status=None, priority=None, assignee=None, project=None, q=None, limit=100):
        return self._call("GET", "/tasks", query={"status": status, "priority": priority, "assignee": assignee,
                                                  "project": project, "q": q, "limit": limit})["tasks"]

    def task(self, task_id):
        return self._call("GET", f"/tasks/{task_id}")["task"]

    def create_task(self, title, **fields):
        return self._call("POST", "/tasks", dict(fields, title=title))["task"]

    def update_task(self, task_id, **fields):
        return self._call("PATCH", f"/tasks/{task_id}", fields)["task"]

    def delete_task(self, task_id):
        return self._call("DELETE", f"/tasks/{task_id}")

    def comment(self, task_id, body):
        return self._call("POST", f"/tasks/{task_id}/comments", {"body": body})
