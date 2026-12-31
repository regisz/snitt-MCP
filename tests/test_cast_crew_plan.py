# -*- coding: utf-8 -*-
"""Fixture tests for crew/cast write dry-run plans and apply refusal (no live POST)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from snitt_client.client import (
    CAST_DELETE_APPLY_REFUSED,
    CAST_EDIT_APPLY_REFUSED,
    CAST_EDIT_REDIRECT,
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
    if path == "/kozremukodesek/1063350/szerkesztes":
        return httpx.Response(200, text=(FIXTURES / "form_edit_cast_1063350_fragment.html").read_text(encoding="utf-8"))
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
        with pytest.raises(SnittClientError, match="already on the sheet"):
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
        assert VOICES_APPLY_REFUSED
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
        if path in {"/kereses", "/api/authors_with_names_and_birthdays_deathdays.json"}:
            return httpx.Response(200, text="[]")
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


def test_apply_add_cast_posts_sampled_fields_and_returns_cast() -> None:
    posted: dict[str, str] = {}
    headers_seen: dict[str, str] = {}
    sheet_html = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    after_html = sheet_html.replace(
        '<div class="small_contribution contribution_1063350">',
        '<div class="small_contribution contribution_1892854"><div class="contribution_name">'
        '<a href="/muveszek/enoki-junya">Enoki Junya</a></div><div class="contribution_role">'
        '<a class="action" href="/kozremukodesek/1892854" rel="modal">Yuzaki Nasa (hang)</a></div>'
        '<div class="contribution_buttons"></div></div><div class="small_contribution contribution_1063350">',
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
            return httpx.Response(200, text=(FIXTURES / "form_cast_nyarido_fragment.html").read_text(encoding="utf-8"))
        if path == "/kereses":
            return httpx.Response(200, text=(FIXTURES / "kereses_hanae_natsuki_fragment.html").read_text(encoding="utf-8"))
        if path == "/api/authors_with_names_and_birthdays_deathdays.json":
            return httpx.Response(
                200, text=(FIXTURES / "authors_hanae_natsuki.json").read_text(encoding="utf-8"),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_add_cast("nyarido-szamitas", "Enoki Junya", "Yuzaki Nasa (hang)")
        assert plan.already_present is False
        assert tuple(plan.fields) == (
            "utf8", "contribution[is_crew]", "contribution[name]", "contribution[role]", "commit",
        )
        assert plan.fields["contribution[is_crew]"] == "0"
        assert plan.fields["commit"] == "Hozzáadás"
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_add_cast(plan, allow_save=False)
        assert posted == {}
        result = client.apply_add_cast(plan, allow_save=True)
    assert posted == {
        "utf8": "✓",
        "contribution[is_crew]": "0",
        "contribution[name]": "Enoki Junya",
        "contribution[role]": "Yuzaki Nasa (hang)",
        "commit": "Hozzáadás",
    }
    assert headers_seen["accept"].startswith("text/javascript")
    assert headers_seen["x-requested-with"] == "XMLHttpRequest"
    assert headers_seen["csrf_present"] == "yes"
    assert "TEST_CSRF_TOKEN" not in result.response_body
    assert result.ok is True
    assert result.verified is True
    names = [row["actor_name"] for row in result.verify_details["cast"]]
    assert "Enoki Junya" in names
    assert result.verify_details["matched"][0]["contribution_id"] == 1892854
    assert result.verify_details["matched"][0]["role"] == "Yuzaki Nasa (hang)"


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


def test_plan_edit_cast_reads_the_gear_mentes_form() -> None:
    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(_handler)) as client:
        plan = client.plan_edit_cast(
            "nyarido-szamitas", 1063350, name="Hanae Natsuki", role="Ajiro Shinpei", voice="Hanae Natsuki",
        )
        assert plan.kind == "edit_cast"
        assert plan.actor_name == "Hanae Natsuki"
        assert plan.editable_fields == ("name", "role", "voice")
        assert plan.not_editable_fields == ()
        assert plan.planned_fields["contribution[role]"] == "Ajiro Shinpei"
        assert plan.planned_fields["contribution[voice_author_tokens]"] == ""
        assert plan.apply_allowed is False
        assert any("GET /kozremukodesek/1063350/szerkesztes" in note for note in plan.notes)
        assert any("commit=Mentés" in note for note in plan.notes)
        assert any("does not submit Mentés" in note for note in plan.notes)
        missing = client.plan_edit_cast("nyarido-szamitas", 1063351, role="Kofune Ushio")
        assert missing.not_editable_fields == ("role",)
        assert any("no Menü gear" in note for note in missing.notes)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_edit_cast(plan, allow_save=False)
        with pytest.raises(SnittClientError, match="role change"):
            client.apply_edit_cast(plan, allow_save=True)
        with pytest.raises(SnittClientError, match="not on the cast list"):
            client.plan_edit_cast("nyarido-szamitas", 1063340, role="rendező")
    assert CAST_EDIT_APPLY_REFUSED
    assert CAST_EDIT_REDIRECT


def test_plan_delete_cast_reads_torles_on_the_gear_form() -> None:
    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(_handler)) as client:
        plan = client.plan_delete_cast("nyarido-szamitas", 1063350)
        assert plan.kind == "delete_cast"
        assert plan.delete_available is True
        assert plan.path == "/kozremukodesek/1063350"
        assert plan.method == "POST"
        assert plan.fields == {"_method": "delete"}
        assert plan.apply_allowed is False
        assert any("Törlés" in note for note in plan.notes)
        missing = client.plan_delete_cast("nyarido-szamitas", 1063351)
        assert missing.delete_available is False
        assert missing.path == ""
        assert any("not available" in note for note in missing.notes)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_delete_cast(plan, allow_save=False)
        with pytest.raises(SnittClientError, match="not on the cast list"):
            client.plan_delete_cast("nyarido-szamitas", 1063340)
    assert CAST_DELETE_APPLY_REFUSED


def test_apply_edit_cast_posts_sampled_role_mentes() -> None:
    posted: dict[str, str] = {}
    headers_seen: dict[str, str] = {}
    form_html = (FIXTURES / "form_edit_cast_1063350_fragment.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if path != "/kozremukodesek/1063350":
                raise AssertionError(f"Unexpected POST {path}")
            posted.update(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            headers_seen["accept"] = request.headers.get("accept", "")
            headers_seen["x-requested-with"] = request.headers.get("x-requested-with", "")
            headers_seen["csrf_present"] = "yes" if request.headers.get("x-csrf-token") else "no"
            return httpx.Response(200, text="modalbox.reloadParent()", headers={"content-type": "text/javascript; charset=utf-8"})
        if path == "/kozremukodesek/1063350/szerkesztes":
            html = form_html.replace("Ajiro Shinpei (hang)", posted.get("contribution[role]", "Ajiro Shinpei (hang)"))
            return httpx.Response(200, text=html)
        return _handler(request)

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_edit_cast("nyarido-szamitas", 1063350, role="Ajiro Shinpei")
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_edit_cast(plan, allow_save=False)
        assert posted == {}
        result = client.apply_edit_cast(plan, allow_save=True)
    assert posted["contribution[role]"] == "Ajiro Shinpei"
    assert posted["_method"] == "patch"
    assert posted["commit"] == "Mentés"
    assert posted["contribution[author_id]"] == "100700"
    assert posted["contribution[is_main]"] == "0"
    assert headers_seen["x-requested-with"] == "XMLHttpRequest"
    assert headers_seen["csrf_present"] == "yes"
    assert "TEST_CSRF_TOKEN" not in result.response_body
    assert result.ok is True
    assert result.verify_details["role"] == "Ajiro Shinpei"


def test_apply_delete_cast_posts_sampled_method_and_returns_cast() -> None:
    posted: dict[str, str] = {}
    sheet_html = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    after_html = sheet_html.replace(
        '<div class="small_contribution contribution_1063350"><div class="contribution_name">'
        '<a href="/muveszek/hanae-natsuki">Hanae Natsuki</a></div><div class="contribution_role">'
        '<a class="action" href="/kozremukodesek/1063350" rel="modal">Ajiro Shinpei (hang)</a></div>'
        '<div class="contribution_buttons"><a class="right tooltip for_users" href="/kozremukodesek/1063350/szerkesztes" '
        'rel="modal" title="Menü"><i class="fas fa-cog"></i></a></div></div>',
        "",
    )
    expected_body = "$('.contribution_1063350').fadeOut(500, function(){$('.contribution_1063350').remove()});"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if path != "/kozremukodesek/1063350":
                raise AssertionError(f"Unexpected POST {path}")
            posted.update(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(200, text=expected_body, headers={"content-type": "text/javascript; charset=utf-8"})
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=after_html if posted else sheet_html)
        return _handler(request)

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        plan = client.plan_delete_cast("nyarido-szamitas", 1063350)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_delete_cast(plan, allow_save=False)
        assert posted == {}
        result = client.apply_delete_cast(plan, allow_save=True)
    assert posted == {"_method": "delete"}
    assert result.ok is True
    ids = [row["contribution_id"] for row in result.verify_details["cast"]]
    assert 1063350 not in ids
    assert result.verify_details["still_present"] is False
    assert result.verify_details["other_cast_ids_kept"] is True


def test_cast_row_without_role_is_listed_and_not_added_again() -> None:
    """Row markup from the live subversion-2027 sheet, 2026-12-28."""
    rows = "".join(
        f'<div class="small_contribution contribution_{row_id}"><div class="contribution_name"><a href="/muveszek/{path}">{name}</a></div>'
        f'<div class="contribution_role">{role}</div><div class="contribution_buttons"></div></div>'
        for row_id, path, name, role in (
            (1893564, "teresa-palmer", "Teresa Palmer", ""),
            (1893576, "benedict-wall", "Benedict Wall", '<a href="/kozremukodesek/1893576">P.J. Wilson</a>'),
        )
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path == "/filmek/nyarido-szamitas":
            sheet = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
            return httpx.Response(200, text=f'<div class="mainbox"><h2>Szereplők</h2>{rows}</div>{sheet}')
        return _handler(request)

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        assert [(row.actor_name, row.role, row.contribution_id) for row in client.list_cast("nyarido-szamitas")] == [
            ("Teresa Palmer", "", 1893564), ("Benedict Wall", "P.J. Wilson", 1893576),
        ]
        duplicate = client.plan_add_cast("nyarido-szamitas", "Teresa Palmer", "Example")
        assert duplicate.already_present is True
        assert any("1893564" in note for note in duplicate.notes)
        with pytest.raises(SnittClientError, match="without a role"):
            client.apply_add_cast(duplicate, allow_save=True)
        second = client.plan_add_cast("nyarido-szamitas", "Benedict Wall", "Example")
        assert second.already_present is False
        assert any("another role" in note for note in second.notes)


def _role_popup(*, role_field: bool = True, voice: str = "[]") -> str:
    """Edit-voices popup of another user's row, as shown live on 2026-12-28."""
    role = '<input type="text" value="" name="contribution[role]" />' if role_field else ""
    return (
        '<h1>Közreműködés szerkesztése</h1><form class="edit_contribution" id="edit_contribution_5" '
        'action="/kozremukodesek/5/update_voices" method="post"><input name="utf8" type="hidden" value="&#x2713;" />'
        f'<input type="hidden" name="_method" value="patch" />{role}<input type="text" name="contribution[voice_author_tokens]" />'
        f'<input type="submit" name="commit" value="Mentés" /></form><script>x({{ prePopulate: {voice} }})</script>'
    )


def _role_client(posted: list[tuple[str, dict[str, str]]], popup: str, *, saved: bool = True) -> SnittClient:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            posted.append((path, dict(httpx.QueryParams(request.content.decode("utf-8")))))
            return httpx.Response(200, text="ok")
        if path == "/filmek/nyarido-szamitas":
            role = posted[-1][1]["contribution[role]"] if posted and saved else ""
            row = (
                '<div class="small_contribution contribution_5"><div class="contribution_name"><a href="/muveszek/lily-james">Lily James</a>'
                f'</div><div class="contribution_role">{role}</div><div class="contribution_buttons">'
                '<a href="/kozremukodesek/5/edit_voices" title="Menü"></a></div></div>'
            )
            sheet = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
            return httpx.Response(200, text=f'<div class="mainbox"><h2>Szereplők</h2>{row}</div>{sheet}')
        if path == "/kozremukodesek/5/edit_voices":
            return httpx.Response(200, text=popup)
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("saved", [True, False])
def test_missing_role_is_filled_in_on_a_foreign_row(saved: bool) -> None:
    posted: list[tuple[str, dict[str, str]]] = []
    with _role_client(posted, _role_popup(), saved=saved) as client:
        plan = client.plan_edit_cast("nyarido-szamitas", 5, role="Page Gamble")
        assert plan.editable_fields == ("role",)
        assert any("locks the role" in note for note in plan.notes)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_edit_cast(plan, allow_save=False)
        assert posted == []
        result = client.apply_edit_cast(plan, allow_save=True)
    assert posted == [("/kozremukodesek/5/update_voices", {
        "utf8": "✓", "_method": "patch", "contribution[role]": "Page Gamble", "contribution[voice_author_tokens]": "", "commit": "Mentés",
    })]
    assert result.ok is saved


@pytest.mark.parametrize(("popup", "message"), [
    (_role_popup(role_field=False), "not on the gear form"),
    (_role_popup(voice='[{"id":1,"name":"X"}]'), "Hungarian voice"),
])
def test_missing_role_refusals_do_not_post(popup: str, message: str) -> None:
    posted: list[tuple[str, dict[str, str]]] = []
    with _role_client(posted, popup) as client:
        plan = client.plan_edit_cast("nyarido-szamitas", 5, role="Page Gamble")
        with pytest.raises(SnittClientError, match=message):
            client.apply_edit_cast(plan, allow_save=True)
    assert posted == []
