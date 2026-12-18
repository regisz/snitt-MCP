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
