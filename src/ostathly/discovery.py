"""Discover a Blackboard site's Learn version and login methods from its public pages."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

STUDENT_LABELS = ("طلاب", "طالب", "student")


def classify_login_page(html: str, base_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    methods: list[str] = []
    if soup.select_one("#user_id") and soup.select_one("#password"):
        methods.append("native")
    text = soup.get_text(" ", strip=True)
    mfa = bool(re.search(r"Multi-Factor Authentication|المصادقة المتعددة", text))
    saml_links: list[dict[str, str]] = []
    cas_links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        label = a.get_text(" ", strip=True)
        full = urljoin(base_url + "/", href)
        if "/auth-saml/saml/login" in href:
            saml_links.append({"label": label, "url": full})
        elif "bb-auth-provider-cas" in href or "casLogin" in href:
            cas_links.append(full)
    if cas_links:
        methods.append("cas")
    if saml_links:
        methods.append("saml_portal")
    if re.search(r"نفاذ|Nafath", text, re.I):
        methods.append("nafath")
    student_sso = None
    for link in saml_links:
        if any(word in link["label"].lower() for word in STUDENT_LABELS):
            student_sso = link["url"]
            break
    if student_sso is None and len(saml_links) == 1:
        student_sso = saml_links[0]["url"]
    ultra = "/ultra" in html or "%2Fultra" in html
    return {
        "methods": methods or ["unverified"],
        "builtin_mfa_widget": mfa,
        "saml_links": saml_links,
        "cas_links": cas_links,
        "student_sso_url": student_sso,
        "learn_mode_hint": "ultra" if ultra else "unknown",
    }


async def discover(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    parts = urlsplit(url if "://" in url else "https://" + url)
    base = f"https://{parts.hostname}"
    out: dict[str, Any] = {"base_url": base}
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, transport=transport) as client:
        try:
            v = await client.get(base + "/learn/api/public/v1/system/version")
            if v.status_code == 200:
                out["learn_version"] = v.json().get("learn")
        except (httpx.HTTPError, ValueError):
            out["learn_version"] = None
        page = await client.get(base + "/")
        out["final_url"] = str(page.url)
        out.update(classify_login_page(page.text, base))
    path = urlsplit(out.get("student_sso_url") or "").path
    out["draft_registry_entry"] = {
        "id": (parts.hostname or "").split(".")[1] if (parts.hostname or "").startswith("lms.") else (parts.hostname or "").split(".")[0],
        "base_url": base,
        "learn_mode": out.get("learn_mode_hint"),
        "login": {
            "methods": out["methods"],
            "start_url": "/",
            "student_sso_url": (path + "?" + urlsplit(out["student_sso_url"]).query) if path else None,
        },
        "verified": False,
    }
    return out
