"""Parse verified Snitt film-sheet HTML into SheetSnapshot."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from snitt_client.episode_titles import parse_snitt_air_date_text
from snitt_client.models import (
    DescriptionEntry,
    EpisodeEntry,
    EpisodeFormSnapshot,
    EpisodeOption,
    LinkEntry,
    SheetSnapshot,
    StreamingRef,
    TagRef,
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
_DESCRIPTION_ID_RE = re.compile(r"^description_(\d+)$")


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
    )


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


_EPISODE_NUMBER_RE = re.compile(r"(\d+)\.\s*rész")


def parse_epizodok_list_html(html: str) -> list[EpisodeEntry]:
    """Parse GET ``/filmek/<slug>/epizodok`` episode table rows.

    Verified (Hyouken S1, 2026-12): ``N. rész``, first ``em`` = English title,
    second ``em`` = Eredeti, ``div.date`` = air date; gear → ``/epizodok/<id>/szerkesztes``.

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
        number_match = _EPISODE_NUMBER_RE.search(number_text)
        episode_number = int(number_match.group(1)) if number_match else None
        wider = row.select_one("td.wider") or row
        ems = [em.get_text(" ", strip=True) for em in wider.find_all("em")]
        english = ems[0] if len(ems) >= 1 and ems[0] else None
        original = ems[1] if len(ems) >= 2 and ems[1] else None
        date_el = wider.select_one("div.date")
        date_text = date_el.get_text(" ", strip=True) if date_el is not None else None
        air = parse_snitt_air_date_text(date_text)
        results.append(
            EpisodeEntry(
                episode_id=episode_id,
                episode_number=episode_number,
                english_title=english,
                original_title=original,
                original_air_date=air.isoformat() if air else None,
                edit_path=f"/epizodok/{episode_id}/szerkesztes",
                detail_path=f"/epizodok/{episode_id}",
            )
        )
    results.sort(key=lambda item: (item.episode_number is None, item.episode_number or 0, item.episode_id))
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
