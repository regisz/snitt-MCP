# -*- coding: utf-8 -*-
"""Offline tests for AniDB password resolution (mocked subprocess/file; no live AUTH)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from snitt_anidb.client import AniDBClient
from snitt_anidb.password import (
    lookup_kwallet,
    lookup_secret_tool,
    read_pass_file,
    resolve_stored_password,
)
from snitt_anidb.rate_limit import FloodRateLimiter
from snitt_anidb.session import AniDBAuthError, AniDBCredentials
from snitt_anidb.transport import MockUdpTransport


def _identity(password: str = "") -> AniDBCredentials:
    return AniDBCredentials(
        user="testuser",
        password=password,
        client="snittanidb",
        clientver=1,
        protover=3,
    )


def _idle_client(password: str = "") -> AniDBClient:
    return AniDBClient(
        credentials=_identity(password),
        transport=MockUdpTransport(),
        rate_limiter=FloodRateLimiter(sleeper=lambda _s: None),
        create_socket=False,
    )


def test_lookup_secret_tool_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("snitt_anidb.password.shutil.which", lambda _name: "/usr/bin/secret-tool")

    def fake_run(argv, **_kwargs):
        assert argv[:2] == ["secret-tool", "lookup"]
        assert "snitt-anidb" in argv
        assert "testuser" in argv
        completed = MagicMock()
        completed.returncode = 0
        completed.stdout = "wallet-secret\n"
        return completed

    monkeypatch.setattr("snitt_anidb.password.subprocess.run", fake_run)
    assert lookup_secret_tool("testuser") == "wallet-secret"


def test_lookup_secret_tool_missing_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("snitt_anidb.password.shutil.which", lambda _name: None)
    assert lookup_secret_tool("testuser") is None


def test_lookup_kwallet_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("snitt_anidb.password.shutil.which", lambda _name: "/usr/bin/kwallet-query")

    def fake_run(argv, **_kwargs):
        assert argv[0] == "kwallet-query"
        assert "--read-password" in argv
        assert "snitt-anidb/testuser" in argv
        completed = MagicMock()
        completed.returncode = 0
        completed.stdout = "kwallet-secret\n"
        return completed

    monkeypatch.setattr("snitt_anidb.password.subprocess.run", fake_run)
    assert lookup_kwallet("testuser") == "kwallet-secret"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX mode bits")
def test_read_pass_file_requires_0600(tmp_path: Path) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("file-secret\n", encoding="utf-8")
    os.chmod(path, 0o644)
    assert read_pass_file(path) is None
    os.chmod(path, 0o600)
    assert read_pass_file(path) == "file-secret"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ACL")
@pytest.mark.parametrize("sid", ["S-1-5-32-545", "S-1-1-0"], ids=["Users", "Everyone"])
def test_read_pass_file_rejects_access_for_others_on_windows(tmp_path: Path, sid: str) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("file-secret\n", encoding="utf-8")
    assert read_pass_file(path) == "file-secret"
    subprocess.run(["icacls", str(path), "/grant", f"*{sid}:(R)"], check=True, capture_output=True)
    assert read_pass_file(path) is None
    subprocess.run(["icacls", str(path), "/remove:g", f"*{sid}"], check=True, capture_output=True)
    assert read_pass_file(path) == "file-secret"


def test_read_pass_file_ignores_byte_order_mark(tmp_path: Path) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("file-secret\n", encoding="utf-8-sig")
    os.chmod(path, 0o600)
    assert read_pass_file(path) == "file-secret"


def test_resolve_order_secret_tool_before_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("file-secret", encoding="utf-8")
    os.chmod(path, 0o600)
    monkeypatch.setattr("snitt_anidb.password.lookup_secret_tool", lambda _u: "from-secret-tool")
    monkeypatch.setattr("snitt_anidb.password.lookup_kwallet", lambda _u: "from-kwallet")
    secret, source = resolve_stored_password("testuser", pass_file=path)
    assert secret == "from-secret-tool"
    assert source == "secret-tool"


def test_resolve_falls_back_to_kwallet_then_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("file-secret", encoding="utf-8")
    os.chmod(path, 0o600)
    monkeypatch.setattr("snitt_anidb.password.lookup_secret_tool", lambda _u: None)
    monkeypatch.setattr("snitt_anidb.password.lookup_kwallet", lambda _u: "from-kwallet")
    secret, source = resolve_stored_password("testuser", pass_file=path)
    assert (secret, source) == ("from-kwallet", "kwallet")
    monkeypatch.setattr("snitt_anidb.password.lookup_kwallet", lambda _u: None)
    secret, source = resolve_stored_password("testuser", pass_file=path)
    assert (secret, source) == ("file-secret", "pass-file")


def test_client_memory_beats_external(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _idle_client()
    client.set_password("memory-wins")
    monkeypatch.setattr(
        "snitt_anidb.client.resolve_stored_password",
        lambda _u, pass_file=None: ("external", "secret-tool"),
    )
    assert client._effective_password(_identity(), probe_external=True) == "memory-wins"
    assert client.session_status(load_creds=False)["password_source"] == "memory"


def test_client_external_beats_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _idle_client(password="legacy-pass")
    monkeypatch.setattr(
        "snitt_anidb.client.resolve_stored_password",
        lambda _u, pass_file=None: ("from-wallet", "secret-tool"),
    )
    assert client._effective_password(_identity("legacy-pass"), probe_external=True) == "from-wallet"
    assert client.password_in_memory is True
    hydrated = client.hydrate_password(allow_prompt=False)
    assert hydrated["ready"] is True
    assert hydrated["password_source"] == "secret-tool"
    assert "from-wallet" not in str(hydrated)


def test_client_legacy_last_when_external_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _idle_client(password="legacy-pass")
    monkeypatch.setattr(
        "snitt_anidb.client.resolve_stored_password",
        lambda _u, pass_file=None: (None, None),
    )
    assert client._effective_password(_identity("legacy-pass"), probe_external=True) == "legacy-pass"
    assert client._password_source == "legacy-env-or-cfg"


def test_client_auth_uses_file_password(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("file-for-auth", encoding="utf-8")
    os.chmod(path, 0o600)
    monkeypatch.setattr("snitt_anidb.password.lookup_secret_tool", lambda _u: None)
    monkeypatch.setattr("snitt_anidb.password.lookup_kwallet", lambda _u: None)
    monkeypatch.setattr("snitt_anidb.password.pass_file_path", lambda explicit=None: path)
    transport = MockUdpTransport()
    transport.queue("200 sess LOGIN ACCEPTED", "330 NO SUCH ANIME")
    client = AniDBClient(
        credentials=_identity(""),
        transport=transport,
        rate_limiter=FloodRateLimiter(sleeper=lambda _s: None),
        create_socket=False,
    )
    result = client.lookup_anime(aid=1)
    assert result["ok"] is False
    assert "pass=file-for-auth" in transport.sent[0].decode()
    assert client._password_source == "pass-file"


def test_hydrate_getpass_last(monkeypatch: pytest.MonkeyPatch) -> None:
    client = AniDBClient(
        credentials=_identity(""),
        create_socket=False,
        interactive=True,
    )
    monkeypatch.setattr(
        "snitt_anidb.client.resolve_stored_password",
        lambda _u, pass_file=None: (None, None),
    )
    monkeypatch.setattr("snitt_anidb.client.getpass.getpass", lambda _prompt="": "typed")
    result = client.hydrate_password(allow_prompt=True)
    assert result["ready"] is True
    assert result["password_source"] == "getpass"
    assert "typed" not in str(result)


def test_missing_password_message_mentions_wallet(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _idle_client("")
    monkeypatch.setattr(
        "snitt_anidb.client.resolve_stored_password",
        lambda _u, pass_file=None: (None, None),
    )
    with pytest.raises(AniDBAuthError) as exc_info:
        client.ensure_auth()
    assert "secret-tool" in str(exc_info.value) or "anidb.pass" in str(exc_info.value)
