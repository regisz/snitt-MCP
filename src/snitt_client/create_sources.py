"""Public MAL / MyDramaList / IMDb readers for new-sheet create plans.

MAL and MyDramaList selectors come from pages fetched on 2026-12-22. IMDb Company Credits uses the title page URL and the path called
companycredits/?ref_=tt_dt_cmpy. A challenge or unreadable GET opens the same URL in a background browser. A challenge or captcha in
that browser stops the read. The challenge is not solved, and no other IMDb endpoint is used.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

MAL_ANIME_URL = "https://myanimelist.net/anime/{mal_id}"
MDL_TITLE_URL = "https://mydramalist.com/{mdl_id}"
IMDB_COMPANYCREDITS_URL = "https://www.imdb.com/title/{imdb_id}/companycredits/?ref_=tt_dt_cmpy"
SOURCE_USER_AGENT = "snitt-client/0.1"
IMDB_BROWSER_BINARIES = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
IMDB_BROWSER_TIMEOUT_SECONDS = 60
_IMDB_ID_RE = re.compile(r"^(?:https?://(?:www\.)?imdb\.com/title/)?(tt\d+)/?", re.IGNORECASE)
_MDL_ID_RE = re.compile(r"^(?:https?://(?:www\.)?mydramalist\.com/)?(\d+(?:-[^/?#]+)?)/?$", re.IGNORECASE)
_MAL_DATE_RE = re.compile(
    r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2}),\s+(\d{4})\b"
)
_MDL_DURATION_RE = re.compile(
    r"(?:(\d+)\s*hr\.)?\s*(?:(\d+)\s*min\.)?",
    re.IGNORECASE,
)
_MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}


class SourceReadError(RuntimeError):
    """Raised when a named public source page cannot be read."""


@dataclass(frozen=True)
class MalAnimeRecord:
    """Fields parsed from a verified MAL anime HTML page."""

    mal_id: int
    url: str
    main_title: str
    english_title: str | None
    japanese_title: str | None
    media_type: str | None
    aired_text: str | None
    duration_text: str | None
    studios: tuple[str, ...]
    imdb_url: str | None
    image_url: str | None = None
    episodes_text: str | None = None
    canonical_url: str | None = None
    status_text: str | None = None
    synonyms_text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "mal_id": self.mal_id,
            "url": self.url,
            "main_title": self.main_title,
            "english_title": self.english_title,
            "japanese_title": self.japanese_title,
            "media_type": self.media_type,
            "aired_text": self.aired_text,
            "duration_text": self.duration_text,
            "studios": list(self.studios),
            "imdb_url": self.imdb_url,
            "image_url": self.image_url,
            "episodes_text": self.episodes_text,
            "canonical_url": self.canonical_url,
            "status_text": self.status_text,
        }


@dataclass(frozen=True)
class MdlTitleRecord:
    """Fields parsed from a verified MyDramaList title HTML page."""

    mdl_id: str
    url: str
    display_title: str
    details_title: str | None
    native_title: str | None
    also_known_as: tuple[str, ...]
    country: str | None
    media_type: str | None
    release_date_text: str | None
    release_date_iso: str | None
    duration_text: str | None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "mdl_id": self.mdl_id,
            "url": self.url,
            "display_title": self.display_title,
            "details_title": self.details_title,
            "native_title": self.native_title,
            "also_known_as": list(self.also_known_as),
            "country": self.country,
            "media_type": self.media_type,
            "release_date_text": self.release_date_text,
            "release_date_iso": self.release_date_iso,
            "duration_text": self.duration_text,
        }


@dataclass(frozen=True)
class ImdbCompanyCreditsResult:
    """Outcome of a GET of the IMDb Company Credits page."""

    imdb_id: str
    url: str
    readable: bool
    production_companies: tuple[str, ...]
    reason: str | None
    status_code: int | None = None
    browser_read: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "imdb_id": self.imdb_id,
            "url": self.url,
            "readable": self.readable,
            "production_companies": list(self.production_companies),
            "reason": self.reason,
            "status_code": self.status_code,
            "browser_read": self.browser_read,
        }


def normalize_imdb_id(value: str) -> str:
    """Return a ``tt`` IMDb id from a raw id or title URL.

    :param str value: IMDb id or title URL.
    :rtype: str
    """
    match = _IMDB_ID_RE.match(value.strip())
    if not match:
        raise SourceReadError(f"Not an IMDb title id or URL: {value!r}")
    return match.group(1).lower()


def normalize_mdl_id(value: str) -> str:
    """Return a MyDramaList path id such as ``713669-the-goblin``.

    Numeric-only ids returned HTTP 500 on 2026-12-22, so a slug suffix is required.

    :param str value: MDL id or title URL.
    :rtype: str
    """
    match = _MDL_ID_RE.match(value.strip())
    if not match:
        raise SourceReadError(f"Not a MyDramaList title id or URL: {value!r}")
    mdl_id = match.group(1)
    if "-" not in mdl_id:
        raise SourceReadError(
            "MyDramaList numeric id without slug returned HTTP 500; pass id-slug, e.g. 713669-the-goblin"
        )
    return mdl_id


def parse_mal_aired_start(aired_text: str | None) -> tuple[int, int, int] | None:
    """Parse a MAL Aired start date ``Mon D, YYYY`` when the day is present.

    :param str | None aired_text: Raw MAL Aired text.
    :rtype: tuple[int, int, int] | None
    """
    if not aired_text:
        return None
    start = aired_text.split(" to ", 1)[0].strip()
    match = _MAL_DATE_RE.match(start)
    if not match:
        return None
    month = _MONTHS[match.group(1)]
    day = int(match.group(2))
    year = int(match.group(3))
    try:
        datetime(year, month, day)
    except ValueError:
        return None
    return year, month, day


def parse_mal_aired_end_year(aired_text: str | None) -> int | None:
    """Return the MAL Aired end year when the text has a `` to `` end date.

    :param str | None aired_text: Raw MAL Aired text.
    :rtype: int | None
    """
    if not aired_text or " to " not in aired_text:
        return None
    end = aired_text.split(" to ", 1)[1].strip()
    match = _MAL_DATE_RE.match(end)
    if not match:
        return None
    return int(match.group(3))


def mal_status_is_finished(status_text: str | None) -> bool:
    """Return whether MAL Status is the verified finished value ``Finished Airing``.

    :param str | None status_text: Raw MAL Status text.
    :rtype: bool
    """
    return (status_text or "").strip().casefold() == "finished airing"


def parse_mdl_release_date(
    release_date_text: str | None, release_date_iso: str | None
) -> tuple[int, int, int] | None:
    """Parse a MyDramaList release date from ISO content or ``Mon D, YYYY`` text.

    :param str | None release_date_text: Visible release date.
    :param str | None release_date_iso: Optional ``content`` / ISO date.
    :rtype: tuple[int, int, int] | None
    """
    if release_date_iso:
        try:
            parsed = datetime.strptime(release_date_iso[:10], "%Y-%m-%d")
            return parsed.year, parsed.month, parsed.day
        except ValueError:
            pass
    return parse_mal_aired_start(release_date_text)


def parse_mdl_movie_duration_minutes(duration_text: str | None, media_type: str | None) -> int | None:
    """Return movie minutes from MyDramaList ``N hr. M min.`` text.

    Series duration is left unused: Snitt has no episode-length field, so a series Hossz stays empty.

    :param str | None duration_text: Raw MDL Duration text.
    :param str | None media_type: MDL Type text.
    :rtype: int | None
    """
    if not duration_text or (media_type or "").strip().lower() != "movie":
        return None
    match = _MDL_DURATION_RE.search(duration_text)
    if not match or (match.group(1) is None and match.group(2) is None):
        return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    total = hours * 60 + minutes
    return total or None


def join_producers(names: Iterable[str]) -> str:
    r"""Return the ``Gyártó`` value for the form. Snitt splits it at commas; a comma inside a name is written ``\,``.

    :param Iterable[str] names: Producer names.
    :rtype: str
    """
    return ", ".join(name.strip().replace(",", r"\,") for name in names if name and name.strip())


def split_producers(value: str) -> list[str]:
    """Return the producer names of a ``Gyártó`` form value.

    :param str value: Value from ``join_producers``.
    :rtype: list[str]
    """
    return [name for part in re.split(r"(?<!\\),", value) if (name := part.replace(r"\,", ",").strip())]


def parse_mal_anime_html(html: str, *, mal_id: int, url: str) -> MalAnimeRecord:
    """Parse verified MAL anime HTML fields.

    :param str html: Anime page HTML.
    :param int mal_id: MAL anime id.
    :param str url: Fetched URL.
    :rtype: MalAnimeRecord
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("h1.title-name")
    main_title = heading.get_text(" ", strip=True) if heading else ""
    if not main_title:
        raise SourceReadError("MAL page has no h1.title-name")
    studios = tuple(_mal_studios(soup))
    pads = _mal_pads(soup)
    imdb_url = None
    for anchor in soup.select("a[href*='imdb.com/title/']"):
        href = anchor.get("href") or ""
        if "imdb.com/title/" in href:
            imdb_url = href
            break
    return MalAnimeRecord(
        mal_id=mal_id,
        url=url,
        main_title=main_title,
        english_title=_none_if_blank(pads.get("English:")),
        japanese_title=_none_if_blank(pads.get("Japanese:")),
        media_type=_none_if_blank(pads.get("Type:")),
        aired_text=_none_if_blank(pads.get("Aired:")),
        duration_text=_none_if_blank(pads.get("Duration:")),
        studios=studios,
        imdb_url=imdb_url,
        image_url=_mal_image_url(soup),
        episodes_text=_none_if_blank(pads.get("Episodes:")),
        canonical_url=_mal_canonical_url(soup),
        status_text=_none_if_blank(pads.get("Status:")),
        synonyms_text=_none_if_blank(pads.get("Synonyms:")),
    )


def _mal_image_url(soup: BeautifulSoup) -> str | None:
    """Return the MAL anime cover URL from verified page markup.

    Live GET of /anime/55651 on 2026-12-22 used ``img[itemprop=image]`` with ``data-src``, matching ``meta[property=og:image]``. This
    URL is a candidate file only; it is not a verified official Snitt poster.

    :param BeautifulSoup soup: Parsed MAL anime HTML.
    :rtype: str | None
    """
    image = soup.select_one("img[itemprop=image]")
    if image is not None:
        for attr in ("data-src", "src"):
            value = (image.get(attr) or "").strip()
            if value and "spacer.gif" not in value:
                return value
    og_image = soup.select_one('meta[property="og:image"]')
    if og_image is not None:
        value = (og_image.get("content") or "").strip()
        if value:
            return value
    return None


def _mal_canonical_url(soup: BeautifulSoup) -> str | None:
    """Return the MAL canonical anime URL when the page names one.

    Live GET of /anime/55651 on 2026-12-22 used ``link[rel=canonical]`` and the same value on ``meta[property=og:url]``.

    :param BeautifulSoup soup: Parsed MAL anime HTML.
    :rtype: str | None
    """
    canonical = soup.select_one("link[rel=canonical]")
    if canonical is not None:
        value = (canonical.get("href") or "").strip()
        if value:
            return value
    og_url = soup.select_one('meta[property="og:url"]')
    if og_url is not None:
        value = (og_url.get("content") or "").strip()
        if value:
            return value
    return None


def parse_mdl_title_html(html: str, *, mdl_id: str, url: str) -> MdlTitleRecord:
    """Parse verified MyDramaList title HTML fields.

    :param str html: Title page HTML.
    :param str mdl_id: MDL id-slug.
    :param str url: Fetched URL.
    :rtype: MdlTitleRecord
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("h1.film-title") or soup.find("h1")
    display_title = heading.get_text(" ", strip=True) if heading else ""
    if not display_title:
        raise SourceReadError("MyDramaList page has no h1 title")
    release_iso = None
    for li in soup.select("li.list-item"):
        label = li.find("b", class_="inline")
        if label and label.get_text(" ", strip=True).startswith("Release Date") and li.get("content"):
            release_iso = li.get("content")
            break
    items = _mdl_items(soup)
    aka_raw = items.get("Also Known As:", "")
    aka = tuple(part.strip() for part in aka_raw.split(",") if part.strip())
    details_title = items.get("Title:")
    if not details_title:
        name = soup.select_one("span[itemprop=name]")
        details_title = name.get_text(" ", strip=True) if name else None
    return MdlTitleRecord(
        mdl_id=mdl_id,
        url=url,
        display_title=display_title,
        details_title=_none_if_blank(details_title),
        native_title=_none_if_blank(items.get("Native Title:")),
        also_known_as=aka,
        country=_none_if_blank(items.get("Country:")),
        media_type=_none_if_blank(items.get("Type:")),
        release_date_text=_none_if_blank(items.get("Release Date:")),
        release_date_iso=_none_if_blank(release_iso),
        duration_text=_none_if_blank(items.get("Duration:")),
    )


def imdb_companycredits_url(imdb_id: str) -> str:
    """Return the Company Credits URL for a title id.

    The page fragment ``#production`` is not part of the request.

    :param str imdb_id: IMDb title id or URL.
    :rtype: str
    """
    return IMDB_COMPANYCREDITS_URL.format(imdb_id=normalize_imdb_id(imdb_id))


def inspect_imdb_companycredits_html(html: str, *, status_code: int) -> tuple[bool, str | None]:
    """Return whether Company Credits HTML is a readable page body.

    :param str html: Response body.
    :param int status_code: HTTP status.
    :rtype: tuple[bool, str | None]
    """
    lowered = html.lower()
    if status_code != 200:
        return False, f"IMDb Company Credits page could not be read: HTTP {status_code}"
    if (
        "challenge.js" in lowered
        or "awswafcookiedomainlist" in lowered
        or "confirm you are human" in lowered
        or "403 forbidden" in lowered
    ):
        return False, "IMDb Company Credits page could not be read: AWS WAF / human-check page"
    if "production companies" not in lowered:
        return False, "IMDb Company Credits page could not be read: Production Companies heading missing"
    return True, None


def inspect_imdb_browser_html(html: str) -> tuple[bool, str | None]:
    """Return whether a background-browser Company Credits page is readable.

    A page that already shows Production Companies is readable even when IMDb scripts mention a WAF. A challenge or captcha page without
    that heading is not readable, and the challenge is not solved.

    :param str html: Browser page HTML.
    :rtype: tuple[bool, str | None]
    """
    lowered = html.lower()
    if not html.strip():
        return False, "IMDb Company Credits background browser returned an empty page"
    has_heading = "production companies" in lowered
    if not has_heading and (
        "403 forbidden" in lowered
        or "captcha" in lowered
        or "confirm you are human" in lowered
        or "challenge.js" in lowered
        or "awswafcookiedomainlist" in lowered
    ):
        return False, (
            "IMDb Company Credits background browser saw a challenge or captcha; Gyártó left empty. "
            "The challenge was not solved."
        )
    if not has_heading:
        return False, "IMDb Company Credits background browser page could not be read: Production Companies heading missing"
    return True, None


def chrome_page_user_agent(chrome: str) -> str:
    """Return the ordinary Chrome User-Agent for this installed browser.

    Headless Chrome otherwise sends HeadlessChrome, which is not the User-Agent a normal page load from that browser sends.

    :param str chrome: Chrome or Chromium executable path.
    :rtype: str
    """
    completed = subprocess.run([chrome, "--version"], check=False, capture_output=True, text=True, timeout=10)
    match = re.search(r"(\d+)\.", completed.stdout or "")
    major = match.group(1) if match else "131"
    return (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )


def find_imdb_browser() -> str | None:
    """Return the first installed Chrome or Chromium executable, or None.

    :rtype: str | None
    """
    for name in IMDB_BROWSER_BINARIES:
        path = shutil.which(name)
        if path:
            return path
    return None


def read_companycredits_with_browser(url: str) -> tuple[str | None, str | None]:
    """Open the Company Credits URL in a background browser and return the page HTML.

    The browser uses an isolated temporary profile and does not open a window on the desktop. A missing browser or a failed load returns
    no HTML and a reason. The challenge is not solved.

    :param str url: Company Credits URL.
    :rtype: tuple[str | None, str | None]
    """
    chrome = find_imdb_browser()
    if chrome is None:
        return None, "no Chrome or Chromium browser is installed for the background Company Credits read"
    env = os.environ.copy()
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        user_agent = chrome_page_user_agent(chrome)
        with tempfile.TemporaryDirectory(prefix="snitt-imdb-browser-") as profile:
            completed = subprocess.run(
                [
                    chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                    f"--user-data-dir={profile}", f"--user-agent={user_agent}", "--virtual-time-budget=15000",
                    "--dump-dom", url,
                ],
                check=False, capture_output=True, text=True, timeout=IMDB_BROWSER_TIMEOUT_SECONDS, env=env,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"background browser Company Credits read failed: {exc}"
    html = completed.stdout or ""
    if not html.strip():
        detail = (completed.stderr or "").strip() or f"exit {completed.returncode}"
        return None, f"background browser Company Credits read returned no page: {detail}"
    return html, None


def parse_imdb_production_companies(html: str) -> tuple[str, ...]:
    """Return Production Companies names from a readable Company Credits page.

    Company names are the section links. Parenthetical notes under a company are not names. The list stops at the next credits heading,
    such as Distributors.

    :param str html: Company Credits HTML.
    :rtype: tuple[str, ...]
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = None
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5"]):
        if tag.get_text(" ", strip=True).casefold() == "production companies":
            heading = tag
            break
    if heading is None:
        return ()
    names: list[str] = []
    seen: set[str] = set()
    for element in heading.find_all_next():
        if element.name in {"h1", "h2", "h3", "h4", "h5"} and element is not heading:
            break
        if element.name != "a":
            continue
        href = element.get("href") or ""
        if "/company/" not in href:
            continue
        name = element.get_text(" ", strip=True)
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return tuple(names)


class SourceClient:
    """HTTP GET client for public MAL, MyDramaList, and IMDb pages."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        """Create a source client.

        :param httpx.BaseTransport | None transport: Optional httpx transport (tests).
        """
        self._client = httpx.Client(
            headers={"User-Agent": SOURCE_USER_AGENT},
            follow_redirects=True,
            timeout=40.0,
            transport=transport,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self) -> SourceClient:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def fetch_mal_anime(self, mal_id: int) -> MalAnimeRecord:
        """GET and parse a MAL anime page.

        :param int mal_id: MAL anime id.
        :rtype: MalAnimeRecord
        """
        if mal_id <= 0:
            raise SourceReadError("MAL anime id must be a positive integer")
        url = MAL_ANIME_URL.format(mal_id=mal_id)
        response = self._client.get(url)
        if response.status_code != 200:
            raise SourceReadError(f"MAL GET {url} returned HTTP {response.status_code}")
        return parse_mal_anime_html(response.text, mal_id=mal_id, url=str(response.url))

    def fetch_mal_html(self, url: str) -> str:
        """GET a MAL URL and return the HTML body.

        :param str url: Absolute MAL URL from a verified page link or canonical URL.
        :rtype: str
        """
        response = self._client.get(url)
        if response.status_code != 200:
            raise SourceReadError(f"MAL GET {url} returned HTTP {response.status_code}")
        return response.text

    def fetch_mdl_title(self, mdl_id: str) -> MdlTitleRecord:
        """GET and parse a MyDramaList title page.

        :param str mdl_id: MDL id-slug or URL.
        :rtype: MdlTitleRecord
        """
        normalized = normalize_mdl_id(mdl_id)
        url = MDL_TITLE_URL.format(mdl_id=normalized)
        response = self._client.get(url)
        if response.status_code != 200:
            raise SourceReadError(f"MyDramaList GET {url} returned HTTP {response.status_code}")
        return parse_mdl_title_html(response.text, mdl_id=normalized, url=str(response.url))

    def fetch_imdb_company_credits(self, imdb_id: str) -> ImdbCompanyCreditsResult:
        """GET the IMDb Company Credits page and read Production Companies when the page is readable.

        The request URL is the title id plus ``companycredits/?ref_=tt_dt_cmpy``. A challenge or unreadable GET opens the same URL in a
        background browser and reads only Production Companies. A browser challenge or captcha stops the read.

        :param str imdb_id: IMDb title id or URL.
        :rtype: ImdbCompanyCreditsResult
        """
        normalized = normalize_imdb_id(imdb_id)
        url = imdb_companycredits_url(normalized)
        response = self._client.get(url)
        readable, reason = inspect_imdb_companycredits_html(response.text, status_code=response.status_code)
        companies: tuple[str, ...] = ()
        browser_read = False
        if readable:
            companies = parse_imdb_production_companies(response.text)
            if not companies:
                readable = False
                reason = "IMDb Company Credits page could not be read: Production Companies names missing"
        else:
            browser_read = True
            html, browser_error = read_companycredits_with_browser(url)
            if html is None:
                reason = (
                    f"{reason}; background browser could not read the page: {browser_error}"
                    if reason else browser_error
                )
            else:
                readable, browser_reason = inspect_imdb_browser_html(html)
                if readable:
                    companies = parse_imdb_production_companies(html)
                    if companies:
                        reason = None
                    else:
                        readable = False
                        reason = (
                            "IMDb Company Credits background browser page could not be read: "
                            "Production Companies names missing"
                        )
                else:
                    reason = browser_reason
        return ImdbCompanyCreditsResult(
            imdb_id=normalized,
            url=url,
            readable=readable,
            production_companies=companies,
            reason=reason,
            status_code=response.status_code,
            browser_read=browser_read,
        )


def imdb_id_from_mal_url(imdb_url: str | None) -> str | None:
    """Extract a ``tt`` id from a MAL Resources IMDb URL when present.

    :param str | None imdb_url: IMDb URL from MAL HTML.
    :rtype: str | None
    """
    if not imdb_url:
        return None
    path = urlparse(imdb_url).path
    match = re.search(r"(tt\d+)", path)
    return match.group(1) if match else None


def _mal_pads(soup: BeautifulSoup) -> dict[str, str]:
    pads: dict[str, str] = {}
    for pad in soup.select("div.spaceit_pad"):
        dark = pad.find("span", class_="dark_text")
        if dark is None:
            continue
        label = dark.get_text(" ", strip=True)
        dark.extract()
        pads[label] = pad.get_text(" ", strip=True)
    return pads


def _mdl_items(soup: BeautifulSoup) -> dict[str, str]:
    items: dict[str, str] = {}
    for li in soup.select("li.list-item"):
        label_el = li.find("b", class_="inline")
        if label_el is None:
            continue
        label = label_el.get_text(" ", strip=True)
        if not label.endswith(":"):
            label = f"{label}:"
        label_el.extract()
        text = li.get_text(" ", strip=True)
        items.setdefault(label, text)
    return items


def _mal_studios(soup: BeautifulSoup) -> list[str]:
    """Return the studio names. Each name is a link, so a comma inside a name does not split it."""
    for pad in soup.select("div.spaceit_pad"):
        dark = pad.find("span", class_="dark_text")
        if dark is not None and dark.get_text(strip=True) == "Studios:":
            return [name for link in pad.select("a[href*='/anime/producer/']") if (name := link.get_text(" ", strip=True))]
    return []


def _none_if_blank(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None
