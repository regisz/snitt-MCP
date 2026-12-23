"""Repair plan for an existing sheet. Does not create a sheet or POST episodes."""

from __future__ import annotations

from typing import Any

import httpx
from bs4 import BeautifulSoup

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import (
    MalAnimeRecord,
    SourceClient,
    SourceReadError,
    mal_status_is_finished,
    normalize_imdb_id,
    parse_mal_aired_end_year,
)
from snitt_client.models import SaveResult, SheetSnapshot, TagRef
from snitt_client.poster_plan import existing_poster_urls
from snitt_client.source_links import (
    EPISODE_APPLY_REFUSED,
    GYARTO_MANUAL_WARNING,
    LINK_RULE,
    LINK_RULE_NOTE,
    collect_mal_links,
    is_series,
    mal_id_from_links,
    plan_mal_episodes,
    refuse_episode_create,
    urls_already_present,
)

BOOK_EDIT_APPLY_NOTE = (
    "Repair plans book[imdb_id], book[end_year], and book[duration] from the edit form. Apply does not POST "
    "form.edit_book: no sanitized Mentés sample exists for that save."
)
SERIES_DURATION_REASON = (
    "Series duration stays empty. Snitt has no episode-length field, so book[duration] is not recorded for a series."
)


def plan_repair(
    client: SnittClient,
    *,
    slug: str,
    mal_id: int | None = None,
    image_file: str | None = None,
    description: str | None = None,
    genres: list[str] | None = None,
    tags: list[str] | None = None,
    streaming: list[str] | None = None,
    source_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Plan missing links and other existing-sheet repairs. No POST and no new sheet.

    :param SnittClient client: Logged-in Snitt client.
    :param str slug: Existing sheet slug.
    :param int | None mal_id: MAL anime id. When omitted, read it from a sheet MAL link.
    :param str | None image_file: Caller-chosen poster file, used only if the sheet has no poster.
    :param str | None description: Caller description, planned only when the sheet has none.
    :param list[str] | None genres: Caller genre names.
    :param list[str] | None tags: Caller open tag names.
    :param list[str] | None streaming: Caller Snitt streaming service names.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :rtype: dict[str, Any]
    """
    requested_slug = slug.strip().strip("/")
    if not requested_slug or requested_slug == "uj":
        raise SnittClientError("Repair needs an existing sheet slug.")
    sheet = client.resolve_sheet(requested_slug)
    slug_key = sheet.slug
    existing_links = client.list_links(slug_key)
    existing_urls = [entry.url for entry in existing_links]
    poster_urls = existing_poster_urls(client, slug_key)
    descriptions = client.list_descriptions(slug_key)
    book_current = _read_book_edit_fields(client, slug_key, sheet.book_id)
    return _repair_plan_from_sheet(
        client,
        sheet=sheet,
        requested_slug=requested_slug,
        existing_urls=existing_urls,
        poster_urls=poster_urls,
        has_descriptions=bool(descriptions),
        book_current=book_current,
        book_path=f"/filmek/{slug_key}/szerkesztes",
        mal_id=mal_id,
        image_file=image_file,
        description=description,
        genres=genres,
        tags=tags,
        streaming=streaming,
        source_transport=source_transport,
        sheet_exists=True,
    )


def plan_repair_for_new_sheet(
    client: SnittClient,
    *,
    title: str,
    create_fields: dict[str, str],
    genre_names: list[str],
    mal_id: int | None = None,
    image_file: str | None = None,
    description: str | None = None,
    genres: list[str] | None = None,
    tags: list[str] | None = None,
    streaming: list[str] | None = None,
    source_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Plan the same repair steps for the empty sheet that create would produce. No POST and no new sheet.

    :param SnittClient client: Snitt client. The sheet is not read, because create has not written it yet.
    :param str title: Title that the create plan would write.
    :param dict[str, str] create_fields: Create-form fields, including book[imdb_id] when create would write it.
    :param list[str] genre_names: Genre names that the create POST would put on the sheet.
    :param int | None mal_id: MAL anime id.
    :param str | None image_file: Caller-chosen poster file.
    :param str | None description: Caller description.
    :param list[str] | None genres: Caller genre names.
    :param list[str] | None tags: Caller open tag names.
    :param list[str] | None streaming: Caller Snitt streaming service names.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :rtype: dict[str, Any]
    """
    sheet = SheetSnapshot(
        slug="",
        url="",
        title=title,
        csrf_token=None,
        all_tags=[TagRef(name=name) for name in genre_names if name],
    )
    book_current = {
        "book[imdb_id]": (create_fields.get("book[imdb_id]") or "").strip(),
        "book[end_year]": "",
        "book[publisher]": "",
        "book[duration]": (create_fields.get("book[duration]") or "").strip(),
    }
    return _repair_plan_from_sheet(
        client,
        sheet=sheet,
        requested_slug="",
        existing_urls=[],
        poster_urls=[],
        has_descriptions=False,
        book_current=book_current,
        book_path="GET /filmek/<slug>/szerkesztes after create",
        mal_id=mal_id,
        image_file=image_file,
        description=description,
        genres=genres,
        tags=tags,
        streaming=streaming,
        source_transport=source_transport,
        sheet_exists=False,
    )


def _repair_plan_from_sheet(
    client: SnittClient,
    *,
    sheet: SheetSnapshot,
    requested_slug: str,
    existing_urls: list[str],
    poster_urls: list[str],
    has_descriptions: bool,
    book_current: dict[str, str],
    book_path: str,
    mal_id: int | None,
    image_file: str | None,
    description: str | None,
    genres: list[str] | None,
    tags: list[str] | None,
    streaming: list[str] | None,
    source_transport: httpx.BaseTransport | None,
    sheet_exists: bool,
) -> dict[str, Any]:
    """Build the repair plan from sheet state. Used for a live sheet and for the sheet create would produce.

    :param SnittClient client: Snitt client.
    :param SheetSnapshot sheet: Live sheet, or the projected sheet that create would produce.
    :param str requested_slug: Slug the caller asked for. Empty when the sheet does not exist yet.
    :param list[str] existing_urls: Link URLs already on the sheet.
    :param list[str] poster_urls: Poster URLs already on the sheet.
    :param bool has_descriptions: Whether the sheet already has a description.
    :param dict[str, str] book_current: Current book[imdb_id], book[end_year], book[publisher], and book[duration].
    :param str book_path: Edit-form path named in the book-field plan.
    :param int | None mal_id: Caller MAL id. When omitted, read it from the sheet links.
    :param str | None image_file: Caller poster file.
    :param str | None description: Caller description.
    :param list[str] | None genres: Caller genre names.
    :param list[str] | None tags: Caller open tag names.
    :param list[str] | None streaming: Caller streaming service names.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :param bool sheet_exists: True when the plan read a live sheet.
    :rtype: dict[str, Any]
    """
    slug_key = sheet.slug
    resolved_mal = mal_id or mal_id_from_links(existing_urls)
    notes = [
        LINK_RULE_NOTE,
        "Repair expects an existing sheet and does not create one.",
        EPISODE_APPLY_REFUSED,
        "Plan only. Apply requires allow_save.",
        BOOK_EDIT_APPLY_NOTE,
        GYARTO_MANUAL_WARNING,
    ]
    if not sheet_exists:
        notes.append("This repair plan is for the sheet that create would produce. The sheet does not exist yet.")
    links: list[dict[str, Any]] = []
    missing_links: list[dict[str, Any]] = []
    empty_links = {kind: "No MAL id was available from the caller or the sheet links." for kind in LINK_RULE}
    episodes: list[dict[str, Any]] = []
    series = False
    mal_summary = None
    mal_record: MalAnimeRecord | None = None
    transport = source_transport if source_transport is not None else client.source_transport
    if resolved_mal is not None:
        with SourceClient(transport=transport) as sources:
            try:
                html = sources.fetch_mal_html(f"https://myanimelist.net/anime/{resolved_mal}")
                mal = sources.fetch_mal_anime(resolved_mal)
            except SourceReadError as exc:
                raise SnittClientError(str(exc)) from exc
            links, empty_links = collect_mal_links(html, mal)
            series = is_series(mal)
            mal_record = mal
            mal_summary = {
                "mal_id": mal.mal_id,
                "type": mal.media_type,
                "episodes": mal.episodes_text,
                "canonical_url": mal.canonical_url,
                "status": mal.status_text,
                "aired": mal.aired_text,
            }
            if series:
                planned, episode_note = plan_mal_episodes(sources, mal)
                if episode_note:
                    notes.append(episode_note)
                existing_numbers: set[int] = set()
                if sheet_exists:
                    existing_numbers = {
                        entry.episode_number for entry in client.list_episodes(slug_key) if entry.episode_number
                    }
                for item in planned:
                    row = dict(item)
                    row["already_present"] = item["episode_number"] in existing_numbers
                    row["action"] = "update" if row["already_present"] else "create"
                    episodes.append(row)
    for link in links:
        present = urls_already_present(link["url"], existing_urls)
        row = dict(link)
        row["already_present"] = present
        if not present:
            missing_links.append(row)
    poster = {
        "already_present": bool(poster_urls),
        "existing": poster_urls,
        "image_file": image_file,
        "note": "Poster upload is planned only when the sheet has no poster and the caller chose a file.",
    }
    caller_genres = [item.strip() for item in (genres or []) if item.strip()]
    if series and "sorozat" not in caller_genres and not sheet.has_tag_named("sorozat"):
        caller_genres.append("sorozat")
    if sheet_exists and slug_key != requested_slug:
        notes.append(f"Requested slug {requested_slug!r} continued on the same book at slug {slug_key!r}.")
    missing_genres = [name for name in caller_genres if not sheet.has_tag_named(name)]
    missing_tags = [item.strip() for item in (tags or []) if item.strip() and not sheet.has_tag_named(item.strip())]
    missing_streaming = [
        item.strip()
        for item in (streaming or [])
        if item.strip() and not sheet.has_streaming_named(item.strip())
    ]
    description_text = (description or "").strip() or None
    series_sheet = series or sheet.has_tag_named("sorozat")
    if sheet_exists and not series_sheet and (book_current.get("book[duration]") or "").strip():
        try:
            series_sheet = bool(client.list_episodes(slug_key))
        except (SnittClientError, httpx.HTTPError):
            series_sheet = False
    book_fields = _book_fields_from_current(book_current, existing_urls, mal_record, book_path, series=series_sheet)
    return {
        "kind": "repair",
        "slug": slug_key,
        "requested_slug": requested_slug,
        "book_id": sheet.book_id,
        "title": sheet.title,
        "dry_run": True,
        "saved": False,
        "apply_allowed": True,
        "episode_apply_allowed": False,
        "creates_sheet": False,
        "link_rule": list(LINK_RULE),
        "mal": mal_summary,
        "links": links,
        "missing_links": missing_links,
        "empty_links": empty_links,
        "existing_link_urls": existing_urls,
        "poster": poster,
        "description": {
            "caller": description_text,
            "already_present": has_descriptions,
            "planned": bool(description_text) and not has_descriptions,
        },
        "missing_genres": missing_genres,
        "missing_tags": missing_tags,
        "missing_streaming": missing_streaming,
        "episodes": episodes,
        "book_fields": book_fields,
        "notes": notes,
    }


def apply_repair(client: SnittClient, plan: dict[str, Any], *, allow_save: bool) -> SaveResult:
    """Apply missing repair steps when allow_save is true. Never creates a sheet or episode.

    :param SnittClient client: Logged-in Snitt client.
    :param dict[str, Any] plan: Repair plan from ``plan_repair``.
    :param bool allow_save: Explicit write gate.
    :rtype: SaveResult
    """
    if not allow_save:
        raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
    book_id = plan.get("book_id")
    slug = plan["slug"]
    sheet = client.resolve_sheet(slug, book_id=book_id)
    slug = sheet.slug
    book_id = sheet.book_id
    details: dict[str, Any] = {
        "slug": slug,
        "requested_slug": plan.get("requested_slug") or slug,
        "links": [],
        "creates_sheet": False,
        "book_fields": plan.get("book_fields"),
        "warnings": [GYARTO_MANUAL_WARNING, BOOK_EDIT_APPLY_NOTE],
    }

    def refresh() -> None:
        nonlocal slug, book_id
        current = client.resolve_sheet(slug, book_id=book_id)
        slug = current.slug
        book_id = current.book_id
        details["slug"] = slug

    for link in plan.get("missing_links") or []:
        link_plan = client.plan_add_link(slug, link["url"], title=link.get("title"))
        if link_plan.already_present:
            details["links"].append({"url": link["url"], "skipped": "already present"})
            continue
        details["links"].append(client.save_link(link_plan, allow_save=True).to_dict())
        refresh()
    poster = plan.get("poster") or {}
    if poster.get("image_file") and not poster.get("already_present"):
        poster_plan = client.plan_poster(slug=slug, image_file=poster["image_file"])
        details["poster"] = client.apply_poster(poster_plan, allow_save=True).to_dict()
        refresh()
    description = plan.get("description") or {}
    if description.get("planned") and description.get("caller"):
        desc_plan = client.plan_add_description(slug, description["caller"])
        details["description"] = client.save_description(desc_plan, allow_save=True).to_dict()
        refresh()
    for name in plan.get("missing_genres") or []:
        details.setdefault("genres", []).append(
            client.save_tagging(client.plan_add_genre(slug, name), allow_save=True).to_dict()
        )
        refresh()
    for name in plan.get("missing_tags") or []:
        details.setdefault("tags", []).append(
            client.save_tagging(client.plan_add_tag(slug, name), allow_save=True).to_dict()
        )
        refresh()
    for name in plan.get("missing_streaming") or []:
        details.setdefault("streaming", []).append(
            client.save_streaming(client.plan_add_streaming(slug, service_name=name), allow_save=True).to_dict()
        )
        refresh()
    try:
        refuse_episode_create()
    except SnittClientError as exc:
        details["episodes"] = {"ok": False, "error": str(exc)}
    details["warnings"] = [GYARTO_MANUAL_WARNING, BOOK_EDIT_APPLY_NOTE]
    return SaveResult(
        ok=False,
        status_code=200,
        response_content_type=None,
        response_body="",
        verified=False,
        verify_details=details,
    )


def _book_fields_from_current(
    current: dict[str, str],
    existing_urls: list[str],
    mal: MalAnimeRecord | None,
    path: str,
    *,
    series: bool = False,
) -> dict[str, Any]:
    """Plan edit-form IMDb id, end year, and duration from current values. Gyártó stays empty.

    :param dict[str, str] current: Current book[imdb_id], book[end_year], book[publisher], and book[duration].
    :param list[str] existing_urls: Link URLs already on the sheet.
    :param MalAnimeRecord | None mal: Parsed MAL record when a MAL id was available.
    :param str path: Edit-form path named in the plan.
    :param bool series: True when MAL, the sorozat genre, or existing episodes mark the sheet as a series.
    :rtype: dict[str, Any]
    """
    imdb = _plan_imdb_field(current.get("book[imdb_id]") or "", existing_urls, mal)
    end_year = _plan_end_year_field(current.get("book[end_year]") or "", mal)
    duration = _plan_duration_field(current.get("book[duration]") or "", series)
    publisher_current = current.get("book[publisher]") or ""
    return {
        "form": "form.edit_book",
        "path": path,
        "book[imdb_id]": imdb,
        "book[end_year]": end_year,
        "book[duration]": duration,
        "book[publisher]": {
            "field": "book[publisher]",
            "label": "Gyártó",
            "current": publisher_current,
            "planned": None,
            "warning": GYARTO_MANUAL_WARNING,
        },
        "apply_writes_book_fields": False,
    }


def _read_book_edit_fields(client: SnittClient, slug: str, book_id: int | None) -> dict[str, str]:
    """GET the edit form and return book[imdb_id], book[end_year], book[publisher], and book[duration].

    :param SnittClient client: Snitt client.
    :param str slug: Current sheet slug.
    :param int | None book_id: Expected book id.
    :rtype: dict[str, str]
    """
    response = client._client.get(f"/filmek/{slug}/szerkesztes")
    response.raise_for_status()
    client.require_sheet_resource(slug, response, book_id=book_id)
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.select_one("form.edit_book")
    if form is None:
        raise SnittClientError(f"GET /filmek/{slug}/szerkesztes did not return form.edit_book.")
    values: dict[str, str] = {}
    for name in ("book[imdb_id]", "book[end_year]", "book[publisher]"):
        field = form.select_one(f'[name="{name}"]')
        if field is None:
            raise SnittClientError(f"Edit form is missing {name}.")
        values[name] = (field.get("value") or "").strip()
    duration = form.select_one('[name="book[duration]"]')
    values["book[duration]"] = ((duration.get("value") if duration is not None else "") or "").strip()
    return values


def _plan_imdb_field(current: str, existing_urls: list[str], mal: MalAnimeRecord | None) -> dict[str, Any]:
    """Plan book[imdb_id] from the current field, a sheet IMDb link, or a MAL IMDb URL.

    :param str current: Current edit-form value.
    :param list[str] existing_urls: Sheet link URLs.
    :param MalAnimeRecord | None mal: Parsed MAL record.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[imdb_id]",
        "label": "IMDb.com link vagy azonosító",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
    }
    if current:
        row["reason"] = "book[imdb_id] is already filled."
        return row
    for url in existing_urls:
        planned = _imdb_id_or_none(url)
        if planned:
            row["planned"] = planned
            row["source"] = f"sheet link {url}"
            return row
    if mal is not None and mal.imdb_url:
        planned = _imdb_id_or_none(mal.imdb_url)
        if planned:
            row["planned"] = planned
            row["source"] = f"MAL {mal.mal_id} IMDb link"
            return row
    row["reason"] = "The sheet links and the MAL page gave no IMDb URL or tt id; book[imdb_id] stays empty."
    return row


def _plan_duration_field(current: str, series: bool) -> dict[str, Any]:
    """Plan book[duration]. A series stays empty because Snitt has no episode-length field.

    :param str current: Current edit-form value.
    :param bool series: True when the sheet is a series.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[duration]",
        "label": "Hossz",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
    }
    if series:
        if current:
            row["planned"] = ""
            row["reason"] = f"{SERIES_DURATION_REASON} Clear the filled series duration."
        else:
            row["reason"] = SERIES_DURATION_REASON
        return row
    if current:
        row["reason"] = "book[duration] is already filled."
        return row
    row["reason"] = "Duration stays empty unless the sheet is not a series and a verified movie minute value exists."
    return row


def _plan_end_year_field(current: str, mal: MalAnimeRecord | None) -> dict[str, Any]:
    """Plan book[end_year] only when MAL Status is Finished Airing and Aired gives an end year.

    :param str current: Current edit-form value.
    :param MalAnimeRecord | None mal: Parsed MAL record.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[end_year]",
        "label": "Befejezés éve (befejezett sorozat esetén)",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
    }
    if current:
        row["reason"] = "book[end_year] is already filled."
        return row
    if mal is None:
        row["reason"] = "No MAL page was read; book[end_year] stays empty."
        return row
    if not mal_status_is_finished(mal.status_text):
        row["reason"] = (
            f"MAL Status is {mal.status_text!r}; the source did not state that the series is finished. "
            "Episode count is not an end year. book[end_year] stays empty."
        )
        return row
    end_year = parse_mal_aired_end_year(mal.aired_text)
    if end_year is None:
        row["reason"] = (
            f"MAL Status is Finished Airing, but Aired {mal.aired_text!r} gave no end year. book[end_year] stays empty."
        )
        return row
    row["planned"] = str(end_year)
    row["source"] = f"MAL {mal.mal_id} Status {mal.status_text!r} and Aired {mal.aired_text!r}"
    return row


def _imdb_id_or_none(value: str) -> str | None:
    """Return a tt id when ``value`` is an IMDb id or title URL.

    :param str value: Candidate id or URL.
    :rtype: str | None
    """
    try:
        return normalize_imdb_id(value)
    except SourceReadError:
        return None

