"""Poster plan from the verified GET form and gated apply from the Mentés sample."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import SourceClient, SourceReadError
from snitt_client.models import PosterPlan, SaveResult

POSTER_POST_VERIFIED = (
    "Verified POST /filmek/<slug>/plakatok (2026-12-22 Mentés sample): multipart utf8, authenticity_token, "
    "cover[image], commit=Mentés; success is 302 Location /filmek/<slug>, then a /system/covers/ image on the sheet."
)
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHEET_SLUG_RE = re.compile(r"^/filmek/([^/?#]+)/?$")
_LABEL_MAX_BYTES = 5 * 1024 * 1024
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_CONTENT_TYPES = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def plan_poster(
    client: SnittClient,
    *,
    slug: str,
    mal_id: int | None = None,
    image_url: str | None = None,
    image_file: str | None = None,
    source_transport: httpx.BaseTransport | None = None,
) -> PosterPlan:
    """GET the poster form and build a dry-run plan. Does not upload.

    MAL ``image_url`` is offered only as a candidate. The caller chooses the file
    with ``image_url`` or ``image_file``. Neither choice is treated as a verified
    official poster.

    :param SnittClient client: Logged-in Snitt client used for the form GET.
    :param str slug: Existing sheet slug.
    :param int | None mal_id: Optional MAL anime id whose image_url is a candidate.
    :param str | None image_url: Caller-chosen candidate URL.
    :param str | None image_file: Caller-chosen local file path.
    :param httpx.BaseTransport | None source_transport: Optional MAL HTTP transport.
    :rtype: PosterPlan
    """
    slug_key = _normalize_slug(slug)
    if image_url and image_file:
        raise SnittClientError("Pass only one of image_url or image_file; the caller chooses the poster file.")
    form_path = f"/filmek/{slug_key}/plakatok/uj"
    response = client._client.get(form_path)
    response.raise_for_status()
    form = parse_poster_form_html(response.text, slug=slug_key)
    candidate = None
    sources_note = "No MAL id was given; no MAL image_url candidate was fetched."
    if mal_id is not None:
        transport = source_transport if source_transport is not None else client.source_transport
        with SourceClient(transport=transport) as sources_http:
            try:
                mal = sources_http.fetch_mal_anime(mal_id)
            except SourceReadError as exc:
                raise SnittClientError(str(exc)) from exc
        if mal.image_url:
            candidate = {
                "source": "mal",
                "mal_id": mal.mal_id,
                "image_url": mal.image_url,
                "official_poster_verified": False,
                "note": "MAL image_url is a candidate file only, not a verified official Snitt poster.",
            }
            sources_note = f"MAL {mal.mal_id} image_url offered as a candidate; caller must choose."
        else:
            sources_note = f"MAL {mal.mal_id} page had no verified image_url; no candidate offered."
    chosen = _chosen_file(image_url=image_url, image_file=image_file)
    notes = [
        "Poster upload is separate from create. Apply needs allow_save and a caller-chosen local image_file.",
        "Form label: Kép (legfeljebb 5 MB, JPG, PNG vagy WEBP). cover[image] is required.",
        "Modal GET has no authenticity_token; the full-page GET used here includes hidden authenticity_token.",
        "Help text on milyen-plakatot-tolthetek-fel is content guidance; this plan does not judge official status.",
        sources_note,
        "Caller choice is recorded only when image_url or image_file is passed. MAL candidate is not auto-selected.",
        "Apply refuses when the sheet coverbox or poster list already has a /system/covers/ image.",
        POSTER_POST_VERIFIED,
    ]
    fields = {
        "utf8": form["utf8"],
        "cover[image]": chosen["value"] if chosen else "",
        "commit": form["commit"],
    }
    return PosterPlan(
        kind="poster",
        slug=slug_key,
        method=form["method"],
        path=form["action"],
        form_path=form_path,
        dry_run=True,
        saved=False,
        apply_allowed=True,
        csrf_token_present=form["csrf_token_present"],
        form=form,
        fields=fields,
        candidate=candidate,
        chosen=chosen,
        notes=tuple(notes),
    )


def apply_poster(client: SnittClient, plan: PosterPlan, *, allow_save: bool) -> SaveResult:
    """POST the verified multipart poster form, then re-fetch the sheet cover.

    Refuses without allow_save, without a local image_file, and when the sheet
    already has a poster. Success is the verified 302 Location sheet plus a
    ``/system/covers/`` image in ``div.coverbox``.

    :param SnittClient client: Logged-in Snitt client.
    :param PosterPlan plan: Dry-run poster plan.
    :param bool allow_save: Explicit write gate.
    :rtype: SaveResult
    """
    if not allow_save:
        raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
    chosen = plan.chosen or {}
    if chosen.get("source") != "caller_image_file":
        raise SnittClientError("Refusing poster upload: apply needs a caller-chosen local image_file from the Mentés sample.")
    if not chosen.get("label_type_ok") or not chosen.get("label_size_ok"):
        raise SnittClientError("Refusing poster upload: local file is outside the form label JPG/PNG/WEBP and 5 MB.")
    existing = existing_poster_urls(client, plan.slug)
    if existing:
        raise SnittClientError(f"Refusing poster upload: sheet already has a poster {existing[0]}.")
    form_fields, file_part = _poster_post_parts(client, plan)
    response = client._client.post(plan.path, data=form_fields, files=file_part, follow_redirects=False)
    location = response.headers.get("location")
    slug = _slug_from_location(location, client.base_url)
    details: dict[str, Any] = {
        "location": location,
        "slug": slug,
        "url": urljoin(client.base_url + "/", f"filmek/{slug}") if slug else None,
    }
    verified = False
    if response.status_code == 302 and slug == plan.slug:
        sheet = client._client.get(f"/filmek/{plan.slug}")
        sheet.raise_for_status()
        listing = client._client.get(f"/filmek/{plan.slug}/plakatok")
        listing.raise_for_status()
        coverbox = coverbox_cover_urls(sheet.text)
        list_covers = poster_list_cover_urls(listing.text)
        details.update(
            {
                "coverbox_covers": coverbox,
                "plakatok_covers": list_covers,
                "cover_url": coverbox[0] if coverbox else None,
            }
        )
        verified = bool(coverbox)
    return SaveResult(
        ok=response.status_code == 302 and slug == plan.slug and verified,
        status_code=response.status_code,
        response_content_type=response.headers.get("content-type"),
        response_body=response.text[:4000],
        verified=verified,
        verify_details=details,
    )


def existing_poster_urls(client: SnittClient, slug: str) -> list[str]:
    """Return existing poster URLs from the sheet coverbox and poster list.

    :param SnittClient client: Snitt client.
    :param str slug: Sheet slug.
    :rtype: list[str]
    """
    sheet = client._client.get(f"/filmek/{slug}")
    sheet.raise_for_status()
    client.require_sheet_resource(slug, sheet)
    listing = client._client.get(f"/filmek/{slug}/plakatok")
    listing.raise_for_status()
    client.require_sheet_resource(slug, listing)
    found: list[str] = []
    for url in coverbox_cover_urls(sheet.text) + poster_list_cover_urls(listing.text):
        if url not in found:
            found.append(url)
    return found


def coverbox_cover_urls(html: str) -> list[str]:
    """Return ``/system/covers/`` image URLs inside ``div.coverbox``.

    :param str html: Sheet HTML.
    :rtype: list[str]
    """
    soup = BeautifulSoup(html, "html.parser")
    box = soup.select_one("div.coverbox")
    if box is None:
        return []
    return _cover_urls(box)


def poster_list_cover_urls(html: str) -> list[str]:
    """Return ``/system/covers/`` image URLs from GET ``/filmek/<slug>/plakatok``.

    :param str html: Poster list HTML.
    :rtype: list[str]
    """
    return _cover_urls(BeautifulSoup(html, "html.parser"))


def parse_poster_form_html(html: str, *, slug: str) -> dict[str, Any]:
    """Parse verified ``form#new_cover`` facts from a poster-form GET.

    :param str html: Full-page or modal HTML.
    :param str slug: Sheet slug expected in the form action.
    :rtype: dict[str, Any]
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    heading_text = heading.get_text(" ", strip=True) if heading else ""
    if heading_text != "Plakát hozzáadása":
        raise SnittClientError(f"Poster form GET has no h1 'Plakát hozzáadása' (got {heading_text!r}).")
    form = soup.select_one("form#new_cover")
    if form is None:
        raise SnittClientError("Poster form GET did not return form#new_cover.")
    action = form.get("action") or ""
    expected_action = f"/filmek/{slug}/plakatok"
    if action != expected_action:
        raise SnittClientError(f"Poster form action {action!r} does not match {expected_action!r}.")
    method = (form.get("method") or "").upper()
    if method != "POST":
        raise SnittClientError(f"Poster form method is {method!r}, expected POST.")
    enctype = form.get("enctype") or ""
    if enctype != "multipart/form-data":
        raise SnittClientError(f"Poster form enctype is {enctype!r}, expected multipart/form-data.")
    image = form.select_one('input[name="cover[image]"]')
    if image is None or (image.get("type") or "") != "file":
        raise SnittClientError("Poster form is missing file input cover[image].")
    commit = form.select_one('input[name="commit"]')
    commit_value = commit.get("value") if commit is not None else None
    if commit_value != "Mentés":
        raise SnittClientError(f"Poster form commit is {commit_value!r}, expected Mentés.")
    utf8_el = form.select_one('input[name="utf8"]')
    utf8_value = utf8_el.get("value") if utf8_el is not None and utf8_el.get("value") else "✓"
    label = form.select_one('label[for="cover_image"]')
    label_text = label.get_text(" ", strip=True) if label is not None else ""
    token_el = form.select_one('input[name="authenticity_token"]')
    return {
        "heading": heading_text,
        "form_id": "new_cover",
        "method": method,
        "action": action,
        "enctype": enctype,
        "data_remote": form.get("data-remote"),
        "data_type": form.get("data-type"),
        "utf8": utf8_value,
        "image_field": "cover[image]",
        "image_required": image.has_attr("required"),
        "image_accept": image.get("accept"),
        "label": label_text,
        "commit": commit_value,
        "csrf_token_present": bool(token_el and token_el.get("value")),
    }


def _normalize_slug(slug: str) -> str:
    value = (slug or "").strip().strip("/")
    if value.startswith("filmek/"):
        value = value[len("filmek/") :]
    if not _SLUG_RE.match(value) or value == "uj":
        raise SnittClientError(f"Not a sheet slug: {slug!r}")
    return value


def _chosen_file(*, image_url: str | None, image_file: str | None) -> dict[str, Any] | None:
    if image_url:
        parsed = urlparse(image_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise SnittClientError(f"image_url must be an http(s) URL: {image_url!r}")
        return {
            "source": "caller_image_url",
            "value": image_url.strip(),
            "official_poster_verified": False,
            "downloaded": False,
        }
    if image_file:
        path = Path(image_file).expanduser()
        if not path.is_file():
            raise SnittClientError(f"image_file is not a readable file: {image_file!r}")
        data = path.read_bytes()
        kind = _image_kind(data)
        return {
            "source": "caller_image_file",
            "value": str(path),
            "bytes": len(data),
            "detected_type": kind,
            "label_type_ok": kind in {"jpeg", "png", "webp"},
            "label_size_ok": len(data) <= _LABEL_MAX_BYTES,
            "official_poster_verified": False,
            "note": "Size and type checks use the form label only; server Mentés rules are unverified.",
        }
    return None


def _poster_post_parts(client: SnittClient, plan: PosterPlan) -> tuple[dict[str, str], dict[str, tuple[str, bytes, str]]]:
    response = client._client.get(plan.form_path)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.select_one("form#new_cover")
    if form is None:
        raise SnittClientError("GET poster form did not return form#new_cover.")
    token_el = form.select_one('input[name="authenticity_token"]')
    token = token_el.get("value") if token_el else None
    if not token:
        raise SnittClientError("Missing authenticity_token on the full-page poster form.")
    utf8_el = form.select_one('input[name="utf8"]')
    commit_el = form.select_one('input[name="commit"]')
    path = Path(str(plan.chosen["value"]))
    data = path.read_bytes()
    kind = _image_kind(data)
    if kind not in _CONTENT_TYPES:
        raise SnittClientError("Refusing poster upload: local file is not JPG, PNG, or WEBP.")
    fields = {
        "utf8": utf8_el.get("value") if utf8_el and utf8_el.get("value") else "✓",
        "authenticity_token": token,
        "commit": commit_el.get("value") if commit_el and commit_el.get("value") else "Mentés",
    }
    files = {"cover[image]": (path.name, data, _CONTENT_TYPES[kind])}
    return fields, files


def _slug_from_location(location: str | None, base_url: str) -> str | None:
    if not location:
        return None
    path = urlparse(urljoin(base_url + "/", location)).path
    match = _SHEET_SLUG_RE.match(path)
    if not match or match.group(1) == "uj":
        return None
    return match.group(1)


def _cover_urls(node: BeautifulSoup | Any) -> list[str]:
    urls: list[str] = []
    for img in node.select("img"):
        src = img.get("src") or ""
        if "/system/covers/" in src and src not in urls:
            urls.append(src)
    return urls


def _image_kind(data: bytes) -> str | None:
    if data.startswith(_JPEG_MAGIC):
        return "jpeg"
    if data.startswith(_PNG_MAGIC):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
