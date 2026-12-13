# Getting started

Ostathly runs entirely on your own computer. It connects your local MCP AI assistant (Claude Desktop, Claude Code, Antigravity, Cursor, Codex CLI, or Gemini CLI) directly to your university's Blackboard with zero intermediary server.

## 1. Quick install (recommended)

**macOS / Linux:**
```bash
curl -fsSL https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.sh | bash
```

**Windows (PowerShell):**
```powershell
irm https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.ps1 | iex
```

Or from a local git clone:
```bash
git clone https://github.com/sal2049/ostathly
cd ostathly
bash scripts/mac_setup.sh
```

## 2. Log in to your university

```bash
ostathly universities      # find your university id: uoh, ksu, qu, pnu, ...
ostathly login uoh         # opens your university's real login page
```

A browser window opens on **your university's own Blackboard login page** (Blackboard form, Microsoft, CAS, university portal, Nafath, or 2FA).
- Ostathly never sees or stores your password.
- It keeps only your Blackboard session, encrypted with a key in your OS keychain.

Verify your connection:
```bash
ostathly status
ostathly upcoming --days 14
```

## 3. Connect your AI app

`ostathly setup` automatically detects and configures every installed local MCP client:
- **Claude Desktop** (`claude_desktop_config.json`)
- **Claude Code** (`~/.claude.json`)
- **Antigravity** (`~/.gemini/config/mcp_config.json`)
- **Gemini CLI** (`~/.gemini/settings.json`)
- **Cursor** (`~/.cursor/mcp.json`)
- **Codex CLI** (`~/.codex/config.toml`)

```bash
ostathly setup --no-login          # wire all detected local AI apps
ostathly setup --clients cursor    # wire a specific client
ostathly setup --dry-run           # preview changes without writing
```

Restart your AI app after setup. Clients without inline MCP App cards automatically open a secure `127.0.0.1` review page in your browser when submitting.

## 4. Things to ask

| Ask (Arabic or English) | Tool used |
|---|---|
| «وش علي هالأسبوع؟» What's due this week? | `get_upcoming` (inline deadlines card, Riyadh time) |
| «وش الجديد في مقرراتي؟» What's new? | `whats_new` |
| «لخّص لي محاضرة الأسبوع ٣» Summarise week 3's lecture | `browse_course` -> `read_material` |
| «اقرأ لي وصف واجب Proposal» Read the brief for Proposal | `get_assignment_brief` |
| «وش قال الدكتور عن تقريري؟» What did my professor say? | `get_submissions` |
| «نزّل لي سلايدات المحاضرة ٢» Download lecture 2 slides | `download_file(source="material")` |
| «سلّم التقرير على واجب Proposal» Submit my report | `submit_attempt` (opens inline review card) |

### Reviewed submission (human-only)
1. Save or edit your assignment file inside `~/Ostathly`, `~/Documents`, `~/Desktop`, or `~/Downloads`.
2. Ask your AI assistant to prepare the submission (`submit_attempt`).
3. An inline review card appears showing the assignment, attempts left, file SHA-256, and any summary of edits (`changes_summary`). Nothing is sent yet.
4. Toggle **«فتحت الملف وراجعته»** and press **«إرسال إلى Blackboard»**. The AI cannot press this button.

To disable submission cards for a specific course from the terminal:
```bash
ostathly submit-policy <course_id> --disable
```

## 5. Terminal CLI commands (read-only)

Add `--json` to any command for raw JSON output:
```bash
ostathly courses
ostathly upcoming --days 14
ostathly new
ostathly grades
ostathly announcements
ostathly discussions <course_id>
ostathly download <course_id> <item_id>
```

## 6. Optional environment variables

| Variable | Default | Meaning |
|---|---|---|
| `OSTATHLY_HOME` | `~/.ostathly` | Encrypted sessions and browser profiles |
| `OSTATHLY_DOWNLOADS_DIR` | `~/Ostathly/Downloads` | Where downloaded course/attempt files are saved |
| `OSTATHLY_ENABLE_SUBMIT` | `true` | Set `false` for strict read-only mode |
| `OSTATHLY_KEEPALIVE_MINUTES` | `45` | Background keep-alive interval (`0` disables) |
| `OSTATHLY_RATE_PER_SEC` | `5` | Request rate limit to Blackboard |
