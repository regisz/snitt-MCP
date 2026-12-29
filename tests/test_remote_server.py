# -*- coding: utf-8 -*-
"""Remote server: access control, the read-only limits, and the OAuth flow. Nothing here opens a live site."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.remote_auth import MAX_FAILED_LOGINS, MAX_UNAPPROVED_CLIENTS, AuthStore
from snitt_client.remote_server import SNITT_PATH_RE, SOURCE_HOSTS, ReadOnlyTransport, create_remote_app, redact

URL = "https://home.example.ts.net"
PASSWORD = "nagyon hosszu teszt jelszo"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def _cheap_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "snitt_client.remote_auth._password_hash", lambda password, salt: hashlib.sha256(salt + password.encode()).hexdigest(),
    )


@pytest.fixture
def store(tmp_path: Path) -> AuthStore:
    result = AuthStore(tmp_path / "state")
    result.set_password(PASSWORD)
    return result


@pytest.fixture
def sent() -> list[httpx.Request]:
    return []


@pytest.fixture
def web(store: AuthStore, sent: list[httpx.Request], tmp_path: Path) -> Iterator[TestClient]:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, text="<html></html>")

    def factory() -> SnittClient:
        inner = httpx.MockTransport(handler)
        return SnittClient(
            cookie_header="browser=test",
            transport=ReadOnlyTransport(inner, hosts=frozenset({"snitt.hu"}), paths=SNITT_PATH_RE),
            source_transport=ReadOnlyTransport(inner, hosts=SOURCE_HOSTS),
        )

    with TestClient(create_remote_app(URL, tmp_path / "state", factory), base_url=URL, follow_redirects=False) as client:
        yield client


def register(web: TestClient, uri: str = CLAUDE, method: str = "none") -> httpx.Response:
    return web.post("/register", json={
        "redirect_uris": [uri], "client_name": "<b>Claude</b>", "token_endpoint_auth_method": method,
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    })


def start(web: TestClient, client_id: str, uri: str = CLAUDE, **extra: str) -> httpx.Response:
    return web.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": uri, "state": "st",
        "code_challenge": CHALLENGE, "code_challenge_method": "S256", "resource": f"{URL}/mcp", **extra,
    })


def approval_id(response: httpx.Response) -> str:
    return parse_qs(urlsplit(response.headers["location"]).query)["request"][0]


def approve(web: TestClient, request_id: str, password: str = PASSWORD, action: str = "approve") -> httpx.Response:
    return web.post("/approve", data={"request": request_id, "password": password, "action": action})


def get_code(web: TestClient, client_id: str) -> str:
    location = approve(web, approval_id(start(web, client_id))).headers["location"]
    query = parse_qs(urlsplit(location).query)
    assert location.startswith(CLAUDE + "?") and query["state"] == ["st"]
    return query["code"][0]


def exchange(web: TestClient, client_id: str, code: str, verifier: str = VERIFIER) -> httpx.Response:
    return web.post("/token", data={
        "grant_type": "authorization_code", "code": code, "client_id": client_id, "redirect_uri": CLAUDE, "code_verifier": verifier,
    })


def refresh(web: TestClient, client_id: str, token: str) -> httpx.Response:
    return web.post("/token", data={"grant_type": "refresh_token", "refresh_token": token, "client_id": client_id})


def sign_in(web: TestClient) -> tuple[str, dict[str, Any]]:
    client_id = register(web).json()["client_id"]
    return client_id, exchange(web, client_id, get_code(web, client_id)).json()


def rpc(web: TestClient, token: str | None, method: str, params: dict[str, Any] | None = None, **headers: str) -> httpx.Response:
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    return web.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers={**MCP_HEADERS, **auth, **headers},
    )


def call(web: TestClient, token: str, name: str, **arguments: Any) -> dict[str, Any]:
    return rpc(web, token, "tools/call", {"name": name, "arguments": arguments}).json()["result"]


def test_no_access_without_a_valid_token(web: TestClient, sent: list[httpx.Request]) -> None:
    _client_id, tokens = sign_in(web)
    refused = [
        rpc(web, None, "tools/list"),
        rpc(web, "wrong", "tools/list"),
        rpc(web, tokens["refresh_token"], "tools/list"),
        web.post(f"/mcp?access_token={tokens['access_token']}", json={}, headers=MCP_HEADERS),
        web.get("/mcp"),
    ]
    assert [response.status_code for response in refused] == [401] * 5
    assert f'resource_metadata="{URL}/.well-known/oauth-protected-resource/mcp"' in refused[0].headers["www-authenticate"]
    assert sent == []


def test_metadata_for_the_clients(web: TestClient) -> None:
    resource = web.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == f"{URL}/mcp"
    server = web.get("/.well-known/oauth-authorization-server").json()
    assert server["registration_endpoint"] == f"{URL}/register"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert "none" in server["token_endpoint_auth_methods_supported"]


def test_wrong_host_and_origin_are_refused(web: TestClient) -> None:
    _client_id, tokens = sign_in(web)
    token = tokens["access_token"]
    assert rpc(web, token, "tools/list").status_code == 200
    assert rpc(web, token, "tools/list", Host="evil.example").status_code == 421
    assert rpc(web, token, "tools/list", Origin="https://evil.example").status_code == 403


def test_only_read_and_plan_tools(web: TestClient, sent: list[httpx.Request]) -> None:
    _client_id, tokens = sign_in(web)
    token = tokens["access_token"]
    tools = {tool["name"]: tool for tool in rpc(web, token, "tools/list").json()["result"]["tools"]}
    assert {"snitt_list_cast", "snitt_plan_repair", "snitt_series_watch_span"} <= set(tools)
    assert not [name for name in tools if "apply" in name or name == "snitt_plan_poster"]
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools.values())
    assert not [name for name, tool in tools.items() if {"image_file", "image_url", "allow_save"} & set(tool["inputSchema"]["properties"])]
    assert call(web, token, "snitt_apply_favorite", slug="x", want_favorite=True, allow_save=True)["isError"]
    assert call(web, token, "snitt_plan_repair", slug="x", image_file="/etc/passwd")["isError"]
    assert sent == []


def test_instructions_start_with_the_remote_limits(web: TestClient) -> None:
    _client_id, tokens = sign_in(web)
    result = rpc(web, tokens["access_token"], "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"},
    }).json()["result"]
    assert "This is the remote, read-only Snitt server" in result["instructions"][:200]


def test_slug_cannot_reach_other_pages(web: TestClient, sent: list[httpx.Request]) -> None:
    _client_id, tokens = sign_in(web)
    for slug in ("../kijelentkezes", "../tagok/x/uzenetek", "x/torles", "x/../../beallitasok", "..%2fbeallitasok", "//evil.example/x"):
        call(web, tokens["access_token"], "snitt_fetch_sheet", slug=slug)
    assert all(request.url.host == "snitt.hu" and SNITT_PATH_RE.fullmatch(request.url.path) for request in sent)
    assert not [request for request in sent if re.search("kijelentkezes|uzenetek|beallitasok|torles", request.url.path)]


@pytest.mark.parametrize(("method", "url"), [
    ("POST", "https://snitt.hu/filmek/x"),
    ("DELETE", "https://snitt.hu/trailerek/1"),
    ("GET", "http://snitt.hu/filmek/x"),
    ("GET", "https://snitt.hu:8443/filmek/x"),
    ("GET", "https://evil.example/filmek/x"),
    ("GET", "http://127.0.0.1:11434/api/tags"),
    ("GET", "https://snitt.hu/kijelentkezes"),
    ("GET", "https://snitt.hu/filmek/%2e%2e/beallitasok"),
])
def test_transport_refuses(method: str, url: str) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"sent: {request.method} {request.url}")

    transport = ReadOnlyTransport(httpx.MockTransport(never), hosts=frozenset({"snitt.hu"}), paths=SNITT_PATH_RE)
    with httpx.Client(transport=transport) as client, pytest.raises(SnittClientError):
        client.request(method, url)


def test_transport_checks_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "myanimelist.net"
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest"})

    transport = ReadOnlyTransport(httpx.MockTransport(handler), hosts=SOURCE_HOSTS)
    with httpx.Client(transport=transport, follow_redirects=True) as client, pytest.raises(SnittClientError):
        client.get("https://myanimelist.net/anime/1")


def test_registration_needs_a_known_redirect(web: TestClient, store: AuthStore) -> None:
    google = "https://oauth-redirect.googleusercontent.com"
    for uri in (
        "https://evil.example/cb", "http://localhost:1234/cb", CLAUDE + "/x", CLAUDE + "?next=x", "https://claude.ai.evil.example/api/mcp/auth_callback",
        google + "/r/other", google + "/r/user_bound_custom-mcp-1/../x", "https://x@oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-1",
    ):
        assert register(web, uri).status_code == 400, uri
    assert store.read()["clients"] == {}
    assert register(web, google + "/r/user_bound_custom-mcp-1-home_example_ts_net").status_code == 201


def test_waiting_clients_are_capped_and_approved_ones_stay(web: TestClient, store: AuthStore) -> None:
    client_id, _tokens = sign_in(web)
    for _ in range(MAX_UNAPPROVED_CLIENTS + 5):
        register(web)
    clients = store.read()["clients"]
    assert client_id in clients and len(clients) == MAX_UNAPPROVED_CLIENTS + 1


def test_approval_page(web: TestClient) -> None:
    client_id = register(web).json()["client_id"]
    page = web.get(start(web, client_id).headers["location"])
    assert "&lt;b&gt;Claude&lt;/b&gt;" in page.text and "<b>Claude" not in page.text and CLAUDE in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    denied = approve(web, approval_id(start(web, client_id)), action="deny")
    assert "error=access_denied" in denied.headers["location"]
    assert approve(web, "unknown").status_code == 400
    assert web.post("/approve", content=b"x" * 5000).status_code == 413


def test_wrong_passwords_lock_the_page(web: TestClient) -> None:
    client_id = register(web).json()["client_id"]
    request_id = approval_id(start(web, client_id))
    codes = [approve(web, request_id, "rossz").status_code for _ in range(MAX_FAILED_LOGINS)]
    assert codes == [401] * (MAX_FAILED_LOGINS - 1) + [429]
    assert approve(web, request_id).status_code == 429


def test_code_needs_the_verifier_and_works_once(web: TestClient) -> None:
    client_id = register(web).json()["client_id"]
    code = get_code(web, client_id)
    assert exchange(web, client_id, code, "w" * 64).status_code == 400
    other = register(web).json()["client_id"]
    assert exchange(web, other, code).status_code == 400
    assert exchange(web, client_id, code).status_code == 200
    assert exchange(web, client_id, code).status_code == 400


def test_other_resource_is_refused(web: TestClient) -> None:
    client_id = register(web).json()["client_id"]
    assert "error=invalid_request" in start(web, client_id, resource="https://evil.example/mcp").headers["location"]


def test_client_with_a_secret_must_send_it(web: TestClient) -> None:
    client_id = register(web, method="client_secret_post").json()["client_id"]
    assert exchange(web, client_id, get_code(web, client_id)).status_code == 401


def test_refresh_revoke_and_expiry(web: TestClient, store: AuthStore, monkeypatch: pytest.MonkeyPatch) -> None:
    client_id, first = sign_in(web)
    second = refresh(web, client_id, first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert rpc(web, second["access_token"], "tools/list").status_code == 200
    real_time = time.time
    with monkeypatch.context() as patch:
        patch.setattr(time, "time", lambda: real_time() + 120)
        assert refresh(web, client_id, first["refresh_token"]).status_code == 400
        patch.setattr(time, "time", lambda: real_time() + 4000)
        assert rpc(web, second["access_token"], "tools/list").status_code == 401
    assert store.revoke_client(client_id)
    assert rpc(web, second["access_token"], "tools/list").status_code == 401
    assert refresh(web, client_id, second["refresh_token"]).status_code == 401


def test_state_file_is_private_and_has_no_secrets(web: TestClient, store: AuthStore, tmp_path: Path) -> None:
    _client_id, tokens = sign_in(web)
    path = tmp_path / "state" / "auth.json"
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700
    text = path.read_text(encoding="utf-8")
    assert PASSWORD not in text and tokens["access_token"] not in text and tokens["refresh_token"] not in text


def test_start_needs_a_password_and_an_https_origin(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="No password"):
        create_remote_app(URL, tmp_path / "empty")
    for url in ("", "http://home.example.ts.net", URL + "/mcp"):
        with pytest.raises(ValueError, match="https origin"):
            create_remote_app(url, tmp_path / "empty")


def test_form_tokens_are_removed_from_output() -> None:
    plan = {"fields": {"authenticity_token": "secret", "rating": "8"}, "rows": ({"csrf_token": "secret"},), "csrf_token_present": True}
    assert "secret" not in json.dumps(redact(plan))
    assert redact(plan)["fields"]["rating"] == "8" and redact(plan)["csrf_token_present"] is True
