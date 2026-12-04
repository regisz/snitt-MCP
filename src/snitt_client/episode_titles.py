"""Helpers for Snitt episode title / air-date field conventions."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

_HU_MONTHS = {
    "január": 1,
    "február": 2,
    "március": 3,
    "április": 4,
    "május": 5,
    "június": 6,
    "július": 7,
    "augusztus": 8,
    "szeptember": 9,
    "október": 10,
    "november": 11,
    "december": 12,
}

_DATE_RE = re.compile(
    r"^\s*(\d{4})\.\s*([A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű]+)\s+(\d{1,2})\.?\s*$",
    re.UNICODE,
)


def format_original_title(*, latin_title: str, script_title: str | None = None) -> str:
    """Format Snitt ``Eredeti cím`` as ``<latin> (<script>)`` when script differs.

    Balázs rule / form: when the original is not English-only, store
    ``<latin or english title> (<original-script title>)``. Empty script or an
    identical script returns the latin title alone.

    :param str latin_title: English or romaji title (left side).
    :param str | None script_title: Kanji/kana or other non-latin original.
    :rtype: str
    """
    latin = (latin_title or "").strip()
    script = (script_title or "").strip()
    if not script or script == latin:
        return latin
    if not latin:
        return script
    return f"{latin} ({script})"


def snitt_episode_title_fields(
    *,
    english_title: str,
    original_script_title: str | None = None,
    hungarian_title: str | None = None,
    original_latin_title: str | None = None,
) -> dict[str, str]:
    """Map catalog titles to Snitt episode form fields.

    Magyar cím stays empty unless a real Hungarian title exists.
    Angol cím = English. Eredeti cím uses ``format_original_title`` with
    ``original_latin_title`` (romaji) when given, otherwise the English title.

    :param str english_title: English episode title.
    :param str | None original_script_title: Kanji/kana (or other script).
    :param str | None hungarian_title: Hungarian title only when it exists.
    :param str | None original_latin_title: Optional romaji for the left side of Eredeti.
    :rtype: dict[str, str]
    """
    english = (english_title or "").strip()
    latin = (original_latin_title or "").strip() or english
    return {
        "title": (hungarian_title or "").strip(),
        "english_title": english,
        "original_title": format_original_title(latin_title=latin, script_title=original_script_title),
    }


def parse_snitt_air_date_text(text: str | None) -> date | None:
    """Parse a list-page ``div.date`` value like ``2023. január  6.``.

    :param str | None text: Raw date text from the epizódok list.
    :rtype: date | None
    """
    if not text:
        return None
    match = _DATE_RE.match(text.replace("\xa0", " "))
    if match is None:
        return None
    year_s, month_s, day_s = match.groups()
    month = _HU_MONTHS.get(month_s.lower())
    if month is None:
        return None
    try:
        return date(int(year_s), month, int(day_s))
    except ValueError:
        return None


def air_date_to_form_fields(value: date | None) -> dict[str, str]:
    """Build Rails multiparameter date fields for ``episode[original_air_date]``.

    :param date | None value: Air date or ``None`` for empty selects.
    :rtype: dict[str, str]
    """
    if value is None:
        return {
            "episode[original_air_date(1i)]": "",
            "episode[original_air_date(2i)]": "",
            "episode[original_air_date(3i)]": "",
        }
    return {
        "episode[original_air_date(1i)]": str(value.year),
        "episode[original_air_date(2i)]": str(value.month),
        "episode[original_air_date(3i)]": str(value.day),
    }


def form_fields_to_air_date(fields: dict[str, str]) -> date | None:
    """Parse year/month/day selects from an episode edit form.

    :param dict[str, str] fields: Parsed form field map.
    :rtype: date | None
    """
    year_s = (fields.get("episode[original_air_date(1i)]") or "").strip()
    month_s = (fields.get("episode[original_air_date(2i)]") or "").strip()
    day_s = (fields.get("episode[original_air_date(3i)]") or "").strip()
    if not year_s or not month_s or not day_s:
        return None
    try:
        return date(int(year_s), int(month_s), int(day_s))
    except ValueError:
        return None


def mal_episode_to_snitt_fields(episode: dict[str, Any]) -> dict[str, Any]:
    """Map a ``mal-mcp`` / Jikan-style episode dict to Snitt title + air date fields.

    Expected keys: ``title``, optional ``title_japanese``, optional ``aired`` ISO.

    :param dict[str, Any] episode: One MAL episode object.
    :rtype: dict[str, Any]
    """
    titles = snitt_episode_title_fields(
        english_title=str(episode.get("title") or ""),
        original_script_title=(str(episode["title_japanese"]) if episode.get("title_japanese") else None),
    )
    aired_raw = episode.get("aired")
    air: date | None = None
    if isinstance(aired_raw, str) and aired_raw.strip():
        # e.g. 2023-04-08T00:00:00+00:00
        day_part = aired_raw.strip()[:10]
        try:
            air = date.fromisoformat(day_part)
        except ValueError:
            air = None
    return {
        **titles,
        "original_air_date": air.isoformat() if air else None,
        "original_air_date_fields": air_date_to_form_fields(air),
        "mal_id": episode.get("mal_id"),
    }
