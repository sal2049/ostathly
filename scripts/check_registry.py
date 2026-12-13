"""Check every university in the registry against its live Blackboard site (public pages only, no login).

    python scripts/check_registry.py

For each university: does the Learn version API answer (it is a live Blackboard Learn site), and does the
login page load. Exits 1 if any Blackboard site does not answer. Login pages that end on the university's
own sign-in host (SAML, CAS, Microsoft, Nafath) are expected: the student logs in there in a real browser.
"""

from __future__ import annotations

import asyncio
import sys
from urllib.parse import urlsplit

import httpx

from ostathly.discovery import classify_login_page
from ostathly.universities import University, load_registry


async def check(client: httpx.AsyncClient, u: University) -> dict:
    row = {"id": u.id, "learn": "", "login_page": "", "ends_on": "", "detected": ""}
    try:
        v = await client.get(u.base_url + "/learn/api/public/v1/system/version")
        learn = v.json().get("learn") or {} if v.status_code == 200 else {}
        row["learn"] = f"{learn.get('major')}.{learn.get('minor')}" if learn else f"HTTP {v.status_code}"
    except (httpx.HTTPError, ValueError) as exc:
        row["learn"] = type(exc).__name__
    try:
        page = await client.get(u.login_url)
        row["login_page"] = str(page.status_code)
        row["ends_on"] = urlsplit(str(page.url)).hostname or ""
        row["detected"] = ",".join(classify_login_page(page.text, u.base_url)["methods"])
    except httpx.HTTPError as exc:
        # a browser fills in missing TLS intermediates that httpx does not, so an IdP error here is not fatal
        row["login_page"] = type(exc).__name__
    return row


async def main() -> int:
    unis = list(load_registry().values())
    async with httpx.AsyncClient(timeout=25, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 ostathly-registry-check"}) as c:
        rows = await asyncio.gather(*(check(c, u) for u in unis))
    print(f"{'ID':9} {'LEARN':10} {'LOGIN':16} {'ENDS ON':36} DETECTED")
    for r in rows:
        print(f"{r['id']:9} {r['learn']:10} {r['login_page']:16} {r['ends_on']:36} {r['detected']}")
    down = [r["id"] for r in rows if not r["learn"][:1].isdigit()]
    print(f"\n{len(rows) - len(down)}/{len(rows)} Blackboard sites answer." + (f" Not answering: {', '.join(down)}" if down else ""))
    return 1 if down else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
