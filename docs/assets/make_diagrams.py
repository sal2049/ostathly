"""Draw the README architecture diagram in the Ostathly palette, light and dark.

    python docs/assets/make_diagrams.py

Writes docs/assets/architecture-light.svg and architecture-dark.svg. Plain SVG with system fonts,
so it renders on GitHub without any web fonts.
"""

from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

THEMES = {
    "light": {"bg": "#F4F8FC", "panel": "#E3EEF9", "card": "#FFFFFF", "ink": "#0B2545", "muted": "#3E5776",
              "line": "#1D7FD1", "accent": "#1D7FD1", "on_accent": "#FFFFFF", "blush": "#FFD3C7", "on_blush": "#0B2545"},
    "dark": {"bg": "#0B2545", "panel": "#12305A", "card": "#183B6B", "ink": "#F2F7FC", "muted": "#BFE0FA",
             "line": "#4FA3EA", "accent": "#1D7FD1", "on_accent": "#FFFFFF", "blush": "#FFD3C7", "on_blush": "#0B2545"},
}
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def cap_symbol(x: float, y: float, size: float) -> str:
    """The Tilt mark from the favicon, as a nested SVG."""
    svg = (ROOT / "site/assets/favicon.svg").read_text(encoding="utf-8")
    svg = re.sub(r"<title>.*?</title>", "", svg, flags=re.S)
    head, rest = svg.split(">", 1)  # only the root <svg> loses its size; the tile keeps its own
    head = re.sub(r'\s(width|height)="\d+"', "", head)
    return head.replace("<svg ", f'<svg x="{x}" y="{y}" width="{size}" height="{size}" ', 1) + ">" + rest


def text(x, y, s, size, fill, weight=400, anchor="start"):
    s = s.replace("&", "&amp;").replace("<", "&lt;")
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>'


def draw(t: dict) -> str:
    W, H = 1200, 620
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}" role="img" '
           f'aria-label="Ostathly runs on your computer between your AI app and your university\'s Blackboard">',
           '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
           f'<path d="M0 0L10 5L0 10z" fill="{t["line"]}"/></marker></defs>',
           f'<rect width="{W}" height="{H}" rx="28" fill="{t["bg"]}"/>']

    # your computer
    out.append(f'<rect x="32" y="64" width="836" height="452" rx="24" fill="{t["panel"]}"/>')
    out.append(text(60, 104, "Your computer", 20, t["ink"], 700))
    out.append(text(60, 130, "Everything runs here. No Ostathly server, no account.", 15, t["muted"]))

    def card(x, y, w, h):
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{t["card"]}"/>'

    # 1. you
    out += [card(56, 170, 184, 200), text(78, 214, "You", 24, t["ink"], 800),
            text(78, 242, "ask in Arabic or English", 14, t["muted"]),
            f'<rect x="76" y="272" width="148" height="38" rx="14" fill="{t["accent"]}"/>',
            text(150, 296, "What's due this week?", 13, t["on_accent"], 600, "middle"),
            f'<rect x="76" y="318" width="148" height="34" rx="12" fill="{t["blush"]}"/>',
            text(150, 340, "Draft it in the template", 13, t["on_blush"], 600, "middle")]
    # 2. AI app
    out += [card(304, 170, 206, 200), text(326, 214, "Your AI app", 22, t["ink"], 800),
            text(326, 250, "Claude Desktop", 16, t["ink"], 600), text(326, 278, "Claude Code", 16, t["ink"], 600),
            text(326, 306, "Gemini CLI", 16, t["ink"], 600), text(326, 328, "(experimental)", 13, t["muted"]),
            text(326, 356, "does the writing and thinking", 13, t["muted"])]
    # 3. Ostathly
    out += [card(574, 150, 270, 340), cap_symbol(596, 170, 46),
            text(654, 192, "Ostathly", 22, t["ink"], 800), text(654, 214, "أستاذلي · MCP server", 14, t["muted"])]
    rows = [("26 tools for your courses", "deadlines, files, grades, feedback"),
            ("Session encrypted on disk", "key in your OS keychain"),
            ("Arabic Word, PDF, PowerPoint", "in your professor's template"),
            ("Review card before submit", "only you can press Submit"),
            ("Quizzes and exams blocked", "never read, never submitted")]
    for i, (a, b) in enumerate(rows):
        y = 252 + i * 46
        out += [f'<circle cx="604" cy="{y - 5}" r="5" fill="{t["accent"]}"/>', text(618, y, a, 15, t["ink"], 600), text(618, y + 19, b, 13, t["muted"])]
    # 4. Blackboard
    out += [card(936, 170, 232, 200), text(958, 214, "Your university's", 18, t["ink"], 800),
            text(958, 238, "Blackboard", 22, t["ink"], 800),
            text(958, 274, "uoh.blackboard.com", 14, t["muted"]), text(958, 296, "lms.ksu.edu.sa", 14, t["muted"]),
            text(958, 318, "qu.blackboard.com", 14, t["muted"]), text(958, 350, "33 Saudi universities", 14, t["accent"], 700)]

    def arrow(x1, x2, y, label, sub=None):
        parts = [f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{t["line"]}" stroke-width="3" stroke-linecap="round" marker-end="url(#arrow)"/>',
                 text((x1 + x2) / 2, y - 12, label, 13, t["ink"], 700, "middle")]
        if sub:
            parts.append(text((x1 + x2) / 2, y + 22, sub, 12, t["muted"], 400, "middle"))
        return parts

    out += arrow(244, 296, 270, "asks")
    out += arrow(514, 566, 270, "MCP")
    out += arrow(848, 928, 270, "HTTPS", "your account")

    # login note under Blackboard
    out += [card(936, 396, 232, 120),
            text(958, 428, "First login", 16, t["ink"], 800),
            text(958, 452, "A browser opens on your", 13, t["muted"]),
            text(958, 470, "university's own page. Your", 13, t["muted"]),
            text(958, 488, "password never reaches", 13, t["muted"]), text(958, 506, "Ostathly.", 13, t["muted"])]

    # footer
    out.append(text(60, 568, "Open source (MIT) · not affiliated with Blackboard, Anthology or any university", 15, t["muted"]))
    out.append("</svg>")
    return "\n".join(out)


if __name__ == "__main__":
    for name, theme in THEMES.items():
        path = HERE / f"architecture-{name}.svg"
        path.write_text(draw(theme) + "\n", encoding="utf-8")
        print("wrote", path.relative_to(ROOT))
