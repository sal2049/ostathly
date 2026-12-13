"""AC-3.4: the Blackboard client cannot issue non-GET calls or leave the allow-list."""

import time

import httpx
import pytest
import respx

from ostathly.blackboard.http import GuardedClient, WriteGrant
from ostathly.errors import ForbiddenRequest, NotFound, SessionExpired, UniversityUnavailable

from .conftest import BASE


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        yield r


@pytest.fixture
def client(record):
    return GuardedClient(record, rate=1000, burst=1000)


@respx.mock
async def test_get_sends_cookies_and_ua(client):
    route = respx.get(f"{BASE}/learn/api/public/v1/users/me").mock(
        return_value=httpx.Response(200, json={"id": "_42_1"})
    )
    assert (await client.get_json("/learn/api/public/v1/users/me"))["id"] == "_42_1"
    req = route.calls[0].request
    assert "JSESSIONID=j1" in req.headers["cookie"]
    assert req.headers["user-agent"] == "TestUA/1.0"


async def test_no_generic_write_methods(client, router):
    router.route().mock(return_value=httpx.Response(200, json={}))
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ForbiddenRequest):
            await client._send(method, "/learn/api/public/v1/users/me")
    assert router.calls.call_count == 0
    assert not any(hasattr(client, name) for name in ("post", "put", "patch", "delete", "request", "api_request"))


async def test_paths_outside_allow_list_rejected(client, router):
    router.route().mock(return_value=httpx.Response(200, json={}))
    for path in ("/webapps/blackboard/execute/courseMain", "/learn/api/public/../../etc", "https://evil.com/x", "/ultra"):
        with pytest.raises(ForbiddenRequest):
            await client.get_json(path)
    assert router.calls.call_count == 0


async def test_write_requires_review_minted_grant(client, router):
    router.route().mock(return_value=httpx.Response(201, json={}))
    forged = WriteGrant(course_id="_1_1", column_id="_2_1", expires_monotonic=time.monotonic() + 60)
    with pytest.raises(ForbiddenRequest):
        await client.write(forged, "POST", "/learn/api/public/v1/uploads")
    with pytest.raises(ForbiddenRequest):
        await client.write("token", "POST", "/learn/api/public/v1/uploads")  # type: ignore[arg-type]
    assert router.calls.call_count == 0


async def test_grant_scoped_to_one_assignment(client, router):
    router.route().mock(return_value=httpx.Response(201, json={"id": "_9_1"}))
    grant = WriteGrant(course_id="_1_1", column_id="_2_1", expires_monotonic=time.monotonic() + 60, _minted_by_review=True)
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "POST", "/learn/api/public/v2/courses/_1_1/gradebook/columns/_OTHER_1/attempts")
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "POST", "/learn/api/v1/courses/_1_1/gradebook/columns/_OTHER_1/attempts")
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "DELETE", "/learn/api/public/v2/courses/_1_1/gradebook/columns/_2_1/attempts/_9_1")
    # Old broken v2 columns/.../files route must be rejected
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "POST", "/learn/api/public/v2/courses/_1_1/gradebook/columns/_2_1/attempts/_9_1/files")
    # Attempt-level PATCH is rejected until attempt_id is bound to the grant
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "PATCH", "/learn/api/v1/courses/_1_1/gradebook/attempts/_9_1", json={})
    resp = await client.write(grant, "POST", "/learn/api/v1/courses/_1_1/gradebook/columns/_2_1/attempts", json={})
    assert resp.status_code == 201
    assert router.calls[0].request.headers["x-blackboard-xsrf"] == "tok123"
    grant.bind_attempt("_9_1")
    # Cannot rebind to another attempt or PATCH a different attempt
    with pytest.raises(ForbiddenRequest):
        grant.bind_attempt("_OTHER_ATT")
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "PATCH", "/learn/api/v1/courses/_1_1/gradebook/attempts/_OTHER_ATT", json={})
    resp2 = await client.write(grant, "PATCH", "/learn/api/v1/courses/_1_1/gradebook/attempts/_9_1", json={})
    assert resp2.status_code == 201


@respx.mock
async def test_expired_grant_rejected(client):
    grant = WriteGrant(course_id="_1_1", column_id="_2_1", expires_monotonic=time.monotonic() - 1, _minted_by_review=True)
    with pytest.raises(ForbiddenRequest):
        await client.write(grant, "POST", "/learn/api/public/v1/uploads")


@respx.mock
async def test_401_is_session_expired(client):
    respx.get(f"{BASE}/learn/api/public/v1/users/me").mock(return_value=httpx.Response(401))
    with pytest.raises(SessionExpired):
        await client.get_json("/learn/api/public/v1/users/me")


@respx.mock
async def test_html_login_page_is_session_expired(client):
    respx.get(f"{BASE}/learn/api/public/v1/users/me").mock(
        return_value=httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"})
    )
    with pytest.raises(SessionExpired):
        await client.get_json("/learn/api/public/v1/users/me")


@respx.mock
async def test_redirect_to_login_is_session_expired(client):
    respx.get(f"{BASE}/learn/api/public/v1/users/me").mock(
        return_value=httpx.Response(302, headers={"location": "/webapps/login/?action=relogin"})
    )
    with pytest.raises(SessionExpired):
        await client.get_json("/learn/api/public/v1/users/me")


@pytest.mark.parametrize(
    "path, cdn_url",
    [
        ("/learn/api/public/v1/courses/_1_1/contents/_2_1/attachments/_3_1/download", "https://x.content.blackboardcdn.com/f.pdf"),
        ("/bbcswebdav/pid-1-dt-content-rid-2_1/xid-2_1?sig=a", "https://prod01-euc1-prod01-xythos.prod.files.blackboard.com/f.pdf"),
    ],
)
@respx.mock
async def test_cdn_redirect_without_cookies(client, path, cdn_url):
    respx.get(f"{BASE}{path.split('?')[0]}").mock(return_value=httpx.Response(302, headers={"location": cdn_url + "?sig=1"}))
    cdn = respx.get(cdn_url).mock(
        return_value=httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    )
    data, mime, _ = await client.get_bytes(path)
    assert data == b"%PDF" and mime == "application/pdf"
    assert "cookie" not in cdn.calls[0].request.headers


@respx.mock
async def test_redirect_to_foreign_host_refused(client):
    path = "/learn/api/public/v1/courses/_1_1/contents/_2_1/attachments/_3_1/download"
    respx.get(f"{BASE}{path}").mock(return_value=httpx.Response(302, headers={"location": "https://evil.example/x"}))
    with pytest.raises(ForbiddenRequest):
        await client.get_bytes(path)


@respx.mock
async def test_404_and_retry_on_503(client, monkeypatch):
    import ostathly.blackboard.http as h

    async def no_sleep(_):
        return None

    monkeypatch.setattr(h.asyncio, "sleep", no_sleep)
    respx.get(f"{BASE}/learn/api/public/v1/a").mock(return_value=httpx.Response(404, json={}))
    with pytest.raises(NotFound):
        await client.get_json("/learn/api/public/v1/a")
    route = respx.get(f"{BASE}/learn/api/public/v1/b").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json={"ok": True})]
    )
    assert (await client.get_json("/learn/api/public/v1/b")) == {"ok": True}
    assert route.call_count == 2
    respx.get(f"{BASE}/learn/api/public/v1/c").mock(return_value=httpx.Response(503))
    with pytest.raises(UniversityUnavailable):
        await client.get_json("/learn/api/public/v1/c")


@respx.mock
async def test_rotated_cookie_is_saved(record):
    saved = []
    c = GuardedClient(record, rate=1000, burst=1000, on_cookies_changed=saved.append)
    respx.get(f"{BASE}/learn/api/public/v1/users/me").mock(
        return_value=httpx.Response(200, json={"id": "_42_1"}, headers={"set-cookie": "BbRouter=expires:2000000000,xsrf:new; Path=/"})
    )
    await c.get_json("/learn/api/public/v1/users/me")
    assert saved and record.cookie("BbRouter").startswith("expires:2000000000")


@respx.mock
async def test_get_bytes_enforces_max_bytes_while_streaming(client):
    from ostathly.errors import OstathlyError

    path = "/learn/api/public/v1/courses/_1_1/contents/_2_1/attachments/_3_1/download"
    respx.get(f"{BASE}{path}").mock(
        return_value=httpx.Response(200, content=b"x" * 2048, headers={"content-type": "application/octet-stream"})
    )
    with pytest.raises(OstathlyError):
        await client.get_bytes(path, max_bytes=1024)


@respx.mock
async def test_get_bytes_handles_gzip_compressed_cdn_response(client):
    """Streaming downloads must strip content-encoding after aiter_bytes() decodes the stream."""
    import gzip

    path = "/learn/api/public/v1/courses/_1_1/contents/_2_1/attachments/_3_1/download"
    pdf_bytes = b"%PDF-1.4 sample content"
    respx.get(f"{BASE}{path}").mock(
        return_value=httpx.Response(
            200,
            content=gzip.compress(pdf_bytes),
            headers={"content-type": "application/pdf", "content-encoding": "gzip"},
        )
    )
    data, mime, _ = await client.get_bytes(path)
    assert data == pdf_bytes
    assert mime == "application/pdf"
