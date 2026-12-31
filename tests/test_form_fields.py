"""What a save posts for the fields that nobody asked to change."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from bs4 import BeautifulSoup

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.form_fields import browser_form_fields, token_input_values
from snitt_client.parse import parse_cast_edit_form_fields, parse_episode_edit_form
from snitt_client.repair_plan import _apply_book_edit_mentes

FIXTURES = Path(__file__).parent / "fixtures"
EPISODE = (FIXTURES / "epizod_szerkesztes_full.fragment.html").read_text(encoding="utf-8")
SPECIAL = EPISODE.replace('id="episode_is_special"', 'checked="checked" id="episode_is_special"')
BOOK = (FIXTURES / "szerkesztes_fangkai_full_book_fragment.html").read_text(encoding="utf-8")
SLUG = "fangkai-nage-nuwu"
END_YEAR = {"book[end_year]": {"planned": "2026"}}


def _fields(html: str, page_html: str = "") -> dict[str, str]:
    return browser_form_fields(BeautifulSoup(f"<form>{html}</form>", "html.parser").form, page_html=page_html)


def test_only_a_checked_box_replaces_the_hidden_zero() -> None:
    box = '<input type="hidden" name="a" value="0"><input type="checkbox" name="a" value="1"{}>'
    assert _fields(box.format("")) == {"a": "0"}
    assert _fields(box.format(" checked")) == {"a": "1"}
    assert _fields('<input type="radio" name="r" value="x"><input type="radio" name="r" value="y" checked>') == {"r": "y"}


def test_other_controls_are_read_as_a_browser_posts_them() -> None:
    assert _fields('<textarea name="t">\n a\n</textarea>') == {"t": " a\n"}
    assert _fields('<input name="x" value="1" disabled><button name="b" value="2">B</button><input type="submit" name="other" value="3">') == {}
    assert _fields('<select name="s"><option value="1">a</option><option value="2" selected>b</option></select>') == {"s": "2"}


def test_script_filled_fields_keep_their_stored_ids() -> None:
    script = "$('#g').tokenInput('/api/g.json', {{ hintText: null, prePopulate: {} }})"
    field = '<input id="g" name="g" type="text">'
    assert _fields(field, script.format('[{"id":53,"name":"a, ] b"},{"id":65,"name":"c"}]')) == {"g": "53,65"}
    assert _fields(field, script.format("[]")) == {"g": ""}
    assert token_input_values(script.format("someVariable")) == {"g": None}
    with pytest.raises(ValueError, match="could not be read"):
        _fields(field, script.format("someVariable"))


def test_cast_edit_form_keeps_the_stored_hungarian_voice() -> None:
    html = (
        '<form id="edit_contribution_5" action="/kozremukodesek/5" method="post"><input name="contribution[role]" value="A">'
        '<input id="contribution_voice_author_tokens" name="contribution[voice_author_tokens]" type="text"></form>'
        "<script>$('#contribution_voice_author_tokens').tokenInput('/x.json', { prePopulate: [{\"id\":7,\"name\":\"V\"}] })</script>"
    )
    assert parse_cast_edit_form_fields(html, contribution_id=5)["contribution[voice_author_tokens]"] == "7"


@pytest.mark.parametrize(("html", "special"), [(EPISODE, "0"), (SPECIAL, "1")])
def test_episode_plan_leaves_the_special_box_as_it_is(html: str, special: str) -> None:
    form = parse_episode_edit_form(html)
    assert form is not None and form.action == "/epizodok/1023038"
    with _episode_client([html]) as client:
        plan = client.plan_update_episode(1023038, original_air_date="2026-03-02")
    assert plan.fields["episode[is_special]"] == special
    assert plan.path == "/epizodok/1023038"
    assert "authenticity_token" not in plan.fields


def test_episode_save_reports_a_change_nobody_asked_for() -> None:
    for after, ok in ((EPISODE, True), (SPECIAL, False)):
        with _episode_client([EPISODE, after]) as client:
            plan = client.plan_update_episode(1023038, original_air_date="2026-03-02")
            result = client.save_update_episode(plan, allow_save=True, csrf_token="token")
        assert result.ok is ok
        if not ok:
            assert result.verified is False
            assert result.verify_details["unrequested_changes"] == {"episode[is_special]": {"before": "0", "after": "1"}}
            assert "is_special" in result.verify_details["reason"]


def _episode_client(pages: list[str]) -> SnittClient:
    """Serve the first page until a save, and then the last one."""
    saved: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            saved.append(True)
            return httpx.Response(200, text="modalbox.reloadParent()")
        return httpx.Response(200, text=pages[-1] if saved else pages[0])

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def _book_client(posted: list[tuple[str, dict[str, str]]], before: str, after: str, status: int = 302) -> SnittClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append((request.url.path, dict(httpx.QueryParams(request.content.decode("utf-8")))))
            return httpx.Response(status, headers={"location": f"https://snitt.hu/filmek/{SLUG}"})
        if request.url.path == f"/filmek/{SLUG}/szerkesztes":
            return httpx.Response(200, text=after if posted else before)
        return httpx.Response(404)

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


SAVED = BOOK.replace('name="book[end_year]"', 'name="book[end_year]" value="2026"')


def test_full_sheet_form_saves_the_end_year_and_keeps_everything_else() -> None:
    posted: list[tuple[str, dict[str, str]]] = []
    with _book_client(posted, BOOK, SAVED) as client:
        result = _apply_book_edit_mentes(client, SLUG, None, END_YEAR)
    [(path, fields)] = posted
    assert path == f"/filmek/{SLUG}"
    assert fields["book[end_year]"] == "2026"
    assert fields["book[genre]"] == "53,65,67,143,1230"
    assert fields["book[nationality]"] == "266"
    assert fields["book[warning]"] == "132,1211,1295"
    assert fields["book[title]"] == "Fangkai Nage Nuwu"
    assert [fields[f"book[original_released_on({part}i)]"] for part in (1, 2, 3)] == ["2026", "3", "2"]
    assert result["ok"] is True
    assert result["planned_posted"] == {"book[end_year]": "2026"}


@pytest.mark.parametrize(("after", "field"), [
    (BOOK, "book[end_year]"),
    (SAVED.replace('{"id":53,"name":"animációs"},', ""), "book[genre]"),
])
def test_full_sheet_form_save_is_not_ok_when_a_field_differs_afterwards(after: str, field: str) -> None:
    with _book_client([], BOOK, after) as client:
        result = _apply_book_edit_mentes(client, SLUG, None, END_YEAR)
    assert result["ok"] is False
    assert list(result["differs_after_save"]) == [field]


@pytest.mark.parametrize("before", [BOOK.split("<script>")[0], BOOK.replace('[{"id":266,"name":"kínai"}]', "stored")])
def test_full_sheet_form_is_not_posted_when_stored_values_are_unreadable(before: str) -> None:
    posted: list[tuple[str, dict[str, str]]] = []
    with _book_client(posted, before, before) as client, pytest.raises(SnittClientError, match="could (erase|not be read)"):
        _apply_book_edit_mentes(client, SLUG, None, END_YEAR)
    assert posted == []


def test_an_unknown_form_address_is_refused() -> None:
    posted: list[tuple[str, dict[str, str]]] = []
    page = BOOK.replace(f'action="/filmek/{SLUG}"', 'action="/filmek/x/torles"')
    with _book_client(posted, page, page) as client, pytest.raises(SnittClientError, match="torles"):
        _apply_book_edit_mentes(client, SLUG, None, END_YEAR)
    assert posted == []


def _producer_client(posted: list[bool], form_value: str, producers: list[str], *, before: str | None = None) -> SnittClient:
    """Serve the full form with ``form_value`` as Gyártó (``before`` until the save) and a sheet that lists ``producers``."""
    links = "".join(f'<a href="/gyartok/{number}">{name}</a>' for number, name in enumerate(producers))
    sheet = f'<title>Cím</title><a href="/x?bookmarkable_id=115999&bookmarkable_type=Book">+</a><h1 class="book"><span class="item">Cím</span></h1><div class="coverbox">{links}</div>'

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append(True)
            return httpx.Response(302, headers={"location": f"https://snitt.hu/filmek/{SLUG}"})
        if request.url.path == f"/filmek/{SLUG}/szerkesztes":
            shown = form_value if posted or before is None else before
            return httpx.Response(200, text=(SAVED if posted else BOOK).replace('value="Thundray"', f'value="{shown}"'))
        return httpx.Response(200, text=sheet)

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


def test_a_save_must_not_split_a_stored_producer_name() -> None:
    posted: list[bool] = []
    with _producer_client(posted, "Wit Studio, Példa, Inc.", ["Wit Studio", "Példa, Inc."]) as client:
        with pytest.raises(SnittClientError, match="nothing was posted"):
            _apply_book_edit_mentes(client, SLUG, None, END_YEAR)
    assert posted == []
    with _producer_client(posted, r"Wit Studio, Példa\, Inc.", ["Wit Studio", "Példa, Inc."]) as client:
        assert _apply_book_edit_mentes(client, SLUG, None, END_YEAR)["ok"] is True


@pytest.mark.parametrize(("producers", "ok"), [(["Példa, Inc."], True), (["Példa", "Inc."], False)])
def test_a_new_producer_with_a_comma_is_checked_on_the_sheet(producers: list[str], ok: bool) -> None:
    value = r"Példa\, Inc."
    posted: list[bool] = []
    with _producer_client(posted, value, producers, before="") as client:
        result = _apply_book_edit_mentes(client, SLUG, None, {**END_YEAR, "book[publisher]": {"planned": value}})
    assert posted == [True]
    assert result["ok"] is ok
