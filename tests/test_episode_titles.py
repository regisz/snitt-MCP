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
    is_asian_sheet,
    mal_episode_to_snitt_fields,
    original_title_from_mal,
    parse_snitt_air_date_text,
    validate_original_title,
)
from snitt_client.parse import parse_episode_edit_form, parse_epizodok_list_html

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(("native", "romaji", "expected"), [
    ("鑑定士は不遇職", "Kanteishi wa Fuguushoku", "鑑定士は不遇職 (Kanteishi wa Fuguushoku)"),
    ("放开那个女巫", "Fangkai Nage Nuwu", "放开那个女巫 (Fangkai Nage Nuwu)"),
    ("Beater", "Beater", "Beater"),
    ("Beater", None, "Beater"),
    ("少年", None, None),
    ("少年", "しょうねん", None),
    (None, "Shounen", None),
    ("", "", None),
])
def test_format_original_title(native: str | None, romaji: str | None, expected: str | None) -> None:
    assert format_original_title(native, romaji) == expected
    if expected:
        assert validate_original_title(expected, asian=True) is None


@pytest.mark.parametrize("value", [
    "夏祭り(前編) (Natsumatsuri (Zenpen))",
    "TVの少女 (TV no Shoujo)",
    "コーヒー (Koohii)",
    "안녕 (Annyeong)",
    "สวัสดี (Sawatdi)",
    "Steins;Gate (Part 1)",
    "",
])
def test_right_original_titles_of_asian_works(value: str) -> None:
    assert validate_original_title(value, asian=True) is None


@pytest.mark.parametrize(("value", "message"), [
    ("Shoujo (少女)", "'少女 (Shoujo)'"),
    ("Natsumatsuri (Zenpen) (夏祭り(前編))", "'夏祭り(前編) (Natsumatsuri (Zenpen))'"),
    ("少女(Shoujo)", "'少女 (Shoujo)'"),
    ("少女", "transcription in parentheses is missing"),
    ("夏祭り(前編)", "transcription in parentheses is missing"),
    ("第1話 (1)", "transcription in parentheses is missing"),
    ("少女 Shoujo", "transcription in parentheses is missing"),
])
def test_wrong_original_titles_of_asian_works(value: str, message: str) -> None:
    assert message in (validate_original_title(value, asian=True) or "")


def test_original_title_of_other_works_may_lack_the_transcription() -> None:
    assert "'Матрица (Matritsa)'" in (validate_original_title("Matritsa (Матрица)", asian=False) or "")
    assert "'Матрица (Matritsa)'" in (validate_original_title("Матрица(Matritsa)", asian=False) or "")
    for value in ("Матрица (Matritsa)", "Матрица", "Матрица (часть 1)", "La Casa (Parte 1)", "Ωmega (Part 1)"):
        assert validate_original_title(value, asian=False) is None


def test_only_the_nationality_makes_a_sheet_asian() -> None:
    assert is_asian_sheet(["japán", "sorozat"]) is True
    assert is_asian_sheet(["animációs", "anime"]) is True
    assert is_asian_sheet(["amerikai", "Japán"]) is False
    assert is_asian_sheet([]) is False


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
    # Without a transcription the title would not have the right form; the English title is not one.
    assert mapped["original_title"] == ""
    with_romaji = mal_episode_to_snitt_fields({"title": "Castaway", "title_japanese": "漂流者", "title_romanji": "Hyouryuusha"})
    assert with_romaji["original_title"] == "漂流者 (Hyouryuusha)"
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
            original_title="例 (Rei)",
            asian=True,
            original_air_date="2026-10-09",
        )
        assert plan.path == "/epizodok/1002356/setup"
        assert plan.fields["episode[english_title]"] == "Example EN"
        assert plan.fields["episode[original_title]"] == "例 (Rei)"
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


def _titled_episode_client(labels: str, menu: str = '<a href="/filmek/x/linkek">Linkek</a>') -> SnittClient:
    empty = (FIXTURES / "epizod_szerkesztes_empty.fragment.html").read_text(encoding="utf-8")
    links = "".join(f'<a href="/cimkek/{number}">{label}</a>' for number, label in enumerate(labels.split(",")))
    pages = {
        "/epizodok/1002356/szerkesztes": empty,
        "/epizodok/1002356": f'<a href="/filmek/uj">Új</a>{menu}<a href="/filmek/other">Más film</a>',
        "/filmek/x": f'<div class="mainbox">{links}</div>',
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(200, text=pages[request.url.path])

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def test_episode_plan_checks_the_original_title_by_the_sheet() -> None:
    with _titled_episode_client("japán,anime") as client:
        plan = client.plan_update_episode(1002356, original_title="少女 (Shoujo)")
        assert plan.fields["episode[original_title]"] == "少女 (Shoujo)"
        assert any("Asian" in note for note in plan.notes)
        with pytest.raises(SnittClientError, match=r"少女 \(Shoujo\)"):
            client.plan_update_episode(1002356, original_title="Shoujo (少女)")
        with pytest.raises(SnittClientError, match="transcription in parentheses is missing"):
            client.plan_update_episode(1002356, original_title="少女")
        assert client.plan_update_episode(1002356, original_title="少女", asian=False).fields["episode[original_title]"] == "少女"
    with _titled_episode_client("orosz,dráma") as client:
        plan = client.plan_update_episode(1002356, original_title="Матрица")
        assert any("Hungarian title" in note for note in plan.notes)
        plan = client.plan_update_episode(1002356, original_title="Матрица (Matritsa)")
        assert plan.fields["episode[original_title]"] == "Матрица (Matritsa)"
        with pytest.raises(SnittClientError, match=r"Матрица \(Matritsa\)"):
            client.plan_update_episode(1002356, original_title="Matritsa (Матрица)")
    with _titled_episode_client("japán", menu="") as client, pytest.raises(SnittClientError, match="asian=true"):
        client.plan_update_episode(1002356, original_title="少女 (Shoujo)")


@pytest.mark.parametrize(("text", "expected"), [
    ("Itazura Ookami to Waraenai Joudan\xa0(いたずら狼と笑えない冗談)", "いたずら狼と笑えない冗談 (Itazura Ookami to Waraenai Joudan)"),
    ("Shukumei (Zenpen) (宿命(前編))", "宿命(前編) (Shukumei (Zenpen))"),
    ("いたずら狼 (Itazura Ookami)", "いたずら狼 (Itazura Ookami)"),
    ("Love Letter (LOVE LETTER)", "LOVE LETTER"),
    ("Kaze no Uta (Part 1)", None),
    ("Kaze no Uta", None),
    ("風の歌", None),
    ("風 (歌)", None),
    ("", None),
    (None, None),
])
def test_mal_episode_subtitle_becomes_the_snitt_form(text: str | None, expected: str | None) -> None:
    assert original_title_from_mal(text) == expected
    if expected:
        assert validate_original_title(expected, asian=True) is None
