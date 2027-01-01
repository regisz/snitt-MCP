# -*- coding: utf-8 -*-
"""Offline tests: a locked desktop wallet is reported, never prompted for."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from snitt_anidb import cli
from snitt_anidb import password as password_mod
from snitt_anidb.client import AniDBClient
from snitt_anidb.mcp_server import create_mcp
from snitt_anidb.rate_limit import FloodRateLimiter
from snitt_anidb.session import AniDBCredentials, AniDBWalletLockedError
from snitt_anidb.transport import MockUdpTransport

SECRET = "never-echo-this"


def _identity(password: str = "") -> AniDBCredentials:
    return AniDBCredentials(user="testuser", password=password, client="snittanidb", clientver=1, protover=3)


def _client(password: str = "") -> AniDBClient:
    return AniDBClient(
        credentials=_identity(password),
        transport=MockUdpTransport(),
        rate_limiter=FloodRateLimiter(sleeper=lambda _s: None),
        create_socket=False,
    )


@pytest.fixture
def locked(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Locked wallet, no pass file; records any wallet lookup attempt."""
    calls: list[str] = []
    monkeypatch.setattr(password_mod, "secret_service_locked", lambda: True)
    monkeypatch.setattr(password_mod, "pass_file_path", lambda explicit=None: tmp_path / "missing.pass")

    def _lookup(name: str):
        def fake(_user: str) -> str:
            calls.append(name)
            return SECRET

        return fake

    monkeypatch.setattr(password_mod, "lookup_secret_tool", _lookup("secret-tool"))
    monkeypatch.setattr(password_mod, "lookup_kwallet", _lookup("kwallet"))
    return calls


def _fake_run(stdout: str, returncode: int = 0):
    def run(argv, **_kwargs):
        return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")

    return run


@pytest.mark.parametrize(
    ("tool", "stdout", "expected"),
    [
        ("busctl", "b true\n", True),
        ("busctl", "b false\n", False),
        ("gdbus", "(<true>,)\n", True),
        ("gdbus", "(<false>,)\n", False),
    ],
)
def test_secret_service_locked_parses_dbus_reply(monkeypatch, tool, stdout, expected) -> None:
    monkeypatch.undo()  # drop the conftest stub: test the real function
    monkeypatch.setattr(password_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name == tool else None)
    monkeypatch.setattr(password_mod.subprocess, "run", _fake_run(stdout))
    assert password_mod.secret_service_locked() is expected


def test_secret_service_unavailable(monkeypatch) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(password_mod.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(password_mod.subprocess, "run", _fake_run("", returncode=1))
    assert password_mod.secret_service_locked() is None
    assert password_mod.wallet_state() == password_mod.WALLET_UNAVAILABLE


def test_locked_wallet_skips_lookups_that_would_prompt(locked: list[str]) -> None:
    assert password_mod.resolve_stored_password("testuser") == (None, None)
    assert locked == []


def test_locked_wallet_still_uses_pass_file(locked: list[str], monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "anidb.pass"
    path.write_text("from-file\n", encoding="utf-8")
    path.chmod(0o600)
    monkeypatch.setattr(password_mod, "pass_file_path", lambda explicit=None: path)
    assert password_mod.resolve_stored_password("testuser") == ("from-file", "pass-file")
    assert locked == []


def test_unlocked_wallet_is_used(locked: list[str], monkeypatch) -> None:
    monkeypatch.setattr(password_mod, "secret_service_locked", lambda: False)
    assert password_mod.resolve_stored_password("testuser") == (SECRET, "secret-tool")


def test_auth_raises_wallet_locked_with_action(locked: list[str]) -> None:
    client = _client()
    with pytest.raises(AniDBWalletLockedError) as info:
        client.ensure_auth()
    err = info.value
    assert err.code == "wallet_locked"
    assert "secret-tool lookup service snitt-anidb username testuser >/dev/null" in err.action
    assert err.unlock_command in str(err)


def test_legacy_password_beats_locked_wallet(locked: list[str]) -> None:
    client = _client(password="legacy-pass")
    assert client.hydrate_password(allow_prompt=False)["ready"] is True
    assert locked == []


def test_status_and_hydrate_report_locked(locked: list[str]) -> None:
    client = _client()
    status = client.session_status()
    assert status["wallet"] == "locked"
    hydrated = client.hydrate_password(allow_prompt=False)
    assert hydrated["ready"] is False
    assert hydrated["wallet"] == "locked"
    assert hydrated["code"] == "wallet_locked"
    assert "unlock" in hydrated["action"]


def test_mcp_tool_returns_machine_readable_wallet_locked(locked: list[str]) -> None:
    client = _client()
    mcp = create_mcp(client_factory=lambda: client)
    result = asyncio.run(mcp._tool_manager.call_tool("anidb_mylist_stats", {}))
    assert result["ok"] is False
    assert result["code"] == "wallet_locked"
    assert result["error_type"] == "AniDBWalletLockedError"
    assert result["unlock_command"].startswith("secret-tool lookup")
    assert "retry" in result["action"]
    assert SECRET not in json.dumps(result)
    status = asyncio.run(mcp._tool_manager.call_tool("anidb_session_status", {}))
    assert status["wallet"] == "locked"


def test_cli_exits_3_without_getpass(locked: list[str], monkeypatch, capsys) -> None:
    def no_prompt(*_args, **_kwargs):
        raise AssertionError("getpass must not run while the wallet is locked")

    monkeypatch.setattr("snitt_anidb.client.getpass.getpass", no_prompt, raising=False)
    monkeypatch.setattr(cli, "AniDBClient", lambda **_kw: _client())
    assert cli.main(["session-status"]) == cli.EXIT_WALLET_LOCKED
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert out["code"] == "wallet_locked"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no D-Bus user bus")
def test_helper_env_fills_in_user_bus(monkeypatch, tmp_path: Path) -> None:
    import socket

    bus = tmp_path / "bus"
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(bus))
    try:
        monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        env = password_mod._helper_env()
        assert env["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={bus}"
        monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/elsewhere")
        assert password_mod._helper_env()["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/elsewhere"
    finally:
        sock.close()


def test_helper_env_without_bus_socket(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert "DBUS_SESSION_BUS_ADDRESS" not in password_mod._helper_env()
