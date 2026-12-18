"""Move template declarations into a nonce-protected stylesheet per response."""
from html import unescape
import re

_DECLARATION = re.compile(r' data-tf-css="([^"]*)"')
_ALLOWED = re.compile(r"""[a-zA-Z0-9 ,:;.%#()'_-]*""")


def apply_styles(page, nonce):
    rules = {}

    def reference(match):
        value = unescape(match[1])
        if not _ALLOWED.fullmatch(value) or "url(" in value.lower():
            return ""
        key = rules.setdefault(value, len(rules))
        return f' data-style-id="{key}"'

    if "</head>" not in page:
        return page
    page = _DECLARATION.sub(reference, page)
    css = "".join(f'[data-style-id="{key}"][data-style-id]{{{value}}}' for value, key in rules.items())
    return page.replace("</head>", f'<style nonce="{nonce}">{css}</style></head>', 1)
