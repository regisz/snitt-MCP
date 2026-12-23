"""Repair plan for an existing sheet. Does not create a sheet or POST episodes."""

from __future__ import annotations

from typing import Any

import httpx

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import SourceClient, SourceReadError
from snitt_client.full_create import refuse_episode_create
from snitt_client.models import SaveResult
from snitt_client.poster_plan import existing_poster_urls
from snitt_client.source_links import (
    EPISODE_APPLY_REFUSED,
    LINK_RULE,
    LINK_RULE_NOTE,
    collect_mal_links,
    is_series,
    mal_id_from_links,
    plan_mal_episodes,
    urls_already_present,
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
    resolved_mal = mal_id or mal_id_from_links(existing_urls)
    notes = [
        LINK_RULE_NOTE,
        "Repair expects an existing sheet and does not create one.",
        EPISODE_APPLY_REFUSED,
        "Plan only. Apply requires allow_save.",
    ]
    links: list[dict[str, Any]] = []
    missing_links: list[dict[str, Any]] = []
    empty_links = {kind: "No MAL id was available from the caller or the sheet links." for kind in LINK_RULE}
    episodes: list[dict[str, Any]] = []
    series = False
    mal_summary = None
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
            mal_summary = {
                "mal_id": mal.mal_id,
                "type": mal.media_type,
                "episodes": mal.episodes_text,
                "canonical_url": mal.canonical_url,
            }
            if series:
                planned, episode_note = plan_mal_episodes(sources, mal)
                if episode_note:
                    notes.append(episode_note)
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
    poster_urls = existing_poster_urls(client, slug_key)
    poster = {
        "already_present": bool(poster_urls),
        "existing": poster_urls,
        "image_file": image_file,
        "note": "Poster upload is planned only when the sheet has no poster and the caller chose a file.",
    }
    descriptions = client.list_descriptions(slug_key)
    caller_genres = [item.strip() for item in (genres or []) if item.strip()]
    if series and "sorozat" not in caller_genres and not sheet.has_tag_named("sorozat"):
        caller_genres.append("sorozat")
    if slug_key != requested_slug:
        notes.append(f"Requested slug {requested_slug!r} continued on the same book at slug {slug_key!r}.")
    missing_genres = [name for name in caller_genres if not sheet.has_tag_named(name)]
    missing_tags = [item.strip() for item in (tags or []) if item.strip() and not sheet.has_tag_named(item.strip())]
    missing_streaming = [
        item.strip()
        for item in (streaming or [])
        if item.strip() and not sheet.has_streaming_named(item.strip())
    ]
    description_text = (description or "").strip() or None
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
            "already_present": bool(descriptions),
            "planned": bool(description_text) and not descriptions,
        },
        "missing_genres": missing_genres,
        "missing_tags": missing_tags,
        "missing_streaming": missing_streaming,
        "episodes": episodes,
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
    return SaveResult(
        ok=False,
        status_code=200,
        response_content_type=None,
        response_body="",
        verified=False,
        verify_details=details,
    )
