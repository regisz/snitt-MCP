"""Trailer list, plan, and gated save against the 2026-12-28 page markup."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.parse import parse_trailers_html, youtube_video_id

SHEET = (Path(__file__).parent / "fixtures" / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
PATH = "/filmek/nyarido-szamitas/trailerek"
OLD_ID = "8Eg-BaDX85s"
NEW_ID = "OIzN8yKDnH4"
NEW_URL = f"https://www.youtube.com/watch?v={NEW_ID}"
FORM = (
    f'<h1>Trailer hozzáadása</h1><form class="new_trailer" id="new_trailer" action="{PATH}" data-remote="true" method="post">'
    '<input name="utf8" type="hidden" value="&#x2713;" /><input type="text" name="trailer[youtube_id]" />'
    '<input type="text" name="trailer[voice]" /><input type="text" name="trailer[subtitle]" />'
    '<input type="submit" name="commit" value="Mentés" /></form>'
)


def _item(trailer_id: int, video_id: str, voice: str, subtitle: str = "") -> str:
    extra = f'<span class="dot"> · </span><i class="fas fa-file-alt"></i> {subtitle}' if subtitle else ""
    return (
        f'<div class="item trailer trailer_{trailer_id}" id="trailer_{trailer_id}"><a class="user_selector" href="/tagok/x">X</a>'
        f"<a data-id='&lt;iframe src=\"//www.youtube.com/embed/{video_id}?wmode=opaque&amp;rel=0\"&gt;&lt;/iframe&gt;' href=\"#\" "
        f'rel="trailerbox"></a><div class="trailerinfo"><i class="fas fa-microphone"></i> {voice}{extra}</div></div>'
    )


def _client(posted: list[dict[str, str]], *, saved: bool = True, form: str = FORM) -> SnittClient:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            assert path == PATH
            assert request.headers["X-CSRF-Token"]
            posted.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(200, text="ok")
        if path == PATH:
            added = _item(2, NEW_ID, posted[-1]["trailer[voice]"], posted[-1]["trailer[subtitle]"]) if posted and saved else ""
            return httpx.Response(200, text="<h1>Trailerek</h1>" + _item(38705, OLD_ID, "japán", "angol") + added)
        if path == f"{PATH}/uj":
            return httpx.Response(200, text=form)
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=SHEET)
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def test_list_reads_video_and_languages() -> None:
    with _client([]) as client:
        (entry,) = client.list_trailers("nyarido-szamitas")
    assert (entry.trailer_id, entry.youtube_id, entry.voice, entry.subtitle) == (38705, OLD_ID, "japán", "angol")
    assert parse_trailers_html("<h1>Trailerek</h1>") == []
    assert parse_trailers_html("<h1>Más oldal</h1>") is None


@pytest.mark.parametrize("saved", [True, False])
@pytest.mark.parametrize("subtitle", ["magyar", None])
def test_save_posts_the_form_and_verifies(subtitle: str | None, saved: bool) -> None:
    posted: list[dict[str, str]] = []
    with _client(posted, saved=saved) as client:
        plan = client.plan_add_trailer("nyarido-szamitas", f"https://youtu.be/{NEW_ID}?si=abc", " angol ", subtitle=subtitle)
        assert plan.already_present is False
        assert posted == []
        result = client.save_trailer(plan, allow_save=True)
    assert posted == [{
        "utf8": "✓", "trailer[youtube_id]": NEW_URL, "trailer[voice]": "angol", "trailer[subtitle]": subtitle or "", "commit": "Mentés",
    }]
    assert result.ok is saved
    assert result.verify_details["languages_match"] is saved


def test_refusals_do_not_post() -> None:
    posted: list[dict[str, str]] = []
    with _client(posted) as client:
        present = client.plan_add_trailer("nyarido-szamitas", f"https://m.youtube.com/watch?v={OLD_ID}&t=3", "japán")
        assert present.already_present is True
        with pytest.raises(SnittClientError, match="already present"):
            client.save_trailer(present, allow_save=True)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_trailer(client.plan_add_trailer("nyarido-szamitas", NEW_URL, "angol"), allow_save=False)
        with pytest.raises(SnittClientError, match="voice language is empty"):
            client.plan_add_trailer("nyarido-szamitas", NEW_URL, " ")
        with pytest.raises(SnittClientError, match="Not a YouTube"):
            client.plan_add_trailer("nyarido-szamitas", "https://vimeo.com/1", "angol")
    with _client(posted, form=FORM.replace("trailer[voice]", "trailer[lang]")) as client:
        with pytest.raises(SnittClientError, match="form changed"):
            client.plan_add_trailer("nyarido-szamitas", NEW_URL, "angol")
    assert posted == []


@pytest.mark.parametrize(("url", "expected"), [
    (f"https://www.youtube.com/watch?list=PL1&v={NEW_ID}", NEW_ID),
    (f"https://www.youtube.com/embed/{NEW_ID}?rel=0", NEW_ID),
    (f"https://youtube.com/shorts/{NEW_ID}", NEW_ID),
    ("https://www.youtube.com/@channel", None),
    ("https://www.youtube.com/watch?v=short", None),
    (f"https://example.com/watch?v={NEW_ID}", None),
    (NEW_ID, None),
])
def test_youtube_video_id(url: str, expected: str | None) -> None:
    assert youtube_video_id(url) == expected


def _delete_client(posted: list[str], *, own: bool = True, removed: tuple[int, ...] = (2,)) -> SnittClient:
    button = '<div class="right"><a class="button alert delete_inplace" href="/trailerek/2">Törlés</a></div>' if own else ""
    items = {1: _item(1, OLD_ID, "japán", "angol"), 2: _item(2, NEW_ID, "angol")}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            assert request.headers["X-CSRF-Token"]
            posted.append(f"{path} {request.content.decode()}")
            return httpx.Response(200, text="ok")
        if path == PATH:
            kept = [html for key, html in items.items() if not (posted and key in removed)]
            return httpx.Response(200, text="<h1>Trailerek</h1>" + "".join(kept))
        if path == "/trailerek/2/szerkesztes":
            return httpx.Response(200, text=f"<h1>Trailer</h1>{button}")
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=SHEET)
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(("removed", "ok"), [((2,), True), ((), False), ((1, 2), False)])
def test_delete_posts_and_verifies(removed: tuple[int, ...], ok: bool) -> None:
    posted: list[str] = []
    with _delete_client(posted, removed=removed) as client:
        plan = client.plan_delete_trailer("nyarido-szamitas", 2)
        assert NEW_ID in plan.notes[0]
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_delete_trailer(plan, allow_save=False)
        assert posted == []
        result = client.save_delete_trailer(plan, allow_save=True)
    assert posted == ["/trailerek/2 _method=delete"]
    assert result.ok is ok


def test_delete_refuses_foreign_or_unlisted_trailer() -> None:
    posted: list[str] = []
    with _delete_client(posted, own=False) as client:
        with pytest.raises(SnittClientError, match="no Törlés button"):
            client.plan_delete_trailer("nyarido-szamitas", 2)
        with pytest.raises(SnittClientError, match="not on the trailer list"):
            client.plan_delete_trailer("nyarido-szamitas", 3)
    assert posted == []
