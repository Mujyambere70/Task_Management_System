"""Use the demo application and generated notes. No real user media or external requests."""

import logging
import os
from pathlib import Path
import tempfile
import threading
from PIL import Image, ImageDraw, ImageFont
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from release_check import fixture, session, LANGS


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    out = Path("screenshots/v5")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
        app = fixture(root)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        url = "http://127.0.0.1:" + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        b = pw.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
        errors = []
        widths = 0
        for lang in LANGS:
            c = b.new_context(
                service_workers="block", viewport=dict(width=390, height=844)
            )
            c.route(
                "**/*",
                lambda r: (
                    r.continue_() if r.request.url.startswith(url + "/") else r.abort()
                ),
            )
            cookie = app.session_interface.get_signing_serializer(app).dumps(
                session(app, 1, lang)
            )
            c.add_cookies([dict(name="session", value=cookie, url=url)])
            p = c.new_page()
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on(
                "console",
                lambda m: (
                    errors.append(m.text[:180])
                    if "Content Security Policy" in m.text
                    else None
                ),
            )
            for w, h in ([(1200, 1130), (390, 844)] if lang == "en" else [(390, 844)]):
                p.set_viewport_size(dict(width=w, height=h))
                for name, route in [
                    ("board", "/board"),
                    ("meeting", "/board"),
                    ("scan", "/board"),
                    ("focus", "/tasks/1"),
                    ("form", "/tasks/new"),
                    ("estimate", "/reports/estimates"),
                    ("profile", "/profile"),
                ]:
                    p.goto(url + route)
                    if not (p.evaluate("document.documentElement.lang") == lang):
                        raise AssertionError(
                            "p.evaluate('document.documentElement.lang') == lang"
                        )
                    if lang == "ar":
                        if not (p.evaluate("document.documentElement.dir") == "rtl"):
                            raise AssertionError(
                                "p.evaluate('document.documentElement.dir') == 'rtl'"
                            )
                    if name in ("meeting", "scan"):
                        p.click(f'[data-capture="{name}"]')
                    if name == "meeting":
                        p.set_input_files(
                            "#subtitle",
                            dict(
                                name="meeting.vtt",
                                mimeType="text/vtt",
                                buffer=b"WEBVTT\n00:01 --> 00:04\nAnna will review the design tomorrow.\nPlease send the urgent invoice in 2 days.",
                            ),
                        )
                        p.wait_for_function(
                            "document.querySelector('#transcript').value.length>0"
                        )
                        p.click("#preview")
                        p.wait_for_selector("#rows input")
                        if not (p.locator("#rows fieldset").count() == 2):
                            raise AssertionError(
                                "p.locator('#rows fieldset').count() == 2"
                            )
                        if not (
                            p.locator(
                                "#rows select[name=assignee_id]"
                            ).first.input_value()
                            == "2"
                        ):
                            raise AssertionError(
                                "p.locator('#rows select[name=assignee_id]').first.input_value() == '2'"
                            )
                    if name == "scan" and lang == "en":
                        im = Image.new("RGB", (900, 400), "white")
                        d = ImageDraw.Draw(im)
                        for x, color, title in [
                            (20, "#ffec66", "Ship report"),
                            (460, "#63beff", "Review code"),
                        ]:
                            d.rectangle((x, 30, x + 410, 360), fill=color)
                            d.text(
                                (x + 44, 154),
                                title,
                                fill="black",
                                font=ImageFont.truetype(
                                    "static/fonts/DejaVuSans.ttf", 44
                                ),
                            )
                        file = Path(root) / "notes.png"
                        im.save(file)
                        p.set_input_files("#photo", file)
                        p.click("#preview")
                        p.wait_for_selector("#rows input", timeout=90000)
                        if not (
                            p.locator("#rows input[name=title]").evaluate_all(
                                "els=>els.map(e=>e.value)"
                            )
                            == ["Ship report", "Review code"]
                        ):
                            raise AssertionError(
                                "p.locator('#rows input[name=title]').evaluate_all('els=>els.map(e=>e.value)') == ['Ship report', 'Review code']"
                            )
                        if not (
                            p.locator("#rows select[name=status]").evaluate_all(
                                "els=>els.map(e=>e.value)"
                            )
                            == p.locator("[data-color]").evaluate_all(
                                "els=>els.slice(0,2).map(e=>e.value)"
                            )
                        ):
                            raise AssertionError(
                                "p.locator('#rows select[name=status]').evaluate_all('els=>els.map(e=>e.value)') == p.locator('[data-color]').evaluate_all('els=>els.slice(0,2).map(e=>e.value)')"
                            )
                    if name == "focus":
                        p.click("#summarize")
                        p.wait_for_selector("#highlights li")
                        p.click(".v5-focus summary")
                        p.locator(".v5-focus").evaluate(
                            "e=>e.scrollIntoView({block:'center'})"
                        )
                    if name == "form":
                        p.fill("input[name=title]", app.store.task(1, ws=1)["title"])
                        p.select_option("[name=repeat]", "weekly")
                        p.wait_for_selector(".v5-match a")
                    p.wait_for_timeout(200)
                    width = p.evaluate("document.documentElement.scrollWidth")
                    if width > w:
                        errors.append((lang, name, width))
                    if w == 390:
                        widths += 1
                    if (
                        lang == "en"
                        and name != "profile"
                        or (lang == "ar" and name == "meeting")
                    ):
                        if lang == "ar":
                            p.evaluate("document.body.dataset.theme='dark'")
                        p.screenshot(path=out / f"{name}-{lang}-{w}.png")
                    if name == "meeting" and w == 1200:
                        with p.expect_response(
                            lambda r: r.url == url + "/api/v5/tasks"
                        ) as result:
                            p.click("#importTasks footer button")
                        if not (result.value.ok):
                            raise AssertionError("result.value.ok")
                        p.wait_for_url(url + "/board")
                print(lang, w, "checked", errors, flush=True)
            c.close()
        b.close()
        server.shutdown()
        print(widths, "mobile layouts")
        if not (not errors):
            raise AssertionError(errors)


if __name__ == "__main__":
    main()
