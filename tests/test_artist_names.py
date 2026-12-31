"""Nobody gets a second artist page because Snitt stores the name in another spelling."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from snitt_client.artist_names import plain_name, surname_of
from snitt_client.client import SnittClient, SnittClientError
from snitt_client.mcp_server import create_mcp
from snitt_client.parse import parse_kereses_artists_html

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "nyarido-szamitas"


def _client(
    artists: list[str], *, posted: list[dict[str, str]] | None = None, labels: str = "japán", queries: list[str] | None = None, broken: bool = False,
) -> SnittClient:
    """Serve a sheet and an artist search over ``artists``; a repeated name is a second page."""
    tags = "".join(f'<a href="/cimkek/{label}">{label}</a>' for label in labels.split(","))

    def handler(request: httpx.Request) -> httpx.Response:
        path, params = request.url.path, request.url.params
        if request.method == "POST":
            assert posted is not None, "unexpected POST"
            posted.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(200, text="modalbox.reloadParent()")
        if path == f"/filmek/{SLUG}":
            row = ""
            if posted:
                name = posted[-1]["contribution[name]"]
                row = (
                    '<h2>Szereplők</h2><div class="small_contribution contribution_9"><div class="contribution_name"><a href="/muveszek/x">'
                    f'{name}</a></div><div class="contribution_role">Role (hang)</div></div>'
                )
            return httpx.Response(200, text=f'<meta name="csrf-token" content="T"><div class="mainbox">{tags}{row}</div>')
        if path == f"/filmek/{SLUG}/kozremukodesek/uj":
            kind = "crew" if params.get("contribution[is_crew]") else "cast"
            return httpx.Response(200, text=(FIXTURES / f"form_{kind}_nyarido_fragment.html").read_text(encoding="utf-8"))
        if broken:
            return httpx.Response(502)
        query = params["q"]
        if queries is not None and path == "/kereses":
            queries.append(query)
        hits = [(number, name) for number, name in enumerate(artists, 1) if query.casefold() in name.casefold()]
        if path == "/kereses":
            links = "".join(f'<p><a href="/muveszek/artist-{number}">{name}</a></p>' for number, name in hits)
            return httpx.Response(200, text=f"<table><tr><td><h3>Művészek</h3>{links}</td></tr></table>")
        return httpx.Response(200, json=[{"id": number, "name": f"{name} (1991. június 26. –)"} for number, name in hits])

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def test_name_parts() -> None:
    assert plain_name("Hanae Natsuki (1991. június 26. –)") == "Hanae Natsuki"
    assert plain_name("John Smith (II)") == "John Smith (II)"
    assert surname_of("Kouno Marina", family_first=True) == "Kouno"
    assert surname_of("Bryce Papenbrook", family_first=False) == "Papenbrook"
    assert surname_of("Gackt", family_first=True) is None


def test_a_marked_part_of_a_word_does_not_split_the_name() -> None:
    html = '<table><tr><td><h3>Művészek</h3><p><a href="/muveszek/nathanael-vass">Nat<em>hanae</em>l Vass</a></p></td></tr></table>'
    assert [hit.name for hit in parse_kereses_artists_html(html)] == ["Nathanael Vass"]


def test_an_exact_name_needs_no_surname_search() -> None:
    queries: list[str] = []
    with _client(["Kono Marina", "Kono Yui"], queries=queries) as client:
        found = client.search_artists("Kono Marina")
    assert found["surname_matches"] == []
    assert queries == ["Kono Marina"]


def test_surname_matches_put_the_most_similar_name_first_and_skip_parts_of_words() -> None:
    with _client(["Kono Akikazu", "Elena Kononova", "Kono Mariná"]) as client:
        found = client.search_artists("Kono Marinna")
    assert found["search_hits"] == []
    assert [hit.name for hit in found["surname_matches"]] == ["Kono Mariná", "Kono Akikazu"]


@pytest.mark.parametrize(("labels", "name", "surname"), [
    ("japán", "Kono Marinna", "Kono"),
    ("amerikai", "Brice Papenbrook", "Papenbrook"),
    ("magyar", "Kovács Jánoss", "Kovács"),
    ("indonéz", "Iko Uwaiss", "Uwaiss"),
    ("thaiföldi", "Bright Vachirawit Chivaaree", "Chivaaree"),
])
def test_the_sheet_tells_which_word_is_the_surname(labels: str, name: str, surname: str) -> None:
    queries: list[str] = []
    with _client([], labels=labels, queries=queries) as client:
        assert client.check_artist(SLUG, name)["status"] == "new"
    assert queries == [name, surname]


def test_a_possible_other_spelling_needs_confirmation() -> None:
    posted: list[dict[str, str]] = []
    with _client(["Kono Marina"], posted=posted) as client:
        plan = client.plan_add_cast(SLUG, "Kono Marinna", "Role (hang)")
        assert plan.artist is not None and plan.artist["status"] == "possible"
        with pytest.raises(SnittClientError, match="Kono Marina .*confirm_new_artist"):
            client.apply_add_cast(plan, allow_save=True)
        assert posted == []
        assert client.apply_add_cast(plan, allow_save=True, confirm_new_artist=True).ok is True
    assert [row["contribution[name]"] for row in posted] == ["Kono Marinna"]


@pytest.mark.parametrize(("artists", "broken", "message"), [
    (["Kono Marina", "Kono Marina"], False, "2 artist pages"),
    ([], True, "search failed"),
])
def test_two_pages_or_a_failed_search_are_refused_even_with_confirmation(artists: list[str], broken: bool, message: str) -> None:
    with _client(artists, broken=broken) as client:
        for plan, save in (
            (client.plan_add_cast(SLUG, "Kono Marina", "Role (hang)"), client.apply_add_cast),
            (client.plan_add_crew(SLUG, "Kono Marina", "rendező"), client.apply_add_crew),
        ):
            with pytest.raises(SnittClientError, match=message):
                save(plan, allow_save=True, confirm_new_artist=True)


@pytest.mark.parametrize(("tool", "extra"), [("snitt_apply_add_cast", {"role": "Role (hang)"}), ("snitt_apply_add_crew", {"job": "rendező"})])
def test_the_tools_return_the_candidates(tool: str, extra: dict[str, Any]) -> None:
    mcp = create_mcp(client_factory=lambda: _client(["Kono Marina"]))
    result = asyncio.run(mcp.call_tool(tool, {"slug": SLUG, "name": "Kono Marinna", "allow_save": True, **extra}))
    payload = json.loads(result[0][0].text if isinstance(result, tuple) else result[0].text)
    assert payload["ok"] is False
    assert "confirm_new_artist" in payload["error"]
    assert [row["name"] for row in payload["candidates"]] == ["Kono Marina"]
