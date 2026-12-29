# -*- coding: utf-8 -*-
"""Tests for locked episode fields, repair ``only`` and ``imdb_id``, and link matching by id (no live POST)."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.source_links import urls_already_present

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "tonikaku-kawaii-joshikou-hen-2023"
EPISODE_ID = 773721
PAGES = {
    f"/filmek/{SLUG}": (FIXTURES / "sheet_joshikou_fragment.html").read_text(encoding="utf-8"),
    f"/filmek/{SLUG}/szerkesztes": (FIXTURES / "szerkesztes_joshikou_book_fragment.html").read_text(encoding="utf-8"),
    f"/filmek/{SLUG}/linkek": "<html><body><h1>Linkek</h1></body></html>",
    f"/filmek/{SLUG}/plakatok": "<html><body><h1>Plakátok</h1></body></html>",
    f"/filmek/{SLUG}/leirasok": "<html><body><h1>Leírások</h1></body></html>",
    f"/filmek/{SLUG}/epizodok": "<html><body><p>Még nincsenek epizódok feltöltve.</p></body></html>",
}
SOURCES = {
    "/anime/55651": "mal_anime_55651_fragment.html",
    "/anime/55651/Tonikaku_Kawaii__Joshikou-hen/episode": "mal_episodes_55651_fragment.html",
}


def _source_handler(request: httpx.Request) -> httpx.Response:
    name = SOURCES.get(request.url.path)
    if name is None:
        return httpx.Response(404, text="missing")
    return httpx.Response(200, text=(FIXTURES / name).read_text(encoding="utf-8"))


def _repair_client(posted: list[tuple[str, dict[str, str]]]) -> SnittClient:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            posted.append((path, dict(httpx.QueryParams(request.content.decode("utf-8")))))
            return httpx.Response(302, headers={"Location": f"https://snitt.hu/filmek/{SLUG}"})
        if path in PAGES:
            return httpx.Response(200, text=PAGES[path])
        return httpx.Response(404, text=f"missing {path}")

    return SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(handler),
        source_transport=httpx.MockTransport(_source_handler),
    )


def _episode_client(posted: list[dict[str, str]]) -> SnittClient:
    before = (FIXTURES / "epizod_szerkesztes_filled_partial.fragment.html").read_text(encoding="utf-8")
    after = before.replace('value="" name="episode[title]"', 'value="Magyar példa" name="episode[title]"')

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            posted.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(200, text="modalbox.reloadParent()")
        if request.url.path == f"/epizodok/{EPISODE_ID}/szerkesztes":
            return httpx.Response(200, text=after if posted else before)
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def test_episode_save_refuses_when_every_requested_field_is_locked() -> None:
    posted: list[dict[str, str]] = []
    with _episode_client(posted) as client:
        plan = client.plan_update_episode(EPISODE_ID, original_title="姉妹 (Shimai)")
        with pytest.raises(SnittClientError, match="original_title.*hibabejelentés"):
            client.save_update_episode(plan, allow_save=True, csrf_token="token")
    assert posted == []


def test_episode_save_is_not_ok_when_one_requested_field_is_locked() -> None:
    posted: list[dict[str, str]] = []
    with _episode_client(posted) as client:
        plan = client.plan_update_episode(EPISODE_ID, title="Magyar példa", original_title="姉妹 (Shimai)")
        result = client.save_update_episode(plan, allow_save=True, csrf_token="token")
    assert posted[0]["episode[title]"] == "Magyar példa"
    assert result.ok is False
    assert result.verified is True
    assert result.verify_details["skipped_keys"] == ["original_title"]
    assert "original_title" in result.verify_details["reason"]


def test_episode_save_stays_ok_when_no_requested_field_is_locked() -> None:
    posted: list[dict[str, str]] = []
    with _episode_client(posted) as client:
        plan = client.plan_update_episode(EPISODE_ID, title="Magyar példa")
        result = client.save_update_episode(plan, allow_save=True, csrf_token="token")
    assert len(posted) == 1
    assert result.ok is True


def test_repair_only_imdb_id_posts_that_field_and_no_link() -> None:
    posted: list[tuple[str, dict[str, str]]] = []
    with _repair_client(posted) as client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651, imdb_id="https://www.imdb.com/title/tt15296306/", only=["imdb_id"])
        assert plan["book_fields"]["book[imdb_id]"]["planned"] == "tt15296306"
        assert plan["missing_links"] == []
        assert plan["missing_genres"] == []
        assert {"links", "genres"} <= set(plan["left_out"])
        assert "https://www.imdb.com/title/tt15296306/" in [row["url"] for row in plan["left_out"]["links"]]
        result = client.apply_repair(plan, allow_save=True)
    assert [path for path, _ in posted] == [f"/filmek/{SLUG}/setup"]
    assert posted[0][1]["book[imdb_id]"] == "tt15296306"
    assert result.verify_details["book_edit"]["planned_posted"] == {"book[imdb_id]": "tt15296306"}


def test_repair_without_only_keeps_every_step() -> None:
    with _repair_client([]) as client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
    assert plan["missing_links"]
    assert plan["missing_genres"] == ["sorozat"]
    assert "left_out" not in plan
    assert "pass imdb_id" in plan["book_fields"]["book[imdb_id]"]["reason"]


@pytest.mark.parametrize("only", [[], ["link"]])
def test_repair_refuses_unknown_or_empty_only(only: list[str]) -> None:
    with _repair_client([]) as client, pytest.raises(SnittClientError, match="Repair steps"):
        client.plan_repair(slug=SLUG, mal_id=55651, only=only)


def test_repair_refuses_a_bad_imdb_id() -> None:
    with _repair_client([]) as client, pytest.raises(SnittClientError, match="IMDb"):
        client.plan_repair(slug=SLUG, mal_id=55651, imdb_id="15296306")


@pytest.mark.parametrize(
    ("planned", "existing", "expected"),
    [
        ("https://anidb.net/perl-bin/animedb.pl?show=anime&aid=15931", "https://anidb.net/anime/15931", True),
        ("https://anidb.net/perl-bin/animedb.pl?show=anime&aid=15931", "https://anidb.net/anime/15421", False),
        ("https://anidb.net/perl-bin/animedb.pl?show=creator&aid=15931", "https://anidb.net/anime/15931", False),
        (
            "http://www.crunchyroll.com/series-279974",
            "https://www.crunchyroll.com/series/GRWMGGQ86/tonikawa-over-the-moon-for-you",
            True,
        ),
        ("http://www.crunchyroll.com/series-279974", "http://www.crunchyroll.com/series-111111", False),
        ("http://www.crunchyroll.com/series-279974", "https://www.crunchyroll.com/watch/GRX0C4N81", False),
        ("https://myanimelist.net/anime/41389/Tonikaku_Kawaii", "https://myanimelist.net/anime/41389", True),
        ("https://myanimelist.net/anime/41389", "https://myanimelist.net/manga/41389", False),
        ("https://anilist.co/anime/127371", "https://anilist.co/anime/127371/Tonikaku-Kawaii-SNS/", True),
        ("https://www.imdb.com/title/tt15296306/", "https://m.imdb.com/title/tt15296306", True),
        ("https://www.imdb.com/title/tt15296306/", "https://www.imdb.com/title/tt12311976/", False),
    ],
)
def test_links_match_by_id_across_url_forms(planned: str, existing: str, expected: bool) -> None:
    assert urls_already_present(planned, [existing]) is expected


FORM_PATH = f"/filmek/{SLUG}/szerkesztes"
PREMIERE = "book[original_released_on]"
MAL_DATE = "2023-07-12"


def _premiere_client(
    posted: list[dict[str, str]], *, year: int = 2023, first_episode: str = "", links: tuple[int, ...] = (), saved: str = "2023. július 12.",
) -> SnittClient:
    """Sheet with an empty original premiere, as on sword-art-online (2026-12-29). It shows ``saved`` after the POST."""
    selects = "".join(
        f'<select name="book[original_released_on({part}i)]"><option value=""></option>'
        + "".join(f'<option value="{value}">{value}</option>' for value in values) + "</select>"
        for part, values in ((1, range(1900, 2032)), (2, range(1, 13)), (3, range(1, 32)))
    )
    empty = re.sub(r'<span class="year tooltip" title="[^"]*"> \(2023\)', f'<span class="year"> ({year})', PAGES[f"/filmek/{SLUG}"])
    filled = empty.replace('<span class="year">', f'<span class="year" title="Eredeti bemutató: {saved}">')
    rows = "".join(f'<div class="item link" id="link_{mal}"><a class="external" href="https://myanimelist.net/anime/{mal}">MAL</a></div>' for mal in links)
    episode = (
        '<h2>1. évad</h2><table><tr><td>1. rész</td><td class="wider"><a href="/epizodok/1/szerkesztes"></a>'
        f'<div class="date">{first_episode}</div></td></tr></table>'
    )
    pages = {
        **PAGES,
        FORM_PATH: PAGES[FORM_PATH].replace("<ul>", f"<ul>{selects}", 1),
        f"/filmek/{SLUG}/linkek": f"<h1>Linkek</h1>{rows}",
        **({f"/filmek/{SLUG}/epizodok": episode} if first_episode else {}),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            posted.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(302, headers={"Location": f"https://snitt.hu/filmek/{SLUG}"})
        if path == f"/filmek/{SLUG}":
            return httpx.Response(200, text=filled if posted and saved else empty)
        return httpx.Response(200, text=pages[path]) if path in pages else httpx.Response(404, text=f"missing {path}")

    return SnittClient(
        cookie_header="browser=test", transport=httpx.MockTransport(handler), source_transport=httpx.MockTransport(_source_handler),
    )


def test_repair_fills_the_empty_premiere_from_mal_and_reads_it_back() -> None:
    posted: list[dict[str, str]] = []
    with _premiere_client(posted, first_episode="2023. július 12.") as client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651, only=["premiere"])
        assert plan["book_fields"][PREMIERE]["planned"] == MAL_DATE
        result = client.apply_repair(plan, allow_save=True)
    assert [posted[0][f"book[original_released_on({part}i)]"] for part in (1, 2, 3)] == ["2023", "7", "12"]
    assert posted[0]["book[end_year]"] == posted[0]["book[publisher]"] == ""
    assert len(posted) == 1
    assert result.ok is True
    assert result.verify_details["book_edit"]["premiere_on_sheet"] == MAL_DATE


@pytest.mark.parametrize("saved", ["", "2023. július 13."])
def test_repair_is_not_ok_when_the_sheet_does_not_show_the_saved_premiere(saved: str) -> None:
    with _premiere_client([], saved=saved) as client:
        result = client.apply_repair(client.plan_repair(slug=SLUG, mal_id=55651, only=["premiere"]), allow_save=True)
    assert result.ok is False
    assert "original premiere" in result.verify_details["book_edit"]["reason"]


@pytest.mark.parametrize(
    ("sheet", "mal_id", "reason"),
    [
        ({"year": 2021}, 55651, "year is 2021"),
        ({"first_episode": "2023. április 7."}, 55651, "episode 1 on the sheet aired on 2023-04-07"),
        ({"links": (55651, 50307)}, None, "several MAL pages"),
    ],
)
def test_repair_leaves_a_doubtful_mal_premiere_empty_but_takes_the_callers(sheet: dict, mal_id: int | None, reason: str) -> None:
    posted: list[dict[str, str]] = []
    with _premiere_client(posted, **sheet) as client:
        row = client.plan_repair(slug=SLUG, mal_id=mal_id, only=["premiere"])["book_fields"][PREMIERE]
        assert row["planned"] is None
        assert reason in row["reason"]
        row = client.plan_repair(slug=SLUG, mal_id=mal_id, premiere="2023-04-07", only=["premiere"])["book_fields"][PREMIERE]
    assert (row["planned"], row["source"]) == ("2023-04-07", "caller premiere")
    assert "MAL 55651 starts on 2023-07-12" in row["warning"]
    assert posted == []


def test_filled_premiere_is_locked_and_not_planned() -> None:
    with _repair_client([]) as client:
        row = client.plan_repair(slug=SLUG, mal_id=55651, premiere="2020-01-01")["book_fields"][PREMIERE]
    assert (row["current"], row["planned"], row["locked"]) == (MAL_DATE, None, True)


@pytest.mark.parametrize("premiere", ["2023", "2023-02-30", "20230712", "12.07.2023"])
def test_repair_refuses_a_premiere_that_is_not_a_full_date(premiere: str) -> None:
    with _repair_client([]) as client, pytest.raises(SnittClientError, match="YYYY-MM-DD"):
        client.plan_repair(slug=SLUG, mal_id=55651, premiere=premiere)
