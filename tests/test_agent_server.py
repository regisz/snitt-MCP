# -*- coding: utf-8 -*-
"""Agent server: the read-only limits and the key file. Nothing here opens a live site."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from snitt_client.agent_keys import AgentStore
from snitt_client.agent_server import SNITT_PATH_RE, SOURCE_HOSTS, ReadOnlyTransport, redact
from snitt_client.client import SnittClient, SnittClientError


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


def test_slug_cannot_reach_other_pages() -> None:
    sent: list[str] = []

    def snitt(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        return httpx.Response(200, text="<html></html>")

    transport = ReadOnlyTransport(httpx.MockTransport(snitt), hosts=frozenset({"snitt.hu"}), paths=SNITT_PATH_RE)
    with SnittClient(cookie_header="browser=test", transport=transport) as client:
        client.fetch_sheet("x")
        for slug in ("../kijelentkezes", "../tagok/x/uzenetek", "x/torles", "x/../../beallitasok", "..%2fbeallitasok"):
            with pytest.raises(SnittClientError):
                client.fetch_sheet(slug)
    assert sent == ["https://snitt.hu/filmek/x"]


def test_form_tokens_are_removed_from_output() -> None:
    plan = {"fields": {"authenticity_token": "secret", "rating": "8"}, "rows": ({"csrf_token": "secret"},), "csrf_token_present": True}
    assert "secret" not in json.dumps(redact(plan))
    assert redact(plan)["fields"]["rating"] == "8" and redact(plan)["csrf_token_present"] is True


def test_key_file_is_private_and_has_no_key(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "state")
    key = store.add_key("Simeon")
    with pytest.raises(ValueError, match="already a key"):
        store.add_key("Simeon")
    store.set_saves_paused(True)
    path = tmp_path / "state" / "agent.json"
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700
    assert key not in path.read_text(encoding="utf-8")
    assert len(store.read()["keys"]) == 1 and store.saves_paused()
