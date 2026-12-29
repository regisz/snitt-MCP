"""Parse verified Snitt film-sheet HTML into SheetSnapshot."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from snitt_client.episode_titles import parse_snitt_air_date_text
from snitt_client.models import (
    ArtistDataRow,
    ArtistSearchHit,
    ArtistSnapshot,
    CastCrewWritePlan,
    CastEntry,
    ContributionSnapshot,
    CrewEntry,
    DescriptionEntry,
    EpisodeEntry,
    EpisodeFormSnapshot,
    EpisodeOption,
    LinkEntry,
    PosterEntry,
    SheetSnapshot,
    StreamingRef,
    TagRef,
    TrailerEntry,
    WatchingFormSnapshot,
)

BASE_URL = "https://snitt.hu"
_LINK_TITLE_BY_HOST = {
    "anilist.co": "AniList",
    "www.anilist.co": "AniList",
    "anidb.net": "AniDB",
    "www.anidb.net": "AniDB",
    "myanimelist.net": "MyAnimeList",
    "www.myanimelist.net": "MyAnimeList",
    "crunchyroll.com": "Crunchyroll",
    "www.crunchyroll.com": "Crunchyroll",
    "imdb.com": "IMDb",
    "www.imdb.com": "IMDb",
    "en.wikipedia.org": "Wikipedia",
    "wikipedia.org": "Wikipedia",
    "www.wikipedia.org": "Wikipedia",
}
_BOOK_ID_RE = re.compile(r"bookmarkable_id=(\d+).*bookmarkable_type=Book|bookmarkable_type=Book.*bookmarkable_id=(\d+)")
_RATER_RE = re.compile(
    r"\$\(['\"]#rating['\"]\)\.rater\(\{[^}]*postHref:\s*['\"]([^'\"]+)['\"][^}]*rating:\s*(\d+(?:\.\d+)?)",
    re.I | re.S,
)
_RATER_RE_ALT = re.compile(
    r"\$\(['\"]#rating['\"]\)\.rater\(\{[^}]*rating:\s*(\d+(?:\.\d+)?)[^}]*postHref:\s*['\"]([^'\"]+)['\"]",
    re.I | re.S,
)
_FAVORITE_ID_RE = re.compile(r"^/kedvenc-filmek/(\d+)$")
_STREAMING_FILTER_RE = re.compile(r"/filmek/streaming\?streaming=(\d+)")
_STREAMING_SERVICE_RE = re.compile(r"/filmek/[^/]+/streaming\?service=(\d+)")
_LINK_ID_RE = re.compile(r"^link_(\d+)$")
_COVER_ID_RE = re.compile(r"^cover_(\d+)$")
_COVER_IMAGE_ID_RE = re.compile(r"/system/covers/\w+/covers_(\d+)\.")
_YEARS_RE = re.compile(r"\((\d{4})(?:\s*(–)\s*(\d{4})?)?\)")
_IMDB_TITLE_RE = re.compile(r"imdb\.com/title/(tt\d+)")
_TRAILER_ID_RE = re.compile(r"^trailer_(\d+)$")
_TRAILER_EMBED_RE = re.compile(r"youtube\.com/embed/([\w-]+)")
_YOUTUBE_ID_RE = re.compile(r"^[\w-]{11}$", re.ASCII)
_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
_DESCRIPTION_ID_RE = re.compile(r"^description_(\d+)$")
_CONTRIBUTION_CLASS_RE = re.compile(r"^contribution_(\d+)$")
_AUTHOR_CLASS_RE = re.compile(r"^author_(\d+)$")
_MUVESZ_PATH_RE = re.compile(r"^/muveszek/([^/?#]+)$")
_KOZREMUKODES_PATH_RE = re.compile(r"^/kozremukodesek/(\d+)$")
_FILM_PATH_RE = re.compile(r"^/filmek/([^/?#]+)$")
_VOICE_TITLE_PREFIX = "Magyar hangja:"
_SKIP_CREW_LABELS = frozenset({"Gyártó", "Streaming"})


def parse_sheet_html(html: str, slug: str, base_url: str = BASE_URL) -> SheetSnapshot:
    """Parse a film sheet HTML document.

    Uses only structures observed in mapping captures: CSRF meta, /cimkek/ links,
    #tags open-tag block, add-modal hrefs under /cimkezesek/ and /leirasok/, plus
    verified user-action widgets (favorite heart, rater, mark-watched, review).

    :param str html: Raw HTML from GET /filmek/<slug>.
    :param str slug: Film slug.
    :param str base_url: Site origin.
    :rtype: SheetSnapshot
    """
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("title")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""
    csrf_meta = soup.find("meta", attrs={"name": "csrf-token"})
    csrf_token = csrf_meta.get("content") if csrf_meta else None
    all_tags: list[TagRef] = []
    seen_hrefs: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if not href.startswith("/cimkek/"):
            continue
        if href in seen_hrefs:
            continue
        seen_hrefs.add(href)
        name = anchor.get_text(" ", strip=True)
        if name:
            all_tags.append(TagRef(name=name, href=href))
    open_tags: list[TagRef] = []
    tags_div = soup.find(id="tags")
    if tags_div:
        for anchor in tags_div.find_all("a", href=True):
            href = anchor["href"]
            if not href.startswith("/cimkek/"):
                continue
            name = anchor.get_text(" ", strip=True)
            if name:
                open_tags.append(TagRef(name=name, href=href))
    open_hrefs = {tag.href for tag in open_tags}
    header_tags = [tag for tag in all_tags if tag.href not in open_hrefs]
    description_nav_text = None
    links_nav_text = None
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if description_nav_text is None and (href.endswith("/leirasok") or href.rstrip("/").endswith("/leirasok")):
            description_nav_text = anchor.get_text(" ", strip=True)
        if links_nav_text is None and (href.endswith("/linkek") or href.rstrip("/").endswith("/linkek")):
            links_nav_text = anchor.get_text(" ", strip=True)
    streaming = _parse_sheet_streaming(soup)
    book_id, personal_stars, set_rating_path = _parse_rating_and_book_id(soup, html)
    favorite = soup.select_one("a.favorite")
    favorite_href = favorite.get("href") if favorite else None
    favorite_classes = favorite.get("class") or [] if favorite else []
    is_favorite = "on" in favorite_classes
    favorite_id = None
    if favorite_href:
        fav_match = _FAVORITE_ID_RE.match(favorite_href)
        if fav_match:
            favorite_id = int(fav_match.group(1))
    sheet_url = urljoin(base_url, f"/filmek/{slug}")
    return SheetSnapshot(
        slug=slug,
        url=sheet_url,
        title=title,
        csrf_token=csrf_token,
        header_tags=header_tags,
        open_tags=open_tags,
        all_tags=all_tags,
        description_nav_text=description_nav_text,
        links_nav_text=links_nav_text,
        streaming=streaming,
        has_add_tag_link=f"/filmek/{slug}/cimkezesek/uj" in html,
        has_add_genre_link=f"/filmek/{slug}/cimkezesek/uj-mufaj" in html,
        has_add_description_link=f"/filmek/{slug}/leirasok/uj" in html,
        has_add_link_link=f"/filmek/{slug}/linkek/uj" in html,
        book_id=book_id,
        is_favorite=is_favorite,
        favorite_href=favorite_href,
        favorite_id=favorite_id,
        personal_stars=personal_stars,
        set_rating_path=set_rating_path,
        has_mark_watched_link=f"/filmek/{slug}/filmnezesek/uj" in html,
        has_add_review_link=f"/filmek/{slug}/ertekelesek/uj" in html,
        basic_data=_parse_basic_data(soup),
    )


def _parse_basic_data(soup: BeautifulSoup) -> dict[str, Any]:
    """Read the basic data that the sheet page shows: titles, years, premieres, length, age rating, producers, and IMDb id.

    Markup seen 2026-12-29. The line under the heading has the other titles in ``em``, English before original. The page does not say
    which one a single title is, so they stay an unlabelled list. The IMDb button shows the sheet's own field: a sheet with only an
    IMDb link in its link list has no button.

    :param BeautifulSoup soup: Parsed sheet.
    :returns: Basic data, or an empty dict when the heading is missing.
    :rtype: dict[str, Any]
    """
    heading = soup.select_one("h1.book")
    name = heading.select_one(".item") if heading else None
    if heading is None or name is None:
        return {}
    year_tag = heading.select_one(".year")
    years = _YEARS_RE.search(year_tag.get_text()) if year_tag else None
    premieres = []
    for part in str(year_tag.get("title") or "").split("·") if year_tag else ():
        label, _, value = part.partition(":")
        if value.strip():
            shown = " ".join(value.split())
            parsed = parse_snitt_air_date_text(shown)
            premieres.append({"label": label.strip(), "date": parsed.isoformat() if parsed else shown})
    other_titles: list[str] = []
    length = age = seasons = None
    details = heading.find_next_sibling("div")
    if details is not None:
        titles = details.find("em")
        if titles is not None:
            other_titles = [text for node in titles.find_all(string=True) if (text := node.strip()) and text != "·"]
        for node in details.find_all(string=True, recursive=False):
            minutes = re.match(r"\s*(\d+)'", node)
            if minutes:
                length = int(minutes.group(1))
        age_tag = details.select_one("a.age")
        age = age_tag.get_text(strip=True) if age_tag else None
        seasons_tag = details.select_one("a[href$='/epizodok']")
        seasons = " ".join(seasons_tag.get_text(" ", strip=True).split()) if seasons_tag else None
    imdb_id = None
    for anchor in soup.select("p > a.external.button[href]"):
        match = _IMDB_TITLE_RE.search(anchor["href"])
        if match and anchor.get_text(strip=True) == "IMDb":
            imdb_id = match.group(1)
    return {
        "title": str(name.find(string=True) or "").strip(),
        "other_titles": other_titles,
        "year": int(years.group(1)) if years else None,
        "end_year": int(years.group(3)) if years and years.group(3) else None,
        "ongoing": bool(years and years.group(2) and not years.group(3)),
        "premieres": premieres,
        "length_minutes": length,
        "age_rating": age,
        "seasons_and_episodes": seasons,
        "producers": [anchor.get_text(" ", strip=True) for anchor in soup.select("div.coverbox a[href^='/gyartok/']")],
        "imdb_id": imdb_id,
    }


def _parse_rating_and_book_id(soup: BeautifulSoup, html: str) -> tuple[int | None, float | None, str | None]:
    """Extract book_id, personal stars, and set_rating path from sheet HTML.

    :param BeautifulSoup soup: Parsed sheet.
    :param str html: Raw HTML (for rater script regex).
    :rtype: tuple[int | None, float | None, str | None]
    """
    book_id = None
    personal_stars = None
    set_rating_path = None
    match = _RATER_RE.search(html) or None
    if match:
        set_rating_path = match.group(1)
        personal_stars = float(match.group(2))
    else:
        alt = _RATER_RE_ALT.search(html)
        if alt:
            personal_stars = float(alt.group(1))
            set_rating_path = alt.group(2)
    if set_rating_path:
        book_match = re.search(r"book_id=(\d+)", set_rating_path)
        if book_match:
            book_id = int(book_match.group(1))
    if book_id is None:
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].replace("&amp;", "&")
            book_match = _BOOK_ID_RE.search(href)
            if book_match:
                book_id = int(book_match.group(1) or book_match.group(2))
                break
    return book_id, personal_stars, set_rating_path


def parse_warnings_html(html: str) -> list[TagRef] | None:
    """Parse the warning-tag popup GET ``/filmek/<slug>/warnings``.

    The sheet page does not list warning tags. A sheet without any gives an empty ``ul``.

    :param str html: Popup HTML.
    :returns: Warning tags, or None when this is not the popup, such as the redirect script of a missing sheet.
    :rtype: list[TagRef] | None
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    if heading is None or heading.get_text(" ", strip=True) != "Figyelmeztető címkék":
        return None
    return [
        TagRef(name=anchor.get_text(" ", strip=True), href=anchor["href"], kinds=("warning",))
        for anchor in soup.find_all("a", href=True)
        if anchor["href"].startswith("/cimkek/")
    ]


def parse_watching_form_html(html: str, slug: str) -> WatchingFormSnapshot:
    """Parse the mark-watched modal from GET ``/filmek/<slug>/filmnezesek/uj``.

    Series forms expose ``watching[episode_id]`` options; movie forms use
    ``watching[in_cinema]`` instead.

    :param str html: Modal HTML.
    :param str slug: Film slug.
    :rtype: WatchingFormSnapshot
    """
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("h1")
    title = title_tag.get_text(" ", strip=True) if title_tag else None
    form = soup.find("form", id="new_watching") or soup.find("form")
    if form is None:
        raise ValueError(f"No watching form found for slug {slug!r}")
    path = form.get("action") or f"/filmek/{slug}/filmnezesek"
    episodes: list[EpisodeOption] = []
    select = form.find("select", attrs={"name": "watching[episode_id]"})
    if select:
        for option in select.find_all("option"):
            value = (option.get("value") or "").strip()
            if not value:
                continue
            episodes.append(EpisodeOption(episode_id=int(value), label=option.get_text(" ", strip=True)))
    return WatchingFormSnapshot(
        slug=slug,
        title=title,
        path=path,
        is_series=bool(episodes) or bool(select),
        episodes=episodes,
        has_in_cinema=form.find("input", attrs={"name": "watching[in_cinema]"}) is not None,
        has_episode_review=form.find("textarea", attrs={"name": "watching[review]"}) is not None,
    )


def description_list_contains_text(html: str, needle: str) -> bool:
    """Return whether a leirasok list/page HTML contains the given text.

    :param str html: HTML from GET /filmek/<slug>/leirasok or /leirasok/<id>.
    :param str needle: Substring to look for.
    :rtype: bool
    """
    if needle in html:
        return True
    return any(needle in entry.text for entry in parse_leirasok_list_html(html))


def extract_leirasok_ids(html: str) -> list[str]:
    """Return /leirasok/<id> paths found on a descriptions list page.

    :param str html: HTML from GET /filmek/<slug>/leirasok.
    :rtype: list[str]
    """
    parsed = [entry.path for entry in parse_leirasok_list_html(html)]
    if parsed:
        return sorted(set(parsed))
    return sorted(set(re.findall(r'href="(/leirasok/\d+)"', html)))


def parse_leirasok_list_html(html: str) -> list[DescriptionEntry]:
    """Parse GET ``/filmek/<slug>/leirasok`` list items (``div.item.description``).

    Verified structure (live 2026-12): ``#description_<id>``, author
    ``a.user_selector``, ``time.date[datetime]``, body in ``div.atom``.
    No separate JSON list endpoint is mapped; pending vs approved is not a
    reliable list-item field for non-editor HTML (editor ``Jóváhagyás`` control
    is role UI, not status).

    :param str html: Description list HTML.
    :rtype: list[DescriptionEntry]
    """
    soup = BeautifulSoup(html, "html.parser")
    entries: list[DescriptionEntry] = []
    for item in soup.select("div.item.description"):
        item_id = item.get("id") or ""
        id_match = _DESCRIPTION_ID_RE.match(item_id)
        if not id_match:
            continue
        description_id = int(id_match.group(1))
        atom = item.select_one("div.atom")
        text = atom.get_text(" ", strip=True) if atom is not None else ""
        if not text:
            continue
        user = item.select_one("a.user_selector")
        time_el = item.select_one("time.date")
        created_at = time_el.get("datetime") if time_el is not None else None
        entries.append(
            DescriptionEntry(
                description_id=description_id,
                text=text,
                path=f"/leirasok/{description_id}",
                username=user.get_text(" ", strip=True) if user else None,
                created_at=created_at,
            )
        )
    return entries


def _parse_sheet_streaming(soup: BeautifulSoup) -> list[StreamingRef]:
    """Parse coverbox Streaming links ``/filmek/streaming?streaming=<id>``.

    :param BeautifulSoup soup: Parsed sheet.
    :rtype: list[StreamingRef]
    """
    results: list[StreamingRef] = []
    seen: set[tuple[str, int | None]] = set()
    for strong in soup.find_all("strong"):
        if strong.get_text(strip=True) != "Streaming":
            continue
        parent = strong.parent
        if parent is None:
            continue
        for anchor in parent.find_all("a", href=True):
            href = anchor["href"]
            match = _STREAMING_FILTER_RE.search(href)
            service_id = int(match.group(1)) if match else None
            name = anchor.get_text(" ", strip=True)
            if not name:
                continue
            key = (name, service_id)
            if key in seen:
                continue
            seen.add(key)
            results.append(StreamingRef(name=name, service_id=service_id, already_present=True, can_add=False))
    return results


def parse_linkek_list_html(html: str) -> list[LinkEntry]:
    """Parse GET ``/filmek/<slug>/linkek`` list items (``div.item.link``).

    :param str html: Link list HTML.
    :rtype: list[LinkEntry]
    """
    soup = BeautifulSoup(html, "html.parser")
    entries: list[LinkEntry] = []
    for item in soup.select("div.item.link"):
        item_id = item.get("id") or ""
        id_match = _LINK_ID_RE.match(item_id)
        if not id_match:
            continue
        external = item.select_one("a.external")
        if external is None or not external.get("href"):
            continue
        user = item.select_one("a.user_selector")
        entries.append(
            LinkEntry(
                link_id=int(id_match.group(1)),
                url=external["href"],
                title=external.get_text(" ", strip=True) or None,
                username=user.get_text(" ", strip=True) if user else None,
            )
        )
    return entries


def next_page_path(html: str) -> str | None:
    """Return the href of the ``Következő »`` pager link. Snitt lists show 10 items a page.

    :param str html: List page HTML.
    :rtype: str | None
    """
    anchor = BeautifulSoup(html, "html.parser").select_one("a.next_page[href]")
    return str(anchor["href"]) if anchor else None


def parse_posters_html(html: str, *, sheet_html: str = "") -> list[PosterEntry]:
    """Parse GET ``/filmek/<slug>/plakatok`` (``div.item.cover``).

    :param str html: Poster list HTML.
    :param str sheet_html: Sheet page HTML, used to mark the poster shown there.
    :rtype: list[PosterEntry]
    """
    shown = {
        match.group(1)
        for img in BeautifulSoup(sheet_html, "html.parser").select("div.coverbox img[src]")
        if (match := _COVER_IMAGE_ID_RE.search(img["src"]))
    }
    entries: list[PosterEntry] = []
    for item in BeautifulSoup(html, "html.parser").select("div.item.cover"):
        id_match = _COVER_ID_RE.match(item.get("id") or "")
        big = item.select_one(".atom a[href*='/system/covers/']")
        image = item.select_one(".atom img[src*='/system/covers/']")
        url = big["href"] if big else image["src"] if image else None
        if not id_match or not url:
            continue
        user = item.select_one("a.user_selector")
        time_tag = item.select_one("time.date")
        entries.append(
            PosterEntry(
                poster_id=int(id_match.group(1)),
                image_url=urljoin(BASE_URL, url),
                username=user.get_text(" ", strip=True) if user else None,
                created_at=time_tag.get("datetime") if time_tag else None,
                on_sheet=id_match.group(1) in shown,
            )
        )
    return entries


def parse_trailers_html(html: str) -> list[TrailerEntry] | None:
    """Parse GET ``/filmek/<slug>/trailerek`` (``div.item.trailer``).

    ``.trailerinfo`` shows the voice language after a microphone icon and the subtitle language after a file icon.

    :param str html: Trailer list HTML.
    :returns: Trailers, or None when this is not the trailer list.
    :rtype: list[TrailerEntry] | None
    """
    soup = BeautifulSoup(html, "html.parser")
    if not any(heading.get_text(" ", strip=True) == "Trailerek" for heading in soup.find_all("h1")):
        return None
    entries: list[TrailerEntry] = []
    for item in soup.select("div.item.trailer"):
        id_match = _TRAILER_ID_RE.match(item.get("id") or "")
        if not id_match:
            continue
        box = item.select_one("a[rel~=trailerbox]")
        embed = _TRAILER_EMBED_RE.search(str(box.get("data-id") or "")) if box else None
        user = item.select_one("a.user_selector")
        languages: dict[str, str] = {}
        for key, icon_class in (("voice", "fa-microphone"), ("subtitle", "fa-file-alt")):
            icon = item.select_one(f".trailerinfo i.{icon_class}")
            text = str(icon.next_sibling or "").strip() if icon else ""
            if text:
                languages[key] = text
        entries.append(
            TrailerEntry(
                trailer_id=int(id_match.group(1)),
                youtube_id=embed.group(1) if embed else None,
                username=user.get_text(" ", strip=True) if user else None,
                **languages,
            )
        )
    return entries


def parse_trailer_form_html(html: str) -> tuple[str, dict[str, str]] | None:
    """Parse the new-trailer form GET ``/filmek/<slug>/trailerek/uj``.

    :param str html: Popup HTML.
    :returns: Form action and its fields with their current values, or None when the form is missing.
    :rtype: tuple[str, dict[str, str]] | None
    """
    form = BeautifulSoup(html, "html.parser").select_one("form#new_trailer")
    if form is None:
        return None
    return form.get("action") or "", {tag["name"]: tag.get("value") or "" for tag in form.select("[name]")}


def trailer_delete_path(html: str) -> str | None:
    """Return the href of the Törlés button in GET ``/trailerek/<id>/szerkesztes``.

    Snitt shows the button only for the viewer's own trailer. Another user's trailer gives a popup with only the heading.

    :param str html: Popup HTML.
    :rtype: str | None
    """
    button = BeautifulSoup(html, "html.parser").select_one("a.delete_inplace[href]")
    return str(button["href"]) if button and button.get_text(strip=True) == "Törlés" else None


def youtube_video_id(url: str) -> str | None:
    """Return the video id of a YouTube watch, youtu.be, embed, shorts, or live URL.

    :param str url: Absolute YouTube URL.
    :rtype: str | None
    """
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.split("/") if part]
    candidate = ""
    if host in {"youtu.be", "www.youtu.be"} and len(parts) == 1:
        candidate = parts[0]
    elif host in _YOUTUBE_HOSTS and parts == ["watch"]:
        candidate = parse_qs(parsed.query).get("v", [""])[0]
    elif host in _YOUTUBE_HOSTS and len(parts) == 2 and parts[0] in {"embed", "shorts", "live"}:
        candidate = parts[1]
    return candidate if _YOUTUBE_ID_RE.match(candidate) else None


def default_link_title(url: str) -> str:
    """Return a short display title for known anime DB / streaming hosts.

    :param str url: Absolute link URL.
    :rtype: str
    """
    host = (urlparse(url).hostname or "").lower()
    if host in _LINK_TITLE_BY_HOST:
        return _LINK_TITLE_BY_HOST[host]
    return host or url


def parse_link_confirm_form(html: str) -> dict[str, str] | None:
    """Parse the Mentés confirm form returned by POST ``…/linkek/add``.

    Live Snitt flow (2026-11): ``linkek/add`` often responds with ``#new_link``
    posting to ``/filmek/<slug>/linkek`` and requiring ``link[title]``. The
    prefilled title may be scraped from the target page; callers must overwrite
    it with the user-preferred title before POST.

    :param str html: Response body from the first add POST.
    :rtype: dict[str, str] | None
    :returns: ``action``, ``link[link]``, ``link[title]`` when a confirm form is present.
    """
    soup = BeautifulSoup(html, "html.parser")
    form = (
        soup.select_one("form#new_link")
        or soup.select_one("form.new_link")
        or soup.select_one("form.add_link")
        or soup.select_one("form[action*='/linkek']")
    )
    if form is None:
        return None
    title_input = form.select_one("input#link_title, input[name='link[title]']")
    if title_input is None:
        return None
    action = (form.get("action") or "").strip()
    if not action:
        return None
    link_input = form.select_one("input#link_link, input[name='link[link]']")
    if link_input is None:
        return None
    link_value = (link_input.get("value") or "").strip()
    title_value = (title_input.get("value") or "").strip()
    if not link_value:
        return None
    if not title_value:
        title_value = default_link_title(link_value)
    return {
        "action": action,
        "link[link]": link_value,
        "link[title]": title_value,
        "commit": "Mentés",
        "utf8": "✓",
    }


def parse_link_edit_form(html: str) -> dict[str, str] | None:
    """Parse GET ``/linkek/<id>/szerkesztes`` edit form when the viewer may edit.

    Verified (2026-12, own link): ``form.edit_link#edit_link_<id>`` posts to
    ``/linkek/<id>`` with ``_method=patch``, ``link[link]``, ``link[title]``,
    ``commit=Mentés``. Other users' szerkesztes pages have no ``edit_link`` form.

    :param str html: Edit-page HTML.
    :rtype: dict[str, str] | None
    :returns: action/fields when editable; ``None`` when not allowed / missing.
    """
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one("form.edit_link") or soup.select_one("form[id^='edit_link_']")
    if form is None:
        return None
    action = (form.get("action") or "").strip()
    if not action:
        return None
    link_input = form.select_one("input#link_link, input[name='link[link]']")
    title_input = form.select_one("input#link_title, input[name='link[title]']")
    if link_input is None or title_input is None:
        return None
    link_value = (link_input.get("value") or "").strip()
    title_value = (title_input.get("value") or "").strip()
    if not link_value:
        return None
    method_input = form.select_one("input[name='_method']")
    method_value = (method_input.get("value") if method_input is not None else None) or "patch"
    return {
        "action": action,
        "link[link]": link_value,
        "link[title]": title_value,
        "_method": method_value,
        "commit": "Mentés",
        "utf8": "✓",
    }


def parse_streaming_edit_html(html: str) -> list[StreamingRef]:
    """Parse Streaming table on GET ``/filmek/<slug>/szerkesztes``.

    Rows with ``Hozzáadás`` → ``can_add=True`` and ``service_id`` from
    ``…/streaming?service=<id>``. Rows already assigned lack the add button
    (observed as ``div.streaming_*`` wrappers) → ``already_present=True``.

    :param str html: Szerkesztés page HTML.
    :rtype: list[StreamingRef]
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = None
    for tag in soup.find_all("h3"):
        if tag.get_text(" ", strip=True) == "Streaming":
            heading = tag
            break
    scope = heading.find_next("table") if heading is not None else None
    if scope is None:
        # fixture / partial HTML: fall back to any ?service= anchors' nearest table
        sample = soup.find("a", href=_STREAMING_SERVICE_RE)
        scope = sample.find_parent("table") if sample is not None else soup
    results: list[StreamingRef] = []
    seen_names: set[str] = set()
    # include streaming_* divs that may wrap present rows between table rows
    nodes = []
    if scope is not None and getattr(scope, "name", None) == "table":
        nodes.append(scope)
        sibling = scope.next_sibling
        # also scan immediate following streaming divs wrongly nested in table markup
        for child in list(scope.children) + list(scope.find_all("div", class_=re.compile(r"^streaming"))):
            nodes.append(child)
    else:
        nodes = [soup]
    rows: list = []
    for node in nodes:
        if hasattr(node, "find_all"):
            rows.extend(node.find_all("tr"))
    # de-dupe row objects while preserving order
    unique_rows = []
    seen_row_ids: set[int] = set()
    for row in rows:
        row_id = id(row)
        if row_id in seen_row_ids:
            continue
        seen_row_ids.add(row_id)
        unique_rows.append(row)
    for row in unique_rows:
        header = row.find("th")
        if header is None:
            continue
        name = header.get_text(" ", strip=True)
        if not name or name in seen_names:
            continue
        add = None
        for anchor in row.find_all("a", href=True):
            if _STREAMING_SERVICE_RE.search(anchor["href"]):
                add = anchor
                break
        if add is not None:
            match = _STREAMING_SERVICE_RE.search(add["href"])
            service_id = int(match.group(1)) if match else None
            seen_names.add(name)
            results.append(StreamingRef(name=name, service_id=service_id, already_present=False, can_add=True))
            continue
        # present-without-add only when inside Streaming table / streaming_* wrapper
        parent_classes = " ".join(row.parent.get("class") or []) if row.parent else ""
        in_streaming_div = bool(re.search(r"\bstreaming\b", parent_classes))
        in_scope_table = scope is not None and (row.find_parent("table") is scope or row.parent is scope)
        if not (in_streaming_div or in_scope_table):
            continue
        seen_names.add(name)
        results.append(StreamingRef(name=name, service_id=None, already_present=True, can_add=False))
    return results


_EPISODE_NUMBER_RE = re.compile(r"^(\d+)\.\s*rész")
_SEASON_HEADING_RE = re.compile(r"^(\d+)\.\s*évad")
_EAST_ASIAN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def parse_epizodok_list_html(html: str) -> list[EpisodeEntry]:
    """Parse GET ``/filmek/<slug>/epizodok`` episode table rows.

    Verified (Hyouken S1, 2026-12): ``N. rész``, first ``em`` = English title, second ``em`` = Eredeti, ``div.date`` = air date; gear →
    ``/epizodok/<id>/szerkesztes``. The plain text before the ``em`` titles is the sheet's own title, often the only one. A single ``em``
    in Japanese, Chinese, or Korean writing is the original title. Each season has its own ``N. évad`` heading and table, and the rows keep
    the page order (seen on 38 series, 2026-12-29). When the table header has ``Írta`` / ``Rendezte``, those cells fill ``written_by`` / ``directed_by``; an
    empty cell stays ``None``.

    :param str html: Epizódok list HTML.
    :rtype: list[EpisodeEntry]
    """
    soup = BeautifulSoup(html, "html.parser")
    results: list[EpisodeEntry] = []
    seen: set[int] = set()
    for anchor in soup.select('a[href*="/epizodok/"][href$="/szerkesztes"]'):
        href = (anchor.get("href") or "").strip()
        match = re.search(r"/epizodok/(\d+)/szerkesztes", href)
        if match is None:
            continue
        episode_id = int(match.group(1))
        if episode_id in seen:
            continue
        row = anchor.find_parent("tr")
        if row is None:
            continue
        seen.add(episode_id)
        number_cell = row.find("td")
        number_text = number_cell.get_text(" ", strip=True) if number_cell is not None else ""
        number_match = _EPISODE_NUMBER_RE.match(number_text)
        season_match = None
        table = row.find_parent("table")
        heading = table.find_previous(["h2", "h3"]) if table is not None else None
        if heading is not None:
            season_match = _SEASON_HEADING_RE.match(heading.get_text(" ", strip=True))
        episode_number = int(number_match.group(1)) if number_match else None
        wider = row.select_one("td.wider") or row
        ems = [em.get_text(" ", strip=True) for em in wider.find_all("em")]
        english = ems[0] if len(ems) >= 1 and ems[0] else None
        original = ems[1] if len(ems) >= 2 and ems[1] else None
        if len(ems) == 1 and english and _EAST_ASIAN_RE.search(english):
            english, original = None, english
        title_cell = row.select_one("td.wider")
        own_text = title_cell.find_all(string=True, recursive=False) if title_cell is not None else []
        title = " ".join(" ".join(own_text).split()) or None
        date_el = wider.select_one("div.date")
        date_text = date_el.get_text(" ", strip=True) if date_el is not None else None
        air = parse_snitt_air_date_text(date_text)
        written_by, directed_by = _episode_credit_cells(row)
        results.append(
            EpisodeEntry(
                episode_id=episode_id,
                episode_number=episode_number,
                english_title=english,
                original_title=original,
                original_air_date=air.isoformat() if air else None,
                edit_path=f"/epizodok/{episode_id}/szerkesztes",
                detail_path=f"/epizodok/{episode_id}",
                written_by=written_by,
                directed_by=directed_by,
                title=title,
                season_number=int(season_match.group(1)) if season_match else None,
                number_text=number_text or None,
            )
        )
    return results


def parse_episode_edit_form(html: str, *, episode_id: int | None = None) -> EpisodeFormSnapshot | None:
    """Parse GET ``/epizodok/<id>/szerkesztes`` modal HTML.

    Empty English/original/air-date episodes expose the full Mentés form
    (``english_title``, ``original_title``, multiparameter date). When those
    values are already set, the modal keeps only ``title`` / ``written_by`` /
    ``directed_by`` plus hibajavítás links for the locked fields.

    :param str html: Edit modal HTML (XHR fragment or full page).
    :param int | None episode_id: Optional id override when the form id is missing.
    :rtype: EpisodeFormSnapshot | None
    """
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one("form.edit_episode") or soup.select_one("form[id^='edit_episode_']")
    if form is None:
        return None
    action = (form.get("action") or "").strip()
    if not action:
        return None
    form_id = form.get("id") or ""
    resolved_id = episode_id
    id_match = re.search(r"edit_episode_(\d+)", form_id)
    if id_match:
        resolved_id = int(id_match.group(1))
    if resolved_id is None:
        action_match = re.search(r"/epizodok/(\d+)/", action)
        if action_match:
            resolved_id = int(action_match.group(1))
    if resolved_id is None:
        return None
    fields: dict[str, str] = {}
    editable: list[str] = []
    for el in form.find_all(["input", "select", "textarea"]):
        name = el.get("name")
        if not name or name == "authenticity_token":
            continue
        if el.name == "select":
            selected = None
            for opt in el.find_all("option"):
                if opt.has_attr("selected"):
                    selected = opt
                    break
            if selected is not None:
                fields[name] = selected.get("value") or ""
            else:
                # no explicit selected → blank option value when present
                blank = el.find("option", attrs={"value": ""})
                fields[name] = "" if blank is not None else ""
        elif el.name == "textarea":
            fields[name] = el.get_text() or ""
        else:
            fields[name] = el.get("value") or ""
        if name.startswith("episode["):
            editable.append(name)
    if "utf8" not in fields:
        fields["utf8"] = "✓"
    if "_method" not in fields:
        fields["_method"] = "patch"
    if "commit" not in fields:
        fields["commit"] = "Mentés"
    hibajavitas: list[str] = []
    for anchor in soup.select('a[href*="hibajavitasok"][href*="Episode"]'):
        href = anchor.get("href") or ""
        key_match = re.search(r"[?&]key=([a-z_]+)", href)
        if key_match:
            hibajavitas.append(key_match.group(1))
    return EpisodeFormSnapshot(
        episode_id=resolved_id,
        action=action,
        fields=fields,
        editable_keys=tuple(dict.fromkeys(editable)),
        hibajavitas_keys=tuple(dict.fromkeys(hibajavitas)),
    )


def parse_crew_html(html: str) -> list[CrewEntry]:
    """Parse coverbox crew credits from GET ``/filmek/<slug>``.

    Verified on ``nyarido-szamitas`` and ``az-otodik-elem-1997``: each crew role is a ``div.paragraph`` with a ``strong`` label, then one
    or more ``div.clearer.contribution_<id>`` artist links. ``#more_crew`` holds the hidden extra roles. ``Gyártó`` and ``Streaming`` are
    not crew.

    :param str html: Film sheet HTML.
    :rtype: list[CrewEntry]
    """
    soup = BeautifulSoup(html, "html.parser")
    cover = soup.select_one("div.coverbox")
    if cover is None:
        return []
    results: list[CrewEntry] = []
    seen: set[tuple[str, str, int | None]] = set()
    more = cover.select_one("#more_crew")
    for paragraph in cover.select("div.paragraph"):
        strong = paragraph.find("strong")
        if strong is None:
            continue
        role = strong.get_text(" ", strip=True)
        if not role or role in _SKIP_CREW_LABELS:
            continue
        in_more = bool(more is not None and paragraph.find_parent(id="more_crew") is not None)
        for block in paragraph.select("div.clearer"):
            anchor = block.select_one('a[href^="/muveszek/"]')
            if anchor is None:
                continue
            href = (anchor.get("href") or "").strip()
            if _MUVESZ_PATH_RE.match(href) is None:
                continue
            name = anchor.get_text(" ", strip=True)
            if not name:
                continue
            contribution_id = _contribution_id_from_classes(block.get("class") or [])
            key = (role, href, contribution_id)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                CrewEntry(
                    role=role, name=name, artist_path=href, contribution_id=contribution_id, in_more_crew=in_more,
                )
            )
    return results


def parse_cast_html(html: str) -> list[CastEntry]:
    """Parse Szereplők rows from GET ``/filmek/<slug>``.

    Verified: ``div.mainbox`` ``h2`` Szereplők, then ``div.small_contribution.contribution_<id>``. Actor link is ``.contribution_name a``,
    role link is ``.contribution_role a`` to ``/kozremukodesek/<id>``. Extra rows sit in ``#more_actors``. A Hungarian voice, when present,
    is ``i.fa-microphone`` with title ``Magyar hangja: <name>`` and parent ``/muveszek/`` href. A row whose role is not filled in has
    an empty ``.contribution_role`` with no link (seen 2026-12-28); it is returned with an empty ``role``.

    :param str html: Film sheet HTML.
    :rtype: list[CastEntry]
    """
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one("div.mainbox") or soup
    results: list[CastEntry] = []
    seen: set[int] = set()
    for block in main.select("div.small_contribution"):
        name_anchor = block.select_one(".contribution_name a[href]")
        role_anchor = block.select_one(".contribution_role a[href]")
        if name_anchor is None:
            continue
        actor_path = (name_anchor.get("href") or "").strip()
        role_href = (role_anchor.get("href") or "").strip() if role_anchor is not None else ""
        actor_name = name_anchor.get_text(" ", strip=True)
        role_cell = block.select_one(".contribution_role")
        role = role_cell.get_text(" ", strip=True) if role_cell is not None else ""
        if not actor_name or _MUVESZ_PATH_RE.match(actor_path) is None:
            continue
        contribution_id = _contribution_id_from_classes(block.get("class") or [])
        href_match = _KOZREMUKODES_PATH_RE.match(role_href)
        if contribution_id is None and href_match is not None:
            contribution_id = int(href_match.group(1))
        if contribution_id is not None:
            if contribution_id in seen:
                continue
            seen.add(contribution_id)
        voice_name, voice_path = _hungarian_voice_from_buttons(block)
        results.append(
            CastEntry(
                actor_name=actor_name,
                actor_path=actor_path,
                role=role,
                contribution_id=contribution_id,
                contribution_path=role_href if href_match is not None else None,
                hungarian_voice_name=voice_name,
                hungarian_voice_path=voice_path,
                in_more_actors=block.find_parent(id="more_actors") is not None,
            )
        )
    return results


def parse_contribution_html(html: str, contribution_id: int) -> ContributionSnapshot:
    """Parse GET ``/kozremukodesek/<id>``.

    Verified on ``/kozremukodesek/1063350``: the ``h1`` heading is the contribution role, ``div.item.author`` holds the artist link to
    ``/muveszek/``, and ``a.fn.book_selector`` or ``.book a[href^=/filmek/]`` is the film. Hungarian voice was not on this page.

    :param str html: Contribution page HTML.
    :param int contribution_id: Id from the requested path.
    :rtype: ContributionSnapshot
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    role = heading.get_text(" ", strip=True) if heading is not None else ""
    artist_block = soup.select_one("div.item.author") or soup.select_one("div.author")
    artist_anchor = None
    artist_id = None
    if artist_block is not None:
        artist_anchor = artist_block.select_one('a[href^="/muveszek/"]')
        artist_id = _author_id_from_classes(artist_block.get("class") or [])
        block_id = artist_block.get("id") or ""
        id_match = _AUTHOR_CLASS_RE.match(block_id)
        if artist_id is None and id_match is not None:
            artist_id = int(id_match.group(1))
    film_anchor = soup.select_one("a.fn.book_selector[href^='/filmek/']") or soup.select_one(
        "div.book a[href^='/filmek/']"
    )
    film_path = (film_anchor.get("href") or "").strip() if film_anchor is not None else None
    film_match = _FILM_PATH_RE.match(film_path or "")
    return ContributionSnapshot(
        contribution_id=contribution_id,
        role=role,
        artist_name=artist_anchor.get_text(" ", strip=True) if artist_anchor is not None else None,
        artist_path=(artist_anchor.get("href") or "").strip() if artist_anchor is not None else None,
        artist_id=artist_id,
        film_slug=film_match.group(1) if film_match is not None else None,
        film_title=film_anchor.get_text(" ", strip=True) if film_anchor is not None else None,
        film_path=film_path if film_match is not None else None,
    )


def parse_artist_html(html: str, slug: str) -> ArtistSnapshot:
    """Parse GET ``/muveszek/<slug>``.

    Verified on ``/muveszek/hanae-natsuki``: ``h1`` holds the display name and optional ``a.label`` nationality; ``table.author_data`` rows
    are ``th``/``td`` pairs; ``h2`` may start with ``Szerepei``.

    :param str html: Artist page HTML.
    :param str slug: Artist slug from the requested path.
    :rtype: ArtistSnapshot
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    nationality = None
    name = ""
    if heading is not None:
        label = heading.select_one("a.label")
        if label is not None:
            nationality = label.get_text(" ", strip=True) or None
            label.extract()
        name = heading.get_text(" ", strip=True)
    rows: list[ArtistDataRow] = []
    table = soup.select_one("table.author_data")
    if table is not None:
        for row in table.find_all("tr"):
            header = row.find("th")
            cell = row.find("td")
            if header is None or cell is None:
                continue
            label_text = header.get_text(" ", strip=True)
            value = cell.get_text(" ", strip=True)
            if not label_text:
                continue
            link = cell.find("a", href=True)
            href = (link.get("href") or "").strip() if link is not None else None
            rows.append(ArtistDataRow(label=label_text, value=value, href=href or None))
    roles_heading = None
    for heading_el in soup.find_all("h2"):
        text = heading_el.get_text(" ", strip=True)
        if text.startswith("Szerepei"):
            roles_heading = text
            break
    return ArtistSnapshot(
        slug=slug, name=name, nationality=nationality, data_rows=tuple(rows), roles_heading=roles_heading,
    )


def parse_kereses_artists_html(html: str) -> list[ArtistSearchHit]:
    """Parse artist hits from GET ``/kereses?q=``.

    Verified: results table has an ``h3`` starting with ``Művészek``; hits are ``p a[href^=/muveszek/<slug>]``.

    :param str html: Search results HTML.
    :rtype: list[ArtistSearchHit]
    """
    soup = BeautifulSoup(html, "html.parser")
    results: list[ArtistSearchHit] = []
    seen: set[str] = set()
    for heading in soup.find_all("h3"):
        heading_text = heading.get_text(" ", strip=True)
        if not heading_text.startswith("Művészek"):
            continue
        cell = heading.find_parent("td") or heading.parent
        if cell is None:
            continue
        for anchor in cell.select('a[href^="/muveszek/"]'):
            href = (anchor.get("href") or "").strip()
            match = _MUVESZ_PATH_RE.match(href)
            if match is None:
                continue
            slug = match.group(1)
            if slug in seen:
                continue
            seen.add(slug)
            name = anchor.get_text(" ", strip=True)
            if not name:
                continue
            results.append(ArtistSearchHit(name=name, slug=slug, href=href, source="kereses"))
    return results


def parse_authors_api_payload(payload: object) -> list[ArtistSearchHit]:
    """Parse GET ``/api/authors_with_names_and_birthdays_deathdays.json?q=``.

    Verified payload: a JSON list of ``{id, name}``. Empty ``q`` returns 403.

    :param object payload: Decoded JSON body.
    :rtype: list[ArtistSearchHit]
    """
    if not isinstance(payload, list):
        return []
    results: list[ArtistSearchHit] = []
    for item in payload:
        if not isinstance(item, dict) or "id" not in item or "name" not in item:
            continue
        results.append(
            ArtistSearchHit(name=str(item["name"]), artist_id=int(item["id"]), source="authors_api")
        )
    return results


def _episode_credit_cells(row) -> tuple[str | None, str | None]:
    """Return Írta / Rendezte cell text for one episode table row when those headers exist.

    :param row: Episode ``tr`` element.
    :rtype: tuple[str | None, str | None]
    """
    table = row.find_parent("table")
    if table is None:
        return None, None
    header_row = table.find("tr")
    if header_row is None:
        return None, None
    headers = [cell.get_text(" ", strip=True) for cell in header_row.find_all(["th", "td"])]
    cells = row.find_all("td")
    written_by = _cell_text_for_header(headers, cells, "Írta")
    directed_by = _cell_text_for_header(headers, cells, "Rendezte")
    return written_by, directed_by


def _cell_text_for_header(headers: list[str], cells: list, header: str) -> str | None:
    """Return stripped cell text for ``header``, or None when the column or text is missing.

    :param list[str] headers: Header labels from the first table row.
    :param list cells: ``td`` cells of the data row.
    :param str header: Exact header label.
    :rtype: str | None
    """
    if header not in headers:
        return None
    index = headers.index(header)
    if index >= len(cells):
        return None
    text = cells[index].get_text(" ", strip=True)
    return text or None


def _contribution_id_from_classes(classes: list[str]) -> int | None:
    """Return the numeric id from a ``contribution_<id>`` class list.

    :param list[str] classes: Element class names.
    :rtype: int | None
    """
    for class_name in classes:
        match = _CONTRIBUTION_CLASS_RE.match(class_name)
        if match is not None:
            return int(match.group(1))
    return None


def _author_id_from_classes(classes: list[str]) -> int | None:
    """Return the numeric id from an ``author_<id>`` class list.

    :param list[str] classes: Element class names.
    :rtype: int | None
    """
    for class_name in classes:
        match = _AUTHOR_CLASS_RE.match(class_name)
        if match is not None:
            return int(match.group(1))
    return None


def _hungarian_voice_from_buttons(block) -> tuple[str | None, str | None]:
    """Return Hungarian voice name and artist path from a cast row microphone, when present.

    :param block: ``div.small_contribution`` element.
    :rtype: tuple[str | None, str | None]
    """
    icon = block.select_one(".contribution_buttons i.fa-microphone")
    if icon is None:
        return None, None
    title = (icon.get("title") or "").strip()
    name = title[len(_VOICE_TITLE_PREFIX):].strip() if title.startswith(_VOICE_TITLE_PREFIX) else (title or None)
    anchor = icon.find_parent("a", href=True)
    href = (anchor.get("href") or "").strip() if anchor is not None else None
    if href and _MUVESZ_PATH_RE.match(href) is None:
        href = None
    return name or None, href


def parse_contribution_form_html(html: str, *, slug: str, crew: bool) -> CastCrewWritePlan:
    """Parse GET ``/filmek/<slug>/kozremukodesek/uj`` for crew or the single cast form.

    Verified: form ``#new_contribution`` posts to ``/filmek/<slug>/kozremukodesek`` with ``contribution[is_crew]``, ``contribution[name]``,
    and either ``contribution[job]`` (crew select) or ``contribution[role]`` (cast), plus ``commit=Hozzáadás``. Crew jobs are the non-empty
    ``contribution[job]`` option values.

    :param str html: New-contribution form HTML.
    :param str slug: Film slug.
    :param bool crew: True for the crew form (``contribution[is_crew]=1``).
    :rtype: CastCrewWritePlan
    """
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one("form#new_contribution") or soup.select_one("form.new_contribution")
    if form is None:
        raise ValueError("No new_contribution form in kozremukodesek/uj HTML.")
    action = (form.get("action") or "").strip() or f"/filmek/{slug}/kozremukodesek"
    fields = _form_field_defaults(form)
    expected_crew = "1" if crew else "0"
    if fields.get("contribution[is_crew]") != expected_crew:
        raise ValueError(f"contribution[is_crew] is {fields.get('contribution[is_crew]')!r}, expected {expected_crew!r}.")
    job_choices: tuple[str, ...] = ()
    if crew:
        select = form.select_one('select[name="contribution[job]"]')
        if select is None:
            raise ValueError("Crew form has no contribution[job] select.")
        job_choices = tuple(
            (option.get("value") or "").strip() for option in select.find_all("option") if (option.get("value") or "").strip()
        )
    get_path = (
        f"/filmek/{slug}/kozremukodesek/uj?contribution[is_crew]=true" if crew else f"/filmek/{slug}/kozremukodesek/uj"
    )
    return CastCrewWritePlan(
        kind="add_crew" if crew else "add_cast",
        method="post",
        path=action,
        fields=fields,
        form_get_path=get_path,
        slug=slug,
        job_choices=job_choices,
        notes=(
            (
                "Dry-run only. Apply POSTs the sampled crew Hozzáadás fields only when allow_save is true."
                if crew
                else "Dry-run only. Apply POSTs the sampled cast Hozzáadás fields only when allow_save is true."
            ),
        ),
    )


def parse_cast_gear_href(html: str, contribution_id: int) -> str | None:
    """Return the cast-row Menü gear href from GET ``/filmek/<slug>``.

    Verified on the Joshikou sample row: ``div.small_contribution.contribution_<id>`` ``.contribution_buttons`` contains ``a[title=Menü]``.
    The href is whatever that gear shows. A row without that gear returns None.

    :param str html: Film sheet HTML.
    :param int contribution_id: Cast contribution id.
    :rtype: str | None
    """
    soup = BeautifulSoup(html, "html.parser")
    block = soup.select_one(f"div.small_contribution.contribution_{contribution_id}")
    if block is None:
        return None
    gear = block.select_one('.contribution_buttons a[title="Menü"][href]')
    if gear is None:
        return None
    href = (gear.get("href") or "").strip()
    return href or None


def parse_cast_edit_form_fields(html: str, *, contribution_id: int) -> dict[str, str]:
    """Return the Mentés fields a browser posts from GET ``/kozremukodesek/<id>/szerkesztes``.

    Verified sample: form ``#edit_contribution_<id>`` posts ``utf8``, ``_method=patch``, ``contribution[author_id]``, and the live
    current ``contribution[role]``, ``contribution[voice_author_tokens]``, ``contribution[is_main]``, ``contribution[note]``, and the
    ``contribution[episodes_pattern]`` field, plus ``commit=Mentés``. An unchecked Főbb szerep checkbox is omitted, so only hidden
    ``0`` is posted. Token-input helper inputs with no name are omitted. A textarea whose HTML is only a newline posts an empty value.

    :param str html: Gear edit modal HTML.
    :param int contribution_id: Cast contribution id.
    :rtype: dict[str, str]
    """
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one(f"form#edit_contribution_{contribution_id}")
    expected_action = f"/kozremukodesek/{contribution_id}"
    if form is None or (form.get("action") or "") != expected_action or (form.get("method") or "").lower() != "post":
        raise ValueError(f"Cast edit form #{contribution_id} was not the sampled Mentés form.")
    fields: dict[str, str] = {}
    for element in form.select("input, textarea, select"):
        name = element.get("name")
        if not name:
            continue
        if element.name == "textarea":
            value = element.get_text()
            fields[name] = "" if value == "\n" else value
            continue
        input_type = (element.get("type") or "text").lower()
        if input_type == "checkbox" and not element.has_attr("checked"):
            continue
        if input_type == "submit" and name != "commit":
            continue
        fields[name] = element.get("value") or ""
    submit = form.find("input", attrs={"name": "commit", "type": "submit"})
    if submit is not None:
        fields["commit"] = (submit.get("value") or "").strip()
    return fields


def parse_missing_role_form_fields(html: str, *, contribution_id: int) -> dict[str, str]:
    """Return the Mentés fields of GET ``/kozremukodesek/<id>/edit_voices`` when it offers the empty Szerep field.

    Seen 2026-12-28 on another user's cast rows: the popup has ``contribution[role]`` only while the row has no role. It also has the
    Hungarian voice token field, so a row with a stored voice is refused; posting the empty token field could clear that voice.

    :param str html: Edit-voices popup HTML.
    :param int contribution_id: Cast contribution id.
    :rtype: dict[str, str]
    """
    form = BeautifulSoup(html, "html.parser").select_one(f"form#edit_contribution_{contribution_id}")
    if form is None or form.get("action") != f"/kozremukodesek/{contribution_id}/update_voices":
        raise ValueError(f"No Szerep form for contribution {contribution_id}.")
    fields = {tag["name"]: tag.get("value") or "" for tag in form.select("[name]")}
    if fields.get("contribution[role]") != "":
        raise ValueError(f"The popup of contribution {contribution_id} has no empty Szerep field.")
    if fields.get("contribution[voice_author_tokens]") or re.search(r"prePopulate:\s*\[\s*\]", html) is None:
        raise ValueError(f"Contribution {contribution_id} may already have a Hungarian voice; saving the popup could clear it.")
    return fields


def parse_edit_voices_form_html(html: str, *, contribution_id: int) -> CastCrewWritePlan:
    """Parse GET ``/kozremukodesek/<id>/edit_voices``.

    Verified: form posts to ``/kozremukodesek/<id>/update_voices`` with ``_method=patch``, ``contribution[voice_author_tokens]``, and
    ``commit=Mentés``. The token POST encoding is unknown without a Mentés sample, so the plan leaves that field empty.

    :param str html: Edit-voices form HTML.
    :param int contribution_id: Contribution id.
    :rtype: CastCrewWritePlan
    """
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one(f"form#edit_contribution_{contribution_id}") or soup.select_one("form.edit_contribution")
    if form is None:
        raise ValueError(f"No edit_contribution form for contribution_id={contribution_id}.")
    action = (form.get("action") or "").strip() or f"/kozremukodesek/{contribution_id}/update_voices"
    fields = _form_field_defaults(form)
    if "contribution[voice_author_tokens]" not in fields:
        raise ValueError("Voices form has no contribution[voice_author_tokens] field.")
    fields["contribution[voice_author_tokens]"] = ""
    return CastCrewWritePlan(
        kind="set_cast_voices",
        method="patch",
        path=action,
        fields=fields,
        form_get_path=f"/kozremukodesek/{contribution_id}/edit_voices",
        contribution_id=contribution_id,
        notes=(
            "Dry-run only. contribution[voice_author_tokens] POST encoding is unknown without a Mentés sample.",
            "Apply refuses until a sanitized Mentés sample exists.",
        ),
    )


def parse_edit_episodes_form_html(html: str, *, contribution_id: int) -> CastCrewWritePlan:
    """Parse GET ``/kozremukodesek/<id>/edit_episodes``.

    Verified: form posts to ``/kozremukodesek/<id>/update_episodes`` with ``_method=patch``, ``contribution[episodes_pattern]``, and
    ``commit=Mentés``. Help text on the form lists ``s01``, ``s02e02``, ``s03e01-e12``, and ``-s01e04``.

    :param str html: Edit-episodes form HTML.
    :param int contribution_id: Contribution id.
    :rtype: CastCrewWritePlan
    """
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one(f"form#edit_contribution_{contribution_id}") or soup.select_one("form.edit_contribution")
    if form is None:
        raise ValueError(f"No edit_contribution form for contribution_id={contribution_id}.")
    action = (form.get("action") or "").strip() or f"/kozremukodesek/{contribution_id}/update_episodes"
    fields = _form_field_defaults(form)
    if "contribution[episodes_pattern]" not in fields:
        raise ValueError("Episodes form has no contribution[episodes_pattern] field.")
    return CastCrewWritePlan(
        kind="set_cast_episodes",
        method="patch",
        path=action,
        fields=fields,
        form_get_path=f"/kozremukodesek/{contribution_id}/edit_episodes",
        contribution_id=contribution_id,
        notes=("Dry-run only. Apply refuses until a sanitized Mentés sample exists.",),
    )


def parse_main_cast_form_html(html: str, *, slug: str) -> list[dict[str, str | int]]:
    """Parse GET ``/filmek/<slug>/fobb-szereplok-megadasa`` star links.

    Verified on the main-cast page: each row is ``div.contribution.contribution_<id>`` with ``a.set_main`` ``data-method=patch`` and
    ``href=/kozremukodesek/<id>/set_main``. There is no Mentés form on that page.

    :param str html: Main-cast page HTML.
    :param str slug: Film slug (unused except for caller context).
    :rtype: list[dict[str, str | int]]
    """
    soup = BeautifulSoup(html, "html.parser")
    rows: list[dict[str, str | int]] = []
    seen: set[int] = set()
    for anchor in soup.select("a.set_main[href]"):
        href = (anchor.get("href") or "").strip()
        match = re.match(r"^/kozremukodesek/(\d+)/set_main$", href)
        if match is None:
            continue
        contribution_id = int(match.group(1))
        if contribution_id in seen:
            continue
        seen.add(contribution_id)
        block = anchor.find_parent(class_="contribution") or anchor.parent
        text = block.get_text(" ", strip=True) if block is not None else ""
        rows.append({
            "contribution_id": contribution_id,
            "path": href,
            "method": (anchor.get("data-method") or "patch").lower(),
            "text": text,
            "slug": slug,
        })
    return rows


def mass_actors_field_names(html: str) -> tuple[str, ...]:
    """Return input names inside ``#fields`` on GET ``/filmek/<slug>/mass_actors_form``.

    Verified empty on the nyáridő sample: ``#fields`` has no inputs until the page ``+`` script runs. An empty tuple means the mass POST
    row field names are unknown.

    :param str html: Mass actors form HTML.
    :rtype: tuple[str, ...]
    """
    soup = BeautifulSoup(html, "html.parser")
    fields = soup.select_one("#fields")
    if fields is None:
        return ()
    names = []
    for element in fields.find_all(["input", "select", "textarea"]):
        name = (element.get("name") or "").strip()
        if name:
            names.append(name)
    return tuple(names)


def _form_field_defaults(form) -> dict[str, str]:
    """Return named form controls and their current values, skipping the submit button name only when unnamed.

    :param form: BeautifulSoup form element.
    :rtype: dict[str, str]
    """
    fields: dict[str, str] = {}
    for element in form.find_all(["input", "select", "textarea"]):
        name = (element.get("name") or "").strip()
        if not name or element.get("type") == "submit":
            if name == "commit" and element.get("type") == "submit":
                fields[name] = (element.get("value") or "").strip()
            continue
        if element.name == "textarea":
            fields[name] = element.get_text()
            continue
        if element.name == "select":
            selected = element.find("option", selected=True)
            fields[name] = (selected.get("value") if selected is not None else "") or ""
            continue
        fields[name] = element.get("value") or ""
    submit = form.find("input", attrs={"name": "commit", "type": "submit"})
    if submit is not None:
        fields["commit"] = (submit.get("value") or "").strip()
    return fields
