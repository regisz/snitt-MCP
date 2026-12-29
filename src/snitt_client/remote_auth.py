"""OAuth provider for the remote Snitt MCP server: one owner, one password, a file-backed store.

The protocol handling (PKCE, redirect URI and client checks) is the MCP library's. This module decides who may register, asks the owner for
the password, and stores clients and tokens. Tokens are stored only as SHA-256 hashes.
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    TokenVerifier,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

_logger = logging.getLogger("snitt_remote")

SCOPE = "snitt.read"
ACCESS_TOKEN_SECONDS = 3600
REFRESH_TOKEN_SECONDS = 60 * 24 * 3600
ROTATED_REFRESH_SECONDS = 60
LOCAL_KEY_SECONDS = 10 * 365 * 24 * 3600
CODE_SECONDS = 120
PENDING_SECONDS = 600
MAX_PENDING = 100
UNAPPROVED_CLIENT_SECONDS = 24 * 3600
MAX_UNAPPROVED_CLIENTS = 50
MIN_PASSWORD_LENGTH = 14
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 900

# Claude: claude.com/docs/connectors/building/authentication. Cursor: user report, 2026-11. Any other URI is refused until the owner allows it.
KNOWN_REDIRECT_URIS = frozenset({
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
    "https://www.cursor.com/agents/mcp/oauth/callback",
})
GEMINI_REDIRECT_HOST = "oauth-redirect.googleusercontent.com"
GEMINI_REDIRECT_PATH = "/r/user_bound_custom-mcp-"


def token_hash(token: str) -> str:
    """Return the stored form of a token.

    :param str token: Token text.
    :rtype: str
    """
    return hashlib.sha256(token.encode()).hexdigest()


def _password_hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024).hex()


class AuthStore:
    """JSON file with the password hash, clients, token hashes, and extra redirect URIs. The CLI and the server share it by a file lock."""

    def __init__(self, state_dir: Path) -> None:
        """Create the store.

        :param Path state_dir: Private folder for the state file.
        """
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._path = state_dir / "auth.json"
        self._lock_path = state_dir / "auth.lock"

    def _load(self) -> dict[str, Any]:
        data = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
        return {"password": None, "clients": {}, "tokens": {}, "redirect_uris": [], "saves_paused": False, **data}

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with os.fdopen(os.open(self._lock_path, os.O_RDWR | os.O_CREAT, 0o600), "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def read(self) -> dict[str, Any]:
        """Return the current state.

        :rtype: dict[str, Any]
        """
        with self._locked():
            return self._load()

    @contextmanager
    def edit(self) -> Iterator[dict[str, Any]]:
        """Yield the state for changes, drop expired rows, and save it atomically. An exception inside the block saves nothing.

        :rtype: Iterator[dict[str, Any]]
        """
        with self._locked():
            data = self._load()
            yield data
            now = time.time()
            clients = {
                key: row for key, row in data["clients"].items()
                if row["approved"] or row["created_at"] > now - UNAPPROVED_CLIENT_SECONDS
            }
            data["clients"] = clients
            data["tokens"] = {
                key: row for key, row in data["tokens"].items() if row["expires_at"] > now and row["client_id"] in clients
            }
            temporary = self._path.with_suffix(".tmp")
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as handle:
                json.dump(data, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self._path)

    def set_password(self, password: str) -> None:
        """Store the owner's password as a salted scrypt hash.

        :param str password: New password.
        :raises ValueError: If the password is too short.
        """
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"The password must have at least {MIN_PASSWORD_LENGTH} characters.")
        salt = secrets.token_bytes(16)
        with self.edit() as data:
            data["password"] = {"salt": salt.hex(), "hash": _password_hash(password, salt)}

    def password_matches(self, password: str) -> bool:
        """Compare a password with the stored hash.

        :param str password: Password from the approval page.
        :rtype: bool
        """
        stored = self.read()["password"]
        if not stored:
            return False
        return hmac.compare_digest(_password_hash(password, bytes.fromhex(stored["salt"])), stored["hash"])

    def redirect_allowed(self, uri: str) -> bool:
        """Return whether a client may send the owner's browser to this address after approval.

        :param str uri: Redirect URI.
        :rtype: bool
        """
        if uri in KNOWN_REDIRECT_URIS or uri in self.read()["redirect_uris"]:
            return True
        parts = urlsplit(uri)
        return (
            parts.scheme == "https" and parts.netloc == GEMINI_REDIRECT_HOST and parts.path.startswith(GEMINI_REDIRECT_PATH)
            and "/" not in parts.path.removeprefix(GEMINI_REDIRECT_PATH) and not parts.query and not parts.fragment
        )

    def add_client(self, client: OAuthClientInformationFull) -> None:
        """Store a registered client. It gets no access until the owner approves it.

        :param OAuthClientInformationFull client: Client data.
        """
        with self.edit() as data:
            waiting = sorted((row["created_at"], key) for key, row in data["clients"].items() if not row["approved"])
            for _created, key in waiting[: max(0, len(waiting) - MAX_UNAPPROVED_CLIENTS + 1)]:
                del data["clients"][key]
            data["clients"][client.client_id] = {
                "info": client.model_dump(mode="json", exclude_none=True), "approved": False, "created_at": time.time(),
            }

    def add_local_key(self, name: str) -> str:
        """Create a key for an agent on this machine. Only the local server accepts it.

        :param str name: Label for the client list.
        :returns: The key, which is not stored in readable form.
        :rtype: str
        """
        key = secrets.token_urlsafe(32)
        client_id = secrets.token_hex(16)
        now = time.time()
        with self.edit() as data:
            data["clients"][client_id] = {"info": {"client_id": client_id, "client_name": name}, "approved": True, "created_at": now}
            data["tokens"][token_hash(key)] = {
                "kind": "local", "client_id": client_id, "grant": client_id, "expires_at": int(now + LOCAL_KEY_SECONDS),
            }
        return key

    def token_row(self, token: str, kind: str) -> dict[str, Any] | None:
        """Return a valid token's row when its client still has access.

        :param str token: Token text.
        :param str kind: ``access``, ``refresh``, or ``local``.
        :rtype: dict[str, Any] | None
        """
        data = self.read()
        row = data["tokens"].get(token_hash(token))
        if row is None or row["kind"] != kind or row["expires_at"] <= time.time():
            return None
        client = data["clients"].get(row["client_id"])
        return row if client and client["approved"] else None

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

    def revoke_client(self, client_id: str) -> bool:
        """Delete a client together with its tokens.

        :param str client_id: Client id.
        :rtype: bool
        """
        with self.edit() as data:
            return data["clients"].pop(client_id, None) is not None


@dataclass
class PendingApproval:
    """An authorization request that waits for the owner's password."""

    client: OAuthClientInformationFull
    params: AuthorizationParams
    expires_at: float = field(default_factory=lambda: time.time() + PENDING_SECONDS)


class OwnerAuthProvider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    """OAuth provider where only the owner's password can approve a client."""

    def __init__(self, store: AuthStore, *, public_url: str, resource_url: str) -> None:
        """Create the provider.

        :param AuthStore store: State file.
        :param str public_url: Public origin of the server.
        :param str resource_url: Public URL of the MCP endpoint; every token is bound to it.
        """
        self.store = store
        self._public_url = public_url
        self._resource_url = resource_url
        self._pending: dict[str, PendingApproval] = {}
        self._codes: dict[str, AuthorizationCode] = {}
        self._failures: list[float] = []

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """Return a stored client."""
        row = self.store.read()["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(row["info"]) if row and row["info"].get("redirect_uris") else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Store a client only when every redirect URI is allowed."""
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        refused = [uri for uri in uris if not self.store.redirect_allowed(uri)]
        if refused or not uris:
            _logger.warning("Registration refused, redirect URI not allowed: %.300r", refused)
            raise RegistrationError("invalid_redirect_uri", "This redirect URI is not on the owner's allowlist.")
        self.store.add_client(client_info)
        _logger.info("Client registered, waiting for approval: %.80r", client_info.client_name)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """Send the browser to the password page."""
        if params.resource and params.resource.rstrip("/") != self._resource_url:
            raise AuthorizeError("invalid_request", "Unknown resource.")
        if not self.store.redirect_allowed(str(params.redirect_uri)):
            raise AuthorizeError("unauthorized_client", "This redirect URI is no longer allowed.")
        now = time.time()
        self._pending = {key: row for key, row in self._pending.items() if row.expires_at > now}
        while len(self._pending) >= MAX_PENDING:
            self._pending.pop(next(iter(self._pending)))
        request_id = secrets.token_urlsafe(32)
        self._pending[request_id] = PendingApproval(client, params)
        return f"{self._public_url}/approve?request={request_id}"

    def pending(self, request_id: str) -> PendingApproval | None:
        """Return a waiting request that has not expired.

        :param str request_id: Id from the approval page.
        :rtype: PendingApproval | None
        """
        row = self._pending.get(request_id)
        return row if row and row.expires_at > time.time() else None

    def locked_out(self) -> bool:
        """Return whether too many wrong passwords arrived lately.

        :rtype: bool
        """
        self._failures = [moment for moment in self._failures if moment > time.time() - LOCKOUT_SECONDS]
        return len(self._failures) >= MAX_FAILED_LOGINS

    def approve(self, request_id: str, password: str) -> str | None:
        """Check the password and return the redirect with an authorization code, or None when the password is wrong.

        :param str request_id: Id from the approval page.
        :param str password: Password from the approval page.
        :rtype: str | None
        """
        if self.locked_out():
            return None
        if not self.store.password_matches(password):
            self._failures.append(time.time())
            _logger.warning("Wrong password on the approval page (%s recent)", len(self._failures))
            return None
        row = self._pending.pop(request_id, None)
        if row is None:
            return None
        with self.store.edit() as data:
            stored = data["clients"].get(row.client.client_id)
            if stored is None:
                return None
            stored["approved"] = True
        self._failures.clear()
        now = time.time()
        self._codes = {key: code for key, code in self._codes.items() if code.expires_at > now}
        code = secrets.token_urlsafe(32)
        self._codes[code] = AuthorizationCode(
            code=code, scopes=[SCOPE], expires_at=now + CODE_SECONDS, client_id=row.client.client_id,
            code_challenge=row.params.code_challenge, redirect_uri=row.params.redirect_uri,
            redirect_uri_provided_explicitly=row.params.redirect_uri_provided_explicitly, resource=self._resource_url,
        )
        _logger.info("Client approved: %.80r", row.client.client_name)
        return construct_redirect_uri(str(row.params.redirect_uri), code=code, state=row.params.state)

    def deny(self, request_id: str) -> str | None:
        """Drop a waiting request and return the refusal redirect.

        :param str request_id: Id from the approval page.
        :rtype: str | None
        """
        row = self._pending.pop(request_id, None)
        if row is None:
            return None
        return construct_redirect_uri(str(row.params.redirect_uri), error="access_denied", state=row.params.state)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        """Return a code that belongs to the client."""
        code = self._codes.get(authorization_code)
        return code if code and code.client_id == client.client_id else None

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        """Exchange a code once."""
        if self._codes.pop(authorization_code.code, None) is None:
            raise TokenError("invalid_grant", "authorization code was already used")
        return self._issue(client.client_id, secrets.token_hex(16))

    def _issue(self, client_id: str, grant: str, used_refresh: str | None = None) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = time.time()
        with self.store.edit() as data:
            row = data["clients"].get(client_id)
            if row is None or not row["approved"]:
                raise TokenError("invalid_grant", "client was revoked")
            if used_refresh is not None:
                old = data["tokens"].get(used_refresh)
                if old is None:
                    raise TokenError("invalid_grant", "refresh token was revoked")
                # A short overlap keeps a client connected when two of its refreshes race.
                old["expires_at"] = min(old["expires_at"], now + ROTATED_REFRESH_SECONDS)
            for token, kind, seconds in ((access, "access", ACCESS_TOKEN_SECONDS), (refresh, "refresh", REFRESH_TOKEN_SECONDS)):
                data["tokens"][token_hash(token)] = {
                    "kind": kind, "client_id": client_id, "grant": grant, "expires_at": int(now + seconds),
                }
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=ACCESS_TOKEN_SECONDS, scope=SCOPE)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        """Return a refresh token that belongs to the client."""
        row = self.store.token_row(refresh_token, "refresh")
        if row is None or row["client_id"] != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token, client_id=row["client_id"], scopes=[SCOPE], expires_at=int(row["expires_at"]), resource=self._resource_url,
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        """Rotate the refresh token."""
        row = self.store.token_row(refresh_token.token, "refresh")
        if row is None:
            raise TokenError("invalid_grant", "refresh token was revoked")
        return self._issue(client.client_id, row["grant"], token_hash(refresh_token.token))

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Return the access token when it is valid."""
        row = self.store.token_row(token, "access")
        if row is None:
            return None
        return AccessToken(
            token=token, client_id=row["client_id"], scopes=[SCOPE], expires_at=int(row["expires_at"]), resource=self._resource_url,
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Delete every token of the same sign-in."""
        with self.store.edit() as data:
            row = data["tokens"].get(token_hash(token.token))
            if row:
                data["tokens"] = {key: item for key, item in data["tokens"].items() if item["grant"] != row["grant"]}


class LocalKeyVerifier(TokenVerifier):
    """Accepts the keys made for agents on this machine."""

    def __init__(self, store: AuthStore, resource_url: str) -> None:
        """Create the verifier.

        :param AuthStore store: State file.
        :param str resource_url: URL of the local MCP endpoint.
        """
        self._store = store
        self._resource_url = resource_url

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return the access of a valid local key."""
        row = self._store.token_row(token, "local")
        if row is None:
            return None
        return AccessToken(
            token=token, client_id=row["client_id"], scopes=[SCOPE], expires_at=int(row["expires_at"]), resource=self._resource_url,
        )
