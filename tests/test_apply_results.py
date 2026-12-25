# -*- coding: utf-8 -*-
"""Tests for failed repair steps in ``ok`` and for the link title fix (no live POST)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from snitt_client import repair_plan
from snitt_client.client import SnittClient
from snitt_client.models import SaveResult

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "nyarido-szamitas"
LINK_ID = 102245
LINK_URL = "https://en.wikipedia.org/wiki/The_Faraway_Paladin"
SCRAPED = "The Faraway Paladin - Wikipedia"


def _saved(ok: bool) -> dict[str, Any]:
    return SaveResult(
        ok=ok, status_code=200, response_content_type=None, response_body="", verified=ok, verify_details={}
    ).to_dict()


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        ({"links": [_saved(True), {"url": "x", "skipped": "already present"}], "book_edit": {"ok": True}}, []),
        ({"links": [_saved(True), _saved(False)], "book_edit": {"ok": True}}, ["links"]),
        ({"links": [], "genres": [_saved(False)], "tags": [_saved(False)], "book_edit": {"ok": True}}, ["genres", "tags"]),
        ({"links": [], "poster": _saved(False), "description": _saved(True), "book_edit": {"ok": False}}, ["poster", "book_edit"]),
        ({"links": [], "episodes": {"ok": False, "error": "refused"}, "book_edit": {"ok": True}}, []),
    ],
)
def test_failed_steps_names_every_step_that_was_not_saved(details: dict[str, Any], expected: list[str]) -> None:
    assert repair_plan._failed_steps(details) == expected


def _link_client(*, list_follows_fix: bool) -> SnittClient:
    sheet = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    before = (FIXTURES / "linkek_nyarido_fragment.html").read_text(encoding="utf-8")
    confirm = (FIXTURES / "linkek_confirm_mentes_fragment.html").read_text(encoding="utf-8")
    own = (FIXTURES / "linkek_edit_own_fragment.html").read_text(encoding="utf-8")
    state = {"created": False, "fixed": False}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if path.endswith("/linkek/add"):
                return httpx.Response(200, text=confirm)
            state["fixed" if path == f"/linkek/{LINK_ID}" else "created"] = True
            return httpx.Response(200, text="ok")
        if path == f"/filmek/{SLUG}":
            return httpx.Response(200, text=sheet)
        if path == f"/linkek/{LINK_ID}/szerkesztes":
            return httpx.Response(200, text=own.replace(SCRAPED, "Wikipedia") if state["fixed"] else own)
        if path == f"/filmek/{SLUG}/linkek":
            title = "Wikipedia" if state["fixed"] and list_follows_fix else SCRAPED
            row = (
                f'<div class="item link" id="link_{LINK_ID}"><a class="user_selector" href="/tagok/balage">balage</a>'
                f'<h3><a class="external" href="{LINK_URL}">{title}</a></h3></div>'
            )
            return httpx.Response(200, text=f"<html><body>{row}</body></html>" if state["created"] else before)
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("list_follows_fix", [True, False])
def test_link_title_fix_waits_and_trusts_the_edit_form(monkeypatch: pytest.MonkeyPatch, list_follows_fix: bool) -> None:
    waits: list[float] = []
    monkeypatch.setattr("snitt_client.client.time.sleep", waits.append)
    with _link_client(list_follows_fix=list_follows_fix) as client:
        plan = client.plan_add_link(SLUG, LINK_URL, title="Wikipedia")
        result = client.save_link(plan, allow_save=True)
    assert len(waits) == 1 and waits[0] > 1
    assert result.verify_details["title_fix_ok"] is True
    assert result.verify_details["list_title_stale"] is (not list_follows_fix)
    assert result.ok is True
