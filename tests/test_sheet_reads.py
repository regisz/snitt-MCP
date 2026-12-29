"""Paged sheet lists, poster list, and basic sheet data against the 2026-12-29 page markup."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.parse import parse_epizodok_list_html, parse_sheet_html

SHEET = (Path(__file__).parent / "fixtures" / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
SLUG = "nyarido-szamitas"
SERIES = """
<h1 class="book"><span class="item">Saihate no Paladin <a class="action" href="/folytatasok/x">(Saihate no Paladin 2.)</a> </span>
<span class="year tooltip" title="Eredeti bemutató: 2023. október  7. · Magyarországi tévébemutató: 2024."> (2023–2023)</span></h1>
<div><em>The Faraway Paladin Season 2<span class="dot"> · </span>最果てのパラディン</em><br/>23' <span class="dot"> · </span>
<a href="/cimkek/japan">japán</a> <a class="age tooltip" href="/filmek/osszes-sorozat" title="Korhatár">13</a> <br/>
<a href="/filmek/x/epizodok">1 évad <span class="dot"> · </span> 12 rész</a></div>
<div class="coverbox"><p><strong>Gyártó</strong><br/><a href="/gyartok/olm">OLM</a><span id="more_publishers">
<a href="/gyartok/sunrise-beyond">Sunrise Beyond</a></span></p></div>
<p><a class="external button" href="https://www.imdb.com/title/tt14476244/">IMDb</a></p>
"""


def _link(number: int) -> str:
    return f'<div class="item link" id="link_{number}"><a class="external" href="https://example.com/{number}">L{number}</a></div>'


def _poster(number: int) -> str:
    return (
        f'<div class="item cover" id="cover_{number}"><a class="user_selector" href="/tagok/x">X</a>'
        f'<time class="date" datetime="2023-08-26T07:35:38+02:00"></time><div class="atom">'
        f'<a href="/system/covers/big/covers_{number}.jpg?1"><img src="https://assets.snitt.hu/system/covers/normal/covers_{number}.jpg?1"/>'
        "</a></div></div>"
    )


def _paged_client(name: str, pages: list[str], requested: list[str]) -> SnittClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path == f"/filmek/{SLUG}/{name}":
            page = int(request.url.params.get("page", "1"))
            requested.append(str(request.url.params))
            following = page + 1 if page < len(pages) else None
            pager = f'<a class="next_page" href="/filmek/{SLUG}/{name}?page={following}">Következő »</a>' if following else ""
            return httpx.Response(200, text=pages[page - 1] + pager)
        if request.url.path == f"/filmek/{SLUG}":
            cover = '<div class="coverbox"><img src="https://assets.snitt.hu/system/covers/normal/covers_3.jpg?1"/></div>'
            return httpx.Response(200, text=cover + SHEET)
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def test_links_are_read_from_every_page_once() -> None:
    requested: list[str] = []
    with _paged_client("linkek", [_link(1) + _link(2), _link(2) + _link(3), _link(4)], requested) as client:
        assert [entry.link_id for entry in client.list_links(SLUG)] == [1, 2, 3, 4]
        assert requested == ["", "page=2", "page=3"]
        assert client.plan_add_link(SLUG, "https://example.com/4").already_present is True


def test_pager_that_loops_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f'{_link(1)}<a class="next_page" href="/filmek/{SLUG}/linkek">Következő »</a>')

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(SnittClientError, match="could not be read to the end"):
            client.list_links(SLUG)


def test_posters_from_every_page_and_the_shown_one() -> None:
    with _paged_client("plakatok", [_poster(1) + _poster(2), _poster(3)], []) as client:
        posters = client.list_posters(SLUG)
    assert [(entry.poster_id, entry.on_sheet) for entry in posters] == [(1, False), (2, False), (3, True)]
    assert posters[0].image_url == "https://snitt.hu/system/covers/big/covers_1.jpg?1"
    assert (posters[0].username, posters[0].created_at) == ("X", "2023-08-26T07:35:38+02:00")


def test_basic_data_of_a_series() -> None:
    assert parse_sheet_html(SERIES, slug="x").to_dict()["basic_data"] == {
        "title": "Saihate no Paladin",
        "other_titles": ["The Faraway Paladin Season 2", "最果てのパラディン"],
        "year": 2023,
        "end_year": 2023,
        "ongoing": False,
        "premieres": [
            {"label": "Eredeti bemutató", "date": "2023-10-07"}, {"label": "Magyarországi tévébemutató", "date": "2024."},
        ],
        "length_minutes": 23,
        "age_rating": "13",
        "seasons_and_episodes": "1 évad · 12 rész",
        "producers": ["OLM", "Sunrise Beyond"],
        "imdb_id": "tt14476244",
    }


def test_basic_data_leaves_missing_values_empty() -> None:
    html = '<h1 class="book"><span class="item">Subversion </span><span class="year tooltip"> (2027–)</span></h1><div></div>'
    data = parse_sheet_html(html, slug="x").basic_data
    assert (data["title"], data["year"], data["end_year"], data["ongoing"]) == ("Subversion", 2027, None, True)
    assert data["other_titles"] == data["producers"] == data["premieres"] == []
    assert data["imdb_id"] is data["length_minutes"] is data["age_rating"] is None
    assert parse_sheet_html("<p>x</p>", slug="x").basic_data == {}


def _episode(episode_id: int, number: str, titles: str) -> str:
    return (
        f'<tr><td>{number} <a class="tooltip" href="/epizodok/{episode_id}/user"></a></td><td class="wider">'
        f'<a class="right" href="/epizodok/{episode_id}/szerkesztes" title="Menü"><i class="fas fa-cog"></i></a>{titles}'
        '<div class="date">2010. szeptember  9.</div></td><td></td><td></td></tr>'
    )


def test_episode_titles_seasons_and_numbers() -> None:
    """Title layouts and numbers seen on live episode lists, 2026-12-29."""
    head = '<tr><th>Rész</th><th class="wider">Cím</th><th>Írta</th><th>Rendezte</th></tr>'
    html = (
        f"<h1>Epizódok</h1><h2>1. évad</h2><table>{head}"
        + _episode(1, "1. rész", "Hazatérés<br/><em>Pilot</em>")
        + _episode(2, "2. rész", "Csak magyar cím")
        + _episode(3, "7.5. rész", "<em>The Path Taken</em><br/><em>総集編</em>")
        + _episode(4, "spec", "")
        + f"</table><h2>2. évad</h2><table>{head}"
        + _episode(5, "1. rész", "Olvadás<br/><em>解氷 (Kaihyou)</em>")
        + "</table>"
    )
    rows = [
        (row.episode_id, row.season_number, row.episode_number, row.number_text, row.title, row.english_title, row.original_title)
        for row in parse_epizodok_list_html(html)
    ]
    assert rows == [
        (1, 1, 1, "1. rész", "Hazatérés", "Pilot", None),
        (2, 1, 2, "2. rész", "Csak magyar cím", None, None),
        (3, 1, None, "7.5. rész", None, "The Path Taken", "総集編"),
        (4, 1, None, "spec", None, None, None),
        (5, 2, 1, "1. rész", "Olvadás", None, "解氷 (Kaihyou)"),
    ]
