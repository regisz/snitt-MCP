# -*- coding: utf-8 -*-
"""Fixture tests for sheet parsing and gated dry-run plans (no live POST)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.parse import (
    description_list_contains_text,
    extract_leirasok_ids,
    parse_leirasok_list_html,
    parse_linkek_list_html,
    parse_sheet_html,
    parse_streaming_edit_html,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_sheet_separates_header_and_open_tags() -> None:
    html = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    sheet = parse_sheet_html(html, slug="nyarido-szamitas")
    assert sheet.title.startswith("Nyáridő számítás")
    assert sheet.csrf_token == "TEST_CSRF_TOKEN"
    assert sheet.has_tag_named("anime")
    assert sheet.has_tag_named("időhurok")
    assert {tag.name for tag in sheet.header_tags} >= {"japán", "sorozat", "anime"}
    assert {tag.name for tag in sheet.open_tags} == {"időhurok", "rejtély"}
    assert sheet.has_add_genre_link is True
    assert sheet.description_nav_text == "Leírások 1"
    assert sheet.links_nav_text == "Linkek 4"
    assert sheet.has_add_link_link is True
    assert sheet.has_streaming_named("Disney+")
    assert sheet.streaming[0].service_id == 6


def test_plan_genre_dry_run_uses_verified_fields() -> None:
    html = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    genres = (FIXTURES / "genres_thriller.json").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=html)
        if request.url.path == "/api/genres_with_names.json":
            return httpx.Response(200, text=genres, headers={"content-type": "application/json"})
        return httpx.Response(404, text="missing")

    transport = httpx.MockTransport(handler)
    with SnittClient(cookie_header="browser=test", transport=transport) as client:
        plan = client.plan_add_genre("nyarido-szamitas", "thriller")
        assert plan.kind == "genre"
        assert plan.path == "/filmek/nyarido-szamitas/cimkezesek"
        assert plan.fields["tagging[tag_id]"] == "84"
        assert plan.fields["commit"] == "Hozzáadás"
        assert plan.already_present is False
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_tagging(plan, allow_save=False)


def test_plan_tag_marks_already_present() -> None:
    html = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    payload = json.dumps([{"id": 1, "name": "időhurok"}])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=html)
        if request.url.path == "/api/open_tags_with_names.json":
            return httpx.Response(200, text=payload, headers={"content-type": "application/json"})
        return httpx.Response(404, text="missing")

    transport = httpx.MockTransport(handler)
    with SnittClient(cookie_header="browser=test", transport=transport) as client:
        plan = client.plan_add_tag("nyarido-szamitas", "időhurok")
        assert plan.already_present is True
        with pytest.raises(SnittClientError, match="already present"):
            client.save_tagging(plan, allow_save=True)


def test_description_plan_fields() -> None:
    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(lambda request: httpx.Response(404))) as client:
        plan = client.plan_add_description("dota-a-sarkany-vere", "Davion tapasztalt sárkánylovag")
        assert plan.path == "/filmek/dota-a-sarkany-vere/leirasok"
        assert plan.fields["commit"] == "Mentés"
        assert "description[description]" in plan.fields
        redacted = plan.to_dict()
        assert redacted["fields"]["description[description]"].startswith("[text len=")


def test_list_open_tags_and_genres_use_q_param() -> None:
    open_tags = (FIXTURES / "open_tags_harc.json").read_text(encoding="utf-8")
    genres = (FIXTURES / "genres_a.json").read_text(encoding="utf-8")
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.params.get("q", "")
        seen.append((path, query))
        if path == "/api/open_tags_with_names.json":
            return httpx.Response(200, text=open_tags, headers={"content-type": "application/json"})
        if path == "/api/genres_with_names.json":
            return httpx.Response(200, text=genres, headers={"content-type": "application/json"})
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        tags = client.list_open_tags("  harc  ")
        assert [tag.name for tag in tags] == ["harc", "harcművészet"]
        assert tags[0].tag_id == 295
        genres_list = client.list_genres("a")
        assert len(genres_list) == 5
        assert genres_list[0].name == "akció"
        with pytest.raises(SnittClientError, match="non-empty q"):
            client.list_open_tags("")
        with pytest.raises(SnittClientError, match="non-empty q"):
            client.list_genres("   ")
    assert ("/api/open_tags_with_names.json", "harc") in seen
    assert ("/api/genres_with_names.json", "a") in seen


def test_parse_leirasok_list_fixture() -> None:
    html = (FIXTURES / "leirasok_nyarido_fragment.html").read_text(encoding="utf-8")
    entries = parse_leirasok_list_html(html)
    assert [entry.description_id for entry in entries] == [55221, 82461]
    assert entries[0].username == "Damien_Lambert"
    assert entries[0].path == "/leirasok/55221"
    assert entries[0].created_at == "2022-04-11T09:47:35+02:00"
    assert entries[0].text.startswith("Szülei korai halála után")
    assert entries[1].username == "balage"
    assert entries[1].text.startswith("Davion tapasztalt sárkánylovag")
    assert extract_leirasok_ids(html) == ["/leirasok/55221", "/leirasok/82461"]
    assert description_list_contains_text(html, "Davion tapasztalt sárkánylovag") is True
    empty = parse_leirasok_list_html((FIXTURES / "leirasok_empty_fragment.html").read_text(encoding="utf-8"))
    assert empty == []


def test_list_descriptions_client_uses_leirasok_path() -> None:
    html = (FIXTURES / "leirasok_nyarido_fragment.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/filmek/nyarido-szamitas/leirasok":
            return httpx.Response(200, text=html)
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        entries = client.list_descriptions("nyarido-szamitas")
        assert len(entries) == 2
        assert entries[0].description_id == 55221


def test_parse_linkek_and_streaming_edit_fixtures() -> None:
    links = parse_linkek_list_html((FIXTURES / "linkek_nyarido_fragment.html").read_text(encoding="utf-8"))
    assert [entry.link_id for entry in links] == [62363, 52943, 52942]
    assert links[1].url.startswith("https://anidb.net/")
    services = parse_streaming_edit_html(
        (FIXTURES / "szerkesztes_streaming_nyarido_fragment.html").read_text(encoding="utf-8")
    )
    by_name = {item.name: item for item in services}
    assert by_name["Netflix"].service_id == 3 and by_name["Netflix"].can_add is True
    assert by_name["Disney+"].already_present is True and by_name["Disney+"].can_add is False
    assert by_name["Crunchyroll"].service_id == 12


def test_parse_link_confirm_and_edit_forms() -> None:
    from snitt_client.parse import parse_link_confirm_form, parse_link_edit_form

    confirm = parse_link_confirm_form((FIXTURES / "linkek_confirm_mentes_fragment.html").read_text(encoding="utf-8"))
    assert confirm is not None
    assert confirm["link[title]"] == "The Faraway Paladin - Wikipedia"
    assert confirm["link[link]"].startswith("https://en.wikipedia.org/")
    own = parse_link_edit_form((FIXTURES / "linkek_edit_own_fragment.html").read_text(encoding="utf-8"))
    assert own is not None
    assert own["_method"] == "patch"
    assert own["action"] == "/linkek/102245"
    denied = parse_link_edit_form((FIXTURES / "linkek_edit_denied_fragment.html").read_text(encoding="utf-8"))
    assert denied is None


def test_save_link_prefers_user_title_over_snitt_scrape() -> None:
    from urllib.parse import parse_qsl

    sheet = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    linkek_before = (FIXTURES / "linkek_nyarido_fragment.html").read_text(encoding="utf-8")
    confirm = (FIXTURES / "linkek_confirm_mentes_fragment.html").read_text(encoding="utf-8")
    linkek_after = """<!DOCTYPE html><html><head><meta name="csrf-token" content="TEST_CSRF_TOKEN"/></head><body>
<div class="item link" id="link_99901"><div class="item_content">
<a class="user_selector" href="/tagok/balage">balage</a>
<h3><a class="external" href="https://en.wikipedia.org/wiki/The_Faraway_Paladin">Wikipedia</a></h3>
</div></div>
</body></html>"""
    posts: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            form = dict(parse_qsl(request.content.decode()))
            posts.append((path, form))
            if path.endswith("/linkek/add"):
                return httpx.Response(200, text=confirm)
            if path.endswith("/linkek") and form.get("commit") == "Mentés":
                return httpx.Response(200, text="ok")
            raise AssertionError(f"Unexpected POST {path} {form}")
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=sheet)
        if path == "/filmek/nyarido-szamitas/linkek":
            # after Mentés, list includes the new short title
            return httpx.Response(200, text=linkek_after if posts else linkek_before)
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_add_link(
            "nyarido-szamitas",
            "https://en.wikipedia.org/wiki/The_Faraway_Paladin",
            title="Wikipedia",
        )
        assert plan.title_explicit is True
        result = client.save_link(plan, allow_save=True)
        assert result.ok is True
        assert len(posts) == 2
        assert posts[0][0].endswith("/linkek/add")
        assert posts[1][1]["link[title]"] == "Wikipedia"
        assert posts[1][1]["link[title]"] != "The Faraway Paladin - Wikipedia"
        assert result.verify_details["preferred_title"] == "Wikipedia"
        assert result.verify_details["snitt_suggested_title"] == "The Faraway Paladin - Wikipedia"


def test_plan_update_link_own_vs_denied() -> None:
    own = (FIXTURES / "linkek_edit_own_fragment.html").read_text(encoding="utf-8")
    denied = (FIXTURES / "linkek_edit_denied_fragment.html").read_text(encoding="utf-8")
    sheet = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    posts: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/linkek/102245":
            from urllib.parse import parse_qsl

            posts.append(dict(parse_qsl(request.content.decode())))
            # return updated edit page
            updated = own.replace("The Faraway Paladin - Wikipedia", "Wikipedia")
            return httpx.Response(200, text=updated)
        if path == "/linkek/102245/szerkesztes":
            html = own if not posts else own.replace("The Faraway Paladin - Wikipedia", "Wikipedia")
            return httpx.Response(200, text=html)
        if path == "/linkek/75045/szerkesztes":
            return httpx.Response(200, text=denied)
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=sheet)
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        denied_plan = client.plan_update_link(75045, "MyAnimeList")
        assert denied_plan.editable is False
        with pytest.raises(SnittClientError, match="not editable"):
            client.save_update_link(denied_plan, allow_save=True)
        plan = client.plan_update_link(102245, "Wikipedia")
        assert plan.editable is True
        assert plan.current_title == "The Faraway Paladin - Wikipedia"
        assert plan.fields["_method"] == "patch"
        assert plan.fields["link[title]"] == "Wikipedia"
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_update_link(plan, allow_save=False)
        result = client.save_update_link(plan, allow_save=True)
        assert result.ok is True
        assert posts and posts[0]["link[title]"] == "Wikipedia"
        assert posts[0]["_method"] == "patch"


def test_plan_link_and_streaming_dry_run() -> None:
    sheet = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    linkek = (FIXTURES / "linkek_nyarido_fragment.html").read_text(encoding="utf-8")
    szerkesztes = (FIXTURES / "szerkesztes_streaming_nyarido_fragment.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            raise AssertionError(f"Unexpected POST in dry-run test: {path}")
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=sheet)
        if path == "/filmek/nyarido-szamitas/linkek":
            return httpx.Response(200, text=linkek)
        if path == "/filmek/nyarido-szamitas/szerkesztes":
            return httpx.Response(200, text=szerkesztes)
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        link_plan = client.plan_add_link("nyarido-szamitas", "https://example.com/lawful")
        assert link_plan.path == "/filmek/nyarido-szamitas/linkek/add"
        assert link_plan.fields["link[link]"] == "https://example.com/lawful"
        assert link_plan.fields["commit"] == "Hozzáad"
        assert link_plan.fields["link[title]"] == "example.com"
        assert link_plan.already_present is False
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_link(link_plan, allow_save=False)
        dup = client.plan_add_link("nyarido-szamitas", "https://anidb.net/anime/16033")
        assert dup.already_present is True
        with pytest.raises(SnittClientError, match="already present"):
            client.save_link(dup, allow_save=True)
        streaming_plan = client.plan_add_streaming("nyarido-szamitas", service_name="Netflix")
        assert streaming_plan.service_id == 3
        assert streaming_plan.path == "/filmek/nyarido-szamitas/streaming?service=3"
        assert streaming_plan.fields == {}
        assert streaming_plan.already_present is False
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_streaming(streaming_plan, allow_save=False)
        disney = client.plan_add_streaming("nyarido-szamitas", service_name="Disney+")
        assert disney.already_present is True
        with pytest.raises(SnittClientError, match="already present"):
            client.save_streaming(disney, allow_save=True)
