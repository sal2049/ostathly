<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/ostathly-horizontal-reversed.svg">
    <img alt="Ostathly أستاذلي" src="docs/assets/ostathly-horizontal-colour.svg" height="76">
  </picture>
</p>

<h2 align="center" dir="rtl">بلاك بورد جامعتك، داخل مساعدك الذكي</h2>
<h3 align="center">Your Saudi university's Blackboard, inside your AI assistant</h3>

<p align="center">
An open-source, local-first MCP server for students at Saudi universities. It runs entirely on <b>your own computer</b>: read deadlines, lectures, grades, rubric feedback, and discussions, and submit assignment files only after <b>you</b> review and press Submit on an inline review card.
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-1D7FD1"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-151517">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-14%20tools-FFD3C7?labelColor=151517">
  <img alt="33 Saudi universities" src="https://img.shields.io/badge/universities-33-1D7FD1">
  <img alt="Arabic first" src="https://img.shields.io/badge/عربي-أولًا-FFD3C7?labelColor=151517">
</p>

<p align="center">
  <a href="README.ar.md"><b>العربية</b></a> ·
  <a href="docs/GETTING_STARTED.md">Get started</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

---

## Skip Blackboard. Ask.

| You ask | Ostathly brings back |
|---|---|
| <span dir="rtl">«وش علي هالأسبوع؟»</span><br><sub>What's due this week?</sub> | Every assignment deadline across your current semester, soonest first, in Riyadh time, with submission status. Quizzes never appear. |
| <span dir="rtl">«لخّص لي محاضرة الأسبوع ٣»</span><br><sub>Sum up week 3's lecture</sub> | Extracted PDF/DOCX/PPTX lecture text with page/slide references and pagination hints, ready for your assistant. |
| <span dir="rtl">«اقرأ لي وصف واجب Proposal»</span><br><sub>Read me the Proposal brief</sub> | Full brief in one call: instructions, rubric, due date, attempts allowed, attachments, and template hints. |
| <span dir="rtl">«وش قال الدكتور عن تقريري؟»</span><br><sub>What did my professor say?</sub> | Your attempts, uploaded files, grades, instructor comments, and per-criterion rubric feedback. |
| <span dir="rtl">«سلّمه»</span><br><sub>Hand it in</sub> | An inline review card showing the file, SHA-256 verification, attempts left, and applied changes. Nothing is sent until **you** toggle confirmation and press Submit. |

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.png">
  <img alt="Ostathly runs on your computer, between your AI app and your university's Blackboard. There is no server in between." src="docs/assets/architecture-light.png" width="100%">
</picture>

1. **You log in on your university's own page** in a real browser window (Blackboard form, Microsoft, CAS, university portal, Nafath, or 2FA). Ostathly never sees your password and stores only your Blackboard session, encrypted with a key in your OS keychain.
2. **Your AI app calls Ostathly's 14 lean MCP tools locally.** Designed for modern agentic harnesses (Claude Desktop, Claude Code, Antigravity, Cursor, Codex CLI, Gemini CLI): low schema overhead (~2.1k tokens), strict Pydantic validation, zero redundant wrappers.
3. **Your assistant does the thinking and file editing.** Ostathly calls no AI model of its own and never fights your harness's native file tools.
4. **Submitting requires your hands.** The AI can prepare a review card (`submit_attempt`), but only **you** can press Submit (`approve_submission` is app-only with a single-use `_meta` token the model never sees):

```mermaid
sequenceDiagram
    actor S as You
    participant A as Your AI app
    participant O as Ostathly (local)
    participant B as Blackboard
    S->>A: «سلّم التقرير على واجب Proposal»
    A->>O: submit_attempt(course_id, item_id, file_path, changes_summary)
    O->>B: verify assignment, attempts left & SHA-256
    O-->>S: inline review card (approval token never reaches the AI)
    Note over S,O: Nothing has been sent yet
    S->>O: toggle «فتحت الملف وراجعته» and press Submit
    O->>B: upload file + submit attempt (single-use grant, zero retries)
    B-->>S: receipt: attempt confirmed · NeedsGrading
```

## Quick Install

### macOS & Linux (1 command)
```bash
curl -fsSL https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.sh | bash
```

### Windows (PowerShell)
```powershell
irm https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.ps1 | iex
```

The installer sets up `uv` (if missing), installs `ostathly`, auto-configures your installed local MCP clients (**Claude Desktop, Claude Code, Antigravity, Gemini CLI, Cursor, Codex CLI**), and opens your university's Blackboard sign-in window.

See **[Getting started](docs/GETTING_STARTED.md)** for manual installation, CLI commands, and troubleshooting.

## Lines it never crosses

- **No quizzes, tests, exams, or surveys.** Fail-closed allow-list normalizing both Arabic and English gradebook categories.
- **Human-approved submissions only.** Nothing is ever sent to Blackboard automatically — every submission requires you to toggle confirmation and press Submit yourself on the inline review card (single-use SHA-256 token, 5-minute TTL, zero retries).
- **No passwords, no accounts, no intermediary server.** Your session stays encrypted on your machine.
- **No LLM SDKs, no generic "fetch any URL" tool.** CI fails if any LLM SDK is added.

See [SECURITY.md](SECURITY.md) for the full threat model and private vulnerability disclosure.

## Universities

Works with any Blackboard Learn site. 33 Saudi universities are bundled in [universities.yaml](src/ostathly/universities.yaml) (along with transparent monochrome university logos for MCP cards). **✔** marks live-verified universities; verify yours in 10 minutes via `ostathly probe <id>` (see [Contributing](CONTRIBUTING.md)).

Any other Blackboard site also works directly: `ostathly login https://<your-blackboard-host>`.

## Tools (14 model-visible + 1 app-only)

| Area | Tools |
|---|---|
| Account & Session | `whoami`, `manage_university` (`connect` / `disconnect` / `list`) |
| Courses & Feeds | `list_courses`, `get_upcoming` *(inline card)*, `whats_new`, `get_course_updates` (`announcements` / `calendar` / `attendance` / `messages` / `info`) |
| Materials & Briefs | `browse_course` *(browse folder, inspect attachments, or search)*, `get_assignment_brief`, `read_material` *(paginated PDF/DOCX/PPTX)*, `download_file` (`material` / `attempt`) |
| Grades & Discussions | `get_grades`, `get_submissions`, `get_discussions` |
| Reviewed Submit | `submit_attempt` *(inline review card with optional `changes_summary`)* + `approve_submission` *(app-only)* |

## Development

```bash
git clone https://github.com/sal2049/ostathly && cd ostathly
uv venv && uv pip install -e ".[dev]"
.venv/bin/pytest -q
```

## Licence

[MIT](LICENSE) © 2026 Salman Alhdairs and the Ostathly contributors.

Ostathly is an independent student project and is not affiliated with Blackboard, Anthology, or any university. Use it for your own studies within your university's academic integrity rules.
