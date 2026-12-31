"""Source-page links and MAL episode rows shared by full-create and repair."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from snitt_client.create_sources import MalAnimeRecord, SourceClient, SourceReadError, parse_mal_aired_start
from snitt_client.episode_titles import original_title_from_mal

LINK_RULE: tuple[str, ...] = (
    "MAL",
    "AniDB",
    "AniList",
    "Crunchyroll",
    "Wikipedia",
    "official site",
    "IMDb",
)
LINK_RULE_NOTE = (
    "Add a link only when the source page gives the URL: MAL, AniDB, AniList, Crunchyroll if available, "
    "Wikipedia, official site, IMDb. Do not invent URLs."
)
OTHER_STREAMING = "other streaming"
OTHER_STREAMING_RULE = (
    "Other services in the MAL Streaming Platforms box are not added automatically, because MAL does not say whether the title is "
    "available in Hungary. The plan lists them in skipped_streaming_links. Add one with snitt_apply_link when the title is surely "
    "available there in Hungary and the URL is its own page, not the service's home page."
)
EPISODE_APPLY_REFUSED = (
    "Episode create apply is refused: GET /filmek/<slug>/epizodok/uj and POST /filmek/<slug>/epizodok are verified, "
    "but no sanitized Mentés response sample exists."
)
GYARTO_RULE = (
    "Anime Gyártó is the MAL studios list. Any other sheet uses IMDb Production Companies. "
    "Do not copy MAL producers or OMDb Production. If the chosen source cannot be read, leave Gyártó empty and say so. "
    "IMDb Company Credits URL: take the title IMDb URL and append companycredits/?ref_=tt_dt_cmpy#production. "
    "The fragment is not sent; request https://www.imdb.com/title/<id>/companycredits/?ref_=tt_dt_cmpy. "
    "If that GET returns a challenge or an unreadable page, open the same URL in a background browser and read only the "
    "Production Companies names. If the browser shows a challenge or captcha, stop, leave Gyártó empty, and say so. "
    "Do not solve a captcha, bypass a challenge, or use a hidden API."
)
GYARTO_MANUAL_WARNING = GYARTO_RULE
_MAL_ID_RE = re.compile(r"myanimelist\.net/anime/(\d+)", re.IGNORECASE)
_ANIDB_ID_RE = re.compile(r"^/(?:anime/|a)(\d+)$", re.IGNORECASE)
_ANILIST_ID_RE = re.compile(r"^/anime/(\d+)(?:/|$)", re.IGNORECASE)
_IMDB_ID_RE = re.compile(r"^(?:/[a-z]{2}(?:-[a-z]{2})?)?/title/(tt\d+)(?:/|$)", re.IGNORECASE)
_CRUNCHYROLL_OLD_RE = re.compile(r"^/series-\d+$", re.IGNORECASE)
_CRUNCHYROLL_NEW_RE = re.compile(r"^/(?:[a-z]{2}(?:-[a-z0-9]{2,3})?/)?series/[a-z0-9]+(?:/|$)", re.IGNORECASE)
_MAX_EPISODE_PAGES = 40


def refuse_episode_create() -> None:
    """Refuse episode create until a sanitized Mentés sample exists.

    :raises SnittClientError: Always.
    """
    from snitt_client.client import SnittClientError

    raise SnittClientError(EPISODE_APPLY_REFUSED)


def collect_mal_links(html: str, mal: MalAnimeRecord) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Collect rule links that the MAL anime page actually contains, plus its other streaming services.

    The caller decides about the ``OTHER_STREAMING`` rows; repair does not add them.

    :param str html: MAL anime page HTML.
    :param MalAnimeRecord mal: Parsed MAL record for the same page.
    :rtype: tuple[list[dict[str, Any]], dict[str, str]]
    """
    soup = BeautifulSoup(html, "html.parser")
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(kind: str, url: str, title: str, source: str) -> None:
        cleaned = url.strip()
        if not cleaned or not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            return
        key = cleaned.rstrip("/").casefold()
        if key in seen:
            return
        seen.add(key)
        found.append({"kind": kind, "url": cleaned, "title": title, "source": source})

    mal_url = mal.canonical_url or mal.url
    add("MAL", mal_url, "MyAnimeList", f"MAL {mal.mal_id} page URL")
    for anchor in soup.select("a[href]"):
        href = (anchor.get("href") or "").strip()
        caption = _caption(anchor)
        host = (urlparse(href).hostname or "").lower()
        click_type = anchor.get("data-ga-click-type") or ""
        if "official-site" in click_type or caption == "Official Site":
            add("official site", href, "Official Site", f"MAL {mal.mal_id} Available At")
        elif host.endswith("anidb.net") or caption == "AniDB":
            add("AniDB", href, "AniDB", f"MAL {mal.mal_id} Resources")
        elif host.endswith("anilist.co"):
            add("AniList", href, "AniList", f"MAL {mal.mal_id} page link")
        elif "wikipedia.org" in host or caption == "Wikipedia":
            add("Wikipedia", href, "Wikipedia", f"MAL {mal.mal_id} Resources")
        elif "imdb.com" in host:
            add("IMDb", href, "IMDb", f"MAL {mal.mal_id} page link")
    if mal.imdb_url:
        add("IMDb", mal.imdb_url, "IMDb", f"MAL {mal.mal_id} IMDb link")
    for anchor in soup.select("a.broadcast-item[href]"):
        href = (anchor.get("href") or "").strip()
        caption = _caption(anchor) or (anchor.get("title") or "").strip() or "streaming"
        url = _streaming_url(href)
        if not url:
            continue
        kind = "Crunchyroll" if "crunchyroll" in caption.casefold() or "crunchyroll.com" in url else OTHER_STREAMING
        add(kind, url, "Crunchyroll" if kind == "Crunchyroll" else caption, f"MAL {mal.mal_id} Streaming Platforms")
    empty = _empty_kinds(found)
    return found, empty


def mal_id_from_links(urls: list[str]) -> int | None:
    """Return the first MAL anime id found in existing sheet link URLs.

    :param list[str] urls: Link URLs already on the sheet.
    :rtype: int | None
    """
    for url in urls:
        match = _MAL_ID_RE.search(url or "")
        if match:
            return int(match.group(1))
    return None


def is_series(mal: MalAnimeRecord) -> bool:
    """Return whether MAL type or episode count marks the work as a series.

    :param MalAnimeRecord mal: Parsed MAL anime record.
    :rtype: bool
    """
    media_type = (mal.media_type or "").strip().upper()
    if media_type == "TV":
        return True
    count = episode_count(mal.episodes_text)
    return count is not None and count > 1


def episode_count(episodes_text: str | None) -> int | None:
    """Parse a MAL Episodes value when it is a plain integer.

    :param str | None episodes_text: MAL Episodes pad text.
    :rtype: int | None
    """
    text = (episodes_text or "").strip()
    if text.isdigit():
        return int(text)
    return None


def plan_mal_episodes(sources: SourceClient, mal: MalAnimeRecord) -> tuple[list[dict[str, Any]], str | None]:
    """GET the MAL episode list and return planned Snitt episode fields.

    Episode list URL is the page canonical URL plus ``/episode``. Pagination follows ``div.pagination a[href*='offset=']`` from the
    2026-12-22 MAL pages.

    :param SourceClient sources: Public source client.
    :param MalAnimeRecord mal: Parsed MAL anime record.
    :rtype: tuple[list[dict[str, Any]], str | None]
    """
    if not is_series(mal):
        return [], "MAL type and episode count do not mark this work as a series; no episode plan."
    if not mal.canonical_url:
        return [], "MAL page had no canonical URL; episode list URL was not guessed."
    first_url = mal.canonical_url.rstrip("/") + "/episode"
    pending = [first_url]
    seen_pages: set[str] = set()
    episodes: list[dict[str, Any]] = []
    seen_numbers: set[int] = set()
    while pending and len(seen_pages) < _MAX_EPISODE_PAGES:
        page_url = pending.pop(0)
        if page_url in seen_pages:
            continue
        seen_pages.add(page_url)
        try:
            html = sources.fetch_mal_html(page_url)
        except SourceReadError as exc:
            return episodes, str(exc)
        page_episodes, next_urls = parse_mal_episode_list_html(html, page_url=page_url)
        for item in page_episodes:
            number = item["episode_number"]
            if number in seen_numbers:
                continue
            seen_numbers.add(number)
            episodes.append(item)
        for next_url in next_urls:
            if next_url not in seen_pages and next_url not in pending:
                pending.append(next_url)
    episodes.sort(key=lambda item: item["episode_number"])
    if not episodes:
        return [], f"MAL episode list {first_url} had no table.episode_list rows."
    return episodes, None


def parse_mal_episode_list_html(html: str, *, page_url: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse ``table.episode_list`` rows and pagination links.

    Verified row markup on 2026-12-22: ``tr.episode-list-data``, ``td.episode-number``, ``td.episode-title a``, ``span.di-ib``, and
    ``td.episode-aired``. MAL writes ``<romaji> (<original script>)``; the planned Eredeti cím is ``<original script> (<romaji>)``.

    :param str html: MAL episode list HTML.
    :param str page_url: URL of this list page, used to resolve pagination hrefs.
    :rtype: tuple[list[dict[str, Any]], list[str]]
    """
    soup = BeautifulSoup(html, "html.parser")
    episodes: list[dict[str, Any]] = []
    for row in soup.select("table.episode_list tr.episode-list-data"):
        number_cell = row.select_one("td.episode-number")
        raw_number = (number_cell.get("data-raw") if number_cell else None) or (
            number_cell.get_text(" ", strip=True) if number_cell else ""
        )
        if not str(raw_number).isdigit():
            continue
        number = int(raw_number)
        title_cell = row.select_one("td.episode-title")
        english = ""
        mal_original = ""
        if title_cell is not None:
            link = title_cell.select_one("a")
            english = link.get_text(" ", strip=True) if link else ""
            span = title_cell.select_one("span.di-ib:not(.icon-episode-type-bg)")  # That class is the Filler or Recap badge.
            mal_original = " ".join(span.get_text(" ", strip=True).split()) if span else ""
        original = original_title_from_mal(mal_original)
        aired = row.select_one("td.episode-aired")
        aired_text = aired.get_text(" ", strip=True) if aired else ""
        fields = {
            "episode[episode]": str(number),
            "episode[is_special]": "0",
            "episode[title]": "",
            "episode[english_title]": english,
            "episode[original_title]": original or "",
            "episode[written_by]": "",
            "episode[directed_by]": "",
        }
        aired_parts = parse_mal_aired_start(aired_text)
        if aired_parts:
            year, month, day = aired_parts
            fields["episode[original_air_date(1i)]"] = str(year)
            fields["episode[original_air_date(2i)]"] = str(month)
            fields["episode[original_air_date(3i)]"] = str(day)
        episodes.append(
            {
                "episode_number": number,
                "english_title": english or None,
                "original_title": original,
                "original_title_note": (
                    f"MAL gives {mal_original!r}, which does not have both the original script and the transcription; use AniDB."
                    if mal_original and not original else None
                ),
                "aired_text": aired_text or None,
                "hungarian_title": None,
                "fields": fields,
                "method": "POST",
                "path": "/filmek/<slug>/epizodok",
                "form_path": "/filmek/<slug>/epizodok/uj",
                "apply_allowed": False,
                "apply_refused": EPISODE_APPLY_REFUSED,
                "source": page_url,
            }
        )
    next_urls: list[str] = []
    for anchor in soup.select("div.pagination a[href*='offset=']"):
        href = (anchor.get("href") or "").strip()
        if href:
            next_urls.append(urljoin(page_url, href))
    return episodes, next_urls


def urls_already_present(planned_url: str, existing_urls: list[str]) -> bool:
    """Return whether an existing sheet link matches the planned URL.

    MAL, AniDB, AniList, and IMDb links match by id, whatever the URL form. MAL still gives the old Crunchyroll form
    ``/series-279974``, which has no id in common with ``/series/GRWMGGQ86``, so an old and a new series link count as the same.

    :param str planned_url: URL from the source page.
    :param list[str] existing_urls: URLs already on the sheet.
    :rtype: bool
    """
    wanted = _normalize_link_url(planned_url)
    if any(_normalize_link_url(url) == wanted for url in existing_urls):
        return True
    planned_form = _crunchyroll_form(planned_url)
    if planned_form is None:
        return False
    return any(_crunchyroll_form(url) not in (None, planned_form) for url in existing_urls)


def _caption(anchor) -> str:
    caption = anchor.select_one("div.caption")
    if caption is not None:
        return caption.get_text(" ", strip=True)
    return anchor.get_text(" ", strip=True)


def _streaming_url(href: str) -> str | None:
    parsed = urlparse(href)
    host = (parsed.hostname or "").lower()
    if host == "click.justwatch.com":
        destination = parse_qs(parsed.query).get("r", [""])[0].strip()
        if destination.startswith("http://") or destination.startswith("https://"):
            return destination
        return None
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return None


def _empty_kinds(found: list[dict[str, Any]]) -> dict[str, str]:
    present = {item["kind"] for item in found}
    empty: dict[str, str] = {}
    for kind in LINK_RULE:
        if kind not in present:
            empty[kind] = "The source page did not give a URL for this link kind."
    return empty


def _normalize_link_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    source_id = _source_link_id(host, path, parsed.query)
    if source_id is not None:
        return source_id
    return f"{host}{path}?{parsed.query}".casefold()


def _source_link_id(host: str, path: str, query: str) -> str | None:
    """Return ``site:id`` for a MAL, AniDB, AniList, or IMDb title URL.

    :param str host: Lower-case host without ``www.``.
    :param str path: URL path without a trailing slash.
    :param str query: URL query string.
    :rtype: str | None
    """
    if host == "myanimelist.net":
        match = re.match(r"^/anime/(\d+)(?:/[^/]*)?$", path, re.IGNORECASE)
        return f"mal:{match.group(1)}" if match else None
    if host == "anidb.net":
        match = _ANIDB_ID_RE.match(path)
        if match:
            return f"anidb:{match.group(1)}"
        params = parse_qs(query)
        aid = params.get("aid", [""])[0]
        if path.casefold() == "/perl-bin/animedb.pl" and params.get("show") == ["anime"] and aid.isdigit():
            return f"anidb:{aid}"
        return None
    if host == "anilist.co":
        match = _ANILIST_ID_RE.match(path)
        return f"anilist:{match.group(1)}" if match else None
    if host in {"imdb.com", "m.imdb.com"}:
        match = _IMDB_ID_RE.match(path)
        return f"imdb:{match.group(1).lower()}" if match else None
    return None


def _crunchyroll_form(url: str) -> str | None:
    """Return ``old`` or ``new`` for a Crunchyroll series URL, otherwise None.

    :param str url: Link URL.
    :rtype: str | None
    """
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host not in {"crunchyroll.com", "www.crunchyroll.com"}:
        return None
    path = parsed.path.rstrip("/")
    if _CRUNCHYROLL_OLD_RE.match(path):
        return "old"
    if _CRUNCHYROLL_NEW_RE.match(path):
        return "new"
    return None
