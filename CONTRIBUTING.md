# Contributing to Ostathly

Thank you for helping students at Saudi universities. The most valuable contribution right now is **getting your own university verified**. After that come bug reports, translations and code.

## Get your university verified

The registry (`src/ostathly/universities.yaml`) lists 33 Saudi universities on Blackboard, but only one is verified with a real login so far. Here's how to verify yours:

1. Install Ostathly ([Getting started](docs/GETTING_STARTED.md)).
2. Log in: `ostathly login <id>`. `ostathly universities` lists the ids.
3. Run `ostathly probe <id>`. It writes `probe-report.json` with endpoint shapes only: no names, titles, grades or cookies. **Read it before you share it.**
4. Run the cases in the [test plan](docs/TEST_PLAN.md) and note the results.
5. Open a **University report** issue and attach the report and your result sheet.

We then check how your university labels assignments and quizzes (often in Arabic). We confirm its login method and mark it verified.

A university that isn't in the list at all is still useful: run `ostathly discover https://<its-blackboard-host>` and open an issue with the output. Details are in [Adding a university](docs/ADDING_A_UNIVERSITY.md).

## Develop

```bash
git clone https://github.com/sal2049/ostathly && cd ostathly
uv venv && uv pip install -e ".[dev]"
python -m pytest -q                     # the synthetic Blackboard in tests/fakebb.py needs no account
python scripts/check_no_llm_deps.py     # no LLM SDKs, ever
python scripts/build_plugins.py --check # plugins match the skill sources
python scripts/check_registry.py         # every registry university's live site answers (needs network)
```

**Ground rules for pull requests:**
- **Keep the safety lines** in [SECURITY.md](SECURITY.md): no quiz or exam features, no generic "call any Blackboard URL" tool, no stored passwords, no hosted server, no LLM SDKs. A PR that crosses one won't be merged, however useful it looks.
- **Add a test for the behaviour you change.** For anything near submit or the content filter, also test what must not happen.
- **No real student data in tests, fixtures or screenshots.** Use made-up courses, like the ones in `tests/fakebb.py`.
- **Write user-facing text in Arabic and English.** Saudi dialect is welcome in the Arabic.

## Report a bug

Use the **Bug report** issue template, and include `ostathly --version`, your macOS version and the AI app you use. Paste errors as text. **Never paste cookies, session files or your `~/.ostathly` folder.**

## Code of conduct

Be kind and assume good intent. See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
