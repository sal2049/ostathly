# Ostathly (أستاذلي) - One-step local installer for Windows PowerShell.
#
# Usage:
#   irm https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.ps1 | iex
#
# Installs uv (if missing), ostathly, Playwright Chromium (only if Chrome/Edge missing),
# auto-configures every installed AI app (Claude Desktop, Claude Code, Antigravity,
# Gemini CLI, Cursor, Codex CLI), and connects your university Blackboard.

$ErrorActionPreference = "Stop"

$RepoUrl = if ($env:OSTATHLY_REPO_URL) { $env:OSTATHLY_REPO_URL } else { "https://github.com/sal2049/ostathly.git" }
$Ref     = if ($env:OSTATHLY_REF)      { $env:OSTATHLY_REF }      else { "main" }

Write-Host "`nOstathly (أستاذلي) - 1-Step Local Setup (Windows)`n" -ForegroundColor Cyan

# 1. Ensure uv is installed
Write-Host "1/4  Checking uv" -ForegroundColor White
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  Write-Host "  Installing uv..."
  irm https://astral.sh/uv/install.ps1 | iex
  $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  throw "uv was installed but is not on PATH. Open a new PowerShell window and re-run."
}
Write-Host "  ✔ uv ready" -ForegroundColor Green

# 2. Install ostathly
Write-Host "`n2/4  Installing ostathly" -ForegroundColor White
$PkgSpec = "ostathly @ git+$RepoUrl@$Ref"
uv tool install --python 3.12 --force $PkgSpec
uv tool update-shell 2>$null | Out-Null
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
Write-Host "  ✔ ostathly installed" -ForegroundColor Green

# 3. Ensure browser is available
Write-Host "`n3/4  Checking login browser" -ForegroundColor White
$HasEdge   = (Test-Path "$env:ProgramFiles (x86)\Microsoft\Edge\Application\msedge.exe") -or (Test-Path "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe")
$HasChrome = (Test-Path "$env:ProgramFiles\Google\Chrome\Application\chrome.exe") -or (Test-Path "$env:LocalAppData\Google\Chrome\Application\chrome.exe")
if ($HasEdge -or $HasChrome) {
  Write-Host "  ✔ Edge/Chrome detected; login window will use it" -ForegroundColor Green
} else {
  Write-Host "  Installing Playwright Chromium..."
  $ToolDir = (uv tool dir).Trim()
  & "$ToolDir\ostathly\Scripts\python.exe" -m playwright install chromium
  Write-Host "  ✔ Playwright Chromium installed" -ForegroundColor Green
}

# 4. Auto-wire AI clients & login
Write-Host "`n4/4  Connecting your AI apps & university" -ForegroundColor White
ostathly setup @args
