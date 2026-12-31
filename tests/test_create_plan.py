# -*- coding: utf-8 -*-
"""Fixture tests for new-sheet create plans (no live POST, no live IMDb HTML)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import (
    join_producers,
    parse_mal_anime_html,
    parse_mdl_movie_duration_minutes,
    parse_mdl_title_html,
    split_producers,
)
from snitt_client.mcp_server import create_mcp

FIXTURES = Path(__file__).parent / "fixtures"
GENRES_ANIME = json.dumps([{"id": 143, "name": "anime"}])
GENRES_SOROZAT = json.dumps([{"id": 67, "name": "sorozat"}])


def _source_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.method != "GET":
        raise AssertionError(f"Unexpected source write: {request.method} {path}")
    if path == "/anime/5114":
        html = (FIXTURES / "mal_anime_5114_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == "/anime/16498":
        html = (FIXTURES / "mal_anime_16498_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == "/anime/55651":
        html = (FIXTURES / "mal_anime_55651_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == "/713669-the-goblin":
        html = (FIXTURES / "mdl_713669_the_goblin_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    if path == "/title/tt1355642/companycredits/":
        html = (FIXTURES / "imdb_companycredits_waf_challenge.html").read_text(encoding="utf-8")
        return httpx.Response(202, text=html)
    return httpx.Response(404, text="missing")


def _snitt_handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        raise AssertionError(f"Unexpected Snitt write: {request.method} {request.url.path}")
    if request.url.path == "/api/genres_with_names.json":
        query = request.url.params.get("q", "")
        body = GENRES_SOROZAT if query == "sorozat" else GENRES_ANIME
        return httpx.Response(200, text=body, headers={"content-type": "application/json"})
    return httpx.Response(404, text="missing")


def _mal_client(old: str, new: str) -> SnittClient:
    """Serve the MAL 16498 sample with one change."""
    html = (FIXTURES / "mal_anime_16498_fragment.html").read_text(encoding="utf-8")
    assert old in html
    return SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(lambda request: httpx.Response(200, text=html.replace(old, new))),
    )


def _client() -> SnittClient:
    return SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(_source_handler),
    )


def test_parse_mal_5114_titles_and_studios() -> None:
    html = (FIXTURES / "mal_anime_5114_fragment.html").read_text(encoding="utf-8")
    record = parse_mal_anime_html(html, mal_id=5114, url="https://myanimelist.net/anime/5114")
    assert record.main_title == "Fullmetal Alchemist: Brotherhood"
    assert record.english_title == "Fullmetal Alchemist: Brotherhood"
    assert record.japanese_title == "鋼の錬金術師 FULLMETAL ALCHEMIST"
    assert record.media_type == "TV"
    assert record.studios == ("Bones",)
    assert record.imdb_url is None


def test_parse_mdl_goblin_native_title_and_movie_duration() -> None:
    html = (FIXTURES / "mdl_713669_the_goblin_fragment.html").read_text(encoding="utf-8")
    record = parse_mdl_title_html(html, mdl_id="713669-the-goblin", url="https://mydramalist.com/713669-the-goblin")
    assert record.details_title == "The Goblin"
    assert record.native_title == "피는 물보다 진하다"
    assert record.media_type == "Movie"
    assert record.release_date_iso == "2022-05-25"
    assert parse_mdl_movie_duration_minutes(record.duration_text, record.media_type) == 88


def test_anime_plan_fills_publisher_from_mal_studios_not_producers() -> None:
    with _client() as client:
        plan = client.plan_create_sheet(kind="anime", mal_id=5114, imdb_id="tt1355642")
        assert plan.dry_run is True
        assert plan.saved is False
        assert plan.apply_allowed is True
        assert plan.fields["book[title]"] == "Fullmetal Alchemist: Brotherhood"
        assert plan.fields["book[english_title]"] == ""
        assert plan.fields["book[original_title]"] == "鋼の錬金術師 FULLMETAL ALCHEMIST"
        assert plan.fields["book[year]"] == "2009"
        assert plan.fields["book[original_released_on(1i)]"] == "2009"
        assert plan.fields["book[original_released_on(2i)]"] == "4"
        assert plan.fields["book[original_released_on(3i)]"] == "5"
        assert plan.fields["book[genre]"] == "143,67"
        assert plan.fields["book[imdb_id]"] == "tt1355642"
        assert plan.fields["book[publisher]"] == "Bones"
        assert plan.filled_from["book[publisher]"] == "MAL 5114 Studios"
        assert "Aniplex" not in plan.fields["book[publisher]"]
        assert "Square Enix" not in plan.fields["book[publisher]"]
        assert plan.fields["book[duration]"] == ""
        assert "no episode-length field" in plan.empty["book[duration]"]
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_create_sheet(plan, allow_save=False)


def test_anime_plan_romaji_main_title_keeps_english_separate() -> None:
    with _client() as client:
        plan = client.plan_create_sheet(kind="anime", mal_id=16498)
        assert plan.fields["book[title]"] == "Shingeki no Kyojin"
        assert plan.fields["book[english_title]"] == "Attack on Titan"
        assert plan.fields["book[original_title]"] == "進撃の巨人"
        assert plan.fields["book[publisher]"] == "Wit Studio"
        assert "Production I.G" not in plan.fields["book[publisher]"]
        assert "Kodansha" not in plan.fields["book[publisher]"]


def test_hungarian_title_goes_to_cim_and_keeps_original() -> None:
    with _client() as client:
        plan = client.plan_create_sheet(
            kind="anime",
            mal_id=16498,
            hungarian_title="A titánok harca",
        )
        assert plan.fields["book[title]"] == "A titánok harca"
        assert plan.fields["book[english_title]"] == "Attack on Titan"
        assert plan.fields["book[original_title]"] == "進撃の巨人 (Shingeki no Kyojin)"


def test_asian_plan_uses_mydramalist_not_mal() -> None:
    with _client() as client:
        plan = client.plan_create_sheet(kind="asian", mdl_id="713669-the-goblin")
        assert plan.fields["book[title]"] == "The Goblin"
        assert plan.fields["book[original_title]"] == "피는 물보다 진하다"
        assert plan.fields["book[year]"] == "2022"
        assert plan.fields["book[duration]"] == "88"
        assert plan.fields["book[publisher]"] == ""
        assert "IMDb id" in plan.empty["book[publisher]"]
        assert plan.sources["mdl"]["country"] == "South Korea"
        assert "book[nationality]" in plan.empty


def test_mcp_plan_create_sheet_does_not_post() -> None:
    def factory() -> SnittClient:
        return _client()

    mcp = create_mcp(client_factory=factory)
    import asyncio

    result = asyncio.run(mcp._tool_manager.call_tool("snitt_plan_create_sheet", {"kind": "anime", "mal_id": 5114}))
    assert result["ok"] is True
    assert result["saved"] is False
    assert result["plan"]["fields"]["book[title]"] == "Fullmetal Alchemist: Brotherhood"
    refused = asyncio.run(
        mcp._tool_manager.call_tool(
            "snitt_apply_create_sheet",
            {"kind": "anime", "mal_id": 5114},
        )
    )
    assert refused["ok"] is False
    assert "allow_save" in refused["error"]


def _apply_snitt_handler(*, search_html: str, posted: list[dict[str, str]], allow_post: bool):
    form = (FIXTURES / "filmek_uj_form_fragment.html").read_text(encoding="utf-8")
    sheet = (FIXTURES / "sheet_joshikou_fragment.html").read_text(encoding="utf-8")
    sample = json.loads((FIXTURES / "filmek_create_response.sanitized.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if not allow_post:
                raise AssertionError(f"Unexpected POST {path}")
            body = request.content.decode("utf-8")
            fields = dict(httpx.QueryParams(body))
            posted.append(fields)
            assert path == "/filmek"
            assert fields["commit"] == "Mentés"
            assert fields["book[publisher]"] == "Seven Arcs"
            assert fields["authenticity_token"] == "TEST_CSRF_TOKEN"
            return httpx.Response(
                sample["status"],
                headers={"location": sample["location"], "content-type": sample["headers"]["content-type"]},
                text=sample["body_sanitized"],
            )
        if path == "/api/genres_with_names.json":
            return httpx.Response(200, text=GENRES_ANIME, headers={"content-type": "application/json"})
        if path == "/kereses":
            return httpx.Response(200, text=search_html)
        if path == "/filmek/uj":
            return httpx.Response(200, text=form)
        if path == "/filmek/tonikaku-kawaii-joshikou-hen-2023":
            return httpx.Response(200, text=sheet)
        return httpx.Response(404, text="missing")

    return handler


def test_apply_create_posts_verified_fields_and_refetches_location() -> None:
    posted: list[dict[str, str]] = []
    empty = (FIXTURES / "kereses_joshikou_empty_fragment.html").read_text(encoding="utf-8")
    request_sample = json.loads((FIXTURES / "filmek_create_request.sanitized.json").read_text(encoding="utf-8"))
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_apply_snitt_handler(search_html=empty, posted=posted, allow_post=True)),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_create_sheet(kind="anime", mal_id=55651)
        assert plan.fields["book[title]"] == request_sample["fields"]["book[title]"]
        assert plan.fields["book[english_title]"] == request_sample["fields"]["book[english_title]"]
        assert plan.fields["book[original_title]"] == request_sample["fields"]["book[original_title]"]
        assert plan.fields["book[year]"] == request_sample["fields"]["book[year]"]
        assert plan.fields["book[genre]"] == request_sample["fields"]["book[genre]"]
        assert plan.fields["book[publisher]"] == "Seven Arcs"
        result = client.apply_create_sheet(plan, allow_save=True)
        assert result.ok is True
        assert result.status_code == 302
        assert result.verify_details["slug"] == "tonikaku-kawaii-joshikou-hen-2023"
        assert result.verified is True
        assert posted and posted[0]["book[publisher]"] == "Seven Arcs"
        assert posted[0]["book[title]"] == "Tonikaku Kawaii: Joshikou-hen"
        assert posted[0]["book[genre]"] == "143"
        assert posted[0]["book[duration]"] == ""


def test_apply_create_refuses_when_search_finds_title() -> None:
    posted: list[dict[str, str]] = []
    hit = (FIXTURES / "kereses_joshikou_hit_fragment.html").read_text(encoding="utf-8")
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_apply_snitt_handler(search_html=hit, posted=posted, allow_post=False)),
        source_transport=httpx.MockTransport(_source_handler),
    )
    with client:
        plan = client.plan_create_sheet(kind="anime", mal_id=55651)
        with pytest.raises(SnittClientError, match="search found existing sheet"):
            client.apply_create_sheet(plan, allow_save=True)
        assert posted == []


def test_english_plan_leaves_gyarto_empty_when_browser_sees_challenge(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    browser_urls: list[str] = []
    challenge = (FIXTURES / "imdb_companycredits_waf_challenge.html").read_text(encoding="utf-8")

    def source_handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/title/tt1375666/companycredits/":
            return httpx.Response(202, text=challenge)
        return httpx.Response(404, text="missing")

    def browser_reader(url: str) -> tuple[str | None, str | None]:
        browser_urls.append(url)
        return challenge, None

    monkeypatch.setattr("snitt_client.create_sources.read_companycredits_with_browser", browser_reader)
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(source_handler),
    )
    with client:
        plan = client.plan_create_sheet(kind="english", imdb_id="tt1375666")
        assert plan.fields["book[publisher]"] == ""
        assert "challenge or captcha" in plan.empty["book[publisher]"]
        assert "Gyártó left empty" in plan.empty["book[publisher]"]
        assert plan.sources["imdb"]["url"] == "https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"
        assert plan.sources["imdb"]["browser_read"] is True
        assert plan.sources["imdb"]["production_companies"] == []
    assert seen == ["https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"]
    assert browser_urls == ["https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"]


def test_english_plan_fills_gyarto_from_background_browser_production_companies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    challenge = (FIXTURES / "imdb_companycredits_waf_challenge.html").read_text(encoding="utf-8")
    readable = (FIXTURES / "imdb_companycredits_readable_fragment.html").read_text(encoding="utf-8")
    browser_urls: list[str] = []

    def source_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/title/tt1375666/companycredits/":
            assert str(request.url) == "https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"
            return httpx.Response(202, text=challenge)
        return httpx.Response(404, text="missing")

    def browser_reader(url: str) -> tuple[str | None, str | None]:
        browser_urls.append(url)
        return readable, None

    monkeypatch.setattr("snitt_client.create_sources.read_companycredits_with_browser", browser_reader)
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(source_handler),
    )
    with client:
        plan = client.plan_create_sheet(kind="english", imdb_id="tt1375666")
        assert plan.fields["book[publisher]"] == "Sample Studio, Sample Pictures"
        assert "Sample Distributor" not in plan.fields["book[publisher]"]
        assert plan.filled_from["book[publisher]"] == (
            "IMDb tt1375666 Company Credits / Production Companies (background browser)"
        )
        assert plan.sources["imdb"]["browser_read"] is True
        assert plan.sources["imdb"]["production_companies"] == ["Sample Studio", "Sample Pictures"]
    assert browser_urls == ["https://www.imdb.com/title/tt1375666/companycredits/?ref_=tt_dt_cmpy"]


def test_english_plan_fills_gyarto_from_readable_production_companies() -> None:
    def source_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/title/tt1375666/companycredits/":
            html = (FIXTURES / "imdb_companycredits_readable_fragment.html").read_text(encoding="utf-8")
            return httpx.Response(200, text=html)
        return httpx.Response(404, text="missing")

    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(source_handler),
    )
    with client:
        plan = client.plan_create_sheet(kind="english", imdb_id="https://www.imdb.com/title/tt1375666/")
        assert plan.fields["book[publisher]"] == "Sample Studio, Sample Pictures"
        assert "Sample Distributor" not in plan.fields["book[publisher]"]
        assert plan.filled_from["book[publisher]"] == "IMDb tt1375666 Company Credits / Production Companies"
        assert plan.sources["imdb"]["readable"] is True
        assert plan.sources["imdb"]["browser_read"] is False
        assert plan.sources["imdb"]["url"].endswith("/companycredits/?ref_=tt_dt_cmpy")


def test_a_comma_inside_a_producer_name_is_escaped() -> None:
    names = ["Wit Studio", "Példa, Inc."]
    assert join_producers(names) == r"Wit Studio, Példa\, Inc."
    assert split_producers(join_producers(names)) == names
    with _mal_client(">Wit Studio<", ">Példa, Inc.<") as client:
        assert client.plan_create_sheet(kind="anime", mal_id=16498).fields["book[publisher]"] == r"Példa\, Inc."


def test_english_titles_are_all_listed_once() -> None:
    with _client() as client:
        plan = client.plan_create_sheet(kind="anime", mal_id=16498, english_titles=["AoT: The Series", "attack on titan", "Shingeki no Kyojin"])
        assert plan.fields["book[english_title]"] == "Attack on Titan, AoT: The Series"
        assert plan.fields["book[original_title]"] == "進撃の巨人"
        assert any("AoT, SnK" in note and "english_titles" in note for note in plan.notes)


@pytest.mark.parametrize("english_title", ["Attack on Titan", "AoT: The Series"])
def test_create_search_uses_every_english_title(english_title: str) -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/kereses":
            return _snitt_handler(request)
        queries.append(request.url.params["q"])
        hit = f'<a class="book_selector" href="/filmek/x">{english_title} (2013)</a>' if queries[-1] == english_title else ""
        return httpx.Response(200, text=f'<div id="content">{hit}</div>')

    with SnittClient(
        cookie_header="browser=test", transport=httpx.MockTransport(handler), source_transport=httpx.MockTransport(_source_handler),
    ) as client:
        plan = client.plan_create_sheet(kind="anime", mal_id=16498, english_titles=["AoT: The Series"])
        with pytest.raises(SnittClientError, match="found existing sheet"):
            client.apply_create_sheet(plan, allow_save=True)


def test_an_asian_work_without_a_full_premiere_date_is_not_created() -> None:
    with _mal_client("Apr 7, 2013 to Sep 29, 2013", "2027 to ?") as client:
        plan = client.plan_create_sheet(kind="anime", mal_id=16498)
        assert plan.apply_allowed is False
        with pytest.raises(SnittClientError, match="full premiere date"):
            client.apply_create_sheet(plan, allow_save=True)
