"""Keys and the stop switch of the agent server, kept in one private file. Keys are stored only as SHA-256 hashes."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import IO, Any

from mcp.server.auth.provider import AccessToken, TokenVerifier

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

SCOPE = "snitt"
_LOCK_RETRY_SECONDS = 0.02


@contextmanager
def _exclusive(handle: IO[str]) -> Iterator[None]:
    """Hold an exclusive lock on an open file, waiting until the other holder releases it.

    :param IO[str] handle: Lock file, opened for writing.
    :rtype: Iterator[None]
    """
    if sys.platform != "win32":
        fcntl.flock(handle, fcntl.LOCK_EX)  # closing the file releases it
        yield
        return
    while True:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            break
        except PermissionError:  # held by someone else; LK_LOCK would give up after 10 seconds
            time.sleep(_LOCK_RETRY_SECONDS)
    try:
        yield
    finally:
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def key_hash(key: str) -> str:
    """Return the stored form of a key.

    :param str key: Key text.
    :rtype: str
    """
    return hashlib.sha256(key.encode()).hexdigest()


class AgentStore:
    """JSON file shared by the server and the command line through a file lock."""

    def __init__(self, state_dir: Path) -> None:
        """Create the store.

        :param Path state_dir: Private folder for the state file.
        """
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._path = state_dir / "agent.json"
        self._lock_path = state_dir / "agent.lock"

    def _load(self) -> dict[str, Any]:
        data = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
        return {"keys": {}, "saves_paused": False, **data}

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with os.fdopen(os.open(self._lock_path, os.O_RDWR | os.O_CREAT, 0o600), "r+") as lock, _exclusive(lock):
            yield

    def read(self) -> dict[str, Any]:
        """Return the current state.

        :rtype: dict[str, Any]
        """
        with self._locked():
            return self._load()

    @contextmanager
    def edit(self) -> Iterator[dict[str, Any]]:
        """Yield the state for changes and save it atomically. An exception inside the block saves nothing.

        :rtype: Iterator[dict[str, Any]]
        """
        with self._locked():
            data = self._load()
            yield data
            temporary = self._path.with_suffix(".tmp")
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as handle:
                json.dump(data, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self._path)

    def add_key(self, name: str) -> str:
        """Create a key.

        :param str name: Unique label.
        :returns: The key; it cannot be shown again.
        :rtype: str
        :raises ValueError: If the name is taken.
        """
        key = secrets.token_urlsafe(32)
        with self.edit() as data:
            if any(row["name"] == name for row in data["keys"].values()):
                raise ValueError(f"There is already a key named {name!r}. Revoke it first.")
            data["keys"][key_hash(key)] = {"name": name, "created": date.today().isoformat()}
        return key

    def revoke_key(self, name: str) -> bool:
        """Delete a key; the running server refuses it from the next request.

        :param str name: Label of the key.
        :rtype: bool
        """
        with self.edit() as data:
            kept = {key: row for key, row in data["keys"].items() if row["name"] != name}
            found = len(kept) < len(data["keys"])
            data["keys"] = kept
        return found

    def saves_paused(self) -> bool:
        """Return whether the owner stopped all saves.

        :rtype: bool
        """
        return bool(self.read()["saves_paused"])

    def set_saves_paused(self, paused: bool) -> None:
        """Stop or resume all saves.

        :param bool paused: New state.
        """
        with self.edit() as data:
            data["saves_paused"] = paused


class KeyVerifier(TokenVerifier):
    """Accepts the stored keys as bearer tokens."""

    def __init__(self, store: AgentStore, resource_url: str) -> None:
        """Create the verifier.

        :param AgentStore store: State file.
        :param str resource_url: URL of the MCP endpoint.
        """
        self._store = store
        self._resource_url = resource_url

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return the access of a valid key."""
        row = self._store.read()["keys"].get(key_hash(token))
        return AccessToken(token=token, client_id=row["name"], scopes=[SCOPE], resource=self._resource_url) if row else None
