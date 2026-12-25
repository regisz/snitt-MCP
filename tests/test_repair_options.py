# -*- coding: utf-8 -*-
"""Tests for locked episode fields, repair ``only`` and ``imdb_id``, and link matching by id (no live POST)."""

from __future__ import annotations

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
