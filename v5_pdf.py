"""Render inert pages in memory. Keep non-printable documents as embedded files."""

from io import BytesIO
from pathlib import Path
from threading import Lock
from textwrap import wrap
import csv
from PIL import Image, ImageOps
from pypdf import PdfWriter
import pypdfium2 as pdfium
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
from core import TaskError
from files import extension, IMAGES
from i18n import translate_text as tr

# PDFium is not thread-safe.
_lock = Lock()


def bundle(task, files):
    with _lock:
        try:
            return render(task, files)
        except (
            ValueError,
            RuntimeError,
            OSError,
            Image.DecompressionBombError,
            csv.Error,
        ) as exc:
            raise TaskError("Check the attached files.") from exc


def render(task, files):
    pdfmetrics.registerFont(
        TTFont("TF", str(Path(__file__).parent / "static/fonts/DejaVuSans.ttf"))
    )
    buf = BytesIO()
    c = Canvas(buf, pagesize=(595, 842))

    def page():
        if c.getPageNumber() > 150:
            raise TaskError("Check the attached files.")
        c.showPage()

    def lines(text, y=790):
        for line in text.splitlines():
            for s in wrap(line, 75) or [""]:
                if y < 45:
                    page()
                    y = 790
                c.setFont(
                    "TF", min(11, 500 / max(1, pdfmetrics.stringWidth(s, "TF", 1)))
                )
                c.drawString(44, y, s)
                y -= 16
        return y

    def picture(img):
        img.thumbnail((1400, 2000))
        c.drawImage(
            ImageReader(img.convert("RGB")), 40, 40, 515, 710, preserveAspectRatio=True
        )
        page()

    y = (
        lines(
            f"TaskFlow  /  #{task['id']}  /  {tr('Files')} ({len(files)})\n{task['title']}\n{task['description'] or ''}"
        )
        - 18
    )
    embedded = []
    for f in files:
        y = lines(f"{f['name']}  ({f['size']} B)", y)
    page()
    for i, f in enumerate(files):
        name, data = f["name"], f["bytes"]
        ext = extension(name)
        if ext in IMAGES:
            lines(name)
            with Image.open(BytesIO(data)) as img:
                if img.width * img.height > 16000000:
                    raise TaskError("Check the attached files.")
                picture(ImageOps.exif_transpose(img))
        elif ext == "pdf":
            doc = pdfium.PdfDocument(data)
            try:
                for n in range(len(doc)):
                    p = doc[n]
                    lines(f"{name}  /  {n+1}")
                    picture(p.render(scale=1400 / max(1, *p.get_size())).to_pil())
                    p.close()
            finally:
                doc.close()
        elif ext in ("txt", "csv", "md", "json", "sql", "py", "r", "ipynb"):
            text = data.decode("utf-8-sig", "replace")
            if ext == "csv":
                text = "\n".join("  |  ".join(r) for r in csv.reader(text.splitlines()))
            lines(name + "\n\n" + text)
            page()
        else:
            embedded.append((f"{i+1}-{name}", data))
    c.save()
    if not embedded:
        return buf.getvalue()
    writer = PdfWriter(clone_from=BytesIO(buf.getvalue()))
    for name, data in embedded:
        writer.add_attachment(name, data)
    result = BytesIO()
    writer.write(result)
    return result.getvalue()
