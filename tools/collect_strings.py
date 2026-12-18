"""
tools/collect_strings.py - finds every English text of the interface that needs a translation.

It opens all pages (as the admin, a member and a visitor) in a "recording" language and writes
the texts that the page translator meets into tools/strings_en.json. Texts from Python code
(messages, emails, live events) are added from the source files.
Run:  python tools/collect_strings.py
"""

import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import i18n  # noqa: E402

if "--v5" in sys.argv:
    from pathlib import Path
    keys = json.loads((Path(HERE) / "v5_strings.json").read_text())
    missing = [(p.stem,k) for p in (Path(ROOT) / "translations").glob("*.json")
               for k in keys if not i18n.catalog(p.stem)[0].get(k)]
    print(len(keys), "release strings per catalog. Missing", missing)
    sys.exit(bool(missing))

seen = []
_orig = i18n.translate_text


MISSING = "--missing" in sys.argv          # list only the texts that the catalog does not translate yet
LANG = next((a.split("=")[1] for a in sys.argv if a.startswith("--lang=")), "ru")


def record(text, lang=None):
    key = " ".join(str(text or "").split())
    if MISSING:
        done = _orig(text, LANG)
        if done != text:
            return done
    if key and re.search(r"[A-Za-z]{2}", key) and key not in seen:
        seen.append(key)
    return text


i18n.translate_text = record
if not MISSING:
    i18n.catalog = lambda lang: ({"__record__": "x"}, [])

from demo_data import PASSWORD_USER
from support import FakeNotifier  # noqa: E402
from app import create_app  # noqa: E402

app = create_app(os.path.join(tempfile.mkdtemp(), "c.db"), testing=True, notifier=FakeNotifier(), env={})
store = app.store


def client(email=None, password=PASSWORD_USER):
    c = app.test_client()
    with c.session_transaction() as s:
        s["csrf"] = "x" * 32
        s["lang"] = LANG
    if email:
        c.post("/login", data={"email": email, "password": password, "csrf_token": "x" * 32})
        with c.session_transaction() as s:
            s["lang"] = LANG
    return c


guest = client()
for url in ["/login", "/register", "/forgot", "/reset/x", "/about", "/explore", "/explore?q=zzz",
            "/r/jean-michel-mujyambere", "/r/fatima-haddad", "/r/li-wei", "/r/anna-petrova", "/nope"]:
    guest.get(url)
code = store.memberships(1)[0]["invite_code"]
guest.get("/join/" + code)
guest.get("/register?invite=" + code)

admin = client("admin@taskflow.demo", "Admin@1234")
ws = store.memberships(1)
tasks = store.tasks(ws[0]["id"])
pages = ["/", "/board", "/tasks", "/tasks?status=open", "/tasks/new", "/calendar", "/projects", "/team", "/reports",
         "/reports?metric=hours", "/profile", "/notifications", "/workspaces", "/workspace/settings", "/admin",
         "/admin?tab=data", "/admin?tab=maintenance", "/resumes", "/resumes/1/edit", "/r/jean-michel-mujyambere",
         "/r/jean-michel-ru", "/explore", "/about", "/tasks/99999", "/join/" + code]
pages += [f"/tasks/{t['id']}" for t in tasks[:40]] + [f"/tasks/{tasks[0]['id']}/edit"]
pages += ["/sprints", "/sprints/1", "/sprints/2", "/sprints/2?metric=hours", "/gantt", "/labels", "/search?q=deploy",
          "/search?q=zzzz", "/search?q=a", "/trash", "/admin/site", "/admin/users", "/admin/users/1", "/admin/users/2",
          "/admin/workspaces", "/admin/workspaces/1", "/admin/resumes", "/admin/translations", "/admin/outbox",
          "/admin/outbox?channel=email", "/admin/audit", "/tasks?label=1", "/board?sprint=2",
          # version 1.4
          "/workspace/tools/board", "/workspace/tools/fields", "/workspace/tools/automations", "/workspace/tools/webhooks",
          "/templates", "/templates?edit=1", "/tasks/new?template=1", "/developer", "/calendar/import", "/reports/estimates",
          "/translate/suggest", "/translate/suggest?english=New+task", "/admin/suggestions", "/admin/system",
          "/admin/outbox?channel=webhook", "/install", "/offline", "/tasks?priority=urgent&sort=due"]
# 1.4 launch part: some data first, so the new pages show their lists
_ws0 = ws[0]["id"]
_sid, _tok = store.create_share(1, _ws0, "board", 0, "Note", "client", embed=True)
store.create_share(1, _ws0, "task", tasks[0]["id"], "", "weekly", days=7)
store.create_qr(1, _ws0, "Office wall", "board", "0")
store.create_qr(1, _ws0, "Menu", "url", "https://example.com/menu")
store.create_scim_key(1, _ws0)
store.save_automation(1, _ws0, {"name": "Overdue up", "trigger_kind": "scheduled", "schedule": "mon",
                                "cond_field": ["overdue", "priority"], "cond_value": ["", "low"],
                                "action_kind": ["priority", "notify"], "action_value": ["urgent", "1"]})
pages += ["/share", "/share?tag=client", "/qr", "/workspace/directory", "/admin/report", "/s/" + _tok,
          "/embed/" + _tok, "/s/missing"]
for url in pages:
    admin.get(url)
guest.get("/s/" + _tok)
guest.get("/s/missing")
admin.post("/tasks/" + str(tasks[0]["id"]) + "/timer", data={"csrf_token": "x" * 32})
admin.get("/")
member = client("anna@taskflow.demo")
for url in ["/", "/team", "/profile", "/resumes", "/r/anna-petrova", "/admin", "/workspace/settings"]:
    member.get(url)
fresh = client()
fresh.post("/register", data={"name": "Empty Person", "email": "empty@teamtest.io", "password": PASSWORD_USER,
                              "confirm": PASSWORD_USER, "csrf_token": "x" * 32})
with fresh.session_transaction() as s:
    s["lang"] = "ru"
for url in ["/", "/board", "/tasks", "/projects", "/reports", "/resumes", "/notifications", "/team", "/calendar"]:
    fresh.get(url)
fresh.post("/login/verify")

# texts from the Python code: messages, errors, emails, live events, resume headings
pattern = re.compile(r'(?:TaskError|flash|tr|translate_text|_t|t)\(\s*(f?)"((?:[^"\\]|\\.)+)"')
for name in os.listdir(ROOT):
    if name.endswith(".py"):
        src = open(os.path.join(ROOT, name), encoding="utf-8").read()
        for f, text in pattern.findall(src):
            text = text.replace('\\"', '"')
            if f:
                text = re.sub(r"\{[^}]+\}", "{0}", text, count=1)
                text = re.sub(r"\{[^}0-9][^}]*\}", "{1}", text, count=1)
            record(text)
import store as store_mod  # noqa: E402
import resumes  # noqa: E402
import resume_views  # noqa: E402
for text in store_mod.LIVE.values():
    record(text)
for title, fields in resumes.SECTION_TYPES.values():
    record(title)
    for _k, label, _kind in fields:
        record(label)
for d in (resumes.THEMES, resumes.FONTS, resumes.VISIBILITY):
    for v in d.values():
        record(v)
for s in resume_views.EDITOR_STRINGS + ["Profile", "Present", "This resume is still empty.", "Native", "Fluent",
                                        "Proficient", "Intermediate", "Basic", "Beginner", "Key achievements"]:
    record(s)
for n in list(store_mod.STATUS_NAMES.values()) + list(store_mod.PRIORITY_NAMES.values()):
    record(n)
import admin_store  # noqa: E402
import planning  # noqa: E402
for group, label, _typ, _d, help_text in admin_store.SITE_SETTINGS.values():
    for x in (group, label, help_text):
        if x:
            record(x)
for d in (planning.REPEATS, planning.SPRINT_STATES):
    for v in d.values():
        record(v)
for text in ("sent", "not sent: demo or test address", "not sent: no email service", "failed"):
    record(text)
import v4_store  # noqa: E402
for d in (v4_store.TRIGGERS, v4_store.ACTIONS, v4_store.FIELD_KINDS):
    for v in d.values():
        record(v)
import launch_store  # noqa: E402
for d in (launch_store.CONDITIONS, launch_store.SCHEDULES, launch_store.QR_KINDS, launch_store.SHARE_KINDS):
    for v in d.values():
        record(v)
for text in ("Changes waiting for the internet: {0}", "Moves made offline were saved: {0}.",
             "Saved on this device. It will be sent when you are online again."):
    record(text)
for text in ("Theme: like the device", "Theme: light", "Theme: dark", "Overdue", "Due in the next 7 days",
             "Hello {0},", "Your tasks for this week:", "Sign in with {0}"):
    record(text)

if MISSING:
    print("\n".join(seen))
    sys.exit(0)

out = os.path.join(HERE, "strings_en.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(seen, f, ensure_ascii=False, indent=0)
print(len(seen), "texts ->", out)
