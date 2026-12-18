"""Crawl the demo workspace without using deployment credentials."""

import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app

LANGS = "en ru fr es ar zh rw".split()
PUBLIC = "/login /register /forgot /about /explore /r/anna-petrova /offline /healthz /status".split()
MEMBER = "/ /board /tasks /tasks/new /calendar /projects /team /reports /profile /notifications /workspaces /resumes /sprints /gantt /labels /search /trash /templates /developer /calendar/import /reports/estimates /translate/suggest /install /share /qr /tasks/1 /tasks/1/attachments.pdf /api/v5/tasks/1/summary /api/v5/tasks/similar?q=design".split()
ADMIN = "/workspace/settings /workspace/tools/board /workspace/tools/fields /workspace/tools/automations /workspace/tools/webhooks /workspace/directory".split()
SITE = "/admin /admin/site /admin/users /admin/users/1 /admin/workspaces /admin/workspaces/1 /admin/resumes /admin/translations /admin/outbox /admin/audit /admin/suggestions /admin/system /admin/report".split()


def fixture(root):
    app = create_app(str(Path(root) / "qa.db"), testing=True, env={})
    store = app.store
    store.set_member_role(1, 1, 3, "admin")
    for n in range(5):
        store.add_comment(1, 1, 1, f"Decision {n}. Send the release notes.")
    store.add_attachment(1, 1, "qa.txt", b"QA")
    return app


def cases(app):
    for uid, paths in [
        (None, PUBLIC),
        (2, MEMBER),
        (3, MEMBER + ADMIN + ["/tasks/1/edit"]),
        (1, MEMBER + ADMIN + SITE + ["/tasks/1/edit"]),
    ]:
        yield uid, paths


def session(app, uid, lang):
    return dict(
        lang=lang,
        csrf="local-qa-session",
        **(dict(uid=uid, ws=1, sv=app.store.user(uid)["session_ver"]) if uid else {}),
    )


def main():
    misses = set()
    count = 0
    with tempfile.TemporaryDirectory() as root:
        app = fixture(root)
        for uid, paths in cases(app):
            for lang in LANGS:
                client = app.test_client()
                with client.session_transaction() as s:
                    s.update(session(app, uid, lang))
                seen = set()
                queue = list(paths)
                while queue:
                    path = queue.pop(0)
                    if path in seen:
                        continue
                    seen.add(path)
                    if uid:
                        with client.session_transaction() as state:
                            state["ws"] = 1
                    r = client.get(path, follow_redirects=True)
                    count += 1
                    if r.status_code >= 400 or (uid and r.request.path == "/login"):
                        misses.add((str(uid), path, r.status_code))
                    elif r.mimetype == "text/html" and path in paths:
                        soup = BeautifulSoup(r.data, "html.parser")
                        if soup.html and soup.html.get("lang") != lang:
                            misses.add((str(uid), path, "language-" + lang))
                        for link in soup.select("nav a[href],aside a[href]"):
                            dest = urlsplit(link["href"]).path
                            if (uid != 1 and dest.startswith("/admin")) or (
                                uid in (2, None) and dest in ADMIN
                            ):
                                misses.add((str(uid), dest, "permission"))
                        for a in soup.select("a[href]"):
                            target = urlsplit(a["href"])
                            if (
                                target.netloc
                                or not target.path.startswith("/")
                                or target.path.startswith(
                                    (
                                        "/logout",
                                        "/lang/",
                                        "/auth/",
                                        "/join/",
                                        "/sso/",
                                        "/static/",
                                        "/workspaces/switch",
                                    )
                                )
                            ):
                                continue
                            queue.append(
                                target.path
                                + ("?" + target.query if target.query else "")
                            )
                    r.close()
                print(uid, lang, len(seen), len(misses), flush=True)
    print(count, "requests", sorted(misses))
    return bool(misses)


if __name__ == "__main__":
    sys.exit(main())
