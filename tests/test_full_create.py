# -*- coding: utf-8 -*-
"""Fixture tests for full-create and repair plans (no live POST)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import parse_mal_anime_html
from snitt_client.mcp_server import create_mcp
from snitt_client.models import SaveResult
from snitt_client.source_links import collect_mal_links, parse_mal_episode_list_html
from snitt_client import repair_plan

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
BOOK_EDIT = (FIXTURES / "szerkesztes_joshikou_book_fragment.html").read_text(encoding="utf-8")
IMDB_LINKS = (FIXTURES / "linkek_joshikou_imdb_fragment.html").read_text(encoding="utf-8")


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
    if path == f"/filmek/{SLUG}/szerkesztes":
        return httpx.Response(200, text=BOOK_EDIT)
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
    assert episodes[0]["original_title"] == episodes[0]["fields"]["episode[original_title]"] == "月と星の数式 (Tsuki to hoshi no suushiki)"
    assert all(item["original_title_note"] is None for item in episodes)
    assert episodes[0]["fields"]["episode[title]"] == ""
    assert episodes[0]["fields"]["episode[original_air_date(1i)]"] == "2023"
    assert episodes[0]["apply_allowed"] is False
    assert next_urls == []


def test_mal_episode_without_the_original_script_leaves_the_title_empty() -> None:
    html = """<table class="episode_list"><tr class="episode-list-data"><td class="episode-number" data-raw="1">1</td>
        <td class="episode-title"><a>Wind</a><span class="di-ib">Kaze no Uta</span></td></tr></table>"""
    [episode], _next_urls = parse_mal_episode_list_html(html, page_url="https://myanimelist.net/anime/1/episode")
    assert episode["original_title"] is None
    assert episode["fields"]["episode[original_title]"] == ""
    assert "'Kaze no Uta'" in episode["original_title_note"]


def test_mal_recap_badge_is_not_the_original_title() -> None:
    html = """<table class="episode_list"><tr class="episode-list-data"><td class="episode-number" data-raw="27">27</td>
        <td class="episode-title fs12"><span class="fl-r di-ib pr4 icon-episode-type-bg">Recap</span><a>Interlude Party</a>
        <br/><span class="di-ib">Hazama no Utage (狭間の宴)</span></td></tr></table>"""
    [episode], _next_urls = parse_mal_episode_list_html(html, page_url="https://myanimelist.net/anime/5114/episode")
    assert episode["original_title"] == "狭間の宴 (Hazama no Utage)"


def test_full_create_plan_lists_source_links_and_series_episodes() -> None:
    with _client() as client:
        plan = client.plan_full_create(kind="anime", mal_id=55651)
        assert plan.dry_run is True
        assert plan.saved is False
        assert plan.episode_apply_allowed is False
        assert plan.create["fields"]["book[genre]"] == "143"
        assert "sorozat" in plan.repair["missing_genres"]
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
        if path == f"/filmek/{CURRENT_SLUG}/szerkesztes":
            return httpx.Response(200, text=BOOK_EDIT.replace(SLUG, CURRENT_SLUG))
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


def test_repair_skips_streaming_links_other_than_crunchyroll() -> None:
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_redirect_handler(f"/filmek/{CURRENT_SLUG}")),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
    watcha = "https://watcha.com/contents/tPrzXLO"
    assert "Crunchyroll" in {item["kind"] for item in plan["links"]}
    assert [item["url"] for item in plan["skipped_streaming_links"]] == [watcha]
    assert watcha not in [item["url"] for item in (*plan["links"], *plan["missing_links"])]
    assert "other streaming" not in {*plan["link_rule"], *plan["empty_links"]}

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
    state = {"slug_dead": False, "writes": 0, "edit_posts": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            if path == f"/filmek/{CURRENT_SLUG}/cimkezesek":
                state["writes"] += 1
                return httpx.Response(200, text="modalbox.hide();")
            if path == f"/filmek/{CURRENT_SLUG}/setup":
                state["edit_posts"] += 1
                return httpx.Response(302, headers={"Location": f"https://snitt.hu/filmek/{CURRENT_SLUG}"})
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
        if path == f"/filmek/{SLUG}/szerkesztes":
            return httpx.Response(200, text=BOOK_EDIT)
        if path == f"/filmek/{CURRENT_SLUG}":
            return httpx.Response(200, text=_sheet_html(CURRENT_SLUG))
        if path == f"/filmek/{CURRENT_SLUG}/szerkesztes":
            return httpx.Response(200, text=BOOK_EDIT.replace(SLUG, CURRENT_SLUG))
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
        assert state["edit_posts"] == 1
        assert result.verify_details["slug"] == CURRENT_SLUG
        assert result.verify_details["book_edit"]["posted"] is True
        assert result.verify_details["book_edit"]["path"] == f"/filmek/{CURRENT_SLUG}/setup"
        assert any("MAL studios list" in item for item in result.verify_details["warnings"])


def test_repair_plan_books_imdb_from_sheet_link_and_end_year_from_finished_aired() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/filmek/{SLUG}/linkek":
            return httpx.Response(200, text=IMDB_LINKS)
        return _snitt_handler(request)

    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(handler),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
        imdb = plan["book_fields"]["book[imdb_id]"]
        end_year = plan["book_fields"]["book[end_year]"]
        publisher = plan["book_fields"]["book[publisher]"]
        assert imdb["planned"] == "tt12311976"
        assert imdb["source"] == "sheet link https://www.imdb.com/title/tt12311976/"
        assert end_year["planned"] == "2023"
        assert "Finished Airing" in (end_year["source"] or "")
        assert "Aug 23, 2023" in (end_year["source"] or "")
        assert publisher["planned"] == "Seven Arcs"
        assert publisher["source"] == "MAL 55651 Studios"
        assert plan["book_fields"]["apply_writes_book_fields"] is True
        duration = plan["book_fields"]["book[duration]"]
        assert duration["current"] == ""
        assert duration["planned"] is None
        assert "no episode-length field" in (duration["reason"] or "")
        assert any("MAL studios list" in note for note in plan["notes"])
        assert any("companycredits/?ref_=tt_dt_cmpy" in note for note in plan["notes"])


def test_repair_plan_clears_a_filled_series_duration() -> None:
    filled_edit = BOOK_EDIT.replace(
        'name="book[duration]" type="text" value=""',
        'name="book[duration]" type="text" value="23"',
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/filmek/{SLUG}/szerkesztes":
            return httpx.Response(200, text=filled_edit)
        return _snitt_handler(request)

    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(handler),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
        duration = plan["book_fields"]["book[duration]"]
        assert duration["current"] == "23"
        assert duration["planned"] == ""
        assert "Clear the filled series duration." in (duration["reason"] or "")
        assert plan["book_fields"]["apply_writes_book_fields"] is True


def test_repair_plan_leaves_imdb_empty_when_sheet_and_mal_give_no_id() -> None:
    with _client() as client:
        plan = client.plan_repair(slug=SLUG, mal_id=55651)
        imdb = plan["book_fields"]["book[imdb_id]"]
        assert imdb["planned"] is None
        assert "no IMDb URL" in (imdb["reason"] or "")
        assert plan["book_fields"]["book[end_year]"]["planned"] == "2023"


def test_full_create_plan_fills_anime_gyarto_from_mal_studios() -> None:
    with _client() as client:
        plan = client.plan_full_create(kind="anime", mal_id=55651)
        assert any("MAL studios list" in note for note in plan.notes)
        assert plan.create["fields"]["book[publisher]"] == "Seven Arcs"
        assert "book[end_year]" not in plan.create["fields"]
        assert plan.repair["book_fields"]["book[end_year]"]["planned"] == "2023"
        assert plan.create["fields"]["book[duration]"] == ""
        assert plan.repair["book_fields"]["book[duration]"]["planned"] is None
        assert "no episode-length field" in (plan.repair["book_fields"]["book[duration]"]["reason"] or "")
        assert plan.repair["book_fields"]["book[publisher]"]["planned"] == "Seven Arcs"
        assert plan.repair["book_fields"]["book[publisher]"]["source"] == "MAL 55651 Studios"


def test_full_create_plan_uses_the_repair_book_field_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"repair": 0, "book": 0}
    original_repair = repair_plan.plan_repair_for_new_sheet
    original_book = repair_plan._book_fields_from_current

    def wrapped_repair(*args, **kwargs):
        called["repair"] += 1
        return original_repair(*args, **kwargs)

    def wrapped_book(*args, **kwargs):
        called["book"] += 1
        return original_book(*args, **kwargs)

    monkeypatch.setattr("snitt_client.full_create.plan_repair_for_new_sheet", wrapped_repair)
    monkeypatch.setattr("snitt_client.repair_plan._book_fields_from_current", wrapped_book)
    with _client() as client:
        plan = client.plan_full_create(kind="anime", mal_id=55651)
        assert called["repair"] == 1
        assert called["book"] == 1
        assert plan.repair["book_fields"]["book[imdb_id]"]["planned"] is None
        assert plan.repair["book_fields"]["book[end_year]"]["planned"] == "2023"
        assert plan.repair["creates_sheet"] is False


def test_apply_full_create_calls_plan_repair_and_apply_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    called: dict[str, object] = {}

    def fake_create(self, plan, allow_save=False):
        called["create"] = allow_save
        return SaveResult(
            ok=True,
            status_code=302,
            response_content_type=None,
            response_body="",
            verified=True,
            verify_details={"slug": "new-sheet"},
        )

    def fake_plan_repair(client, **kwargs):
        called["plan_repair"] = kwargs
        return {"slug": kwargs["slug"], "book_id": 1, "missing_links": []}

    def fake_apply_repair(client, plan, *, allow_save):
        called["apply_repair"] = {"slug": plan["slug"], "allow_save": allow_save}
        return SaveResult(
            ok=False,
            status_code=200,
            response_content_type=None,
            response_body="",
            verified=False,
            verify_details={"warnings": ["MAL studios list"], "slug": plan["slug"]},
        )

    monkeypatch.setattr(SnittClient, "apply_create_sheet", fake_create)
    monkeypatch.setattr("snitt_client.full_create.plan_repair", fake_plan_repair)
    monkeypatch.setattr("snitt_client.full_create.apply_repair", fake_apply_repair)
    with _client() as client:
        plan = client.plan_full_create(kind="anime", mal_id=55651, image_file="/tmp/poster.jpg")
        result = client.apply_full_create(plan, allow_save=True)
        assert called["create"] is True
        assert called["plan_repair"]["slug"] == "new-sheet"
        assert called["plan_repair"]["mal_id"] == 55651
        assert called["plan_repair"]["image_file"] == "/tmp/poster.jpg"
        assert called["apply_repair"] == {"slug": "new-sheet", "allow_save": True}
        assert result.verify_details["follow_up"]["slug"] == "new-sheet"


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
    assert any("MAL studios list" in note for note in repair["plan"]["notes"])
    assert repair["plan"]["book_fields"]["book[publisher]"]["planned"] == "Seven Arcs"
    repair_refused = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_repair", {"slug": SLUG, "mal_id": 55651}))
    assert repair_refused["ok"] is False
    assert "allow_save" in repair_refused["error"]
    assert any("MAL studios list" in item for item in repair_refused["warnings"])


def test_apply_repair_posts_sampled_mentes_only_for_fields_still_on_the_form() -> None:
    locked_sheet = _sheet_html(CURRENT_SLUG).replace("> (2023)</span>", "> (2023–2023)</span>").replace(
        '<div class="coverbox"><p><strong>Gyártó</strong><br /><a href="/gyartok/seven-arcs">Seven Arcs</a></p></div>',
        '<div class="coverbox"></div>',
    )
    locked_edit = BOOK_EDIT.replace(SLUG, CURRENT_SLUG).replace(
        (
            '<li><label for="book_end_year">Befejezés éve (befejezett sorozat esetén)</label> '
            '<input id="book_end_year" name="book[end_year]" type="text"/></li>\n'
        ),
        '<li><a href="/hibajavitasok/uj?fixable_id=115840&amp;fixable_type=Book&amp;key=end_year">Javítás</a></li>\n',
    )
    posted: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            if path.startswith("/hibajavitasok"):
                raise AssertionError(f"Repair must not open hibajavitas: {path}")
            if path != f"/filmek/{CURRENT_SLUG}/setup":
                raise AssertionError(f"Unexpected Snitt write: {request.method} {path}")
            body = dict(httpx.QueryParams(request.content.decode("utf-8")))
            posted.append(body)
            return httpx.Response(302, headers={"Location": f"https://snitt.hu/filmek/{CURRENT_SLUG}"})
        if path == f"/filmek/{CURRENT_SLUG}":
            return httpx.Response(200, text=locked_sheet)
        if path == f"/filmek/{CURRENT_SLUG}/linkek":
            return httpx.Response(200, text=EMPTY_LINKS)
        if path == f"/filmek/{CURRENT_SLUG}/plakatok":
            return httpx.Response(200, text=EMPTY_POSTERS)
        if path == f"/filmek/{CURRENT_SLUG}/leirasok":
            return httpx.Response(200, text=EMPTY_DESCRIPTIONS)
        if path == f"/filmek/{CURRENT_SLUG}/epizodok":
            return httpx.Response(200, text=EMPTY_EPISODES)
        if path == f"/filmek/{CURRENT_SLUG}/szerkesztes":
            return httpx.Response(200, text=locked_edit)
        return httpx.Response(404, text=f"missing {path}")

    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(handler),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_repair({"slug": CURRENT_SLUG, "book_id": 115840}, allow_save=False)
        assert posted == []
        plan = client.plan_repair(slug=CURRENT_SLUG, mal_id=55651)
        plan["missing_links"] = []
        plan["missing_genres"] = []
        plan["missing_tags"] = []
        plan["missing_streaming"] = []
        plan["poster"] = {"already_present": True}
        plan["description"] = {"planned": False}
        result = client.apply_repair(plan, allow_save=True)
        assert len(posted) == 1
        assert posted[0]["book[publisher]"] == "Seven Arcs"
        assert posted[0]["_method"] == "patch"
        assert posted[0]["commit"] == "Mentés"
        assert "book[end_year]" not in posted[0]
        assert "authenticity_token" in posted[0]
        assert result.verify_details["book_edit"]["planned_posted"] == {"book[publisher]": "Seven Arcs"}
        assert result.verify_details["book_edit"]["skipped_absent_fields"] == []
        assert "TEST_AUTHENTICITY_TOKEN" not in str(result.to_dict())


def test_repair_reports_filled_missing_end_year_as_locked_and_keeps_empty_publisher() -> None:
    locked_sheet = _sheet_html(CURRENT_SLUG).replace("> (2023)</span>", "> (2023–2023)</span>").replace(
        '<div class="coverbox"><p><strong>Gyártó</strong><br /><a href="/gyartok/seven-arcs">Seven Arcs</a></p></div>',
        '<div class="coverbox"></div>',
    )
    locked_edit = BOOK_EDIT.replace(SLUG, CURRENT_SLUG).replace(
        (
            '<li><label for="book_end_year">Befejezés éve (befejezett sorozat esetén)</label> '
            '<input id="book_end_year" name="book[end_year]" type="text"/></li>\n'
        ),
        '<li><a href="/hibajavitasok/uj?fixable_id=115840&amp;fixable_type=Book&amp;key=end_year">Javítás</a></li>\n',
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            raise AssertionError(f"Unexpected Snitt write: {request.method} {request.url.path}")
        path = request.url.path
        if path.startswith("/hibajavitasok"):
            raise AssertionError(f"Repair must not open hibajavitas: {path}")
        if path == f"/filmek/{CURRENT_SLUG}":
            return httpx.Response(200, text=locked_sheet)
        if path == f"/filmek/{CURRENT_SLUG}/linkek":
            return httpx.Response(200, text=EMPTY_LINKS)
        if path == f"/filmek/{CURRENT_SLUG}/plakatok":
            return httpx.Response(200, text=EMPTY_POSTERS)
        if path == f"/filmek/{CURRENT_SLUG}/leirasok":
            return httpx.Response(200, text=EMPTY_DESCRIPTIONS)
        if path == f"/filmek/{CURRENT_SLUG}/epizodok":
            return httpx.Response(200, text=EMPTY_EPISODES)
        if path == f"/filmek/{CURRENT_SLUG}/szerkesztes":
            return httpx.Response(200, text=locked_edit)
        return httpx.Response(404, text=f"missing {path}")

    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(handler),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_repair(slug=CURRENT_SLUG, mal_id=55651)
        end_year = plan["book_fields"]["book[end_year]"]
        publisher = plan["book_fields"]["book[publisher]"]
        assert plan["book_fields"]["locked_fields"] == ["book[end_year]", "book[original_released_on]"]
        assert end_year["locked"] is True
        assert end_year["current"] == "2023"
        assert end_year["planned"] is None
        assert "book[end_year] is locked" in (end_year["reason"] or "")
        assert "hibabejelentés" in (end_year["reason"] or "")
        assert publisher.get("locked") is False
        assert publisher["current"] == ""
        assert publisher["planned"] == "Seven Arcs"
        assert publisher["source"] == "MAL 55651 Studios"
        assert any("book[end_year]" in note and "hibajavitas" in note for note in plan["notes"])


def test_non_anime_repair_leaves_gyarto_empty_when_browser_sees_challenge(monkeypatch: pytest.MonkeyPatch) -> None:
    slug = "eredet-2010"
    sheet = (
        "<html><body><h1 class=\"book\"><span class=\"item\">Eredet</span></h1>"
        "<a href=\"/konyvjelzok/set?bookmarkable_id=65&amp;bookmarkable_type=Book\">bookmark</a>"
        "<a href=\"/cimkek/sci-fi\">sci-fi</a></body></html>"
    )
    edit = BOOK_EDIT.replace('name="book[imdb_id]" type="text" value=""', 'name="book[imdb_id]" type="text" value="tt1375666"')

    def snitt_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/filmek/{slug}":
            return httpx.Response(200, text=sheet)
        if path == f"/filmek/{slug}/linkek":
            return httpx.Response(200, text=EMPTY_LINKS)
        if path == f"/filmek/{slug}/plakatok":
            return httpx.Response(200, text=EMPTY_POSTERS)
        if path == f"/filmek/{slug}/leirasok":
            return httpx.Response(200, text=EMPTY_DESCRIPTIONS)
        if path == f"/filmek/{slug}/szerkesztes":
            return httpx.Response(200, text=edit)
        return httpx.Response(404, text=f"missing {path}")

    challenge = (FIXTURES / "imdb_companycredits_waf_challenge.html").read_text(encoding="utf-8")
    browser_urls: list[str] = []

    def source_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/title/tt1375666/companycredits/":
            assert str(request.url) == "https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"
            return httpx.Response(202, text=challenge)
        return httpx.Response(404, text="missing")

    def browser_reader(url: str) -> tuple[str | None, str | None]:
        browser_urls.append(url)
        return challenge, None

    monkeypatch.setattr("snitt_client.create_sources.read_companycredits_with_browser", browser_reader)
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(snitt_handler),
        source_transport=httpx.MockTransport(source_handler),
    )
    with client:
        plan = client.plan_repair(slug=slug)
        publisher = plan["book_fields"]["book[publisher]"]
        assert publisher["planned"] is None
        assert "challenge or captcha" in (publisher["reason"] or "")
        assert publisher["imdb"]["url"] == "https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"
        assert publisher["imdb"]["browser_read"] is True
        assert publisher["imdb"]["production_companies"] == []
    assert browser_urls == ["https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"]
