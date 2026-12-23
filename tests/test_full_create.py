# -*- coding: utf-8 -*-
"""Fixture tests for full-create and repair plans (no live POST)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.mcp_server import create_mcp
from snitt_client.source_links import collect_mal_links, parse_mal_episode_list_html
from snitt_client.create_sources import parse_mal_anime_html

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "tonikaku-kawaii-joshikou-hen-2023"
CURRENT_SLUG = "tonikaku-kawaii-joshikou-hen"
HOMEPAGE = "<html><head><title>Snitt</title><link href=\"https://snitt.hu/\" rel=\"canonical\"/></head><body></body></html>"
GENRES_ANIME = json.dumps([{"id": 143, "name": "anime"}])
GENRES_SOROZAT = json.dumps([{"id": 67, "name": "sorozat"}])
EMPTY_LINKS = "<html><body><h1>Linkek</h1></body></html>"
EMPTY_EPISODES = "<html><body><h1>Epizódok</h1><p>Még nincsenek epizódok feltöltve.</p></body></html>"
EMPTY_DESCRIPTIONS = "<html><body><h1>Leírások</h1></body></html>"
EMPTY_POSTERS = "<html><body><h1>Plakátok</h1></body></html>"


def _source_handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        raise AssertionError(f"Unexpected source write: {request.method} {request.url.path}")
    path = request.url.path
    if path == "/anime/55651":
        html = (FIXTURES / "mal_anime_55651_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == "/anime/55651/Tonikaku_Kawaii__Joshikou-hen/episode":
        html = (FIXTURES / "mal_episodes_55651_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == "/title/tt1355642/companycredits/":
        return httpx.Response(202, text="challenge")
    return httpx.Response(404, text="missing")


def _snitt_handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        raise AssertionError(f"Unexpected Snitt write: {request.method} {request.url.path}")
    path = request.url.path
    if path == "/api/genres_with_names.json":
        query = request.url.params.get("q", "")
        body = GENRES_SOROZAT if query == "sorozat" else GENRES_ANIME
        return httpx.Response(200, text=body, headers={"content-type": "application/json"})
    if path == "/kereses":
        html = (FIXTURES / "kereses_joshikou_empty_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == f"/filmek/{SLUG}":
        html = (FIXTURES / "sheet_joshikou_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == f"/filmek/{SLUG}/linkek":
        return httpx.Response(200, text=EMPTY_LINKS)
    if path == f"/filmek/{SLUG}/plakatok":
        return httpx.Response(200, text=EMPTY_POSTERS)
    if path == f"/filmek/{SLUG}/leirasok":
        return httpx.Response(200, text=EMPTY_DESCRIPTIONS)
    if path == f"/filmek/{SLUG}/epizodok":
        return httpx.Response(200, text=EMPTY_EPISODES)
    return httpx.Response(404, text=f"missing {path}")


def _client() -> SnittClient:
    return SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(_source_handler),
    )


def test_mal_55651_links_use_only_urls_the_page_gives() -> None:
    html = (FIXTURES / "mal_anime_55651_fragment.html").read_text(encoding="utf-8")
    mal = parse_mal_anime_html(html, mal_id=55651, url="https://myanimelist.net/anime/55651")
    links, empty = collect_mal_links(html, mal)
    by_kind = {}
    for item in links:
        by_kind.setdefault(item["kind"], []).append(item["url"])
    assert by_kind["MAL"] == ["https://myanimelist.net/anime/55651/Tonikaku_Kawaii__Joshikou-hen"]
    assert by_kind["AniDB"] == ["https://anidb.net/perl-bin/animedb.pl?show=anime&aid=18062"]
    assert by_kind["official site"] == ["https://tonikawa.com/"]
    assert by_kind["Crunchyroll"] == ["http://www.crunchyroll.com/series-279974"]
    assert by_kind["other streaming"] == ["https://watcha.com/contents/tPrzXLO"]
    assert "https://en.wikipedia.org/wiki/Fly_Me_to_the_Moon_(manga)#Anime" in by_kind["Wikipedia"]
    assert "AniList" in empty
    assert "IMDb" in empty
    assert all("twitter.com" not in item["url"] for item in links)
    assert all("animenewsnetwork" not in item["url"] for item in links)
    assert all("justwatch.com" not in item["url"] for item in links)


def test_mal_episode_fixture_plans_four_rows() -> None:
    html = (FIXTURES / "mal_episodes_55651_fragment.html").read_text(encoding="utf-8")
    episodes, next_urls = parse_mal_episode_list_html(html, page_url="https://myanimelist.net/anime/55651/episode")
    assert [item["episode_number"] for item in episodes] == [1, 2, 3, 4]
    assert episodes[0]["english_title"] == "Formulas for the Moon and Stars"
    assert episodes[0]["original_title"].replace("\xa0", " ") == "Tsuki to hoshi no suushiki (月と星の数式)"
    assert episodes[0]["fields"]["episode[title]"] == ""
    assert episodes[0]["fields"]["episode[original_air_date(1i)]"] == "2023"
    assert episodes[0]["apply_allowed"] is False
    assert next_urls == []


def test_full_create_plan_lists_source_links_and_series_episodes() -> None:
    with _client() as client:
        plan = client.plan_full_create(kind="anime", mal_id=55651)
        assert plan.dry_run is True
        assert plan.saved is False
        assert plan.episode_apply_allowed is False
        assert plan.create["fields"]["book[genre]"] == "143,67"
        urls = [item["url"] for item in plan.links]
        assert "https://myanimelist.net/anime/55651/Tonikaku_Kawaii__Joshikou-hen" in urls
        assert "https://anidb.net/perl-bin/animedb.pl?show=anime&aid=18062" in urls
        assert "http://www.crunchyroll.com/series-279974" in urls
        assert "AniList" in plan.empty_links
        assert "IMDb" in plan.empty_links
        assert [item["episode_number"] for item in plan.episodes] == [1, 2, 3, 4]
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_full_create(plan, allow_save=False)


def test_repair_plan_lists_missing_links_and_does_not_create() -> None:
    with _client() as client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
        assert plan["saved"] is False
        assert plan["creates_sheet"] is False
        assert plan["episode_apply_allowed"] is False
        missing = [item["url"] for item in plan["missing_links"]]
        assert "https://anidb.net/perl-bin/animedb.pl?show=anime&aid=18062" in missing
        assert "sorozat" in plan["missing_genres"]
        assert [item["action"] for item in plan["episodes"]] == ["create", "create", "create", "create"]
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_repair(plan, allow_save=False)


def _sheet_html(slug: str) -> str:
    html = (FIXTURES / "sheet_joshikou_fragment.html").read_text(encoding="utf-8")
    return html.replace(SLUG, slug)


def _redirect_handler(location_for_stale: str):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            raise AssertionError(f"Unexpected Snitt write: {request.method} {request.url.path}")
        path = request.url.path
        if path == f"/filmek/{SLUG}" or path.startswith(f"/filmek/{SLUG}/"):
            return httpx.Response(302, headers={"Location": location_for_stale})
        if path == "/":
            return httpx.Response(200, text=HOMEPAGE)
        if path == "/api/genres_with_names.json":
            query = request.url.params.get("q", "")
            body = GENRES_SOROZAT if query == "sorozat" else GENRES_ANIME
            return httpx.Response(200, text=body, headers={"content-type": "application/json"})
        if path == f"/filmek/{CURRENT_SLUG}":
            return httpx.Response(200, text=_sheet_html(CURRENT_SLUG))
        if path == f"/filmek/{CURRENT_SLUG}/linkek":
            return httpx.Response(200, text=EMPTY_LINKS)
        if path == f"/filmek/{CURRENT_SLUG}/plakatok":
            return httpx.Response(200, text=EMPTY_POSTERS)
        if path == f"/filmek/{CURRENT_SLUG}/leirasok":
            return httpx.Response(200, text=EMPTY_DESCRIPTIONS)
        if path == f"/filmek/{CURRENT_SLUG}/epizodok":
            return httpx.Response(200, text=EMPTY_EPISODES)
        return httpx.Response(404, text=f"missing {path}")

    return handler


def test_repair_plan_follows_stale_slug_when_redirect_is_the_same_book() -> None:
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_redirect_handler(f"/filmek/{CURRENT_SLUG}")),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651, streaming=["Crunchyroll"])
        assert plan["saved"] is False
        assert plan["requested_slug"] == SLUG
        assert plan["slug"] == CURRENT_SLUG
        assert plan["book_id"] == 115840
        assert "sorozat" in plan["missing_genres"]
        assert plan["missing_streaming"] == ["Crunchyroll"]
        missing = [item["url"] for item in plan["missing_links"]]
        assert "https://anidb.net/perl-bin/animedb.pl?show=anime&aid=18062" in missing


def test_repair_plan_refuses_stale_slug_that_lands_on_homepage() -> None:
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_redirect_handler("https://snitt.hu/")),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        with pytest.raises(SnittClientError, match="did not land on a film sheet") as caught:
            client.plan_repair(slug=SLUG, mal_id=55651, streaming=["Crunchyroll"])
        message = str(caught.value)
        assert SLUG in message
        assert "https://snitt.hu/" in message
        assert "Book-id recovery needs the book id read before the slug died." in message
        assert "matched 0 catalog rows" not in message


def test_repair_recovers_current_slug_from_book_id_after_slug_lands_on_homepage() -> None:
    state = {"slug_dead": False, "writes": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            if path == f"/filmek/{CURRENT_SLUG}/cimkezesek":
                state["writes"] += 1
                return httpx.Response(200, text="modalbox.hide();")
            raise AssertionError(f"Unexpected Snitt write: {request.method} {path}")
        if path == "/filmek/115840":
            return httpx.Response(200, text=_sheet_html(CURRENT_SLUG))
        if state["slug_dead"] and (path == f"/filmek/{SLUG}" or path.startswith(f"/filmek/{SLUG}/")):
            return httpx.Response(302, headers={"Location": "https://snitt.hu/"})
        if path == "/":
            return httpx.Response(200, text=HOMEPAGE)
        if path == f"/filmek/{SLUG}":
            return httpx.Response(200, text=_sheet_html(SLUG))
        if path == f"/filmek/{SLUG}/linkek" or path == f"/filmek/{CURRENT_SLUG}/linkek":
            return httpx.Response(200, text=EMPTY_LINKS)
        if path == f"/filmek/{SLUG}/plakatok" or path == f"/filmek/{CURRENT_SLUG}/plakatok":
            return httpx.Response(200, text=EMPTY_POSTERS)
        if path == f"/filmek/{SLUG}/leirasok" or path == f"/filmek/{CURRENT_SLUG}/leirasok":
            return httpx.Response(200, text=EMPTY_DESCRIPTIONS)
        if path == f"/filmek/{SLUG}/epizodok" or path == f"/filmek/{CURRENT_SLUG}/epizodok":
            return httpx.Response(200, text=EMPTY_EPISODES)
        if path == f"/filmek/{CURRENT_SLUG}":
            return httpx.Response(200, text=_sheet_html(CURRENT_SLUG))
        if path == "/api/genres_with_names.json":
            query = request.url.params.get("q", "")
            body = GENRES_SOROZAT if query == "sorozat" else GENRES_ANIME
            return httpx.Response(200, text=body, headers={"content-type": "application/json"})
        return httpx.Response(404, text=f"missing {path}")

    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(handler),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
        assert plan["book_id"] == 115840
        assert plan["slug"] == SLUG
        state["slug_dead"] = True
        plan["missing_links"] = []
        plan["missing_genres"] = ["sorozat"]
        plan["missing_tags"] = []
        plan["missing_streaming"] = []
        plan["poster"] = {"already_present": True}
        plan["description"] = {"planned": False}
        result = client.apply_repair(plan, allow_save=True)
        assert state["writes"] == 1
        assert result.verify_details["slug"] == CURRENT_SLUG


def test_repair_plan_keeps_an_unchanged_slug() -> None:
    with _client() as client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
        assert plan["slug"] == SLUG
        assert plan["requested_slug"] == SLUG
        assert plan["book_id"] == 115840
        assert plan["saved"] is False


def test_mcp_full_create_and_repair_refuse_without_allow_save() -> None:
    mcp = create_mcp(client_factory=_client)
    planned = asyncio.run(mcp._tool_manager.call_tool("snitt_plan_full_create", {"kind": "anime", "mal_id": 55651}))
    assert planned["ok"] is True
    assert planned["saved"] is False
    refused = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_full_create", {"kind": "anime", "mal_id": 55651}))
    assert refused["ok"] is False
    assert "allow_save" in refused["error"]
    repair = asyncio.run(mcp._tool_manager.call_tool("snitt_plan_repair", {"slug": SLUG, "mal_id": 55651}))
    assert repair["ok"] is True
    assert repair["plan"]["missing_links"]
    repair_refused = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_repair", {"slug": SLUG, "mal_id": 55651}))
    assert repair_refused["ok"] is False
    assert "allow_save" in repair_refused["error"]
