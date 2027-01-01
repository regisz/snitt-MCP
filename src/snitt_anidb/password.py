"""Resolve AniDB website password from Secret Service / file (never log or echo)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# libsecret attributes for ``secret-tool store|lookup``
SECRET_SERVICE = "snitt-anidb"
SECRET_ATTR_SERVICE = "service"
SECRET_ATTR_USERNAME = "username"

# Optional KWallet fallback (folder / entry under default wallet)
KWALLET_NAME = "kdewallet"
KWALLET_FOLDER = "Passwords"
KWALLET_ENTRY_PREFIX = "snitt-anidb"

DEFAULT_PASS_FILE = Path.home() / ".config" / "snitt" / "anidb.pass"
PASS_FILE_ENV = "ANIDB_PASS_FILE"

# Reject group/other read/write/execute bits (must be owner-only when present).
_INSECURE_MODE_MASK = 0o077

_SUBPROCESS_TIMEOUT = 5.0

# Secret Service (KDE ksecretd / KWallet, GNOME Keyring) default collection.
_SECRETS_BUS_NAME = "org.freedesktop.secrets"
_SECRETS_DEFAULT_COLLECTION = "/org/freedesktop/secrets/aliases/default"
_SECRETS_COLLECTION_IFACE = "org.freedesktop.Secret.Collection"

WALLET_UNLOCKED = "unlocked"
WALLET_LOCKED = "locked"
WALLET_UNAVAILABLE = "unavailable"


def pass_file_path(explicit: Path | None = None) -> Path:
    """Return the local password file path (not the identity ``anidb.cfg``).

    :param Path | None explicit: Optional override.
    :rtype: Path
    """
    if explicit is not None:
        return explicit
    env_path = os.environ.get(PASS_FILE_ENV, "").strip()
    return Path(env_path) if env_path else DEFAULT_PASS_FILE


def kwallet_entry_name(username: str) -> str:
    """Return the KWallet entry name for ``username``.

    :param str username: AniDB username.
    :rtype: str
    """
    user = (username or "").strip()
    if user:
        return f"{KWALLET_ENTRY_PREFIX}/{user}"
    return KWALLET_ENTRY_PREFIX


def _helper_env() -> dict[str, str]:
    """Return the environment for wallet helpers, with the user's D-Bus bus filled in.

    MCP hosts may start servers with a minimal environment (e.g. only HOME/USER),
    without ``DBUS_SESSION_BUS_ADDRESS`` or ``XDG_RUNTIME_DIR``. Then
    ``secret-tool`` / ``busctl`` cannot reach the desktop wallet at all. When the
    standard per-user bus socket ``/run/user/<uid>/bus`` exists and belongs to
    this user, point the helpers at it.

    :rtype: dict[str, str]
    """
    env = dict(os.environ)
    if env.get("DBUS_SESSION_BUS_ADDRESS") or not hasattr(os, "getuid"):  # no per-user bus on Windows
        return env
    uid = os.getuid()
    runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}")
    bus = runtime / "bus"
    try:
        if not bus.is_socket() or bus.stat().st_uid != uid:
            return env
    except OSError:
        return env
    env.setdefault("XDG_RUNTIME_DIR", str(runtime))
    env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    return env


def _run_capture(argv: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """Run a helper CLI; return None on missing binary / failure. Never logs stdout."""
    try:
        return subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
            input=input_text,
            timeout=_SUBPROCESS_TIMEOUT,
            env=_helper_env(),
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None


def secret_service_locked() -> bool | None:
    """Return whether the default Secret Service collection is locked.

    Reads the ``Locked`` D-Bus property only, so it never opens an unlock
    prompt. On KDE Plasma 6 the collection is the KWallet ``kdewallet``.

    :returns: True when locked, False when open, None when no Secret Service
        or no D-Bus CLI (``busctl`` / ``gdbus``) is available.
    :rtype: bool | None
    """
    if shutil.which("busctl") is not None:
        completed = _run_capture(
            [
                "busctl",
                "--user",
                "get-property",
                _SECRETS_BUS_NAME,
                _SECRETS_DEFAULT_COLLECTION,
                _SECRETS_COLLECTION_IFACE,
                "Locked",
            ]
        )
        if completed is not None and completed.returncode == 0:
            reply = (completed.stdout or "").strip()  # e.g. "b true"
            if reply in ("b true", "b false"):
                return reply == "b true"
    if shutil.which("gdbus") is not None:
        completed = _run_capture(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                _SECRETS_BUS_NAME,
                "--object-path",
                _SECRETS_DEFAULT_COLLECTION,
                "--method",
                "org.freedesktop.DBus.Properties.Get",
                _SECRETS_COLLECTION_IFACE,
                "Locked",
            ]
        )
        if completed is not None and completed.returncode == 0:
            reply = (completed.stdout or "").strip()  # e.g. "(<true>,)"
            if "true" in reply:
                return True
            if "false" in reply:
                return False
    return None


def wallet_state() -> str:
    """Return the desktop wallet state without unlocking it.

    :returns: ``unlocked``, ``locked`` or ``unavailable``.
    :rtype: str
    """
    locked = secret_service_locked()
    if locked is None:
        return WALLET_UNAVAILABLE
    return WALLET_LOCKED if locked else WALLET_UNLOCKED


def lookup_secret_tool(username: str) -> str | None:
    """Lookup password via ``secret-tool`` (libsecret / KDE Secret Service).

    Attributes: ``service=snitt-anidb``, ``username=<AniDB user>``.

    :param str username: AniDB username attribute.
    :rtype: str | None
    """
    user = (username or "").strip()
    if not user or shutil.which("secret-tool") is None:
        return None
    completed = _run_capture(
        [
            "secret-tool",
            "lookup",
            SECRET_ATTR_SERVICE,
            SECRET_SERVICE,
            SECRET_ATTR_USERNAME,
            user,
        ]
    )
    if completed is None or completed.returncode != 0:
        return None
    secret = (completed.stdout or "").rstrip("\n")
    return secret or None


def lookup_kwallet(username: str) -> str | None:
    """Lookup password via ``kwallet-query`` (native KWallet fallback).

    Entry: ``Passwords`` / ``snitt-anidb/<username>`` in wallet ``kdewallet``.

    :param str username: AniDB username.
    :rtype: str | None
    """
    if shutil.which("kwallet-query") is None:
        return None
    entry = kwallet_entry_name(username)
    completed = _run_capture(
        [
            "kwallet-query",
            KWALLET_NAME,
            "--folder",
            KWALLET_FOLDER,
            "--read-password",
            entry,
        ]
    )
    if completed is None or completed.returncode != 0:
        return None
    secret = (completed.stdout or "").rstrip("\n")
    return secret or None


def _is_owner_only(path: Path) -> bool:
    """Return whether other users have no access to ``path``.

    POSIX: no group/other permission bits. Windows: the ACL grants access only to the
    current user, SYSTEM and Administrators.

    :param Path path: Existing file.
    :rtype: bool
    :raises OSError: If the permissions cannot be read.
    """
    if sys.platform == "win32":
        from snitt_anidb.windows_acl import is_private_file

        return is_private_file(path)
    return not path.stat().st_mode & _INSECURE_MODE_MASK


def read_pass_file(path: Path | None = None) -> str | None:
    """Read ``~/.config/snitt/anidb.pass`` when only its owner has access (``0600``-class).

    Rejects the file if other users have access. Does not create the file.
    A UTF-8 byte order mark, which some Windows editors write, is not part of the password.

    :param Path | None path: Optional override (or ``ANIDB_PASS_FILE``).
    :rtype: str | None
    """
    target = pass_file_path(path)
    try:
        if not target.is_file():
            return None
        if not _is_owner_only(target):
            return None
        secret = target.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    return secret or None


def resolve_stored_password(
    username: str,
    *,
    pass_file: Path | None = None,
) -> tuple[str | None, str | None]:
    """Resolve password from Secret Service / KWallet / pass file (no legacy env).

    Order: ``secret-tool`` → ``kwallet-query`` → ``anidb.pass``. Never logs secrets.
    When the wallet is locked, both wallet lookups are skipped: they would open an
    unlock prompt that nobody may be there to answer, and block until timeout.

    :param str username: AniDB username (wallet attribute / entry).
    :param Path | None pass_file: Optional pass-file override.
    :returns: ``(password, source)`` where source is ``secret-tool``, ``kwallet``,
        ``pass-file``, or both None when missing.
    :rtype: tuple[str | None, str | None]
    """
    if wallet_state() != WALLET_LOCKED:
        secret = lookup_secret_tool(username)
        if secret:
            return secret, "secret-tool"
        secret = lookup_kwallet(username)
        if secret:
            return secret, "kwallet"
    secret = read_pass_file(pass_file)
    if secret:
        return secret, "pass-file"
    return None, None
