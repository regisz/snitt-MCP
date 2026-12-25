# -*- coding: utf-8 -*-
"""Saved tag catalog lookup tests (no live Snitt POST)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.parse import parse_warnings_html
from snitt_client.tag_catalog import (
    CATALOG_PATH,
    TagCatalogError,
    list_catalog_tags,
    load_tag_catalog,
    resolve_catalog_tag,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_saved_catalog_has_3d_note_and_warning_tags() -> None:
    catalog = load_tag_catalog()
    assert CATALOG_PATH.is_file()
    tags = catalog["tags"]
    assert catalog["counts"]["tags"] == len(tags)
    three_d = resolve_catalog_tag("3D")
    assert three_d.note
    warning = resolve_catalog_tag("meztelenség")
    assert warning.name == "meztelenség"
    assert "warning" in warning.kinds
    assert catalog["counts"]["warning"] == sum(1 for row in tags if "warning" in row["kinds"])


@pytest.mark.parametrize("name", ["baleset", "mentális betegség", "pedofília"])
def test_shared_name_resolves_by_kind(name: str) -> None:
    assert resolve_catalog_tag(name).kinds == ("open_tag",)
    assert resolve_catalog_tag(name, warning=True).kinds == ("warning",)
    assert len([item for item in list_catalog_tags(name) if item.name == name]) == 2


def test_plain_name_is_not_a_warning_tag() -> None:
    with pytest.raises(TagCatalogError, match="warning tag named 'harc'"):
        resolve_catalog_tag("harc", warning=True)


def test_two_plain_tags_with_one_name_stay_an_error(tmp_path: Path) -> None:
    path = tmp_path / "catalog.json"
    rows = [{"id": n, "name": "x", "href": f"/cimkek/x-{n}", "kinds": ["open_tag"], "note": ""} for n in (1, 2)]
    path.write_text(json.dumps({"tags": rows}), encoding="utf-8")
    with pytest.raises(TagCatalogError, match="2 tags named"):
        resolve_catalog_tag("x", path)


def _tag_client(posted: list[dict[str, str]], *, saved: bool = True) -> SnittClient:
    """Sheet with the live popup shape: warning tags show only at /warnings."""
    html = (FIXTURES / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
    popup = '<h1>Figyelmeztető címkék</h1><ul><li><a href="/cimkek/gyilkossag">gyilkosság</a></li>{}</ul>'

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            assert path == "/filmek/nyarido-szamitas/cimkezesek"
            posted.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(200, text="ok")
        added = posted[-1]["tagging[tag_id]"] if posted and saved else None
        if path == "/filmek/nyarido-szamitas/warnings":
            return httpx.Response(200, text=popup.format('<li><a href="/cimkek/baleset-2">baleset</a></li>' if added == "1214" else ""))
        if path == "/filmek/nyarido-szamitas":
            return httpx.Response(200, text=html + ('<a href="/cimkek/baleset">baleset</a>' if added == "298" else ""))
        return httpx.Response(404, text="missing")

    return SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("saved", [True, False])
@pytest.mark.parametrize(("method", "tag_id", "href"), [
    ("plan_add_tag", "298", "/cimkek/baleset"),
    ("plan_add_warning", "1214", "/cimkek/baleset-2"),
])
def test_shared_name_is_saved_and_verified_by_kind(method: str, tag_id: str, href: str, saved: bool) -> None:
    posted: list[dict[str, str]] = []
    with _tag_client(posted, saved=saved) as client:
        plan = getattr(client, method)("nyarido-szamitas", "baleset")
        assert plan.already_present is False
        result = client.save_tagging(plan, allow_save=True)
    assert posted == [{"utf8": "✓", "tagging[tag_id]": tag_id, "commit": "Hozzáadás"}]
    assert result.ok is saved
    assert result.verify_details["matching_hrefs"] == ([href] if saved else [])


def test_present_warning_tag_is_not_posted_again() -> None:
    posted: list[dict[str, str]] = []
    with _tag_client(posted) as client:
        plan = client.plan_add_warning("nyarido-szamitas", "gyilkosság")
        assert plan.already_present is True
        with pytest.raises(SnittClientError, match="already present"):
            client.save_tagging(plan, allow_save=True)
        with pytest.raises(SnittClientError, match="allow_save"):
            client.save_tagging(client.plan_add_warning("nyarido-szamitas", "erőszak"), allow_save=False)
    assert posted == []


def test_plan_add_tag_points_to_the_warning_command() -> None:
    with _tag_client([]) as client, pytest.raises(SnittClientError, match="snitt_plan_add_warning"):
        client.plan_add_tag("nyarido-szamitas", "meztelenség")


def test_warnings_popup_empty_list_and_missing_sheet() -> None:
    assert parse_warnings_html("<h1>Figyelmeztető címkék</h1><ul></ul>") == []
    assert parse_warnings_html("modalbox.hide(); Turbolinks.visit('https://snitt.hu/')") is None


def test_list_tags_finds_harc_from_saved_catalog() -> None:
    with SnittClient(cookie_header="browser=test", transport=httpx.MockTransport(lambda request: httpx.Response(404))) as client:
        tags = client.list_tags("harc")
        names = {tag.name for tag in tags}
        assert "harc" in names
        assert "harcművészet" in names
        with pytest.raises(SnittClientError, match="non-empty q"):
            client.list_tags("  ")


def test_catalog_json_notes_are_strings() -> None:
    payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    for row in payload["tags"]:
        assert isinstance(row["note"], str)
        assert row["name"]
        assert row["href"]
        assert row["id"]
