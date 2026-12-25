"""Saved Snitt tag catalog lookup for tag commands."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from snitt_client.models import TagRef

CATALOG_PATH = Path(__file__).resolve().parent / "data" / "snitt-tag-catalog.json"
WARNING_NEEDS_OWN_COMMAND = (
    "{name!r} is a warning tag, and the sheet adds those separately. Use snitt_plan_add_warning / snitt_apply_warning, "
    "or plan-warning / apply-warning on the command line."
)


class TagCatalogError(Exception):
    """Raised when the saved tag catalog cannot answer a lookup."""


def load_tag_catalog(path: Path | None = None) -> dict[str, Any]:
    """Load the saved tag catalog JSON.

    :param Path | None path: Optional catalog path. Default is the checkout catalog beside this module, under data/.
    :rtype: dict[str, Any]
    """
    catalog_path = path or CATALOG_PATH
    if not catalog_path.is_file():
        raise TagCatalogError(f"Saved tag catalog is missing: {catalog_path}")
    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("tags"), list):
        raise TagCatalogError(f"Saved tag catalog has no tags list: {catalog_path}")
    return payload


def catalog_tag_ref(row: dict[str, Any]) -> TagRef:
    """Return a TagRef from one catalog row.

    :param dict[str, Any] row: Catalog row with id, name, href, kinds, and note.
    :rtype: TagRef
    """
    kinds = tuple(str(kind) for kind in (row.get("kinds") or []) if str(kind).strip())
    tag_id = row.get("id")
    return TagRef(
        name=str(row.get("name") or ""),
        href=str(row.get("href") or "") or None,
        tag_id=int(tag_id) if tag_id is not None else None,
        note=str(row.get("note") or ""),
        kinds=kinds,
    )


def resolve_catalog_tag(name: str, path: Path | None = None, *, warning: bool = False) -> TagRef:
    """Return the catalog tag whose name matches exactly.

    A few names exist twice, as a plain tag and as a warning tag. The plain tag is returned then, unless ``warning`` is True.

    :param str name: Exact tag display name.
    :param Path | None path: Optional catalog path.
    :param bool warning: True looks only among warning tags.
    :rtype: TagRef
    """
    target = name.strip()
    if not target:
        raise TagCatalogError("Tag lookup needs a non-empty name.")
    matches = [catalog_tag_ref(row) for row in load_tag_catalog(path)["tags"] if str(row.get("name") or "") == target]
    if warning:
        matches = [item for item in matches if "warning" in item.kinds]
    else:
        matches = [item for item in matches if "warning" not in item.kinds] or matches
    if not matches:
        raise TagCatalogError(f"No saved catalog {'warning tag' if warning else 'tag'} named {target!r}.")
    if len(matches) > 1:
        ids = ", ".join(str(item.tag_id) for item in matches)
        raise TagCatalogError(f"Saved catalog has {len(matches)} tags named {target!r}: {ids}.")
    return matches[0]


def list_catalog_tags(query: str, path: Path | None = None) -> list[TagRef]:
    """Return catalog tags whose name contains the query, including warning tags.

    :param str query: Non-empty name fragment.
    :param Path | None path: Optional catalog path.
    :rtype: list[TagRef]
    """
    needle = query.strip()
    if not needle:
        raise TagCatalogError("Tag list needs a non-empty q.")
    folded = needle.casefold()
    matches = [catalog_tag_ref(row) for row in load_tag_catalog(path)["tags"] if folded in str(row.get("name") or "").casefold()]
    matches.sort(key=lambda item: (item.name, item.tag_id or 0))
    return matches
