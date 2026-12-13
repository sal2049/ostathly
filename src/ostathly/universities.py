"""University registry: data, not code. One canonical host per university."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from urllib.parse import urlsplit

import yaml

from .errors import InvalidInput


@dataclass(frozen=True)
class University:
    id: str
    short: str
    name_en: str
    name_ar: str
    type: str
    base_url: str
    aliases: tuple[str, ...] = ()
    learn_mode: str = "ultra"
    methods: tuple[str, ...] = ()
    idp_hosts: tuple[str, ...] = ()
    start_url: str = "/"
    student_sso_url: str | None = None
    notes: str = ""
    verified: bool = False
    logo: str | None = None  # optional path to the university's logo (landing page only)
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    @property
    def login_url(self) -> str:
        path = self.student_sso_url or self.start_url or "/"
        return self.base_url.rstrip("/") + (path if path.startswith("/") else "/" + path)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "short": self.short,
            "name_en": self.name_en,
            "name_ar": self.name_ar,
            "base_url": self.base_url,
            "login_methods": list(self.methods),
            "verified": self.verified,
        }


def _normalize_base(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise InvalidInput("University URL must be an https URL with a host", url=url)
    return f"https://{parts.hostname.lower()}"


def _from_entry(e: dict) -> University:
    login = e.get("login") or {}
    return University(
        id=e["id"],
        short=e.get("short", e["id"].upper()),
        name_en=e.get("name_en", e["id"]),
        name_ar=e.get("name_ar", ""),
        type=e.get("type", "public"),
        base_url=_normalize_base(e["base_url"]),
        aliases=tuple(_normalize_base(a) for a in e.get("aliases") or ()),
        learn_mode=e.get("learn_mode", "ultra"),
        methods=tuple(login.get("methods") or ()),
        idp_hosts=tuple(login.get("idp_hosts") or ()),
        start_url=login.get("start_url") or "/",
        student_sso_url=login.get("student_sso_url"),
        notes=e.get("notes", ""),
        verified=bool(e.get("verified", False)),
        logo=e.get("logo"),
    )


@lru_cache(maxsize=1)
def load_registry() -> dict[str, University]:
    text = resources.files("ostathly").joinpath("universities.yaml").read_text(encoding="utf-8")
    entries = yaml.safe_load(text) or []
    reg: dict[str, University] = {}
    for e in entries:
        u = _from_entry(e)
        if u.id in reg:
            raise ValueError(f"duplicate university id {u.id}")
        reg[u.id] = u
    return reg


def resolve(ref: str) -> University:
    """Find a university by id, short name, canonical URL or alias.

    An unknown https URL becomes an ad-hoc, unverified entry so any Blackboard site can be tried.
    """
    if not ref or not ref.strip():
        raise InvalidInput("Give a university id (e.g. uoh) or its Blackboard URL")
    reg = load_registry()
    key = ref.strip().lower()
    if key in reg:
        return reg[key]
    for u in reg.values():
        if u.short.lower() == key:
            return u
    if "." in key or "://" in key:
        base = _normalize_base(ref)
        for u in reg.values():
            if base == u.base_url or base in u.aliases:
                return u
        host = urlsplit(base).hostname or "custom"
        return University(
            id=host,
            short=host,
            name_en=host,
            name_ar="",
            type="unknown",
            base_url=base,
            methods=("unverified",),
            notes="Ad-hoc entry from a URL; not in the registry.",
        )
    raise InvalidInput(f"Unknown university '{ref}'. Run `ostathly universities` for the list, or pass its URL.")
