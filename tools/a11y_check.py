"""Run with AXE_JS pointing to a local axe.min.js from axe-core."""

import json, logging, os, sys, tempfile, threading
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from release_check import fixture, session, SITE, ADMIN, MEMBER, PUBLIC

logging.getLogger("werkzeug").setLevel(logging.ERROR)


def main():
    with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
        app = fixture(root)
        srv = make_server("127.0.0.1", 0, app, threaded=True)
        url = "http://127.0.0.1:" + str(srv.server_port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        b = pw.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
        issues = {}
        count = 0
        for uid, paths in [
            (None, PUBLIC[:-2]),
            (1, MEMBER[:-3] + ADMIN + SITE + ["/tasks/1/edit"]),
            (2, ["/", "/board", "/tasks/1"]),
            (3, ["/workspace/settings"]),
        ]:
            if uid and os.getenv("QA_THEME") == "dark":
                app.store.set_theme(uid, "dark")
            c = b.new_context(
                viewport=dict(width=1200, height=1130),
                service_workers="block",
                bypass_csp=True,
            )
            c.route(
                "**/*",
                lambda r: (
                    r.continue_() if r.request.url.startswith(url + "/") else r.abort()
                ),
            )
            cookie = app.session_interface.get_signing_serializer(app).dumps(
                session(app, uid, "en")
            )
            c.add_cookies([dict(name="session", value=cookie, url=url)])
            p = c.new_page()
            for path in paths:
                p.goto(url + path)
                p.add_script_tag(path=os.environ["AXE_JS"])
                states = [""]
                if path == "/board":
                    states += ["scan", "meeting"]
                if path == "/tasks/1":
                    states += ["focus"]
                for state in states:
                    if state == "focus":
                        p.click(".v5-focus summary")
                    elif state:
                        p.click(f'[data-capture="{state}"]')
                    violations = p.evaluate(
                        """async()=> (await axe.run({runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}})).violations.map(v=>[v.id,v.nodes.map(n=>[n.target,n.failureSummary])])"""
                    )
                    p.set_viewport_size(dict(width=390, height=844))
                    p.wait_for_timeout(70)
                    width = p.evaluate("document.documentElement.scrollWidth")
                    if width > 390:
                        violations.append(
                            [
                                "width",
                                [
                                    width,
                                    p.evaluate(
                                        'Array.from(document.querySelectorAll("body *")).filter(e=>e.getBoundingClientRect().right>391).map(e=>e.tagName+e.className).slice(0,12)'
                                    ),
                                ],
                            ]
                        )
                    p.set_viewport_size(dict(width=1200, height=1130))
                    if state:
                        p.keyboard.press("Escape")
                    count += 1
                    key = f"{uid} {path} {state}"
                    if violations:
                        issues[key] = violations
                    print(key, [v[0] for v in violations], flush=True)
            c.close()
        b.close()
        srv.shutdown()
        print(count, "states", len(issues), "with findings")
        print(json.dumps(issues))
        return bool(issues)


if __name__ == "__main__":
    sys.exit(main())
