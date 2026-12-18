"""Thin interactive AniDB CLI helpers (getpass into process memory)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from snitt_anidb.client import AniDBClient
from snitt_anidb.session import AniDBAuthError, AniDBWalletLockedError

# Exit code for scripts: password is in the desktop wallet, but it is locked.
EXIT_WALLET_LOCKED = 3
from snitt_client.argparse_compat import argument_parser


def build_parser() -> argparse.ArgumentParser:
    """Return the CLI argument parser.

    :rtype: argparse.ArgumentParser
    """
    parser = argument_parser(
        prog="snitt-anidb",
        description=(
            "AniDB helpers. Password: memory → secret-tool/KWallet → anidb.pass → "
            "getpass (interactive). Prefer omitting ANIDB_PASS from env/mcp.json."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("session-status", help="Print local session status (no UDP)")
    return parser


def _print_json(payload: dict[str, Any]) -> None:
    json.dump(payload, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


def run_session_status(client: AniDBClient) -> int:
    """Hydrate password (wallet/file/legacy, else getpass) then print status.

    :param AniDBClient client: Interactive client.
    :rtype: int
    """
    try:
        hydrated = client.hydrate_password(allow_prompt=False)
        if hydrated.get("code") == AniDBWalletLockedError.code:
            # Do not fall back to getpass: tell the caller to unlock the wallet.
            _print_json({**hydrated, "ok": False, "error_type": AniDBWalletLockedError.__name__})
            return EXIT_WALLET_LOCKED
        if not hydrated.get("ready"):
            client.hydrate_password(allow_prompt=True)
    except (EOFError, KeyboardInterrupt) as exc:
        _print_json({"ok": False, "error": f"Password prompt cancelled: {exc}"})
        return 1
    except AniDBAuthError as exc:
        _print_json({"ok": False, "error": str(exc), "error_type": type(exc).__name__, "code": exc.code})
        return 1
    _print_json(client.session_status())
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the AniDB CLI.

    :param list[str] | None argv: Optional argv override.
    :rtype: int
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    # interactive=True → AUTH paths would also getpass once if still missing
    client = AniDBClient(interactive=True, create_socket=False)
    if args.command == "session-status":
        return run_session_status(client)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
