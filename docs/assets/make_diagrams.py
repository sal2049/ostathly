"""Render crisp 2x light & dark README architecture diagrams using Thmanyah Sans and brand marks.

    .venv/bin/python docs/assets/make_diagrams.py

Writes:
  docs/assets/architecture-dark.png
  docs/assets/architecture-light.png
"""

from __future__ import annotations

import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FONTS_DIR = ROOT / "src" / "ostathly" / "ui" / "fonts"
OSTATHLY_LOGO = ROOT / "src" / "ostathly" / "ui" / "logo.svg"

CLAUDE_SVG = (
    '<svg viewBox="0 0 24 24" width="18" height="18" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z" fill="#D97757"/></svg>'
)

GEMINI_SVG = (
    '<svg viewBox="0 0 24 24" width="18" height="18" xmlns="http://www.w3.org/2000/svg">'
    '<defs>'
    '<linearGradient id="gem0" x1="7" x2="11" y1="15.5" y2="12" gradientUnits="userSpaceOnUse"><stop stop-color="#08B962"/><stop offset="1" stop-color="#08B962" stop-opacity="0"/></linearGradient>'
    '<linearGradient id="gem1" x1="8" x2="11.5" y1="5.5" y2="11" gradientUnits="userSpaceOnUse"><stop stop-color="#F94543"/><stop offset="1" stop-color="#F94543" stop-opacity="0"/></linearGradient>'
    '<linearGradient id="gem2" x1="3.5" x2="17.5" y1="13.5" y2="12" gradientUnits="userSpaceOnUse"><stop stop-color="#FABC12"/><stop offset=".46" stop-color="#FABC12" stop-opacity="0"/></linearGradient>'
    '</defs>'
    '<path d="M20.616 10.835a14.147 14.147 0 01-4.45-3.001 14.111 14.111 0 01-3.678-6.452.503.503 0 00-.975 0 14.134 14.134 0 01-3.679 6.452 14.155 14.155 0 01-4.45 3.001c-.65.28-1.318.505-2.002.678a.502.502 0 000 .975c.684.172 1.35.397 2.002.677a14.147 14.147 0 014.45 3.001 14.112 14.112 0 013.679 6.453.502.502 0 00.975 0c.172-.685.397-1.351.677-2.003a14.145 14.145 0 013.001-4.45 14.113 14.113 0 016.453-3.678.503.503 0 000-.975 13.245 13.245 0 01-2.003-.678z" fill="#3186FF"/>'
    '<path d="M20.616 10.835a14.147 14.147 0 01-4.45-3.001 14.111 14.111 0 01-3.678-6.452.503.503 0 00-.975 0 14.134 14.134 0 01-3.679 6.452 14.155 14.155 0 01-4.45 3.001c-.65.28-1.318.505-2.002.678a.502.502 0 000 .975c.684.172 1.35.397 2.002.677a14.147 14.147 0 014.45 3.001 14.112 14.112 0 013.679 6.453.502.502 0 00.975 0c.172-.685.397-1.351.677-2.003a14.145 14.145 0 013.001-4.45 14.113 14.113 0 016.453-3.678.503.503 0 000-.975 13.245 13.245 0 01-2.003-.678z" fill="url(#gem0)"/>'
    '<path d="M20.616 10.835a14.147 14.147 0 01-4.45-3.001 14.111 14.111 0 01-3.678-6.452.503.503 0 00-.975 0 14.134 14.134 0 01-3.679 6.452 14.155 14.155 0 01-4.45 3.001c-.65.28-1.318.505-2.002.678a.502.502 0 000 .975c.684.172 1.35.397 2.002.677a14.147 14.147 0 014.45 3.001 14.112 14.112 0 013.679 6.453.502.502 0 00.975 0c.172-.685.397-1.351.677-2.003a14.145 14.145 0 013.001-4.45 14.113 14.113 0 016.453-3.678.503.503 0 000-.975 13.245 13.245 0 01-2.003-.678z" fill="url(#gem1)"/>'
    '<path d="M20.616 10.835a14.147 14.147 0 01-4.45-3.001 14.111 14.111 0 01-3.678-6.452.503.503 0 00-.975 0 14.134 14.134 0 01-3.679 6.452 14.155 14.155 0 01-4.45 3.001c-.65.28-1.318.505-2.002.678a.502.502 0 000 .975c.684.172 1.35.397 2.002.677a14.147 14.147 0 014.45 3.001 14.112 14.112 0 013.679 6.453.502.502 0 00.975 0c.172-.685.397-1.351.677-2.003a14.145 14.145 0 013.001-4.45 14.113 14.113 0 016.453-3.678.503.503 0 000-.975 13.245 13.245 0 01-2.003-.678z" fill="url(#gem2)"/>'
    '</svg>'
)

OPENAI_SVG = (
    '<svg fill="currentColor" fill-rule="evenodd" viewBox="0 0 24 24" width="18" height="18" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z"/></svg>'
)

BB_SVG = (
    '<svg viewBox="0 0 36 36" width="36" height="36" fill="none" xmlns="http://www.w3.org/2000/svg">'
    '<rect width="36" height="36" rx="10" fill="var(--bb-bg)"/>'
    '<path d="M7.5 10.5h21" stroke="var(--bb-fg)" stroke-width="1.9" stroke-linecap="round" opacity="0.88"/>'
    '<text x="18" y="23.5" text-anchor="middle" fill="var(--bb-fg)" font-family="Georgia,serif" font-weight="700" font-size="15.5" letter-spacing="-0.5">Bb</text>'
    '<path d="M7.5 27.5c6.5-2.1 14.5-2.1 21 0" stroke="var(--bb-fg)" stroke-width="1.9" stroke-linecap="round" opacity="0.88"/>'
    '</svg>'
)

CHECK_SVG = (
    '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="9.5" stroke-width="1.8"/><path d="m8.5 12.2 2.3 2.3 4.8-5"/></svg>'
)

ARROW_SVG = (
    '<svg viewBox="0 0 46 16" width="46" height="16" fill="none" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M2 8h38" stroke="var(--arrow)" stroke-width="2.2" stroke-linecap="round"/>'
    '<path d="M35 3l6.5 5L35 13" stroke="var(--arrow)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)


def fonts_css() -> str:
    rules = []
    for fname, weight in (
        ("thmanyahsans-Regular.woff2", 400),
        ("thmanyahsans-Medium.woff2", 500),
        ("thmanyahsans-Bold.woff2", 700),
    ):
        raw = (FONTS_DIR / fname).read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        rules.append(
            f'@font-face{{font-family:"Thmanyah Sans";src:url("data:font/woff2;base64,{b64}") format("woff2");'
            f"font-weight:{weight};font-style:normal;font-display:block}}"
        )
    return "\n".join(rules)


def ostathly_logo_data_uri() -> str:
    raw = OSTATHLY_LOGO.read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(raw).decode("ascii")


def build_html(theme: str) -> str:
    return f"""<!doctype html>
<html lang="en" data-theme="{theme}">
<head>
<meta charset="utf-8">
<style>
{fonts_css()}
:root {{
  --canvas: #f4f4f5;
  --zone: #ffffff;
  --card: #f7f7f8;
  --card-hi: #ffffff;
  --fg: #111113;
  --fg-soft: #2c2c30;
  --muted: #6e6e73;
  --line: rgba(0, 0, 0, 0.09);
  --line-soft: rgba(0, 0, 0, 0.06);
  --pill-bg: #1d6eb8;
  --pill-fg: #ffffff;
  --blush: #ffe0d6;
  --blush-fg: #2b1510;
  --ok: #0e9f6e;
  --accent: #1d6eb8;
  --arrow: #1d6eb8;
  --bb-bg: #151517;
  --bb-fg: #ffffff;
  --row-bg: #ffffff;
}}
:root[data-theme="dark"] {{
  --canvas: #09090b;
  --zone: #151517;
  --card: #0e0e10;
  --card-hi: #141417;
  --fg: #f5f5f7;
  --fg-soft: #d4d4d8;
  --muted: #8e8e93;
  --line: rgba(255, 255, 255, 0.085);
  --line-soft: rgba(255, 255, 255, 0.055);
  --pill-bg: #2471bc;
  --pill-fg: #ffffff;
  --blush: #ffd3c7;
  --blush-fg: #1a1412;
  --ok: #34c77b;
  --accent: #4aa3f0;
  --arrow: #4aa3f0;
  --bb-bg: #f5f5f7;
  --bb-fg: #111113;
  --row-bg: #151517;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
  width: 1200px;
  background: var(--canvas);
  color: var(--fg);
  font-family: "Thmanyah Sans", -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  -webkit-font-smoothing: antialiased;
  padding: 28px;
}}
.frame {{
  background: var(--canvas);
  display: flex;
  flex-direction: column;
  gap: 18px;
}}
.main-grid {{
  display: grid;
  grid-template-columns: 1fr 78px 270px;
  align-items: stretch;
  gap: 0;
}}
.local-zone {{
  background: var(--zone);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 22px 24px 24px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}}
.zone-head {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}}
.zone-title {{
  font-size: 19px;
  font-weight: 700;
  letter-spacing: -0.01em;
}}
.zone-sub {{
  font-size: 13.5px;
  color: var(--muted);
  margin-top: 2px;
}}
.local-pill {{
  font-size: 12px;
  font-weight: 600;
  padding: 5px 12px;
  border-radius: 999px;
  background: var(--blush);
  color: var(--blush-fg);
  white-space: nowrap;
}}
.local-flow {{
  display: grid;
  grid-template-columns: 182px 46px 202px 46px 1fr;
  align-items: center;
}}
.card {{
  background: var(--card);
  border: 1px solid var(--line-soft);
  border-radius: 18px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  height: 100%;
  justify-content: center;
}}
.card-title {{
  font-size: 17px;
  font-weight: 700;
  line-height: 1.25;
}}
.card-sub {{
  font-size: 12.5px;
  color: var(--muted);
  line-height: 1.4;
}}
.prompt-stack {{
  display: flex;
  flex-direction: column;
  gap: 9px;
  margin-top: 4px;
}}
.prompt-chip {{
  border-radius: 12px;
  padding: 9px 12px;
  font-size: 12.5px;
  font-weight: 600;
  text-align: center;
  line-height: 1.35;
}}
.prompt-chip.blue {{ background: var(--pill-bg); color: var(--pill-fg); }}
.prompt-chip.blush {{ background: var(--blush); color: var(--blush-fg); }}

.ai-list {{
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 2px;
}}
.ai-row {{
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 10px;
  border-radius: 11px;
  background: var(--row-bg);
  border: 1px solid var(--line-soft);
  font-size: 13px;
  font-weight: 600;
  color: var(--fg);
}}
.ai-row svg {{ flex-shrink: 0; }}
.ai-extra {{
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 2px;
  line-height: 1.4;
}}

.ost-head {{
  display: flex;
  align-items: center;
  gap: 11px;
  margin-bottom: 2px;
}}
.ost-head img {{
  width: 38px;
  height: 38px;
  border-radius: 10px;
  flex-shrink: 0;
}}
.ost-list {{
  display: flex;
  flex-direction: column;
  gap: 10px;
}}
.ost-item {{
  display: flex;
  align-items: flex-start;
  gap: 9px;
}}
.ost-item svg {{
  color: var(--ok);
  margin-top: 2px;
  flex-shrink: 0;
}}
.ost-item strong {{
  display: block;
  font-size: 13px;
  font-weight: 700;
  line-height: 1.3;
  color: var(--fg);
}}
.ost-item span {{
  display: block;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.35;
  margin-top: 1px;
}}

.connector {{
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
}}
.conn-label {{
  font-size: 11.5px;
  font-weight: 700;
  color: var(--fg);
  white-space: nowrap;
}}
.conn-sub {{
  font-size: 10.5px;
  color: var(--muted);
  white-space: nowrap;
}}

.right-col {{
  display: flex;
  flex-direction: column;
  gap: 14px;
}}
.bb-card {{
  background: var(--zone);
  border: 1px solid var(--line);
  border-radius: 20px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1;
  justify-content: center;
}}
.bb-head {{
  display: flex;
  align-items: center;
  gap: 11px;
}}
.bb-hosts {{
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 12px;
  color: var(--muted);
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--card);
  border: 1px solid var(--line-soft);
}}
.uni-count {{
  font-size: 12.5px;
  font-weight: 700;
  color: var(--accent);
}}
.login-card {{
  background: var(--zone);
  border: 1px solid var(--line);
  border-radius: 18px;
  padding: 15px 18px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}}
.login-card strong {{
  font-size: 14px;
  font-weight: 700;
}}
.login-card p {{
  font-size: 12px;
  color: var(--muted);
  line-height: 1.48;
}}

.footer {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--muted);
  padding: 0 6px;
}}
</style>
</head>
<body>
<div class="frame">
  <div class="main-grid">
    <div class="local-zone">
      <div class="zone-head">
        <div>
          <div class="zone-title">Your computer</div>
          <div class="zone-sub">Everything runs locally. No intermediary server, no account.</div>
        </div>
        <span class="local-pill">Local-first MCP</span>
      </div>
      <div class="local-flow">
        <div class="card">
          <div>
            <div class="card-title">You</div>
            <div class="card-sub">Ask in Arabic or English</div>
          </div>
          <div class="prompt-stack">
            <div class="prompt-chip blue" dir="rtl">وش علي هالأسبوع؟</div>
            <div class="prompt-chip blush">Submit my report</div>
          </div>
        </div>

        <div class="connector">
          <span class="conn-label">asks</span>
          {ARROW_SVG}
        </div>

        <div class="card">
          <div>
            <div class="card-title">Your AI app</div>
            <div class="card-sub">Thinking &amp; file editing</div>
          </div>
          <div class="ai-list">
            <div class="ai-row">{CLAUDE_SVG}<span>Claude</span></div>
            <div class="ai-row">{OPENAI_SVG}<span>ChatGPT / Codex</span></div>
            <div class="ai-row">{GEMINI_SVG}<span>Gemini</span></div>
          </div>
          <div class="ai-extra">Claude Desktop · Code · Cursor · Antigravity</div>
        </div>

        <div class="connector">
          <span class="conn-label">MCP</span>
          {ARROW_SVG}
        </div>

        <div class="card">
          <div class="ost-head">
            <img src="{ostathly_logo_data_uri()}" alt="Ostathly">
            <div>
              <div class="card-title">Ostathly</div>
              <div class="card-sub">أستاذلي · Local MCP</div>
            </div>
          </div>
          <div class="ost-list">
            <div class="ost-item">
              {CHECK_SVG}
              <div><strong>14 lean MCP tools</strong><span>Deadlines, files, grades &amp; feedback</span></div>
            </div>
            <div class="ost-item">
              {CHECK_SVG}
              <div><strong>Encrypted local session</strong><span>Key stored in your OS keychain</span></div>
            </div>
            <div class="ost-item">
              {CHECK_SVG}
              <div><strong>Review card before submit</strong><span>Only you can press Submit</span></div>
            </div>
            <div class="ost-item">
              {CHECK_SVG}
              <div><strong>Quizzes &amp; exams blocked</strong><span>Fail-closed Arabic &amp; English filter</span></div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="connector">
      <span class="conn-label">HTTPS</span>
      {ARROW_SVG}
      <span class="conn-sub">your session</span>
    </div>

    <div class="right-col">
      <div class="bb-card">
        <div class="bb-head">
          {BB_SVG}
          <div>
            <div class="card-sub">Your university's</div>
            <div class="card-title">Blackboard</div>
          </div>
        </div>
        <div class="bb-hosts">
          <span>uoh.blackboard.com</span>
          <span>lms.ksu.edu.sa</span>
          <span>qu.blackboard.com</span>
        </div>
        <div class="uni-count">33 Saudi universities supported</div>
      </div>
      <div class="login-card">
        <strong>First login</strong>
        <p>Opens your university's real login page in your browser. Your password never reaches Ostathly.</p>
      </div>
    </div>
  </div>

  <div class="footer">
    <span>Open source (MIT) · Not affiliated with Blackboard, Anthology, or any university</span>
    <span>github.com/sal2049/ostathly</span>
  </div>
</div>
</body>
</html>
"""


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(device_scale_factor=2)
        for theme in ("dark", "light"):
            page = ctx.new_page()
            page.set_viewport_size({"width": 1200, "height": 700})
            page.set_content(build_html(theme), wait_until="load")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(120)
            h = page.evaluate("() => Math.ceil(document.body.getBoundingClientRect().height)")
            page.set_viewport_size({"width": 1200, "height": h})
            page.wait_for_timeout(60)
            out = HERE / f"architecture-{theme}.png"
            page.screenshot(path=str(out), full_page=True)
            print(f"wrote {out.relative_to(ROOT)} (1200x{h} @2x)")
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
