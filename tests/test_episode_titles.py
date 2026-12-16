# -*- coding: utf-8 -*-
"""Fixture tests for episode list/edit parse, title helpers, and gated plans."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.episode_titles import (
    format_original_title,
    mal_episode_to_snitt_fields,
    parse_snitt_air_date_text,
    snitt_episode_title_fields,
)
from snitt_client.parse import parse_episode_edit_form, parse_epizodok_list_html

FIXTURES = Path(__file__).parent / "fixtures"


def test_format_original_title_rule() -> None:
    assert format_original_title(latin_title="Hello", script_title="こんにちは") == "Hello (こんにちは)"
    assert format_original_title(latin_title="Hello", script_title="") == "Hello"
    assert format_original_title(latin_title="Same", script_title="Same") == "Same"
    fields = snitt_episode_title_fields(
        english_title="The Boy",
        original_script_title="少年",
        original_latin_title="Shounen",
        hungarian_title=None,
    )
    assert fields["title"] == ""
    assert fields["english_title"] == "The Boy"
    assert fields["original_title"] == "Shounen (少年)"


def test_mal_episode_mapping() -> None:
    mapped = mal_episode_to_snitt_fields(
        {
            "mal_id": 1,
            "title": "Mash Burnedead and the Body of the Gods",
            "title_japanese": "マッシュ・バーンデッドと鍛えぬかれた筋肉",
            "aired": "2023-04-08T00:00:00+00:00",
        }
    )
    assert mapped["english_title"].startswith("Mash")
    assert mapped["original_title"].endswith("筋肉)")
    assert mapped["original_air_date"] == "2023-04-08"
    assert mapped["original_air_date_fields"]["episode[original_air_date(1i)]"] == "2023"
    assert mapped["original_air_date_fields"]["episode[original_air_date(2i)]"] == "4"
    assert mapped["original_air_date_fields"]["episode[original_air_date(3i)]"] == "8"


def test_parse_list_and_air_date() -> None:
    html = (FIXTURES / "epizodok_list_hyouken_fragment.html").read_text(encoding="utf-8")
    rows = parse_epizodok_list_html(html)
    assert len(rows) == 2
    assert rows[0].episode_id == 773721
    assert rows[0].episode_number == 1
    assert rows[0].english_title and "Strongest" in rows[0].english_title
    assert rows[0].original_title and "世界最強" in rows[0].original_title
    assert rows[0].original_air_date == "2023-01-06"
    assert parse_snitt_air_date_text("2023. január  6.") == date(2023, 1, 6)


def test_parse_empty_and_partial_edit_forms() -> None:
    empty = parse_episode_edit_form(
        (FIXTURES / "epizod_szerkesztes_empty.fragment.html").read_text(encoding="utf-8")
    )
    assert empty is not None
    assert empty.episode_id == 1002356
    assert empty.action == "/epizodok/1002356/setup"
    assert "episode[english_title]" in empty.editable_keys
    assert "episode[original_air_date(1i)]" in empty.editable_keys
    partial = parse_episode_edit_form(
        (FIXTURES / "epizod_szerkesztes_filled_partial.fragment.html").read_text(encoding="utf-8")
    )
    assert partial is not None
    assert "episode[english_title]" not in partial.editable_keys
    assert "english_title" in partial.hibajavitas_keys
    assert "original_air_date" in partial.hibajavitas_keys


def test_plan_update_episode_empty_form() -> None:
    empty = (FIXTURES / "epizod_szerkesztes_empty.fragment.html").read_text(encoding="utf-8")
    list_html = (FIXTURES / "epizodok_list_hyouken_fragment.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            raise AssertionError(f"unexpected POST {request.url.path}")
        if request.url.path == "/epizodok/1002356/szerkesztes":
            return httpx.Response(200, text=empty)
        if request.url.path.endswith("/epizodok"):
            return httpx.Response(200, text=list_html)
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_update_episode(
            1002356,
            english_title="Example EN",
            original_title="Example EN (例)",
            original_air_date="2026-10-09",
        )
        assert plan.path == "/epizodok/1002356/setup"
        assert plan.fields["episode[english_title]"] == "Example EN"
        assert plan.fields["episode[original_title]"] == "Example EN (例)"
        assert plan.fields["episode[original_air_date(1i)]"] == "2026"
        assert plan.fields["episode[original_air_date(2i)]"] == "10"
        assert plan.fields["episode[original_air_date(3i)]"] == "9"
        assert plan.fields["commit"] == "Mentés"
        assert plan.skipped_keys == ()
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_update_episode(plan, allow_save=False)


def test_plan_skips_locked_fields_on_partial_form() -> None:
    partial = (FIXTURES / "epizod_szerkesztes_filled_partial.fragment.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/epizodok/773721/szerkesztes":
            return httpx.Response(200, text=partial)
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_update_episode(
            773721,
            english_title="Should skip",
            original_title="Should skip",
            original_air_date="2023-01-06",
            title="Magyar példa",
        )
        assert plan.fields.get("episode[title]") == "Magyar példa"
        assert "english_title" in plan.skipped_keys
        assert "original_title" in plan.skipped_keys
        assert "original_air_date" in plan.skipped_keys
        assert "episode[english_title]" not in plan.fields
