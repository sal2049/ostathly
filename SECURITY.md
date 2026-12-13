# Security

Ostathly holds a key to a student's university account, so security comes first. This page says what Ostathly does with your data, what it promises never to do, and how to report a problem.

## Reporting a vulnerability

**Please don't open a public issue.** Use GitHub's private reporting instead: **Security → Report a vulnerability** on this repository. You'll get a reply within 7 days.

Include what you found, how to reproduce it, and what an attacker could do with it. Please don't test against other students' accounts. Use your own, or the synthetic Blackboard in `tests/fakebb.py`.

Only the latest release on the default branch is supported.

## What Ostathly does with your data

| | Where it lives | Who can read it |
|---|---|---|
| Your university password and 2FA codes | Only on your university's own login page, in a real browser window | Nobody else: Ostathly never sees them |
| Your Blackboard session (cookies for your university's Blackboard host only) | `~/.ostathly/sessions/<university>.enc`, file mode 0600, encrypted with Fernet | Ostathly on your computer, using a key in your OS keychain |
| The login browser profile ("remember this device") | `~/.ostathly/profiles/<university>`, folder mode 0700 | You |
| Files Ostathly makes or downloads | `~/Ostathly/Generated`, `~/Ostathly/Downloads` | You |
| Course content and answers | Passed to the AI app you use (Claude Desktop, Claude Code, Gemini CLI) | That app, under its own terms |

There is **no Ostathly server and no account**. Nothing is sent anywhere except requests to your own university's Blackboard. `ostathly logout <university> --purge` deletes the session and the browser profile.

## Lines the code never crosses

1. **No quizzes, tests, exams or surveys.** Content is checked against an allow-list that fails closed: an item that can't be identified as allowed is hidden. Category titles are matched in Arabic and English.
2. **Read-only, with one exception.** The HTTP client (`blackboard/http.py`) only sends GET requests to an allow-list of Blackboard paths. The only write is submitting an assignment file, and that needs a one-time grant created when **you** tick the review box and press Submit.
   - The AI can't press Submit: the approve tool is visible only to the review card, and the token never reaches the model.
   - The grant is tied to the file's SHA-256, lasts 5 minutes and works once.
   - A write is never retried, so nothing is submitted twice.
3. **No passwords stored, no forms filled.** The login helper only watches for Blackboard to answer, then asks your consent before keeping the session.
4. **No AI model is called.** Ostathly has no LLM SDK; CI fails if one is added. Your own assistant does the writing.
5. **Only your files.** A file you ask it to submit must be inside `~/Ostathly`, `~/Documents`, `~/Desktop` or `~/Downloads`. Hidden files, symlinks that leave those folders, and non-document file types are refused.

## The local review page

Some AI apps can't show the in-chat review card. For those, Ostathly opens a review page on `127.0.0.1` on a random port. Its protections:
- **One-time link:** the address carries an unguessable token that is only valid once.
- **Other host names:** refused, which blocks DNS rebinding.
- **Cross-site form posts:** refused.
- **Response headers:** framing, referrers, caching and outside resources are all forbidden.

## Checks on every change

The CI workflow (`.github/workflows/ci.yml`) runs:
- **Tests:** more than 100, including the guard tests in `tests/test_guards.py` and `tests/test_http_guard.py`.
- **LLM-dependency ban:** the check that no LLM SDK has been added.
- **Secret scanning:** gitleaks.
- **Dependency audit:** pip-audit.

Dependabot keeps dependencies and actions up to date.

## Things to know

- **Your AI app sees what it reads.** When Ostathly reads a course file or announcement, that text goes to your AI app. Course content is marked as untrusted, so the assistant is told not to follow instructions hidden inside it.
- **Using your account this way may be limited by your university's rules.** Check them, and use Ostathly for your own studies.
- **Ostathly is not affiliated with Blackboard, Anthology or any university.**
