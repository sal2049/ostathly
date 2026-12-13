# Login architecture

## Principle
The student logs in on **the university's own page, in a real browser**. That covers every method: the Blackboard form, CAS, SAML, Microsoft, Nafath, TOTP or SMS.

Ostathly never reads, fills or records any form field. It keeps only the **Blackboard session cookies for that university's canonical host**, after consent, encrypted.

## Local mode (v1)

```
ostathly login uoh            (or the connect_university tool, which starts the same command detached)
 ├─ launch Chrome (or Chromium) with a persistent profile  ~/.ostathly/profiles/uoh   (0700, password saving off)
 ├─ open the university's login_url (registry: start_url or student_sso_url)
 ├─ student logs in however the university requires
 ├─ poll  GET /learn/api/public/v1/users/me  (falls back to /learn/api/v1/users/me) every 2 s, ≤10 min
 ├─ on 200: consent page in the same browser lists cookie names for <host> → Allow / Cancel
 ├─ keep only cookies whose domain is <host> (never IdP, Microsoft, Google or parent-domain cookies)
 └─ save encrypted: Fernet key in the macOS Keychain (`keyring`), file ~/.ostathly/sessions/uoh.enc (0600)
```

**What gets stored:**
- the cookies
- the browser's User-Agent (sent again so the session isn't rejected)
- the Blackboard user id and display name
- an identity hash (sha256 of user id and base URL)
- minted and verified times

**Never stored:** passwords, 2FA codes, IdP cookies, or course content.

## Keeping the session alive (PRD 11a)

| Lever | How it works |
|---|---|
| Persistent profile | IdP/SSO cookies and "trust this device" flags survive in the local profile, so re-login is often one click with no 2FA. |
| Silent refresh | When a call gets a 401 or a login redirect, the server opens the same profile **headless**, loads `/ultra` and checks `users/me`. If it returns 200 with the same identity, the cookies are re-saved and the call is retried once. It never types anything. |
| Keep-alive | While the MCP server runs, a `users/me` call every 10 min (`OSTATHLY_KEEPALIVE_MINUTES`) prevents idle timeouts. Rotated cookies (`Set-Cookie`) are saved automatically. |
| Reconnect | If refresh fails, tools return `session_expired` with the action `connect_university`. That opens the login window and returns right away. |
| Measurement | `ostathly status --timeline` shows the metadata-only log: minted, verified, keepalive_ok/failed, expired, refreshed. The `BbRouter` `timeout` and `expires` fields are recorded as hints. |

**Native-form universities (UOH, Taibah, SU, UT, KFUPM, IU)** have no IdP session for silent refresh to reuse. For them, keep-alive and a long Blackboard session lifetime are what matter.

## Identity checks
- A new login for a university that is already connected must belong to the same Blackboard user. Otherwise it's refused (`identity_mismatch`).
- Silent refresh applies the same check.
- Submit approval re-checks that the connected account is the one that was reviewed.

## No hosted mode
Ostathly is local only, by design (decision D21). There is no Ostathly server, no account and no upload of cookies anywhere.
- Your session never leaves your computer.
- The flip side: Ostathly works only in AI apps that can run a local MCP server (Claude Desktop, Claude Code, Gemini CLI). It doesn't work from a phone or from ChatGPT, which only connects to internet-hosted servers.

A university that turns on Blackboard's official OAuth for third-party apps could one day allow a login without cookies. If that happens, it would still run locally.
