"""Full-create plan: sheet, poster file, source links, caller fields, series episodes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_plan import find_existing_sheet_for_plan, plan_create_sheet
from snitt_client.create_sources import SourceClient
from snitt_client.models import CreateSheetPlan, FullCreatePlan, SaveResult
from snitt_client.source_links import (
    EPISODE_APPLY_REFUSED,
    LINK_RULE,
    LINK_RULE_NOTE,
    collect_mal_links,
    is_series,
    plan_mal_episodes,
)


def plan_full_create(
    client: SnittClient,
    *,
    kind: str,
    mal_id: int | None = None,
    mdl_id: str | None = None,
    imdb_id: str | None = None,
    hungarian_title: str | None = None,
    image_file: str | None = None,
    description: str | None = None,
    genres: list[str] | None = None,
    tags: list[str] | None = None,
    streaming: list[str] | None = None,
    source_transport: httpx.BaseTransport | None = None,
) -> FullCreatePlan:
    """Build a full-create dry run. Does not POST a sheet, poster, link, or episode.

    :param SnittClient client: Snitt client used for genre catalog GET and title search.
    :param str kind: ``anime``, ``asian``, or ``english``.
    :param int | None mal_id: MAL anime id.
    :param str | None mdl_id: MyDramaList id-slug.
    :param str | None imdb_id: Optional IMDb id.
    :param str | None hungarian_title: Hungarian title when one exists.
    :param str | None image_file: Caller-chosen local poster file.
    :param str | None description: Caller-supplied Hungarian description.
    :param list[str] | None genres: Caller-supplied extra genre names.
    :param list[str] | None tags: Caller-supplied open tag names.
    :param list[str] | None streaming: Caller-supplied Snitt streaming service names.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :rtype: FullCreatePlan
    """
    transport = source_transport if source_transport is not None else client.source_transport
    create = plan_create_sheet(
        client,
        kind=kind,
        mal_id=mal_id,
        mdl_id=mdl_id,
        imdb_id=imdb_id,
        hungarian_title=hungarian_title,
        source_transport=transport,
    )
    notes = [
        LINK_RULE_NOTE,
        "Plan only. Apply requires allow_save. This plan does not save a sheet.",
        EPISODE_APPLY_REFUSED,
        "Poster file is the caller choice. MAL image_url is not selected here.",
    ]
    links: list[dict[str, Any]] = []
    empty_links = {kind_name: "No MAL page was read for this work kind." for kind_name in LINK_RULE}
    episodes: list[dict[str, Any]] = []
    create_fields = dict(create.fields)
    filled_from = dict(create.filled_from)
    if kind.strip().lower() == "anime" and mal_id is not None:
        with SourceClient(transport=transport) as sources:
            html = sources.fetch_mal_html(f"https://myanimelist.net/anime/{mal_id}")
            mal = sources.fetch_mal_anime(mal_id)
            links, empty_links = collect_mal_links(html, mal)
            if is_series(mal):
                create_fields, filled_from = _ensure_sorozat(client, create_fields, filled_from, mal.media_type)
                episodes, episode_note = plan_mal_episodes(sources, mal)
                if episode_note:
                    notes.append(episode_note)
            else:
                notes.append("MAL type and episode count do not mark this work as a series; sorozat was not added.")
    existing = find_existing_sheet_for_plan(client, create)
    if existing:
        notes.append(f"Search found existing sheet {existing['url']}; apply-create would refuse a new sheet.")
    poster = _poster_choice(image_file)
    caller = {
        "description": (description or "").strip() or None,
        "genres": [item.strip() for item in (genres or []) if item.strip()],
        "tags": [item.strip() for item in (tags or []) if item.strip()],
        "streaming": [item.strip() for item in (streaming or []) if item.strip()],
        "note": "Caller values are planned after the sheet exists. Empty caller fields stay empty.",
    }
    create_dict = create.to_dict()
    create_dict["fields"] = create_fields
    create_dict["filled_from"] = filled_from
    return FullCreatePlan(
        kind="full_create",
        work_kind=create.work_kind,
        dry_run=True,
        saved=False,
        apply_allowed=True,
        episode_apply_allowed=False,
        create=create_dict,
        poster=poster,
        links=tuple(links),
        empty_links=empty_links,
        caller=caller,
        episodes=tuple(episodes),
        existing_sheet=existing,
        link_rule=LINK_RULE,
        notes=tuple(notes),
    )


def apply_full_create(client: SnittClient, plan: FullCreatePlan, *, allow_save: bool) -> SaveResult:
    """Apply a full-create plan only when allow_save is true. Episode create still refuses.

    :param SnittClient client: Logged-in Snitt client.
    :param FullCreatePlan plan: Dry-run full-create plan.
    :param bool allow_save: Explicit write gate.
    :rtype: SaveResult
    """
    if not allow_save:
        raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
    if plan.existing_sheet:
        raise SnittClientError(
            f"Refusing create: search found existing sheet {plan.existing_sheet['url']}."
        )
    create_plan = _create_plan_from_full(plan)
    created = client.apply_create_sheet(create_plan, allow_save=True)
    details: dict[str, Any] = {"create": created.to_dict(), "episode_apply": EPISODE_APPLY_REFUSED}
    slug = (created.verify_details or {}).get("slug")
    if not created.ok or not slug:
        return SaveResult(
            ok=False,
            status_code=created.status_code,
            response_content_type=created.response_content_type,
            response_body=created.response_body,
            verified=False,
            verify_details=details,
        )
    details["slug"] = slug
    details["follow_up"] = _apply_after_slug(client, plan, slug)
    return SaveResult(
        ok=False,
        status_code=created.status_code,
        response_content_type=created.response_content_type,
        response_body=created.response_body,
        verified=False,
        verify_details=details,
    )


def refuse_episode_create() -> None:
    """Refuse episode create until a sanitized Mentés sample exists.

    :raises SnittClientError: Always.
    """
    raise SnittClientError(EPISODE_APPLY_REFUSED)


def _ensure_sorozat(
    client: SnittClient,
    fields: dict[str, str],
    filled_from: dict[str, str],
    media_type: str | None,
) -> tuple[dict[str, str], dict[str, str]]:
    current = [part for part in (fields.get("book[genre]") or "").split(",") if part]
    try:
        tag = client.resolve_genre("sorozat", exact_name="sorozat")
    except (SnittClientError, httpx.HTTPError) as exc:
        filled_from["book[genre]"] = (
            (filled_from.get("book[genre]") or "") + f" sorozat catalog GET failed ({exc})."
        ).strip()
        return fields, filled_from
    if tag.tag_id is None:
        return fields, filled_from
    sorozat_id = str(tag.tag_id)
    if sorozat_id not in current:
        current.append(sorozat_id)
    fields["book[genre]"] = ",".join(current)
    filled_from["book[genre]"] = (
        (filled_from.get("book[genre]") or "Snitt genre catalog")
        + f"; series or TV adds sorozat={tag.tag_id} (MAL Type {media_type!r})."
    )
    return fields, filled_from


def _poster_choice(image_file: str | None) -> dict[str, Any] | None:
    if not image_file:
        return None
    path = Path(image_file)
    return {
        "image_file": str(path),
        "exists": path.is_file(),
        "note": "Caller-chosen poster file. Upload is planned only after the sheet slug exists.",
    }


def _create_plan_from_full(plan: FullCreatePlan) -> CreateSheetPlan:
    create = plan.create
    return CreateSheetPlan(
        kind=create["kind"],
        work_kind=create["work_kind"],
        method=create["method"],
        path=create["path"],
        dry_run=True,
        saved=False,
        apply_allowed=True,
        fields=dict(create["fields"]),
        filled_from=dict(create["filled_from"]),
        empty=dict(create["empty"]),
        sources=dict(create["sources"]),
        notes=tuple(create.get("notes") or ()),
    )


def _apply_after_slug(client: SnittClient, plan: FullCreatePlan, slug: str) -> dict[str, Any]:
    results: dict[str, Any] = {"links": [], "refused_episodes": len(plan.episodes)}
    poster = plan.poster or {}
    image_file = poster.get("image_file")
    if image_file:
        poster_plan = client.plan_poster(slug=slug, image_file=image_file)
        results["poster"] = client.apply_poster(poster_plan, allow_save=True).to_dict()
    for link in plan.links:
        link_plan = client.plan_add_link(slug, link["url"], title=link.get("title"))
        if link_plan.already_present:
            results["links"].append({"url": link["url"], "skipped": "already present"})
            continue
        results["links"].append(client.save_link(link_plan, allow_save=True).to_dict())
    description = plan.caller.get("description")
    if description:
        desc_plan = client.plan_add_description(slug, description)
        results["description"] = client.save_description(desc_plan, allow_save=True).to_dict()
    for name in plan.caller.get("genres") or []:
        genre_plan = client.plan_add_genre(slug, name)
        results.setdefault("genres", []).append(client.save_tagging(genre_plan, allow_save=True).to_dict())
    for name in plan.caller.get("tags") or []:
        tag_plan = client.plan_add_tag(slug, name)
        results.setdefault("tags", []).append(client.save_tagging(tag_plan, allow_save=True).to_dict())
    for name in plan.caller.get("streaming") or []:
        stream_plan = client.plan_add_streaming(slug, service_name=name)
        results.setdefault("streaming", []).append(client.save_streaming(stream_plan, allow_save=True).to_dict())
    try:
        refuse_episode_create()
    except SnittClientError as exc:
        results["episodes"] = {"ok": False, "error": str(exc)}
    return results
