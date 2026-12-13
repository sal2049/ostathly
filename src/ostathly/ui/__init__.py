"""MCP Apps views (HTML rendered by the chat host in a sandboxed iframe)."""

from __future__ import annotations

import base64
import json
from functools import lru_cache
from importlib import resources

_FONT_WEIGHTS: tuple[tuple[str, int], ...] = (
    ("thmanyahsans-Regular.woff2", 400),
    ("thmanyahsans-Medium.woff2", 500),
    ("thmanyahsans-Bold.woff2", 700),
)

_LOGO_MIMES: dict[str, str] = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


@lru_cache(maxsize=1)
def fonts_css() -> str:
    """Inline @font-face declarations for Thmanyah Sans (zero external network fetches)."""
    fonts_dir = resources.files("ostathly").joinpath("ui", "fonts")
    rules: list[str] = []
    for filename, weight in _FONT_WEIGHTS:
        node = fonts_dir.joinpath(filename)
        try:
            raw = node.read_bytes()
        except (FileNotFoundError, OSError):
            continue
        b64 = base64.b64encode(raw).decode("ascii")
        rules.append(
            f'@font-face{{font-family:"Thmanyah Sans";src:url("data:font/woff2;base64,{b64}") format("woff2");'
            f"font-weight:{weight};font-style:normal;font-display:swap}}"
        )
    return "\n".join(rules)


@lru_cache(maxsize=1)
def university_logos_map() -> dict[str, str]:
    """Map of university registry id -> data URI for all bundled university logos."""
    unis_dir = resources.files("ostathly").joinpath("ui", "unis")
    logos: dict[str, str] = {}
    try:
        entries = list(unis_dir.iterdir())
    except (FileNotFoundError, OSError):
        return logos
    for entry in sorted(entries, key=lambda p: p.name):
        name = entry.name.lower()
        for ext, mime in _LOGO_MIMES.items():
            if name.endswith(ext):
                uni_id = name[: -len(ext)]
                try:
                    b64 = base64.b64encode(entry.read_bytes()).decode("ascii")
                except OSError:
                    continue
                logos[uni_id] = f"data:{mime};base64,{b64}"
                break
    return logos


def university_logo_data_uri(uni_id: str | None) -> str | None:
    if not uni_id:
        return None
    return university_logos_map().get(uni_id.strip().lower())


@lru_cache(maxsize=1)
def _university_logos_js() -> str:
    return "const OST_UNI_LOGOS = " + json.dumps(university_logos_map(), separators=(",", ":")) + ";"


def load(name: str) -> str:
    base = resources.files("ostathly").joinpath("ui")
    bridge = base.joinpath("bridge.js").read_text(encoding="utf-8")
    style = base.joinpath("style.css").read_text(encoding="utf-8").replace("/*FONTS*/", fonts_css())
    html = base.joinpath(name).read_text(encoding="utf-8")
    if "/*UNI_LOGOS*/" in html:
        html = html.replace("/*UNI_LOGOS*/", _university_logos_js())
    return html.replace("/*BRIDGE*/", bridge).replace("/*STYLE*/", style)
