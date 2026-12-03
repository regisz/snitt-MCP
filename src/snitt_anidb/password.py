"""Resolve AniDB website password from Secret Service / file (never log or echo)."""

from __future__ import annotations

import os
import shutil
import subprocess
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
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None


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


def read_pass_file(path: Path | None = None) -> str | None:
    """Read ``~/.config/snitt/anidb.pass`` when mode is owner-only (``0600``-class).

    Rejects the file if group/other permission bits are set. Does not create the file.

    :param Path | None path: Optional override (or ``ANIDB_PASS_FILE``).
    :rtype: str | None
    """
    target = pass_file_path(path)
    try:
        if not target.is_file():
            return None
        mode = target.stat().st_mode & 0o777
        if mode & _INSECURE_MODE_MASK:
            return None
        secret = target.read_text(encoding="utf-8").strip()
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

    :param str username: AniDB username (wallet attribute / entry).
    :param Path | None pass_file: Optional pass-file override.
    :returns: ``(password, source)`` where source is ``secret-tool``, ``kwallet``,
        ``pass-file``, or both None when missing.
    :rtype: tuple[str | None, str | None]
    """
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
