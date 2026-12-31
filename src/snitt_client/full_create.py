"""Full-create plan: create the sheet, then the same repair plan the existing sheet would get."""

from __future__ import annotations

from typing import Any

import httpx

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_plan import find_existing_sheet_for_plan, plan_create_sheet
from snitt_client.models import CreateSheetPlan, FullCreatePlan, SaveResult
from snitt_client.repair_plan import apply_repair, plan_repair, plan_repair_for_new_sheet
from snitt_client.source_links import EPISODE_APPLY_REFUSED, GYARTO_RULE, LINK_RULE, LINK_RULE_NOTE

_GENRE_NAMES_MARKER = "exact names "


def plan_full_create(
    client: SnittClient,
    *,
    kind: str,
    mal_id: int | None = None,
    mdl_id: str | None = None,
    imdb_id: str | None = None,
    hungarian_title: str | None = None,
    english_titles: list[str] | None = None,
    image_file: str | None = None,
    description: str | None = None,
    genres: list[str] | None = None,
    tags: list[str] | None = None,
    streaming: list[str] | None = None,
    source_transport: httpx.BaseTransport | None = None,
) -> FullCreatePlan:
    """Build a create plan, then the same repair plan for the sheet that create would produce. Does not POST.

    :param SnittClient client: Snitt client used for genre catalog GET and title search.
    :param str kind: ``anime``, ``asian``, or ``english``.
    :param int | None mal_id: MAL anime id.
    :param str | None mdl_id: MyDramaList id-slug.
    :param str | None imdb_id: Optional IMDb id.
    :param str | None hungarian_title: Hungarian title when one exists.
    :param list[str] | None english_titles: Further English titles for Angol cím.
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
        english_titles=english_titles,
        source_transport=transport,
    )
    existing = find_existing_sheet_for_plan(client, create)
    repair = plan_repair_for_new_sheet(
        client,
        title=(create.fields.get("book[title]") or "").strip(),
        create_fields=dict(create.fields),
        genre_names=_genre_names_from_create(create.filled_from),
        mal_id=mal_id if kind.strip().lower() == "anime" else None,
        image_file=image_file,
        description=description,
        genres=genres,
        tags=tags,
        streaming=streaming,
        source_transport=transport,
    )
    notes = [
        LINK_RULE_NOTE,
        "Plan only. Apply requires allow_save. This plan does not save a sheet.",
        EPISODE_APPLY_REFUSED,
        "Poster file is the caller choice. MAL image_url is not selected here.",
        GYARTO_RULE,
        "Apply writes the create sheet, then runs the same repair path as apply-repair.",
    ]
    if existing:
        notes.append(f"Search found existing sheet {existing['url']}; apply-create would refuse a new sheet.")
    notes.extend(note for note in repair["notes"] if note not in notes)
    poster = None
    if image_file:
        poster = dict(repair["poster"])
    return FullCreatePlan(
        kind="full_create",
        work_kind=create.work_kind,
        dry_run=True,
        saved=False,
        apply_allowed=True,
        episode_apply_allowed=False,
        create=create.to_dict(),
        poster=poster,
        links=tuple(repair["links"]),
        empty_links=dict(repair["empty_links"]),
        caller={
            "description": (description or "").strip() or None,
            "genres": [item.strip() for item in (genres or []) if item.strip()],
            "tags": [item.strip() for item in (tags or []) if item.strip()],
            "streaming": [item.strip() for item in (streaming or []) if item.strip()],
            "note": "Caller values are planned by the repair plan after the sheet exists. Empty caller fields stay empty.",
        },
        episodes=tuple(repair["episodes"]),
        existing_sheet=existing,
        link_rule=LINK_RULE,
        repair=repair,
        mal_id=mal_id if kind.strip().lower() == "anime" else None,
        image_file=image_file,
        description=(description or "").strip() or None,
        genres=tuple(item.strip() for item in (genres or []) if item.strip()),
        tags=tuple(item.strip() for item in (tags or []) if item.strip()),
        streaming=tuple(item.strip() for item in (streaming or []) if item.strip()),
        notes=tuple(notes),
    )


def apply_full_create(client: SnittClient, plan: FullCreatePlan, *, allow_save: bool) -> SaveResult:
    """Create the sheet, then apply the existing repair path. Episode create still refuses.

    :param SnittClient client: Logged-in Snitt client.
    :param FullCreatePlan plan: Dry-run full-create plan.
    :param bool allow_save: Explicit write gate.
    :rtype: SaveResult
    """
    if not allow_save:
        raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
    if plan.existing_sheet:
        raise SnittClientError(f"Refusing create: search found existing sheet {plan.existing_sheet['url']}.")
    create_plan = _create_plan_from_full(plan)
    created = client.apply_create_sheet(create_plan, allow_save=True)
    details: dict[str, Any] = {
        "create": created.to_dict(),
        "episode_apply": EPISODE_APPLY_REFUSED,
        "warnings": [GYARTO_RULE],
    }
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
    planned_repair = plan_repair(
        client,
        slug=slug,
        mal_id=plan.mal_id,
        image_file=plan.image_file,
        description=plan.description,
        genres=list(plan.genres),
        tags=list(plan.tags),
        streaming=list(plan.streaming),
    )
    repaired = apply_repair(client, planned_repair, allow_save=True)
    details["repair_plan"] = planned_repair
    details["follow_up"] = repaired.verify_details
    details["warnings"] = list((repaired.verify_details or {}).get("warnings") or [GYARTO_RULE])
    return SaveResult(
        ok=False,
        status_code=created.status_code,
        response_content_type=created.response_content_type,
        response_body=created.response_body,
        verified=False,
        verify_details=details,
    )


def _genre_names_from_create(filled_from: dict[str, str]) -> list[str]:
    """Return genre names that the create plan resolved into book[genre].

    :param dict[str, str] filled_from: Create-plan filled_from map.
    :rtype: list[str]
    """
    text = filled_from.get("book[genre]") or ""
    if _GENRE_NAMES_MARKER not in text:
        return []
    chunk = text.split(_GENRE_NAMES_MARKER, 1)[1].split(";", 1)[0]
    names: list[str] = []
    for part in chunk.split(","):
        name = part.split("=", 1)[0].strip()
        if name and name not in names:
            names.append(name)
    return names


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
