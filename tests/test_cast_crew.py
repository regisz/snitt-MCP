# -*- coding: utf-8 -*-
"""Fixture tests for crew/cast/artist read parsers and client GET helpers (no live POST)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.parse import (
    parse_artist_html,
    parse_authors_api_payload,
    parse_cast_html,
    parse_contribution_html,
    parse_crew_html,
    parse_epizodok_list_html,
    parse_kereses_artists_html,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_crew_from_nyarido_coverbox() -> None:
    html = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    crew = parse_crew_html(html)
    assert [(row.role, row.name) for row in crew] == [
        ("Alkotó", "Tanaka Yasunori"),
        ("Rendező", "Watanabe Ayumu"),
        ("Forgatókönyvíró", "Seko Hiroshi"),
        ("Zeneszerző", "Hoashi Keigo"),
        ("Zeneszerző", "Okabe Keiichi"),
        ("Zeneszerző", "Takada Ryuuichi"),
        ("Karaktertervező", "Matsumoto Miki"),
    ]
    assert crew[0].artist_path == "/muveszek/tanaka-yasunori"
    assert crew[0].contribution_id == 982908
    assert crew[-1].in_more_crew is True
    assert all(row.role not in {"Gyártó", "Streaming"} for row in crew)


def test_parse_cast_from_nyarido_and_otodik_voice() -> None:
    nyarido = parse_cast_html((FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8"))
    assert len(nyarido) == 11
    assert nyarido[0].actor_name == "Hanae Natsuki"
    assert nyarido[0].role == "Ajiro Shinpei (hang)"
    assert nyarido[0].contribution_id == 1063350
    assert nyarido[0].hungarian_voice_name is None
    assert nyarido[-1].actor_name == "Konishi Katsuyuki"
    assert nyarido[-1].in_more_actors is True
    otodik = parse_cast_html((FIXTURES / "sheet_otodik_cast_fragment.html").read_text(encoding="utf-8"))
    willis = next(row for row in otodik if row.actor_name == "Bruce Willis")
    assert willis.role == "Korben Dallas"
    assert willis.hungarian_voice_name == "Dörner György"
    assert willis.hungarian_voice_path == "/muveszek/dorner-gyorgy"
    silent = [row for row in otodik if row.hungarian_voice_name is None]
    assert silent, "fixture keeps at least one cast row without a Hungarian-voice microphone"


def test_parse_contribution_artist_and_search() -> None:
    contribution = parse_contribution_html(
        (FIXTURES / "kozremukodes_1063350_fragment.html").read_text(encoding="utf-8"), contribution_id=1063350,
    )
    assert contribution.role == "Ajiro Shinpei"
    assert contribution.artist_name == "Hanae Natsuki"
    assert contribution.artist_path == "/muveszek/hanae-natsuki"
    assert contribution.artist_id == 31252
    assert contribution.film_slug == "nyarido-szamitas"
    artist = parse_artist_html(
        (FIXTURES / "muvesz_hanae_natsuki_fragment.html").read_text(encoding="utf-8"), slug="hanae-natsuki",
    )
    assert artist.name == "Hanae Natsuki"
    assert artist.nationality == "japán"
    assert {row.label: row.value for row in artist.data_rows}["Teljes név"] == "Hanae Natsuki (花江 夏樹)"
    wiki = next(row for row in artist.data_rows if row.label == "Wikipédia")
    assert wiki.href == "https://en.wikipedia.org/wiki/Natsuki_Hanae"
    assert artist.roles_heading == "Szerepei 169"
    hits = parse_kereses_artists_html((FIXTURES / "kereses_hanae_natsuki_fragment.html").read_text(encoding="utf-8"))
    assert [(hit.name, hit.slug) for hit in hits] == [("Hanae Natsuki", "hanae-natsuki")]
    api = parse_authors_api_payload(json.loads((FIXTURES / "authors_hanae_natsuki.json").read_text(encoding="utf-8")))
    assert api[0].artist_id == 31252
    assert api[0].name.startswith("Hanae Natsuki")


def test_parse_episode_written_and_directed_when_cells_present() -> None:
    filled = parse_epizodok_list_html(
        (FIXTURES / "epizodok_list_nyarido_written_fragment.html").read_text(encoding="utf-8")
    )
    assert filled[0].written_by == "Seko Hiroshi"
    assert filled[0].directed_by == "Matsuda Shinji"
    empty = parse_epizodok_list_html((FIXTURES / "epizodok_list_hyouken_fragment.html").read_text(encoding="utf-8"))
    assert empty[0].written_by is None
    assert empty[0].directed_by is None


def test_client_read_helpers_and_empty_artist_query() -> None:
    sheet = (FIXTURES / "sheet_nyarido_cast_crew_fragment.html").read_text(encoding="utf-8")
    contribution = (FIXTURES / "kozremukodes_1063350_fragment.html").read_text(encoding="utf-8")
    artist = (FIXTURES / "muvesz_hanae_natsuki_fragment.html").read_text(encoding="utf-8")
    search = (FIXTURES / "kereses_hanae_natsuki_fragment.html").read_text(encoding="utf-8")
    authors = (FIXTURES / "authors_hanae_natsuki.json").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            raise AssertionError(f"Unexpected write in cast/crew unit test: {request.method} {request.url.path}")
        path = request.url.path
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=sheet)
        if path == "/kozremukodesek/1063350":
            return httpx.Response(200, text=contribution)
        if path == "/muveszek/hanae-natsuki":
            return httpx.Response(200, text=artist)
        if path == "/kereses":
            return httpx.Response(200, text=search)
        if path == "/api/authors_with_names_and_birthdays_deathdays.json":
            return httpx.Response(200, text=authors, headers={"content-type": "application/json"})
        return httpx.Response(404, text="missing")

    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler)) as client:
        crew = client.list_crew("nyarido-szamitas")
        cast = client.list_cast("nyarido-szamitas")
        assert crew[1].name == "Watanabe Ayumu"
        assert cast[0].contribution_path == "/kozremukodesek/1063350"
        fetched = client.fetch_contribution(1063350)
        assert fetched.film_slug == "nyarido-szamitas"
        page = client.fetch_artist("hanae-natsuki")
        assert page.nationality == "japán"
        found = client.search_artists("Hanae Natsuki")
        assert found["search_hits"][0].slug == "hanae-natsuki"
        assert found["api_matches"][0].artist_id == 31252
        with pytest.raises(SnittClientError, match="non-empty q"):
            client.search_artists("  ")
