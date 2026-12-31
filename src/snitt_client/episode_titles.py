"""Helpers for Snitt episode title / air-date field conventions."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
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


# Snitt nationality labels (lower case) of the works that the Asian title rules cover, and the anime genre. The tag "Japán" (set in Japan) is
# another label, so the match is case-sensitive.
ASIAN_LABELS = frozenset({
    "anime", "japán", "koreai", "dél-koreai", "észak-koreai", "kínai", "hongkongi", "tajvani", "thaiföldi", "thai", "vietnami", "szingapúri",
    "maláj", "indonéz", "Fülöp-szigeteki", "mongol",
})


def _letter_scripts(text: str) -> tuple[bool, bool]:
    """Return whether the text has Latin letters, and whether it has letters of another script.

    Marks that several scripts share, such as ``ー`` and ``々``, do not count.
    """
    names = [unicodedata.name(char, "") for char in text if unicodedata.category(char) in {"Ll", "Lu", "Lt", "Lo"}]
    latin = [("LATIN" in name or name.endswith("ORDINAL INDICATOR")) for name in names]
    return any(latin), not all(latin)


def has_non_latin(text: str) -> bool:
    """Return whether the text has a letter outside the Latin script.

    :param str text: Any text.
    :rtype: bool
    """
    return _letter_scripts(text)[1]


def _split_last_parentheses(value: str) -> tuple[str, str] | None:
    """Split ``head (tail)`` at the parentheses that close the text. Full-width parentheses count too."""
    text = value.strip()
    if not text.endswith((")", ")")):
        return None
    depth = 0
    for index in range(len(text) - 1, -1, -1):
        depth += {")": 1, ")": 1, "(": -1, "(": -1}.get(text[index], 0)
        if depth == 0:
            return text[:index].strip(), text[index + 1:-1].strip()
    return None


def format_original_title(native: str | None, romaji: str | None) -> str | None:
    """Return the ``Eredeti cím`` of an episode of an Asian work: ``<original script> (<transcription>)``.

    A Latin original (such as an English title) stands alone.

    :param str | None native: Title in the original script.
    :param str | None romaji: Its transcription (romaji, pinyin, ...). An English translation is not a transcription.
    :returns: The formatted title, or None when a part that the form needs is missing.
    :rtype: str | None
    """
    native, romaji = (native or "").strip(), (romaji or "").strip()
    if not native:
        return None
    if not has_non_latin(native):
        return native
    if not romaji or has_non_latin(romaji):
        return None
    return f"{native} ({romaji})"


def original_title_from_mal(text: str | None) -> str | None:
    """Turn a MAL episode subtitle, ``<romaji> (<original script>)``, into the ``Eredeti cím`` that ``format_original_title`` builds.

    :param str | None text: Subtitle from the MAL episode list.
    :returns: The formatted title, or None when MAL gives only one of the two parts or it is not clear which part is which.
    :rtype: str | None
    """
    parts = _split_last_parentheses(" ".join((text or "").split()))
    if parts is None:
        return None
    romaji, native = parts
    if has_non_latin(romaji) and not has_non_latin(native):
        romaji, native = native, romaji
    if not has_non_latin(native) and native.casefold() != romaji.casefold():
        return None
    return format_original_title(native, romaji)


def validate_original_title(value: str, asian: bool) -> str | None:
    """Check the form of an episode's ``Eredeti cím`` by the Snitt help.

    The form is ``<original script> (<transcription>)``; a title in Latin letters only is taken as an English original. An Asian work must
    have the transcription. For any other work the help asks for it beside a Hungarian title, so a title without it is not refused.

    :param str value: Title to save.
    :param bool asian: Whether the sheet is an Asian work.
    :returns: None when the form is right, otherwise what is wrong, with the right form when it is known.
    :rtype: str | None
    """
    text = value.strip()
    if not has_non_latin(text):
        return None
    head, tail = _split_last_parentheses(text) or (text, "")
    (head_latin, head_native), (tail_latin, tail_native) = _letter_scripts(head), _letter_scripts(tail)
    if tail_native and head_latin and not head_native:
        return f"The original script comes first and the transcription goes in parentheses. Use {f'{tail} ({head})'!r}."
    if not asian and not (head_native and not head_latin and tail_latin and not tail_native):
        return None
    if not (head_native and tail_latin and not tail_native):
        return (
            "The transcription in parentheses is missing: <original script> (<transcription>), such as 鑑定士は不遇職 (Kanteishi wa Fuguushoku). "
            "The episode's cím field is the Hungarian title, so the transcription belongs here."
        )
    if text != f"{head} ({tail})":
        return f"Use ordinary parentheses with one space before them: {f'{head} ({tail})'!r}."
    return None


def is_asian_sheet(labels: Iterable[str]) -> bool:
    """Tell from the sheet's genres and nationalities whether the Asian title rules apply.

    :param Iterable[str] labels: Genre and nationality names in the sheet's header, exactly as shown.
    :rtype: bool
    """
    return not ASIAN_LABELS.isdisjoint(labels)


def snitt_episode_title_fields(
    *,
    english_title: str,
    original_script_title: str | None = None,
    hungarian_title: str | None = None,
    romaji_title: str | None = None,
) -> dict[str, str]:
    """Map catalog titles to Snitt episode form fields.

    Magyar cím stays empty unless a real Hungarian title exists. Angol cím is the English title. Eredeti cím stays empty when
    ``format_original_title`` lacks a part.

    :param str english_title: English episode title.
    :param str | None original_script_title: Kanji/kana (or other script).
    :param str | None hungarian_title: Hungarian title only when it exists.
    :param str | None romaji_title: Transcription of the original title.
    :rtype: dict[str, str]
    """
    return {
        "title": (hungarian_title or "").strip(),
        "english_title": (english_title or "").strip(),
        "original_title": format_original_title(original_script_title, romaji_title) or "",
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

    Expected keys: ``title``, optional ``title_japanese``, optional ``title_romanji`` (the API's own spelling), optional ``aired`` ISO.

    :param dict[str, Any] episode: One MAL episode object.
    :rtype: dict[str, Any]
    """
    titles = snitt_episode_title_fields(
        english_title=str(episode.get("title") or ""),
        original_script_title=str(episode.get("title_japanese") or ""),
        romaji_title=str(episode.get("title_romanji") or ""),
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
