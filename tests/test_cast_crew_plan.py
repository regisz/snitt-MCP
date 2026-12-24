# -*- coding: utf-8 -*-
"""Fixture tests for crew/cast write dry-run plans and apply refusal (no live POST)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from snitt_client.client import (
    CAST_APPLY_REFUSED,
    EPISODES_APPLY_REFUSED,
    MAIN_CAST_APPLY_REFUSED,
    MASS_CAST_APPLY_REFUSED,
    VOICES_APPLY_REFUSED,
    SnittClient,
    SnittClientError,
)
from snitt_client.parse import (
    mass_actors_field_names,
    parse_contribution_form_html,
    parse_edit_episodes_form_html,
    parse_edit_voices_form_html,
    parse_main_cast_form_html,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        raise AssertionError(f"Unexpected write in cast/crew plan test: {request.method} {request.url.path}")
    path = request.url.path
    files = {
        "/filmek/nyarido-szamitas": "sheet_nyarido_cast_crew_fragment.html",
        "/filmek/nyarido-szamitas/fobb-szereplok-megadasa": "form_main_cast_nyarido_fragment.html",
        "/filmek/nyarido-szamitas/mass_actors_form": "form_mass_actors_nyarido_fragment.html",
        "/kozremukodesek/1063350/edit_voices": "form_edit_voices_1063350_fragment.html",
        "/kozremukodesek/1063350/edit_episodes": "form_edit_episodes_1063350_fragment.html",
        "/kozremukodesek/1063340/szerkesztes": "form_edit_crew_1063340_fragment.html",
        "/kereses": "kereses_hanae_natsuki_fragment.html",
    }
    if path == "/filmek/nyarido-szamitas/kozremukodesek/uj":
        name = (
            "form_crew_nyarido_fragment.html"
            if request.url.params.get("contribution[is_crew]") == "true"
            else "form_cast_nyarido_fragment.html"
        )
        return httpx.Response(200, text=(FIXTURES / name).read_text(encoding="utf-8"))
    if path == "/api/authors_with_names_and_birthdays_deathdays.json":
        return httpx.Response(
            200, text=(FIXTURES / "authors_hanae_natsuki.json").read_text(encoding="utf-8"),
            headers={"content-type": "application/json"},
        )
    if path in files:
        return httpx.Response(200, text=(FIXTURES / files[path]).read_text(encoding="utf-8"))
    return httpx.Response(404, text="missing")


def test_parse_known_crew_and_cast_form_fields() -> None:
    crew = parse_contribution_form_html(
        (FIXTURES / "form_crew_nyarido_fragment.html").read_text(encoding="utf-8"), slug="nyarido-szamitas", crew=True,
    )
    assert crew.path == "/filmek/nyarido-szamitas/kozremukodesek"
    assert crew.fields["contribution[is_crew]"] == "1"
    assert crew.fields["contribution[name]"] == ""
    assert "contribution[job]" in crew.fields
    assert crew.fields["commit"] == "Hozzáadás"
    assert "rendező" in crew.job_choices
    assert "casting" in crew.job_choices
    cast = parse_contribution_form_html(
        (FIXTURES / "form_cast_nyarido_fragment.html").read_text(encoding="utf-8"), slug="nyarido-szamitas", crew=False,
    )
    assert cast.fields["contribution[is_crew]"] == "0"
    assert "contribution[role]" in cast.fields
    assert cast.fields["commit"] == "Hozzáadás"


def test_parse_voices_episodes_main_and_empty_mass_fields() -> None:
    voices = parse_edit_voices_form_html(
        (FIXTURES / "form_edit_voices_1063350_fragment.html").read_text(encoding="utf-8"), contribution_id=1063350,
    )
    assert voices.path == "/kozremukodesek/1063350/update_voices"
    assert voices.fields["_method"] == "patch"
    assert "contribution[voice_author_tokens]" in voices.fields
    assert voices.fields["commit"] == "Mentés"
    episodes = parse_edit_episodes_form_html(
        (FIXTURES / "form_edit_episodes_1063350_fragment.html").read_text(encoding="utf-8"), contribution_id=1063350,
    )
    assert episodes.path == "/kozremukodesek/1063350/update_episodes"
    assert "contribution[episodes_pattern]" in episodes.fields
    rows = parse_main_cast_form_html(
        (FIXTURES / "form_main_cast_nyarido_fragment.html").read_text(encoding="utf-8"), slug="nyarido-szamitas",
    )
    assert rows[0]["contribution_id"] == 1063350
    assert rows[0]["path"] == "/kozremukodesek/1063350/set_main"
    assert rows[0]["method"] == "patch"
    assert mass_actors_field_names((FIXTURES / "form_mass_actors_nyarido_fragment.html").read_text(encoding="utf-8")) == ()


def test_plan_reads_form_fields_and_apply_refuses() -> None:
    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(_handler)) as client:
        crew = client.plan_add_crew("nyarido-szamitas", "Watanabe Ayumu", "Rendező")
        assert crew.fields["contribution[name]"] == "Watanabe Ayumu"
        assert crew.fields["contribution[job]"] == "rendező"
        assert crew.already_present is True
        assert crew.apply_allowed is False
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_add_crew(crew, allow_save=False)
        with pytest.raises(SnittClientError, match="already on the sheet"):
            client.apply_add_crew(crew, allow_save=True)
        cast = client.plan_add_cast("nyarido-szamitas", "Hanae Natsuki", "Ajiro Shinpei (hang)")
        assert cast.fields["contribution[role]"] == "Ajiro Shinpei (hang)"
        assert cast.already_present is True
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_add_cast(cast, allow_save=False)
        with pytest.raises(SnittClientError, match="Hozzáadás"):
            client.apply_add_cast(cast, allow_save=True)
        voices = client.plan_set_cast_voices(1063350, ["Hanae Natsuki"])
        assert voices.fields["contribution[voice_author_tokens]"] == ""
        assert voices.path.endswith("/update_voices")
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_set_cast_voices(voices, allow_save=False)
        with pytest.raises(SnittClientError, match="Mentés"):
            client.apply_set_cast_voices(voices, allow_save=True)
        main = client.plan_set_main_cast("nyarido-szamitas", 1063350)
        assert main.path == "/kozremukodesek/1063350/set_main"
        assert main.method == "patch"
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_set_main_cast(main, allow_save=False)
        with pytest.raises(SnittClientError, match="set_main"):
            client.apply_set_main_cast(main, allow_save=True)
        episodes = client.plan_set_cast_episodes(1063350, "s01")
        assert episodes.fields["contribution[episodes_pattern]"] == "s01"
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_set_cast_episodes(episodes, allow_save=False)
        with pytest.raises(SnittClientError, match="Mentés"):
            client.apply_set_cast_episodes(episodes, allow_save=True)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_add_cast_mass("nyarido-szamitas", allow_save=False)
        with pytest.raises(SnittClientError, match="#fields"):
            client.apply_add_cast_mass("nyarido-szamitas", allow_save=True)
        assert CAST_APPLY_REFUSED and VOICES_APPLY_REFUSED
        assert MAIN_CAST_APPLY_REFUSED and EPISODES_APPLY_REFUSED and MASS_CAST_APPLY_REFUSED


def test_apply_add_crew_posts_sampled_fields_and_returns_crew() -> None:
    posted: dict[str, str] = {}
    headers_seen: dict[str, str] = {}
    sheet_html = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    after_html = sheet_html.replace(
        '<div class="paragraph"><strong>Rendező</strong><div class="clearer contribution_1063340">'
        '<a href="/muveszek/watanabe-ayumu">Watanabe Ayumu</a></div></div>',
        '<div class="paragraph"><strong>Rendező</strong><div class="clearer contribution_1063340">'
        '<a href="/muveszek/watanabe-ayumu">Watanabe Ayumu</a></div>'
        '<div class="clearer contribution_1892783"><a href="/muveszek/example-crew">Example Crew</a></div></div>',
    )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if path != "/filmek/nyarido-szamitas/kozremukodesek":
                raise AssertionError(f"Unexpected POST {path}")
            posted.update(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            headers_seen["accept"] = request.headers.get("accept", "")
            headers_seen["x-requested-with"] = request.headers.get("x-requested-with", "")
            headers_seen["csrf_present"] = "yes" if request.headers.get("x-csrf-token") else "no"
            return httpx.Response(200, text="modalbox.reloadParent()", headers={"content-type": "text/javascript; charset=utf-8"})
        if path == "/filmek/nyarido-szamitas":
            html = after_html if posted else sheet_html
            return httpx.Response(200, text=html)
        if path == "/filmek/nyarido-szamitas/kozremukodesek/uj":
            return httpx.Response(200, text=(FIXTURES / "form_crew_nyarido_fragment.html").read_text(encoding="utf-8"))
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_add_crew("nyarido-szamitas", "Example Crew", "rendező")
        assert plan.already_present is False
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_add_crew(plan, allow_save=False)
        assert posted == {}
        result = client.apply_add_crew(plan, allow_save=True)
    assert posted == {
        "utf8": "✓",
        "contribution[is_crew]": "1",
        "contribution[name]": "Example Crew",
        "contribution[job]": "rendező",
        "commit": "Hozzáadás",
    }
    assert headers_seen["accept"].startswith("text/javascript")
    assert headers_seen["x-requested-with"] == "XMLHttpRequest"
    assert headers_seen["csrf_present"] == "yes"
    assert "TEST_CSRF_TOKEN" not in result.response_body
    assert result.ok is True
    assert result.verified is True
    names = [row["name"] for row in result.verify_details["crew"]]
    assert "Example Crew" in names
    assert result.verify_details["matched"][0]["contribution_id"] == 1892783
    assert result.verify_details["matched"][0]["role"] == "Rendező"


def test_plan_delete_crew_reads_sampled_torles_control() -> None:
    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(_handler)) as client:
        plan = client.plan_delete_crew("nyarido-szamitas", 1063340)
        assert plan.kind == "delete_crew"
        assert plan.method == "POST"
        assert plan.path == "/kozremukodesek/1063340"
        assert plan.fields == {"_method": "delete"}
        assert plan.slug == "nyarido-szamitas"
        assert any("Biztosan törlöd?" in note for note in plan.notes)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_delete_crew(plan, allow_save=False)
        with pytest.raises(SnittClientError, match="not on the crew list"):
            client.plan_delete_crew("nyarido-szamitas", 1063350)


def test_apply_delete_crew_posts_sampled_method_and_returns_crew() -> None:
    posted: dict[str, str] = {}
    headers_seen: dict[str, str] = {}
    sheet_html = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    after_html = sheet_html.replace(
        '<div class="paragraph"><strong>Rendező</strong><div class="clearer contribution_1063340">'
        '<a href="/muveszek/watanabe-ayumu">Watanabe Ayumu</a></div></div>',
        '<div class="paragraph"><strong>Rendező</strong></div>',
    )
    expected_body = "$('.contribution_1063340').fadeOut(500, function(){$('.contribution_1063340').remove()});"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if path != "/kozremukodesek/1063340":
                raise AssertionError(f"Unexpected POST {path}")
            posted.update(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            headers_seen["accept"] = request.headers.get("accept", "")
            headers_seen["x-requested-with"] = request.headers.get("x-requested-with", "")
            headers_seen["csrf_present"] = "yes" if request.headers.get("x-csrf-token") else "no"
            return httpx.Response(200, text=expected_body, headers={"content-type": "text/javascript; charset=utf-8"})
        if path == "/filmek/nyarido-szamitas":
            html = after_html if posted else sheet_html
            return httpx.Response(200, text=html)
        if path == "/kozremukodesek/1063340/szerkesztes":
            return httpx.Response(200, text=(FIXTURES / "form_edit_crew_1063340_fragment.html").read_text(encoding="utf-8"))
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_delete_crew("nyarido-szamitas", 1063340)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_delete_crew(plan, allow_save=False)
        assert posted == {}
        result = client.apply_delete_crew(plan, allow_save=True)
    assert posted == {"_method": "delete"}
    assert headers_seen["accept"].startswith("text/javascript")
    assert headers_seen["x-requested-with"] == "XMLHttpRequest"
    assert headers_seen["csrf_present"] == "yes"
    assert "TEST_CSRF_TOKEN" not in result.response_body
    assert result.ok is True
    assert result.verified is True
    ids = [row["contribution_id"] for row in result.verify_details["crew"]]
    assert 1063340 not in ids
    assert 982908 in ids
    assert result.verify_details["still_present"] is False
    assert result.verify_details["other_crew_ids_kept"] is True
