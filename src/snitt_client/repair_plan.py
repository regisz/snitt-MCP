"""Repair plan for an existing sheet. Does not create a sheet or POST episodes."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import httpx
from bs4 import BeautifulSoup

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import (
    MalAnimeRecord,
    SourceClient,
    SourceReadError,
    join_producers,
    mal_status_is_finished,
    normalize_imdb_id,
    parse_mal_aired_end_year,
    parse_mal_aired_start,
    split_producers,
)
from snitt_client.form_fields import browser_form_fields, token_input_values
from snitt_client.models import SaveResult, SheetSnapshot, TagRef
from snitt_client.parse import parse_sheet_html
from snitt_client.poster_plan import existing_poster_urls
from snitt_client.source_links import (
    EPISODE_APPLY_REFUSED,
    GYARTO_RULE,
    LINK_RULE,
    LINK_RULE_NOTE,
    OTHER_STREAMING,
    OTHER_STREAMING_RULE,
    collect_mal_links,
    is_series,
    mal_id_from_links,
    plan_mal_episodes,
    refuse_episode_create,
    urls_already_present,
)

BOOK_EDIT_APPLY_NOTE = (
    "Apply POSTs the sampled form.edit_book Mentés only when allow_save is true, and only for fields still present on the "
    "form. Locked fields are not posted. Repair does not submit hibajavitas."
)
BOOK_EDIT_MENTES_FIELDS = ("book[imdb_id]", "book[end_year]", "book[duration]", "book[publisher]")
SERIES_DURATION_REASON = (
    "Series duration stays empty. Snitt has no episode-length field, so book[duration] is not recorded for a series."
)
LOCKED_FIELD_REASON = (
    "This field is locked: it is filled on the sheet and absent from form.edit_book. "
    "It can change only by hibabejelentés. Repair does not submit hibajavitas."
)
_BOOK_EDIT_FIELDS = ("book[imdb_id]", "book[end_year]", "book[publisher]", "book[duration]")
# Three selects on the form, one ISO date in the plan.
PREMIERE_FIELD = "book[original_released_on]"
PREMIERE_LABEL = "Eredeti bemutató"
# Text fields that are empty in the HTML; the page's script puts the stored ids in them.
_SCRIPT_FILLED = ("book[genre]", "book[nationality]", "book[warning]")
_PREMIERE_PARTS = tuple(f"book[original_released_on({part}i)]" for part in (1, 2, 3))
_PLAN_STEP_KEYS = {
    "links": "missing_links",
    "genres": "missing_genres",
    "tags": "missing_tags",
    "streaming": "missing_streaming",
}
BOOK_STEPS = {
    "imdb_id": "book[imdb_id]",
    "end_year": "book[end_year]",
    "publisher": "book[publisher]",
    "duration": "book[duration]",
    "premiere": PREMIERE_FIELD,
}
REPAIR_STEPS: tuple[str, ...] = (*_PLAN_STEP_KEYS, "poster", "description", *BOOK_STEPS)
_LOCK_KEYS = {
    "book[imdb_id]": "imdb_id",
    "book[end_year]": "end_year",
    "book[publisher]": "publisher",
    "book[duration]": "duration",
}
_YEAR_SPAN_RE = re.compile(r"\((\d{4})(?:\s*[–-]\s*(\d{4}))?\)")
_IMDB_HREF_RE = re.compile(r"imdb\.com/title/(tt\d+)", re.IGNORECASE)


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
    imdb_id: str | None = None,
    only: list[str] | None = None,
    premiere: str | None = None,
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
    :param str | None imdb_id: IMDb id or title URL that the caller found on IMDb. Wins over the sheet links and MAL.
    :param list[str] | None only: Steps from ``REPAIR_STEPS`` to keep. None keeps every step.
    :param str | None premiere: Original premiere as ``YYYY-MM-DD`` that the caller found, for example on AniDB. Wins over MAL.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :rtype: dict[str, Any]
    """
    only_steps = _checked_steps(only)
    caller_imdb = _checked_imdb_id(imdb_id)
    caller_premiere = _checked_premiere(premiere)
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
    plan = _repair_plan_from_sheet(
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
        caller_imdb=caller_imdb,
        caller_premiere=caller_premiere,
    )
    return _keep_only_steps(plan, only_steps)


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
        PREMIERE_FIELD: _premiere_text([create_fields.get(name) or "" for name in _PREMIERE_PARTS]),
        "locked_fields": [],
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
    book_current: dict[str, Any],
    book_path: str,
    mal_id: int | None,
    image_file: str | None,
    description: str | None,
    genres: list[str] | None,
    tags: list[str] | None,
    streaming: list[str] | None,
    source_transport: httpx.BaseTransport | None,
    sheet_exists: bool,
    caller_imdb: str | None = None,
    caller_premiere: str | None = None,
) -> dict[str, Any]:
    """Build the repair plan from sheet state. Used for a live sheet and for the sheet create would produce.

    :param SnittClient client: Snitt client.
    :param SheetSnapshot sheet: Live sheet, or the projected sheet that create would produce.
    :param str requested_slug: Slug the caller asked for. Empty when the sheet does not exist yet.
    :param list[str] existing_urls: Link URLs already on the sheet.
    :param list[str] poster_urls: Poster URLs already on the sheet.
    :param bool has_descriptions: Whether the sheet already has a description.
    :param dict[str, Any] book_current: Current book[imdb_id], book[end_year], book[publisher], book[duration], and locked_fields.
    :param str book_path: Edit-form path named in the book-field plan.
    :param int | None mal_id: Caller MAL id. When omitted, read it from the sheet links.
    :param str | None image_file: Caller poster file.
    :param str | None description: Caller description.
    :param list[str] | None genres: Caller genre names.
    :param list[str] | None tags: Caller open tag names.
    :param list[str] | None streaming: Caller streaming service names.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :param bool sheet_exists: True when the plan read a live sheet.
    :param str | None caller_imdb: Checked IMDb id from the caller.
    :param str | None caller_premiere: Checked original premiere from the caller.
    :rtype: dict[str, Any]
    """
    slug_key = sheet.slug
    resolved_mal = mal_id or mal_id_from_links(existing_urls)
    notes = [
        LINK_RULE_NOTE,
        OTHER_STREAMING_RULE,
        "Repair expects an existing sheet and does not create one.",
        EPISODE_APPLY_REFUSED,
        "Plan only. Apply requires allow_save.",
        BOOK_EDIT_APPLY_NOTE,
        GYARTO_RULE,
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
    skipped_streaming = [link for link in links if link["kind"] == OTHER_STREAMING]
    links = [link for link in links if link["kind"] != OTHER_STREAMING]
    if caller_imdb is not None:
        links = [link for link in links if link["kind"] != "IMDb"]
        links.append(
            {
                "kind": "IMDb",
                "url": f"https://www.imdb.com/title/{caller_imdb}/",
                "title": "IMDb",
                "source": "caller imdb_id",
            }
        )
        empty_links.pop("IMDb", None)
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
    anime_sheet = mal_record is not None or sheet.has_tag_named("anime")
    locked_fields = tuple(book_current.get("locked_fields") or ())
    if locked_fields:
        notes.append(
            "Locked fields filled on the sheet and absent from form.edit_book: "
            + ", ".join(locked_fields)
            + ". Those fields can change only by hibabejelentés. Repair does not submit hibajavitas."
        )
    book_fields = _book_fields_from_current(
        book_current,
        existing_urls,
        mal_record,
        book_path,
        series=series_sheet,
        anime=anime_sheet,
        source_transport=transport,
        locked_fields=locked_fields,
        caller_imdb=caller_imdb,
    )
    book_fields[PREMIERE_FIELD] = _plan_premiere_field(
        client, sheet, book_current, existing_urls, mal_record, caller_mal_id=mal_id, caller=caller_premiere, sheet_exists=sheet_exists,
    )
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
        "skipped_streaming_links": skipped_streaming,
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


def _checked_steps(only: list[str] | None) -> tuple[str, ...] | None:
    """Return the caller's repair steps, or None when every step stays.

    :param list[str] | None only: Caller step names.
    :raises SnittClientError: When the list is empty or has an unknown step.
    :rtype: tuple[str, ...] | None
    """
    if only is None:
        return None
    steps = tuple(item.strip() for item in only)
    unknown = [step for step in steps if step not in REPAIR_STEPS]
    if unknown or not steps:
        raise SnittClientError(f"Unknown or empty only={list(only)!r}. Repair steps: {', '.join(REPAIR_STEPS)}.")
    return steps


def _checked_imdb_id(imdb_id: str | None) -> str | None:
    """Return the caller's IMDb id in ``tt`` form, or None when the caller gave none.

    :param str | None imdb_id: IMDb id or title URL.
    :raises SnittClientError: When the value is not an IMDb title id or URL.
    :rtype: str | None
    """
    if not (imdb_id or "").strip():
        return None
    try:
        return normalize_imdb_id(imdb_id)
    except SourceReadError as exc:
        raise SnittClientError(str(exc)) from exc


def _checked_premiere(premiere: str | None) -> str | None:
    """Return the caller's original premiere, or None when the caller gave none.

    :param str | None premiere: Date as ``YYYY-MM-DD``.
    :raises SnittClientError: When the value is not a full date.
    :rtype: str | None
    """
    text = (premiere or "").strip()
    if not text:
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise SnittClientError(f"premiere needs a full date as YYYY-MM-DD, got {premiere!r}.") from exc


def _premiere_text(parts: list[str]) -> str:
    """Join the year, month, and day of the form. A partly filled date stays visible, so it is not planned over.

    :param list[str] parts: Year, month, and day values.
    :rtype: str
    """
    return "-".join(part.strip().zfill(2) if part.strip() else "?" for part in parts) if any(part.strip() for part in parts) else ""


def _keep_only_steps(plan: dict[str, Any], steps: tuple[str, ...] | None) -> dict[str, Any]:
    """Take the steps the caller did not ask for out of the plan and list them in ``left_out``.

    :param dict[str, Any] plan: Full repair plan.
    :param tuple[str, ...] | None steps: Checked steps. None keeps the whole plan.
    :rtype: dict[str, Any]
    """
    if steps is None:
        return plan
    left_out: dict[str, Any] = {}
    for step, key in _PLAN_STEP_KEYS.items():
        if step not in steps and plan[key]:
            left_out[step] = plan[key]
            plan[key] = []
    if "poster" not in steps and plan["poster"]["image_file"]:
        left_out["poster"] = plan["poster"]["image_file"]
        plan["poster"]["image_file"] = None
    if "description" not in steps and plan["description"]["planned"]:
        left_out["description"] = plan["description"]["caller"]
        plan["description"]["planned"] = False
    for step, name in BOOK_STEPS.items():
        row = plan["book_fields"][name]
        if step not in steps and row["planned"] is not None:
            left_out[step] = row["planned"]
            row["planned"] = None
            row["reason"] = f"{name} was left out, because only does not name {step}."
    plan["only"] = list(steps)
    plan["left_out"] = left_out
    return plan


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
        "warnings": [GYARTO_RULE, BOOK_EDIT_APPLY_NOTE],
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
    details["book_edit"] = _apply_book_edit_mentes(client, slug, book_id, plan.get("book_fields") or {})
    refresh()
    details["warnings"] = [GYARTO_RULE, BOOK_EDIT_APPLY_NOTE]
    book_edit = details["book_edit"]
    details["failed_steps"] = _failed_steps(details)
    all_ok = not details["failed_steps"]
    return SaveResult(
        ok=all_ok,
        status_code=int(book_edit.get("status_code") or 200),
        response_content_type=book_edit.get("response_content_type"),
        response_body="",
        verified=all_ok,
        verify_details=details,
    )


def _failed_steps(details: dict[str, Any]) -> list[str]:
    """Return the repair steps whose save was not ok. Episode create is always refused, so it does not count.

    :param dict[str, Any] details: Per-step save results from ``apply_repair``.
    :rtype: list[str]
    """
    failed: list[str] = []
    for step in ("links", "poster", "description", "genres", "tags", "streaming", "book_edit"):
        saved = details.get(step) or []
        rows = [saved] if isinstance(saved, dict) else saved
        if any(row.get("ok") is False for row in rows):
            failed.append(step)
    return failed


def _apply_book_edit_mentes(
    client: SnittClient, slug: str, book_id: int | None, book_fields: dict[str, Any],
) -> dict[str, Any]:
    """POST the sampled form.edit_book Mentés for planned values whose fields are still on the form.

    The POST keeps every current form value and changes only planned book fields that are still present on the form. Locked fields
    absent from the form are not posted. Hibajavítás is not submitted. The authenticity token is sent and is not stored. After a save on
    the full form every field is compared with what was sent.

    :param SnittClient client: Logged-in Snitt client.
    :param str slug: Current sheet slug.
    :param int | None book_id: Expected book id.
    :param dict[str, Any] book_fields: Repair book-field plan.
    :rtype: dict[str, Any]
    """
    form, fields = _edit_book_form(client, slug, book_id)
    action = form.get("action") or ""
    method = (form.get("method") or "").lower()
    if method != "post" or fields.get("_method") != "patch" or fields.get("commit") != "Mentés":
        raise SnittClientError("Edit form Mentés differs from the sampled POST form.edit_book.")
    full_form = not _is_setup_form(form)
    if re.fullmatch(r"/filmek/[^/]+(?:/setup)?", action) is None:
        raise SnittClientError(f"Edit form action {action!r} is neither /filmek/<slug>/setup nor /filmek/<slug>.")
    planned_posted: dict[str, str] = {}
    skipped_locked: list[str] = []
    for name in BOOK_EDIT_MENTES_FIELDS:
        row = book_fields.get(name) or {}
        planned = row.get("planned")
        if planned is None:
            continue
        if name not in fields:
            skipped_locked.append(name)
            continue
        planned_text = str(planned)
        if fields.get(name) == planned_text:
            continue
        fields[name] = planned_text
        planned_posted[name] = planned_text
    premiere = (book_fields.get(PREMIERE_FIELD) or {}).get("planned")
    if premiere is not None:
        # The three parts go together, and only into an empty date: Snitt locks the date after the save.
        if any(fields.get(name) != "" for name in _PREMIERE_PARTS):
            skipped_locked.append(PREMIERE_FIELD)
        else:
            day = date.fromisoformat(premiere)
            for name, value in zip(_PREMIERE_PARTS, (day.year, day.month, day.day), strict=True):
                if form.select_one(f'select[name="{name}"] option[value="{value}"]') is None:
                    raise SnittClientError(f"The form does not offer {value} for {name}, so nothing was posted.")
                fields[name] = str(value)
            planned_posted[PREMIERE_FIELD] = premiere
    result: dict[str, Any] = {
        "ok": True,
        "posted": False,
        "path": action,
        "planned_posted": planned_posted,
        "skipped_absent_fields": skipped_locked,
        "status_code": 200,
        "response_content_type": None,
    }
    if not planned_posted:
        result["reason"] = "No planned book field is still present on form.edit_book, so Mentés was not posted."
        return result
    stored_names = fields.get("book[publisher]") or ""
    if "," in stored_names and "book[publisher]" not in planned_posted:
        # The full form sends the stored Gyártó back. If it lost the mark of a comma inside a name, the save would split that name.
        shown_names = client.resolve_sheet(slug, book_id=book_id).basic_data.get("producers") or []
        if sorted(split_producers(stored_names)) != sorted(shown_names):
            raise SnittClientError(
                f"The form's Gyártó {stored_names!r} does not match the sheet's list ({'; '.join(shown_names)}), so nothing was posted. "
                "Save this change on the site."
            )
    posted = client._client.post(
        action,
        data=fields,
        headers={
            "Referer": f"https://snitt.hu/filmek/{slug}/szerkesztes",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        follow_redirects=False,
    )
    result["posted"] = True
    result["status_code"] = posted.status_code
    result["response_content_type"] = posted.headers.get("content-type")
    result["location"] = posted.headers.get("location")
    result["ok"] = posted.status_code == 302
    if not result["ok"]:
        result["reason"] = f"Sampled Mentés expected 302, got {posted.status_code}."
    if full_form:
        # This form carries every field of the sheet, so the whole form is read back, even after an unexpected answer.
        problem = _full_form_difference(client, slug, book_id, fields)
        if problem:
            result.update(ok=False, **problem)
    if result["ok"] and (publisher := planned_posted.get("book[publisher]")) and "\\," in publisher:
        shown_names = client.resolve_sheet(slug, book_id=book_id).basic_data.get("producers") or []
        if missing := [name for name in split_producers(publisher) if name not in shown_names]:
            result.update(ok=False, reason=f"Mentés was sent, but the sheet's Gyártó list lacks: {'; '.join(missing)}.")
    if result["ok"] and PREMIERE_FIELD in planned_posted:
        shown = _sheet_premiere(client.resolve_sheet(slug, book_id=book_id))
        result["premiere_on_sheet"] = shown or None
        if shown != premiere:
            result["ok"] = False
            result["reason"] = f"Mentés was sent, but the sheet shows {shown or 'no'} original premiere instead of {premiere}."
    return result


def _edit_book_form(client: SnittClient, slug: str, book_id: int | None) -> tuple[Any, dict[str, str]]:
    """GET the edit page and return form.edit_book with the fields a browser posts, including the authenticity token.

    Snitt shows one of two forms. ``/filmek/<slug>/setup`` has only the fields that are still empty. ``/filmek/<slug>`` is the full form of a
    sheet that the user may still edit; there the page's script fills in műfaj, nemzetiség, and figyelmeztetés, and posting them empty would
    erase them.

    :param SnittClient client: Logged-in Snitt client.
    :param str slug: Current sheet slug.
    :param int | None book_id: Expected book id.
    :rtype: tuple[Any, dict[str, str]]
    """
    response = client._client.get(f"/filmek/{slug}/szerkesztes")
    response.raise_for_status()
    client.require_sheet_resource(slug, response, book_id=book_id)
    form = BeautifulSoup(response.text, "html.parser").select_one("form.edit_book")
    if form is None:
        raise SnittClientError(f"GET /filmek/{slug}/szerkesztes did not return form.edit_book.")
    stored = token_input_values(response.text)
    unread = [name for name in _SCRIPT_FILLED if (field := form.select_one(f'[name="{name}"]')) and field.get("id") not in stored]
    if unread and not _is_setup_form(form):
        raise SnittClientError(f"The stored values of {', '.join(unread)} could not be read from the edit page. Saving could erase them.")
    try:
        return form, browser_form_fields(form, page_html=response.text)
    except ValueError as exc:
        raise SnittClientError(str(exc)) from exc


def _full_form_difference(client: SnittClient, slug: str, book_id: int | None, sent: dict[str, str]) -> dict[str, Any]:
    """Compare the sheet's full edit form after a save with what was sent.

    :param SnittClient client: Logged-in Snitt client.
    :param str slug: Current sheet slug.
    :param int | None book_id: Expected book id.
    :param dict[str, str] sent: Posted fields.
    :returns: Nothing when every field matches, otherwise the reason and the fields that differ.
    :rtype: dict[str, Any]
    """
    try:
        shown = _edit_book_form(client, slug, book_id)[1]
    except (SnittClientError, httpx.HTTPError) as exc:
        return {"reason": f"Mentés was sent, but the edit form could not be read back: {exc}. Check the sheet."}

    def comparable(name: str, value: str) -> Any:
        if name == "book[publisher]":
            # Whether the form shows a comma inside a name as sent is not known; the sheet's own list is checked separately.
            return value.replace("\\,", ",").strip()
        return sorted(value.split(",")) if name in _SCRIPT_FILLED else value.strip()

    differs = {
        name: {"sent": value, "on_form": shown.get(name)}
        for name, value in sent.items()
        if name.startswith("book[") and (name not in shown or comparable(name, shown[name]) != comparable(name, value))
    }
    if not differs:
        return {}
    return {"reason": f"After Mentés the edit form shows other values than sent: {', '.join(differs)}.", "differs_after_save": differs}


def _is_setup_form(form: Any) -> bool:
    return (form.get("action") or "").endswith("/setup")


def _book_fields_from_current(
    current: dict[str, Any],
    existing_urls: list[str],
    mal: MalAnimeRecord | None,
    path: str,
    *,
    series: bool = False,
    anime: bool = False,
    source_transport: httpx.BaseTransport | None = None,
    locked_fields: tuple[str, ...] = (),
    caller_imdb: str | None = None,
) -> dict[str, Any]:
    """Plan edit-form IMDb id, end year, duration, and Gyártó from the current values and the chosen source.

    :param dict[str, Any] current: Current book[imdb_id], book[end_year], book[publisher], book[duration], and locked_fields.
    :param list[str] existing_urls: Link URLs already on the sheet.
    :param MalAnimeRecord | None mal: Parsed MAL record when a MAL id was available.
    :param str path: Edit-form path named in the plan.
    :param bool series: True when MAL, the sorozat genre, or existing episodes mark the sheet as a series.
    :param bool anime: True when the sheet is anime, so Gyártó comes from MAL studios.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :param tuple[str, ...] locked_fields: Book fields filled on the sheet and absent from form.edit_book.
    :param str | None caller_imdb: Checked IMDb id from the caller.
    :rtype: dict[str, Any]
    """
    locked = set(locked_fields)
    imdb = _plan_imdb_field(
        current.get("book[imdb_id]") or "",
        existing_urls,
        mal,
        locked="book[imdb_id]" in locked,
        caller_imdb=caller_imdb,
    )
    end_year = _plan_end_year_field(current.get("book[end_year]") or "", mal, locked="book[end_year]" in locked)
    duration = _plan_duration_field(current.get("book[duration]") or "", series, locked="book[duration]" in locked)
    publisher = _plan_publisher_field(
        current.get("book[publisher]") or "",
        imdb,
        mal,
        anime=anime,
        source_transport=source_transport,
        locked="book[publisher]" in locked,
    )
    return {
        "form": "form.edit_book",
        "path": path,
        "book[imdb_id]": imdb,
        "book[end_year]": end_year,
        "book[duration]": duration,
        "book[publisher]": publisher,
        "apply_writes_book_fields": True,
        "locked_fields": list(locked_fields),
    }


def _plan_publisher_field(
    current: str,
    imdb: dict[str, Any],
    mal: MalAnimeRecord | None,
    *,
    anime: bool,
    source_transport: httpx.BaseTransport | None,
    locked: bool = False,
) -> dict[str, Any]:
    """Plan book[publisher]. Anime uses MAL studios. Any other sheet uses IMDb Production Companies.

    :param str current: Current edit-form Gyártó value.
    :param dict[str, Any] imdb: Planned IMDb id row.
    :param MalAnimeRecord | None mal: Parsed MAL record.
    :param bool anime: True when Gyártó must come from MAL studios.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :param bool locked: True when Gyártó is filled on the sheet and absent from form.edit_book.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[publisher]",
        "label": "Gyártó",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
        "warning": None,
        "locked": locked,
    }
    if locked:
        row["reason"] = f"book[publisher] is locked. {LOCKED_FIELD_REASON}"
        return row
    if current:
        row["reason"] = "book[publisher] is already filled."
        return row
    if anime:
        studios = tuple(name.strip() for name in (mal.studios if mal is not None else ()) if name and name.strip())
        if not studios:
            row["reason"] = "MAL studios could not be read; Gyártó left empty. MAL producers were not copied."
            row["warning"] = row["reason"]
            return row
        row["planned"] = join_producers(studios)
        row["source"] = f"MAL {mal.mal_id} Studios" if mal is not None else "MAL Studios"
        return row
    imdb_id = (imdb.get("current") or imdb.get("planned") or "").strip()
    if not imdb_id:
        row["reason"] = (
            "Non-anime Gyártó must come from IMDb Production Companies. No IMDb id was available. Gyártó left empty."
        )
        row["warning"] = row["reason"]
        return row
    with SourceClient(transport=source_transport) as sources:
        result = sources.fetch_imdb_company_credits(imdb_id)
    row["imdb"] = result.to_dict()
    if result.readable and result.production_companies:
        row["planned"] = join_producers(result.production_companies)
        source = f"IMDb {result.imdb_id} Company Credits / Production Companies"
        if result.browser_read:
            source = f"{source} (background browser)"
        row["source"] = source
        return row
    row["reason"] = result.reason or (
        "IMDb Company Credits page could not be read; Gyártó left empty. OMDb Production was not substituted."
    )
    row["warning"] = row["reason"]
    return row


def _read_book_edit_fields(client: SnittClient, slug: str, book_id: int | None) -> dict[str, Any]:
    """GET the edit form and return current book fields, marking a filled field missing from the form as locked.

    A missing field is not a hard error. When the sheet or the edit page shows that the missing field is filled, the value is read from the
    sheet and the field is listed in ``locked_fields``. Hibajavítás is not submitted.

    :param SnittClient client: Snitt client.
    :param str slug: Current sheet slug.
    :param int | None book_id: Expected book id.
    :rtype: dict[str, Any]
    """
    response = client._client.get(f"/filmek/{slug}/szerkesztes")
    response.raise_for_status()
    client.require_sheet_resource(slug, response, book_id=book_id)
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.select_one("form.edit_book")
    if form is None:
        raise SnittClientError(f"GET /filmek/{slug}/szerkesztes did not return form.edit_book.")
    sheet = client._client.get(f"/filmek/{slug}")
    sheet.raise_for_status()
    client.require_sheet_resource(slug, sheet, book_id=book_id)
    sheet_values = _sheet_book_values(sheet.text)
    lock_keys = _edit_page_lock_keys(soup)
    values: dict[str, Any] = {}
    locked_fields: list[str] = []
    for name in _BOOK_EDIT_FIELDS:
        field = form.select_one(f'[name="{name}"]')
        if field is not None:
            values[name] = (field.get("value") or "").strip()
            continue
        sheet_value = sheet_values.get(name) or ""
        if sheet_value or _LOCK_KEYS[name] in lock_keys:
            values[name] = sheet_value
            locked_fields.append(name)
            continue
        values[name] = ""
    selects = [form.select_one(f'select[name="{name}"]') for name in _PREMIERE_PARTS]
    if all(select is not None for select in selects):
        chosen = [select.select_one("option[selected]") for select in selects]
        values[PREMIERE_FIELD] = _premiere_text([(option.get("value") or "") if option is not None else "" for option in chosen])
    else:
        # Without the selects the date cannot be saved, whether or not the sheet shows it.
        values[PREMIERE_FIELD] = _sheet_premiere(parse_sheet_html(sheet.text, slug=slug))
        locked_fields.append(PREMIERE_FIELD)
    values["locked_fields"] = locked_fields
    return values


def _edit_page_lock_keys(soup: BeautifulSoup) -> set[str]:
    """Return hibajavítás keys linked from the edit page. The forms are not opened.

    :param BeautifulSoup soup: Parsed edit page.
    :rtype: set[str]
    """
    keys: set[str] = set()
    for link in soup.select("a[href*='hibajavitasok/uj']"):
        href = link.get("href") or ""
        match = re.search(r"[?&]key=([^&]+)", href)
        if match:
            keys.add(match.group(1))
    return keys


def _sheet_book_values(html: str) -> dict[str, str]:
    """Return filled book values visible on the sheet for fields that may be locked.

    End year comes from ``span.year`` only when the span shows a year range such as ``(2023–2023)``. A single year is the start year, not
    the end year.

    :param str html: Sheet HTML.
    :rtype: dict[str, str]
    """
    soup = BeautifulSoup(html, "html.parser")
    values = {name: "" for name in _BOOK_EDIT_FIELDS}
    year = soup.select_one("h1.book span.year") or soup.select_one("span.year")
    if year is not None:
        match = _YEAR_SPAN_RE.search(year.get_text(" ", strip=True))
        if match and match.group(2):
            values["book[end_year]"] = match.group(2)
    for link in soup.select("a[href]"):
        match = _IMDB_HREF_RE.search(link.get("href") or "")
        if match:
            values["book[imdb_id]"] = match.group(1)
            break
    cover = soup.select_one("div.coverbox")
    if cover is not None:
        for strong in cover.select("strong"):
            if strong.get_text(" ", strip=True) != "Gyártó":
                continue
            parent = strong.parent
            names = [item.get_text(" ", strip=True) for item in parent.select("a") if item.get_text(" ", strip=True)]
            if names:
                values["book[publisher]"] = join_producers(names)
            break
    return values


def _plan_imdb_field(
    current: str,
    existing_urls: list[str],
    mal: MalAnimeRecord | None,
    *,
    locked: bool = False,
    caller_imdb: str | None = None,
) -> dict[str, Any]:
    """Plan book[imdb_id] from the current field, the caller, a sheet IMDb link, or a MAL IMDb URL.

    :param str current: Current edit-form value.
    :param list[str] existing_urls: Sheet link URLs.
    :param MalAnimeRecord | None mal: Parsed MAL record.
    :param bool locked: True when the IMDb id is filled on the sheet and absent from form.edit_book.
    :param str | None caller_imdb: Checked IMDb id from the caller.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[imdb_id]",
        "label": "IMDb.com link vagy azonosító",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
        "locked": locked,
    }
    if locked:
        row["reason"] = f"book[imdb_id] is locked. {LOCKED_FIELD_REASON}"
        return row
    if current:
        row["reason"] = "book[imdb_id] is already filled."
        return row
    if caller_imdb is not None:
        row["planned"] = caller_imdb
        row["source"] = "caller imdb_id"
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
    row["reason"] = (
        "The sheet links and the MAL page gave no IMDb URL or tt id; book[imdb_id] stays empty. "
        "Search for the title on IMDb and pass imdb_id. IMDb can list an OVA or special as an episode of the series, with its own id."
    )
    return row


def _plan_duration_field(current: str, series: bool, *, locked: bool = False) -> dict[str, Any]:
    """Plan book[duration]. A series stays empty because Snitt has no episode-length field.

    :param str current: Current edit-form value.
    :param bool series: True when the sheet is a series.
    :param bool locked: True when duration is filled on the sheet and absent from form.edit_book.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[duration]",
        "label": "Hossz",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
        "locked": locked,
    }
    if locked:
        row["reason"] = f"book[duration] is locked. {LOCKED_FIELD_REASON}"
        return row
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


def _plan_end_year_field(current: str, mal: MalAnimeRecord | None, *, locked: bool = False) -> dict[str, Any]:
    """Plan book[end_year] only when MAL Status is Finished Airing and Aired gives an end year.

    :param str current: Current edit-form value.
    :param MalAnimeRecord | None mal: Parsed MAL record.
    :param bool locked: True when the end year is filled on the sheet and absent from form.edit_book.
    :rtype: dict[str, Any]
    """
    row: dict[str, Any] = {
        "field": "book[end_year]",
        "label": "Befejezés éve (befejezett sorozat esetén)",
        "current": current,
        "planned": None,
        "source": None,
        "reason": None,
        "locked": locked,
    }
    if locked:
        row["reason"] = f"book[end_year] is locked. {LOCKED_FIELD_REASON}"
        return row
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


def _sheet_premiere(sheet: SheetSnapshot) -> str:
    """Return the original premiere that the sheet shows, or an empty string.

    :param SheetSnapshot sheet: Parsed sheet.
    :rtype: str
    """
    rows = sheet.basic_data.get("premieres") or []
    return next((row["date"] for row in rows if row["label"] == PREMIERE_LABEL), "")


def _first_episode_date(client: SnittClient, slug: str) -> str | None:
    """Return the air date of the first numbered episode in the first season, when the sheet has it.

    :param SnittClient client: Snitt client.
    :param str slug: Sheet slug.
    :rtype: str | None
    """
    rows = [row for row in client.list_episodes(slug) if row.episode_number == 1 and row.season_number in (None, 1)]
    return rows[0].original_air_date if rows else None


def _plan_premiere_field(
    client: SnittClient,
    sheet: SheetSnapshot,
    book_current: dict[str, Any],
    existing_urls: list[str],
    mal: MalAnimeRecord | None,
    *,
    caller_mal_id: int | None,
    caller: str | None,
    sheet_exists: bool,
) -> dict[str, Any]:
    """Plan the original premiere from the caller or the MAL Aired start date.

    Snitt locks the date after the save, so a MAL date is planned only when nothing on the sheet speaks against it. A sheet can link more
    than one MAL page, such as the series and its special (suisei-no-gargantia, 2026-12-29), and the first link may be the wrong one. The
    caller's date is planned anyway, with the same finding as a warning.

    :param SnittClient client: Snitt client.
    :param SheetSnapshot sheet: Sheet snapshot.
    :param dict[str, Any] book_current: Current form values and locked_fields.
    :param list[str] existing_urls: Sheet link URLs.
    :param MalAnimeRecord | None mal: Parsed MAL record.
    :param int | None caller_mal_id: MAL id that the caller chose.
    :param str | None caller: Checked date from the caller.
    :param bool sheet_exists: True when the plan read a live sheet.
    :rtype: dict[str, Any]
    """
    current = book_current.get(PREMIERE_FIELD) or ""
    locked = PREMIERE_FIELD in (book_current.get("locked_fields") or ())
    row: dict[str, Any] = {
        "field": PREMIERE_FIELD, "label": PREMIERE_LABEL, "current": current, "planned": None, "source": None, "reason": None,
        "warning": None, "locked": locked,
    }
    if locked:
        row["reason"] = f"{PREMIERE_FIELD} is locked. {LOCKED_FIELD_REASON}"
        return row
    if current:
        row["reason"] = f"{PREMIERE_FIELD} is already filled."
        return row
    aired = parse_mal_aired_start(mal.aired_text) if mal is not None else None
    mal_date = date(*aired).isoformat() if aired else None
    planned = caller or mal_date
    if planned is None:
        found = "No MAL page was read" if mal is None else f"MAL Aired {mal.aired_text!r} has no full start date"
        row["reason"] = f"{found}; {PREMIERE_FIELD} stays empty. Look the date up on AniDB and pass premiere."
        return row
    doubts = []
    mal_ids = {found for url in existing_urls if (found := mal_id_from_links([url]))}
    if caller is None and caller_mal_id is None and len(mal_ids) > 1:
        doubts.append(f"the sheet links several MAL pages ({', '.join(map(str, sorted(mal_ids)))}), so pass mal_id")
    if caller and mal_date and caller != mal_date:
        doubts.append(f"MAL {mal.mal_id} starts on {mal_date}")
    year = sheet.basic_data.get("year")
    if year and str(year) != planned[:4]:
        doubts.append(f"the sheet's year is {year}")
    first = _first_episode_date(client, sheet.slug) if sheet_exists else None
    if first and first != planned:
        doubts.append(f"episode 1 on the sheet aired on {first}")
    source = "caller premiere" if caller else f"MAL {mal.mal_id} Aired {mal.aired_text!r}"
    if doubts and caller is None:
        row["reason"] = f"{source} gives {planned}, but {'; '.join(doubts)}. {PREMIERE_FIELD} stays empty. Check it and pass premiere."
        row["warning"] = row["reason"]
        return row
    if doubts:
        row["warning"] = f"The caller's date is {planned}, but {'; '.join(doubts)}. Check it: the date locks after the save."
    row["planned"] = planned
    row["source"] = source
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

