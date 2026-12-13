from pathlib import Path

import pytest

from ostathly.discovery import classify_login_page
from ostathly.errors import InvalidInput
from ostathly.universities import load_registry, resolve

PAGES = Path(__file__).parent / "fixtures" / "login_pages"


def test_registry_has_33_unique_universities():
    reg = load_registry()
    assert len(reg) == 33
    hosts = [u.host for u in reg.values()]
    assert len(hosts) == len(set(hosts))
    assert all(u.base_url.startswith("https://") for u in reg.values())


@pytest.mark.parametrize(
    "ref,expected",
    [
        ("uoh", "uoh"),
        ("UoH", "uoh"),
        ("https://uoh.blackboard.com/ultra", "uoh"),
        ("lms.qu.edu.sa", "qu"),  # alias resolves to the canonical entry
        ("https://imamu.blackboard.com", "imsiu"),
    ],
)
def test_resolve(ref, expected):
    assert resolve(ref).id == expected


def test_resolve_alias_uses_canonical_host():
    assert resolve("https://lms.qu.edu.sa").base_url == "https://qu.blackboard.com"


def test_unknown_url_becomes_adhoc_entry():
    u = resolve("https://new.blackboard.com")
    assert u.type == "unknown" and u.base_url == "https://new.blackboard.com"


def test_unknown_id_rejected():
    with pytest.raises(InvalidInput):
        resolve("nope")


def test_qu_login_url_goes_to_student_sso():
    assert "apId=_175_1" in resolve("qu").login_url


def test_discovery_uoh_native_and_cas():
    r = classify_login_page((PAGES / "uoh.html").read_text(), "https://uoh.blackboard.com")
    assert r["methods"] == ["native", "cas"]
    assert r["builtin_mfa_widget"] is True
    assert r["learn_mode_hint"] == "ultra"


def test_discovery_qu_saml_picks_student_button():
    r = classify_login_page((PAGES / "qu.html").read_text(), "https://qu.blackboard.com")
    assert r["methods"] == ["saml_portal"]
    assert "apId=_175_1" in r["student_sso_url"]
    assert len(r["saml_links"]) == 3


def test_discovery_pnu_native_mfa_and_saml():
    r = classify_login_page((PAGES / "pnu.html").read_text(), "https://lms.pnu.edu.sa")
    assert r["methods"] == ["native", "saml_portal"]
    assert r["builtin_mfa_widget"] is True
    assert "apId=_14_1" in r["student_sso_url"]


def test_logo_field_is_optional():
    from ostathly.universities import _from_entry

    base = {"id": "x", "base_url": "https://x.blackboard.com"}
    assert _from_entry(base).logo is None
    assert _from_entry({**base, "logo": "assets/unis/x.svg"}).logo == "assets/unis/x.svg"
    assert all(u.logo is None or isinstance(u.logo, str) for u in load_registry().values())
