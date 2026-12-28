# -*- coding: utf-8 -*-
"""Unit tests for the Snitt stdio MCP adapter (fixture HTTP only; no live POST)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from snitt_client.client import SnittClient
from snitt_client.mcp_server import TOOL_NAMES, create_mcp, list_tool_names

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture_factory() -> SnittClient:
    html = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    genres = (FIXTURES / "genres_thriller.json").read_text(encoding="utf-8")
    genres_a = (FIXTURES / "genres_a.json").read_text(encoding="utf-8")
    open_tags = json.dumps([{"id": 42, "name": "politika"}])
    open_tags_harc = (FIXTURES / "open_tags_harc.json").read_text(encoding="utf-8")
    linkek = (FIXTURES / "linkek_nyarido_fragment.html").read_text(encoding="utf-8")
    leirasok = (FIXTURES / "leirasok_nyarido_fragment.html").read_text(encoding="utf-8")
    szerkesztes = (FIXTURES / "szerkesztes_streaming_nyarido_fragment.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            raise AssertionError(f"Unexpected live POST in MCP unit test: {path}")
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=html)
        if path == "/filmek/nyarido-szamitas/leirasok":
            return httpx.Response(200, text=leirasok)
        if path == "/filmek/nyarido-szamitas/linkek":
            return httpx.Response(200, text=linkek)
        if path == "/filmek/nyarido-szamitas/szerkesztes":
            return httpx.Response(200, text=szerkesztes)
        if path == "/api/genres_with_names.json":
            query = request.url.params.get("q", "")
            body = genres_a if query == "a" else genres
            return httpx.Response(200, text=body, headers={"content-type": "application/json"})
        if path == "/api/open_tags_with_names.json":
            query = request.url.params.get("q", "")
            body = open_tags_harc if query.startswith("har") else open_tags
            return httpx.Response(200, text=body, headers={"content-type": "application/json"})
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def _cast_crew_fixture_factory() -> SnittClient:
    sheet = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    contribution = (FIXTURES / "kozremukodes_1063350_fragment.html").read_text(encoding="utf-8")
    artist = (FIXTURES / "muvesz_hanae_natsuki_fragment.html").read_text(encoding="utf-8")
    search = (FIXTURES / "kereses_hanae_natsuki_fragment.html").read_text(encoding="utf-8")
    authors = (FIXTURES / "authors_hanae_natsuki.json").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            raise AssertionError(f"Unexpected live POST in MCP unit test: {path}")
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=sheet)
        if path == "/kozremukodesek/1063350":
            return httpx.Response(200, text=contribution)
        if path == "/kozremukodesek/1063340/szerkesztes":
            return httpx.Response(200, text=(FIXTURES / "form_edit_crew_1063340_fragment.html").read_text(encoding="utf-8"))
        if path == "/muveszek/hanae-natsuki":
            return httpx.Response(200, text=artist)
        if path == "/kereses":
            return httpx.Response(200, text=search)
        if path == "/api/authors_with_names_and_birthdays_deathdays.json":
            return httpx.Response(200, text=authors, headers={"content-type": "application/json"})
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def _call(mcp, name: str, arguments: dict) -> dict:
    result = asyncio.run(mcp._tool_manager.call_tool(name, arguments))
    assert isinstance(result, dict)
    return result


def test_crew_job_rule_is_in_initialize_and_tool_descriptions() -> None:
    """Another chat must see the crew job rule without this Project conversation."""
    from snitt_client.mcp_server import SHEET_RULE_CREW

    mcp = create_mcp(client_factory=_fixture_factory)
    assert SHEET_RULE_CREW in (mcp.instructions or "")
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in ("snitt_plan_add_crew", "snitt_apply_add_crew"):
        description = tools[name].description or ""
        assert "Crew job must be one of these form values" in description
        assert "Editing → vágó" in description
        assert "Skip a MAL role that maps to more than one job or to none" in description
        assert "Snitt stored name order wins" in description
        assert "family name first without a comma" in description


def test_gyarto_rule_is_in_initialize_and_create_repair_descriptions() -> None:
    """Another chat must see the Gyártó source rule and the IMDb Company Credits URL."""
    from snitt_client.mcp_server import SHEET_RULE_GYARTO

    mcp = create_mcp(client_factory=_fixture_factory)
    assert SHEET_RULE_GYARTO in (mcp.instructions or "")
    assert "background browser" in (mcp.instructions or "")
    assert "challenge or captcha" in (mcp.instructions or "")
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in (
        "snitt_plan_create_sheet",
        "snitt_apply_create_sheet",
        "snitt_plan_repair",
        "snitt_apply_repair",
        "snitt_plan_full_create",
        "snitt_apply_full_create",
    ):
        description = tools[name].description or ""
        assert "Anime Gyártó is the MAL studios list" in description
        assert "IMDb Production Companies" in description
        assert "companycredits/?ref_=tt_dt_cmpy#production" in description
        assert "https://www.imdb.com/title/<id>/companycredits/?ref_=tt_dt_cmpy" in description
        assert "background browser" in description
        assert "challenge or captcha" in description
        assert "Do not copy MAL producers or OMDb Production" in description


def test_locked_field_rule_is_in_initialize_and_repair_full_create_descriptions() -> None:
    """Another chat must see that a filled field missing from the edit form is locked, not a hard error."""
    from snitt_client.mcp_server import SHEET_RULE_LOCKED

    mcp = create_mcp(client_factory=_fixture_factory)
    assert SHEET_RULE_LOCKED in (mcp.instructions or "")
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in (
        "snitt_plan_repair",
        "snitt_apply_repair",
        "snitt_plan_full_create",
        "snitt_apply_full_create",
    ):
        description = tools[name].description or ""
        assert "filled field missing from form.edit_book is locked" in description
        assert "does not treat the missing form field as a hard error" in description
        assert "Repair does not submit hibajavitas" in description
        assert "An empty field still on the form can still be planned" in description


def test_book_mentes_rule_is_in_repair_and_full_create_descriptions() -> None:
    """Another chat must see that apply posts the sampled Mentés only for fields still on the form."""
    from snitt_client.mcp_server import SHEET_RULE_BOOK_MENTES

    mcp = create_mcp(client_factory=_fixture_factory)
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in (
        "snitt_plan_repair",
        "snitt_apply_repair",
        "snitt_plan_full_create",
        "snitt_apply_full_create",
    ):
        description = tools[name].description or ""
        assert SHEET_RULE_BOOK_MENTES in description
        assert "only when allow_save is true" in description
        assert "only for fields still present on the form" in description
        assert "Locked fields absent from the form are not posted" in description


def test_crew_delete_rule_is_in_initialize_and_tool_descriptions() -> None:
    """Another chat must see the crew delete rule without this Project conversation."""
    from snitt_client.mcp_server import SHEET_RULE_CREW_DELETE

    mcp = create_mcp(client_factory=_fixture_factory)
    assert SHEET_RULE_CREW_DELETE in (mcp.instructions or "")
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in ("snitt_plan_delete_crew", "snitt_apply_delete_crew"):
        description = tools[name].description or ""
        assert "POST /kozremukodesek/<id>" in description
        assert "_method=delete" in description
        assert "Biztosan törlöd?" in description
        assert "Refuse without allow_save" in description
        assert "delete only that contribution id" in description
        assert "re-fetch the sheet crew list" in description
        assert "Do not store or log cookies or the token" in description


def test_cast_rule_is_in_initialize_and_tool_descriptions() -> None:
    """Another chat must see the cast query, create, edit, and delete rule without this Project conversation."""
    from snitt_client.mcp_server import SHEET_RULE_CAST

    mcp = create_mcp(client_factory=_fixture_factory)
    assert SHEET_RULE_CAST in (mcp.instructions or "")
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in (
        "snitt_list_cast",
        "snitt_plan_add_cast",
        "snitt_apply_add_cast",
        "snitt_plan_edit_cast",
        "snitt_apply_edit_cast",
        "snitt_plan_delete_cast",
        "snitt_apply_delete_cast",
    ):
        description = tools[name].description or ""
        assert SHEET_RULE_CAST in description
        assert "Stored Snitt order wins" in description
        assert "not editable, not a command error" in description
        assert "Do not invent a delete endpoint" in description
        assert "Apply refuses without allow_save" in description
        assert "Apply-add-cast POSTs the sampled Hozzáadás only when allow_save is true" in description
        assert "only the sampled fields" in description


def test_registered_tool_names_match_contract() -> None:
    names = list_tool_names(create_mcp(client_factory=_fixture_factory))
    assert set(TOOL_NAMES).issubset(set(names))
    assert names == sorted(TOOL_NAMES)


def test_read_only_tools_advertise_read_only_hint() -> None:
    """list_/fetch_/resolve_/verify_* tools set readOnlyHint; apply_* do not."""
    mcp = create_mcp(client_factory=_fixture_factory)
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    read_only_prefixes = ("snitt_list_", "snitt_fetch_", "snitt_resolve_", "snitt_verify_")
    for name, tool in tools.items():
        annotations = tool.annotations
        read_only = bool(annotations and annotations.readOnlyHint)
        if name.startswith(read_only_prefixes):
            assert read_only, name
        elif name.startswith("snitt_apply_"):
            assert not read_only, name


def test_fetch_and_plan_genre_via_mcp_tools() -> None:
    mcp = create_mcp(client_factory=_fixture_factory)
    fetched = _call(mcp, "snitt_fetch_sheet", {"slug": "nyarido-szamitas"})
    assert fetched["ok"] is True
    assert fetched["sheet"]["slug"] == "nyarido-szamitas"
    assert fetched["sheet"]["csrf_token_present"] is True

    plan = _call(mcp, "snitt_plan_add_genre", {"slug": "nyarido-szamitas", "name": "thriller"})
    assert plan["ok"] is True
    assert plan["dry_run"] is True
    assert plan["plan"]["fields"]["tagging[tag_id]"] == "84"
    assert plan["plan"]["fields"]["commit"] == "Hozzáadás"


def test_apply_tools_refuse_without_allow_save() -> None:
    mcp = create_mcp(client_factory=_fixture_factory)
    for tool_name, args in (
        ("snitt_apply_tag", {"slug": "nyarido-szamitas", "name": "politika"}),
        ("snitt_apply_genre", {"slug": "nyarido-szamitas", "name": "thriller"}),
        ("snitt_apply_description", {"slug": "nyarido-szamitas", "text": "példa"}),
        ("snitt_apply_link", {"slug": "nyarido-szamitas", "url": "https://example.com/x"}),
        ("snitt_apply_update_link", {"link_id": 1, "title": "Wikipedia"}),
        ("snitt_apply_update_episode", {"episode_id": 1, "english_title": "Example"}),
        ("snitt_apply_streaming", {"slug": "nyarido-szamitas", "service_name": "Netflix"}),
        ("snitt_apply_trailer", {"slug": "nyarido-szamitas", "url": "https://youtu.be/8Eg-BaDX85s", "voice": "japán"}),
        ("snitt_apply_delete_trailer", {"slug": "nyarido-szamitas", "trailer_id": 38705}),
        ("snitt_apply_mark_watched", {"slug": "nyarido-szamitas"}),
        ("snitt_apply_favorite", {"slug": "nyarido-szamitas", "want_favorite": True}),
        ("snitt_apply_set_rating", {"slug": "nyarido-szamitas", "stars": 7}),
        ("snitt_apply_review", {"slug": "nyarido-szamitas", "text": "példa"}),
        ("snitt_apply_delete_watching", {"watching_id": 1}),
        ("snitt_apply_delete_review", {"review_id": 1}),
        ("snitt_apply_create_sheet", {"kind": "anime", "mal_id": 5114}),
        ("snitt_apply_poster", {"slug": "tonikaku-kawaii-joshikou-hen-2023"}),
        ("snitt_apply_full_create", {"kind": "anime", "mal_id": 55651}),
        ("snitt_apply_repair", {"slug": "tonikaku-kawaii-joshikou-hen-2023", "mal_id": 55651}),
        ("snitt_apply_add_crew", {"slug": "nyarido-szamitas", "name": "Example", "job": "rendező"}),
        ("snitt_apply_delete_crew", {"slug": "nyarido-szamitas", "contribution_id": 1063340}),
        ("snitt_apply_add_cast", {"slug": "nyarido-szamitas", "name": "Example", "role": "szerep"}),
        ("snitt_apply_edit_cast", {"slug": "nyarido-szamitas", "contribution_id": 1063350, "role": "szerep"}),
        ("snitt_apply_delete_cast", {"slug": "nyarido-szamitas", "contribution_id": 1063350}),
        ("snitt_apply_add_cast_mass", {"slug": "nyarido-szamitas"}),
        ("snitt_apply_set_cast_voices", {"contribution_id": 1063350, "voices": ["Example"]}),
        ("snitt_apply_set_main_cast", {"slug": "nyarido-szamitas", "contribution_id": 1063350}),
        ("snitt_apply_set_cast_episodes", {"contribution_id": 1063350, "pattern": "s01"}),
    ):
        result = _call(mcp, tool_name, args)
        assert result["ok"] is False
        assert "allow_save" in result["error"]


def test_verify_sheet_checks_expected_tag() -> None:
    mcp = create_mcp(client_factory=_fixture_factory)
    present = _call(mcp, "snitt_verify_sheet", {"slug": "nyarido-szamitas", "expected_tag": "anime"})
    assert present["ok"] is True
    assert present["expected_tag_present"] is True

    missing = _call(mcp, "snitt_verify_sheet", {"slug": "nyarido-szamitas", "expected_tag": "thriller"})
    assert missing["ok"] is False
    assert missing["expected_tag_present"] is False


def test_session_not_accepted_as_tool_argument() -> None:
    mcp = create_mcp(client_factory=_fixture_factory)
    tool = mcp._tool_manager.get_tool("snitt_fetch_sheet")
    assert tool is not None
    props = tool.parameters.get("properties", {})
    assert "cookie" not in props
    assert "session" not in props
    assert "SNITT_COOKIE" not in props


def test_tag_catalog_rule_is_in_initialize_and_tool_descriptions() -> None:
    """Another chat must see that tag lookup reads the saved catalog, including warning tags."""
    from snitt_client.mcp_server import SHEET_RULE_TAGS

    mcp = create_mcp(client_factory=_fixture_factory)
    assert SHEET_RULE_TAGS in (mcp.instructions or "")
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in ("snitt_resolve_tag", "snitt_list_tags", "snitt_plan_add_tag", "snitt_apply_tag", "snitt_plan_add_warning", "snitt_apply_warning"):
        description = tools[name].description or ""
        assert SHEET_RULE_TAGS in description
        assert "https://snitt.hu/cimkek/osszes" in description
        assert "https://snitt.hu/cimkek/figyelmezteto" in description
        assert "snitt_apply_warning" in description


def test_list_tags_and_genres_via_mcp_tools() -> None:
    mcp = create_mcp(client_factory=_fixture_factory)
    tags = _call(mcp, "snitt_list_tags", {"q": "harc"})
    assert tags["ok"] is True
    names = {item["name"] for item in tags["tags"]}
    assert "harc" in names
    assert "harcművészet" in names
    three_d = _call(mcp, "snitt_resolve_tag", {"name": "3D"})
    assert three_d["ok"] is True
    assert three_d["tag"]["name"] == "3D"
    assert three_d["tag"]["note"]
    warning = _call(mcp, "snitt_resolve_tag", {"name": "meztelenség"})
    assert warning["ok"] is True
    assert warning["tag"]["name"] == "meztelenség"
    assert "warning" in warning["tag"]["kinds"]

    genres = _call(mcp, "snitt_list_genres", {"q": "a"})
    assert genres["ok"] is True
    assert genres["count"] == 5
    assert "akció" in {item["name"] for item in genres["genres"]}

    empty = _call(mcp, "snitt_list_tags", {"q": "  "})
    assert empty["ok"] is False
    assert "non-empty q" in empty["error"]


def test_list_and_plan_links_streaming_via_mcp() -> None:
    mcp = create_mcp(client_factory=_fixture_factory)
    descriptions = _call(mcp, "snitt_list_descriptions", {"slug": "nyarido-szamitas"})
    assert descriptions["ok"] is True
    assert descriptions["count"] == 2
    assert descriptions["descriptions"][0]["description_id"] == 55221
    assert descriptions["descriptions"][1]["text"].startswith("Davion tapasztalt sárkánylovag")
    links = _call(mcp, "snitt_list_links", {"slug": "nyarido-szamitas"})
    assert links["ok"] is True
    assert links["count"] == 3
    streaming = _call(mcp, "snitt_list_streaming", {"slug": "nyarido-szamitas"})
    assert streaming["ok"] is True
    assert any(item["name"] == "Netflix" and item["service_id"] == 3 for item in streaming["streaming"])
    plan_link = _call(mcp, "snitt_plan_add_link", {"slug": "nyarido-szamitas", "url": "https://example.com/ok"})
    assert plan_link["ok"] is True and plan_link["dry_run"] is True
    assert plan_link["plan"]["path"].endswith("/linkek/add")
    plan_stream = _call(mcp, "snitt_plan_add_streaming", {"slug": "nyarido-szamitas", "service_name": "Netflix"})
    assert plan_stream["ok"] is True
    assert plan_stream["plan"]["path"] == "/filmek/nyarido-szamitas/streaming?service=3"


def test_list_crew_cast_and_artist_reads_via_mcp() -> None:
    mcp = create_mcp(client_factory=_cast_crew_fixture_factory)
    crew = _call(mcp, "snitt_list_crew", {"slug": "nyarido-szamitas"})
    assert crew["ok"] is True
    assert crew["count"] == 7
    assert crew["crew"][0]["name"] == "Tanaka Yasunori"
    assert crew["crew"][1]["role"] == "Rendező"
    cast = _call(mcp, "snitt_list_cast", {"slug": "nyarido-szamitas"})
    assert cast["ok"] is True
    assert cast["count"] == 11
    assert cast["cast"][0]["actor_name"] == "Hanae Natsuki"
    assert cast["cast"][0]["role"] == "Ajiro Shinpei (hang)"
    contribution = _call(mcp, "snitt_fetch_contribution", {"contribution_id": 1063350})
    assert contribution["ok"] is True
    assert contribution["contribution"]["film_slug"] == "nyarido-szamitas"
    artist = _call(mcp, "snitt_fetch_artist", {"slug": "hanae-natsuki"})
    assert artist["ok"] is True
    assert artist["artist"]["nationality"] == "japán"
    found = _call(mcp, "snitt_search_artists", {"q": "Hanae Natsuki"})
    assert found["ok"] is True
    assert found["search_hits"][0]["slug"] == "hanae-natsuki"
    assert found["api_matches"][0]["artist_id"] == 31252
    empty = _call(mcp, "snitt_search_artists", {"q": "  "})
    assert empty["ok"] is False
    assert "non-empty q" in empty["error"]
    plan_delete = _call(mcp, "snitt_plan_delete_crew", {"slug": "nyarido-szamitas", "contribution_id": 1063340})
    assert plan_delete["ok"] is True
    assert plan_delete["dry_run"] is True
    assert plan_delete["plan"]["path"] == "/kozremukodesek/1063340"
    assert plan_delete["plan"]["fields"] == {"_method": "delete"}
