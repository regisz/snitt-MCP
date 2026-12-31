"""Decide whether a name is a stored Snitt artist, a possible other spelling of one, or a new artist."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import replace
from difflib import SequenceMatcher
from typing import Any

from snitt_client.models import ArtistSearchHit

MAX_CANDIDATES = 10
# Sheets whose artists Snitt writes family name first, by https://snitt.hu/sugo/muveszek. An anime sheet may have no nationality yet.
FAMILY_FIRST_LABELS = frozenset({
    "anime", "magyar", "japán", "koreai", "dél-koreai", "észak-koreai", "kínai", "hongkongi", "tajvani", "szingapúri", "vietnami",
})
# The authors API adds the life dates to the name: "Hanae Natsuki (1991. június 26. –)".
_LIFE_DATES_RE = re.compile(r"\s*\([^()]*\d[^()]*\)\s*$")


def plain_name(name: str) -> str:
    """Return an artist name without the life dates.

    :param str name: Name as Snitt shows it.
    :rtype: str
    """
    return _LIFE_DATES_RE.sub("", name).strip()


def _folded(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


def exact_matches(name: str, hits: Iterable[ArtistSearchHit]) -> list[ArtistSearchHit]:
    """Return the artist pages whose name is exactly ``name``, apart from upper and lower case.

    :param str name: Requested name.
    :param Iterable[ArtistSearchHit] hits: Hits of one source, so nobody is counted twice.
    :rtype: list[ArtistSearchHit]
    """
    pages = {hit.slug or hit.artist_id: hit for hit in hits if plain_name(hit.name).casefold() == name.strip().casefold()}
    return list(pages.values())


def surname_of(name: str, *, family_first: bool) -> str | None:
    """Return the surname part of a name, or None for a single word.

    :param str name: Full name.
    :param bool family_first: Whether the family name comes first.
    :rtype: str | None
    """
    words = name.replace(",", " ").split()
    return None if len(words) < 2 else words[0 if family_first else -1]


def surname_matches(name: str, surname: str, hits: Iterable[ArtistSearchHit]) -> list[ArtistSearchHit]:
    """Return the artists whose name has ``surname`` as a whole word, the most similar names first.

    :param str name: Requested full name.
    :param str surname: Surname that was searched.
    :param Iterable[ArtistSearchHit] hits: Hits of the surname search, from both sources.
    :rtype: list[ArtistSearchHit]
    """
    found: dict[str, ArtistSearchHit] = {}
    for hit in hits:
        shown = plain_name(hit.name)
        if _folded(surname) in _folded(shown).split():
            found.setdefault(shown.casefold(), replace(hit, name=shown))
    wanted = " ".join(sorted(_folded(name).split()))
    return sorted(
        found.values(), key=lambda hit: SequenceMatcher(None, wanted, " ".join(sorted(_folded(hit.name).split()))).ratio(), reverse=True,
    )


def artist_problem(artist: dict[str, Any] | None, *, confirm_new_artist: bool) -> str | None:
    """Return why a person must not be added yet, or None when the save may go on.

    :param dict[str, Any] | None artist: Result of ``SnittClient.check_artist``.
    :param bool confirm_new_artist: Whether the caller confirmed that this is a new person.
    :rtype: str | None
    """
    status = (artist or {}).get("status")
    if status in {"existing", "new"} or (status == "possible" and confirm_new_artist):
        return None
    return str((artist or {}).get("message") or "The artist name was not checked.")
