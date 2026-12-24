# -*- coding: utf-8 -*-
"""Shared pytest fixtures."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_real_wallet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests off the developer's real desktop wallet (D-Bus).

    Tests that need a wallet state patch ``secret_service_locked`` themselves.
    """
    monkeypatch.setattr("snitt_anidb.password.secret_service_locked", lambda: None)


@pytest.fixture(autouse=True)
def _no_live_imdb_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep unit tests from opening a live background browser for IMDb Company Credits.

    Tests that cover the browser read replace ``read_companycredits_with_browser`` themselves.
    """

    def blocked(url: str) -> tuple[str | None, str | None]:
        raise AssertionError(f"live IMDb browser read is disabled in tests: {url}")

    monkeypatch.setattr("snitt_client.create_sources.read_companycredits_with_browser", blocked)
