# -*- coding: utf-8 -*-
"""Fixture tests for poster plans and gated apply (no live POST)."""

from __future__ import annotations

import asyncio
import json
import tempfile
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import parse_mal_anime_html
from snitt_client.mcp_server import create_mcp
from snitt_client.poster_plan import mal_large_image_url, parse_poster_form_html

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "tonikaku-kawaii-joshikou-hen-2023"
MAL_IMAGE = "https://cdn.myanimelist.net/images/anime/1922/136453.jpg"
MAL_LARGE = "https://cdn.myanimelist.net/images/anime/1922/136453l.jpg"
IMAGE_URL = "https://example.com/poster?id=1"
_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60
_WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 24
# 1x1 PNG
_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x00\x03\x00\x01\x00\x05\xfe\xd4\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _source_handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        raise AssertionError(f"Unexpected source write: {request.method} {request.url.path}")
    if request.url.path == "/anime/55651":
        html = (FIXTURES / "mal_anime_55651_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    return httpx.Response(404, text="missing")


def _snitt_handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        raise AssertionError(f"Unexpected Snitt write: {request.method} {request.url.path}")
    if request.url.path == f"/filmek/{SLUG}/plakatok/uj":
        html = (FIXTURES / "plakatok_uj_full_fragment.html").read_text(encoding="utf-8")
        return httpx.Response(200, text=html)
    return httpx.Response(404, text="missing")


def _client() -> SnittClient:
    return SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_snitt_handler),
        source_transport=httpx.MockTransport(_source_handler),
    )


def test_parse_full_page_poster_form_includes_csrf_flag() -> None:
    html = (FIXTURES / "plakatok_uj_full_fragment.html").read_text(encoding="utf-8")
    form = parse_poster_form_html(html, slug=SLUG)
    assert form["action"] == f"/filmek/{SLUG}/plakatok"
    assert form["enctype"] == "multipart/form-data"
    assert form["image_field"] == "cover[image]"
    assert form["image_required"] is True
    assert form["commit"] == "Mentés"
    assert form["csrf_token_present"] is True
    assert form["data_remote"] is None
    assert "5 MB" in form["label"]
    assert "TEST_CSRF_TOKEN" not in str(form)


def test_parse_modal_poster_form_has_no_csrf() -> None:
    html = (FIXTURES / "plakatok_uj_modal_fragment.html").read_text(encoding="utf-8")
    form = parse_poster_form_html(html, slug=SLUG)
    assert form["csrf_token_present"] is False
    assert form["data_remote"] == "true"
    assert form["data_type"] == "script"


def test_mal_55651_image_url_is_parsed_from_verified_markup() -> None:
    html = (FIXTURES / "mal_anime_55651_fragment.html").read_text(encoding="utf-8")
    record = parse_mal_anime_html(html, mal_id=55651, url="https://myanimelist.net/anime/55651")
    assert record.image_url == MAL_IMAGE


def test_poster_plan_with_only_a_mal_id_chooses_the_large_image() -> None:
    with _client() as client:
        plan = client.plan_poster(slug=SLUG, mal_id=55651)
        assert plan.dry_run is True
        assert plan.saved is False
        assert plan.apply_allowed is True
        assert plan.path == f"/filmek/{SLUG}/plakatok"
        assert plan.fields["cover[image]"] == MAL_LARGE
        assert plan.chosen == {"source": "mal_image_url", "value": MAL_LARGE, "official_poster_verified": False, "downloaded": False}
        assert plan.candidate is not None
        assert plan.candidate["image_url"] == MAL_IMAGE
        assert plan.candidate["official_poster_verified"] is False
        assert plan.csrf_token_present is True
        with pytest.raises(SnittClientError, match="allow_save"):
            client.apply_poster(plan, allow_save=False)


def test_poster_plan_records_caller_file_choice(tmp_path: Path) -> None:
    image_path = tmp_path / "candidate.png"
    image_path.write_bytes(_PNG_1X1)
    with _client() as client:
        plan = client.plan_poster(slug=SLUG, mal_id=55651, image_file=str(image_path))
        assert plan.chosen is not None
        assert plan.chosen["source"] == "caller_image_file"
        assert plan.chosen["detected_type"] == "png"
        assert plan.chosen["label_type_ok"] is True
        assert plan.chosen["official_poster_verified"] is False
        assert plan.fields["cover[image]"] == str(image_path)
        assert plan.candidate["image_url"] == MAL_IMAGE


def test_poster_plan_records_caller_url_without_download() -> None:
    with _client() as client:
        plan = client.plan_poster(slug=SLUG, image_url=MAL_IMAGE)
        assert plan.chosen is not None
        assert plan.chosen["source"] == "caller_image_url"
        assert plan.chosen["downloaded"] is False
        assert plan.candidate is None


def test_mcp_plan_poster_does_not_post() -> None:
    mcp = create_mcp(client_factory=_client)
    result = asyncio.run(mcp._tool_manager.call_tool("snitt_plan_poster", {"slug": SLUG, "mal_id": 55651}))
    assert result["ok"] is True
    assert result["saved"] is False
    assert result["plan"]["apply_allowed"] is True
    assert result["plan"]["candidate"]["image_url"] == MAL_IMAGE
    refused = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_poster", {"slug": SLUG}))
    assert refused["ok"] is False
    assert "allow_save" in refused["error"]
    blocked = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_poster", {"slug": SLUG, "allow_save": True}))
    assert blocked["ok"] is False
    assert "image_file" in blocked["error"]


def _apply_handler(*, sheet_html: str, list_html: str, posted: list[bytes], allow_post: bool, after_sheet: str, after_list: str):
    form = (FIXTURES / "plakatok_uj_full_fragment.html").read_text(encoding="utf-8")
    sample = json.loads((FIXTURES / "plakat_create_response.sanitized.json").read_text(encoding="utf-8"))
    state = {"posted": False}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if not allow_post:
                raise AssertionError(f"Unexpected POST {path}")
            posted.append(request.content)
            assert path == f"/filmek/{SLUG}/plakatok"
            body = request.content
            assert b'name="utf8"' in body
            assert b'name="authenticity_token"' in body
            assert b"TEST_CSRF_TOKEN" in body
            assert b'name="cover[image]"' in body
            assert b'name="commit"' in body
            assert b"Ment" in body
            state["posted"] = True
            return httpx.Response(
                sample["status"],
                headers={"location": sample["location"], "content-type": sample["headers"]["content-type"]},
                text=sample["body_sanitized"],
            )
        if path == f"/filmek/{SLUG}/plakatok/uj":
            return httpx.Response(200, text=form)
        if path == f"/filmek/{SLUG}":
            return httpx.Response(200, text=after_sheet if state["posted"] else sheet_html)
        if path == f"/filmek/{SLUG}/plakatok":
            return httpx.Response(200, text=after_list if state["posted"] else list_html)
        return httpx.Response(404, text="missing")

    return handler


def test_apply_poster_posts_verified_multipart_and_refetches_cover(tmp_path: Path) -> None:
    image_path = tmp_path / "candidate.png"
    image_path.write_bytes(_PNG_1X1)
    posted: list[bytes] = []
    empty_sheet = (FIXTURES / "sheet_joshikou_fragment.html").read_text(encoding="utf-8")
    empty_list = (FIXTURES / "plakatok_joshikou_empty_fragment.html").read_text(encoding="utf-8")
    after_sheet = (FIXTURES / "sheet_joshikou_poster_fragment.html").read_text(encoding="utf-8")
    after_list = (FIXTURES / "plakatok_joshikou_list_fragment.html").read_text(encoding="utf-8")
    sample = json.loads((FIXTURES / "plakat_create_response.sanitized.json").read_text(encoding="utf-8"))
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(
            _apply_handler(
                sheet_html=empty_sheet,
                list_html=empty_list,
                posted=posted,
                allow_post=True,
                after_sheet=after_sheet,
                after_list=after_list,
            )
        ),
    )
    with client:
        plan = client.plan_poster(slug=SLUG, image_file=str(image_path))
        result = client.apply_poster(plan, allow_save=True)
        assert result.ok is True
        assert result.status_code == 302
        assert result.verified is True
        assert result.verify_details["cover_url"] == sample["cover_url"]
        assert posted


def test_apply_poster_refuses_when_sheet_already_has_poster(tmp_path: Path) -> None:
    image_path = tmp_path / "candidate.png"
    image_path.write_bytes(_PNG_1X1)
    posted: list[bytes] = []
    sheet = (FIXTURES / "sheet_joshikou_poster_fragment.html").read_text(encoding="utf-8")
    listing = (FIXTURES / "plakatok_joshikou_list_fragment.html").read_text(encoding="utf-8")
    client = SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(
            _apply_handler(
                sheet_html=sheet,
                list_html=listing,
                posted=posted,
                allow_post=False,
                after_sheet=sheet,
                after_list=listing,
            )
        ),
    )
    with client:
        plan = client.plan_poster(slug=SLUG, image_file=str(image_path))
        with pytest.raises(SnittClientError, match="already has a poster"):
            client.apply_poster(plan, allow_save=True)
        assert posted == []


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Temporary folders go here, so a test can see whether something was left behind."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def _url_client(download: Callable[[httpx.Request], httpx.Response], posted: list[bytes], *, has_poster: bool = False) -> SnittClient:
    """Serve a sheet and mocked downloads. MAL pages come from the fixtures."""
    before = "sheet_joshikou_poster_fragment.html" if has_poster else "sheet_joshikou_fragment.html"
    listing = "plakatok_joshikou_list_fragment.html" if has_poster else "plakatok_joshikou_empty_fragment.html"

    def text(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    def source(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        return _source_handler(request) if request.url.host == "myanimelist.net" else download(request)

    return SnittClient(
        cookie_header="browser=test",
        transport=httpx.MockTransport(_apply_handler(
            sheet_html=text(before), list_html=text(listing), posted=posted, allow_post=True,
            after_sheet=text("sheet_joshikou_poster_fragment.html"), after_list=text("plakatok_joshikou_list_fragment.html"),
        )),
        source_transport=httpx.MockTransport(source),
    )


@pytest.mark.parametrize(("data", "name", "content_type"), [
    (_JPEG, b"poster.jpg", b"image/jpeg"), (_PNG_1X1, b"poster.png", b"image/png"), (_WEBP, b"poster.webp", b"image/webp"),
])
def test_apply_downloads_the_url_uploads_it_and_deletes_the_file(temp_root: Path, data: bytes, name: bytes, content_type: bytes) -> None:
    posted: list[bytes] = []
    with _url_client(lambda request: httpx.Response(200, content=data, headers={"content-type": "text/plain"}), posted) as client:
        result = client.apply_poster(client.plan_poster(slug=SLUG, image_url=IMAGE_URL), allow_save=True)
    assert result.ok is True
    [body] = posted
    assert data in body and b'filename="' + name + b'"' in body and content_type in body
    assert result.verify_details["image_url"] == IMAGE_URL
    assert list(temp_root.iterdir()) == []


def test_apply_with_only_a_mal_id_uploads_the_large_image(temp_root: Path) -> None:
    posted: list[bytes] = []
    asked: list[str] = []

    def download(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, content=_JPEG)

    mcp = create_mcp(client_factory=lambda: _url_client(download, posted))
    arguments = {"slug": SLUG, "mal_id": 55651}
    refused = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_poster", arguments))
    assert refused["ok"] is False and asked == posted == []
    asyncio.run(mcp._tool_manager.call_tool("snitt_plan_poster", arguments))
    assert asked == posted == []
    saved = asyncio.run(mcp._tool_manager.call_tool("snitt_apply_poster", {**arguments, "allow_save": True}))
    assert saved["ok"] is True
    assert asked == [MAL_LARGE] and len(posted) == 1
    assert list(temp_root.iterdir()) == []


def test_large_mal_image_address() -> None:
    assert mal_large_image_url(MAL_IMAGE) == mal_large_image_url(MAL_LARGE) == MAL_LARGE
    assert mal_large_image_url(MAL_IMAGE.replace(".jpg", "t.webp?s=1")) == MAL_LARGE
    assert mal_large_image_url("https://example.com/136453.jpg") is None
    assert mal_large_image_url(None) is None


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


@pytest.mark.parametrize(("download", "message"), [
    (lambda request: httpx.Response(200, content=b"<html>poster.jpg</html>", headers={"content-type": "image/jpeg"}), "not a JPG"),
    (lambda request: httpx.Response(200, content=b"GIF89a" + b"\x00" * 20), "not a JPG"),
    (lambda request: httpx.Response(200, content=_JPEG + b"\x00" * (5 * 1024 * 1024)), "over 5 MB"),
    (lambda request: httpx.Response(404, content=_JPEG), "HTTP 404"),
    (lambda request: httpx.Response(302, headers={"location": "http://example.com/poster.jpg"}), "Only an https"),
    (lambda request: httpx.Response(302, headers={"location": "/again"}), "redirects"),
    (_timeout, "timed out"),
])
def test_a_bad_download_is_refused_and_leaves_no_file(
    temp_root: Path, download: Callable[[httpx.Request], httpx.Response], message: str,
) -> None:
    posted: list[bytes] = []
    with _url_client(download, posted) as client:
        plan = client.plan_poster(slug=SLUG, image_url=IMAGE_URL)
        with pytest.raises(SnittClientError, match=message):
            client.apply_poster(plan, allow_save=True)
    assert posted == []
    assert list(temp_root.iterdir()) == []


def test_a_slow_download_is_stopped(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("snitt_client.poster_plan._DOWNLOAD_MAX_SECONDS", -1)
    posted: list[bytes] = []
    with _url_client(lambda request: httpx.Response(200, content=_JPEG), posted) as client:
        plan = client.plan_poster(slug=SLUG, image_url=IMAGE_URL)
        with pytest.raises(SnittClientError, match="seconds"):
            client.apply_poster(plan, allow_save=True)
    assert posted == []


@pytest.mark.parametrize("url", ["http://example.com/a.jpg", "file:///etc/passwd", "ftp://example.com/a.jpg", "https:///a.jpg", "a.jpg"])
def test_only_https_urls_are_accepted(url: str) -> None:
    with _client() as client, pytest.raises(SnittClientError, match="https"):
        client.plan_poster(slug=SLUG, image_url=url)


def test_nothing_is_downloaded_for_a_sheet_that_has_a_poster() -> None:
    posted: list[bytes] = []

    def download(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected download {request.url}")

    with _url_client(download, posted, has_poster=True) as client:
        plan = client.plan_poster(slug=SLUG, image_url=IMAGE_URL)
        with pytest.raises(SnittClientError, match="already has a poster"):
            client.apply_poster(plan, allow_save=True)
    assert posted == []
