"""Snitt HTTP client: fetch, resolve, dry-run plans, gated save, verify."""

from __future__ import annotations

import re
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import httpx

from snitt_client.history_parse import (
    build_series_watch_span,
    parse_ertekeles_detail_html,
    parse_ertekelesek_list_html,
    parse_filmnezesek_list_html,
)
from snitt_client.artist_names import (
    FAMILY_FIRST_LABELS, MAX_CANDIDATES, artist_problem, exact_matches, plain_name, surname_matches, surname_of,
)
from snitt_client.episode_titles import (
    air_date_to_form_fields,
    form_fields_to_air_date,
    has_non_latin,
    is_asian_sheet,
    validate_original_title,
)
from snitt_client.models import (
    ArtistSearchHit,
    ArtistSnapshot,
    CastCrewWritePlan,
    CastDeletePlan,
    CastEditPlan,
    CastEntry,
    ContributionSnapshot,
    CrewEntry,
    DeletePlan,
    DescriptionEntry,
    DescriptionPlan,
    EpisodeEntry,
    EpisodeFormSnapshot,
    EpisodeUpdatePlan,
    CreateSheetPlan,
    FavoritePlan,
    FullCreatePlan,
    PosterPlan,
    LinkEntry,
    LinkPlan,
    LinkUpdatePlan,
    PosterEntry,
    RatingEntry,
    RatingPlan,
    ReviewPlan,
    SaveResult,
    SeriesWatchSpan,
    SheetSnapshot,
    StreamingPlan,
    StreamingRef,
    TaggingPlan,
    TagRef,
    TrailerEntry,
    TrailerPlan,
    WatchingEvent,
    WatchingFormSnapshot,
    WatchingPlan,
)
from snitt_client.parse import (
    default_link_title,
    description_list_contains_text,
    extract_leirasok_ids,
    mass_actors_field_names,
    next_page_path,
    parse_artist_html,
    parse_authors_api_payload,
    parse_cast_edit_form_fields,
    parse_cast_gear_href,
    parse_cast_html,
    parse_contribution_form_html,
    parse_contribution_html,
    parse_crew_html,
    parse_edit_episodes_form_html,
    parse_edit_voices_form_html,
    parse_episode_edit_form,
    parse_epizodok_list_html,
    parse_kereses_artists_html,
    parse_leirasok_list_html,
    parse_link_confirm_form,
    parse_link_edit_form,
    parse_linkek_list_html,
    parse_main_cast_form_html,
    parse_missing_role_form_fields,
    parse_posters_html,
    parse_sheet_html,
    parse_streaming_edit_html,
    parse_trailer_form_html,
    parse_trailers_html,
    parse_warnings_html,
    parse_watching_form_html,
    trailer_delete_path,
    youtube_video_id,
)
from snitt_client.session import cookie_header_to_httpx_cookies, load_cookie_header
from snitt_client.tag_catalog import (
    WARNING_NEEDS_OWN_COMMAND,
    TagCatalogError,
    list_catalog_tags,
    resolve_catalog_tag,
)

BASE_URL = "https://snitt.hu"
_SHEET_PATH_RE = re.compile(r"^/filmek/([^/?#]+)/?$")
OPEN_TAGS_API = "/api/open_tags_with_names.json"
GENRES_API = "/api/genres_with_names.json"
AUTHORS_API = "/api/authors_with_names_and_birthdays_deathdays.json"
JS_ACCEPT = "text/javascript, application/javascript, application/ecmascript, application/x-ecmascript, */*; q=0.01"
JSON_ACCEPT = "application/json, text/javascript, */*; q=0.01"
DEFAULT_USERNAME = "balage"
LINK_TITLE_FIX_WAIT = 1.1
MAX_LIST_PAGES = 100
CREW_HOZZAADAS_OK = "modalbox.reloadParent()"
TRAILER_POST_FIELDS = ("utf8", "trailer[youtube_id]", "trailer[voice]", "trailer[subtitle]", "commit")
CREW_POST_FIELDS = ("utf8", "contribution[is_crew]", "contribution[name]", "contribution[job]", "commit")
CAST_HOZZAADAS_OK = "modalbox.reloadParent()"
CAST_POST_FIELDS = ("utf8", "contribution[is_crew]", "contribution[name]", "contribution[role]", "commit")
CAST_EDIT_OK = "modalbox.reloadParent()"
CAST_EDIT_POST_FIELDS = (
    "utf8", "_method", "contribution[author_id]", "contribution[role]", "contribution[voice_author_tokens]", "contribution[is_main]",
    "contribution[note]", "contribution[episodes_pattern]", "commit",
)
CAST_MISSING_ROLE_POST_FIELDS = (
    "utf8", "_method", "contribution[role]", "contribution[voice_author_tokens]", "commit",
)
CAST_DELETE_CONFIRM = "Biztosan törlöd?"
CREW_DELETE_CONFIRM = "Biztosan törlöd?"
VOICES_APPLY_REFUSED = (
    "Set cast voices apply is refused: GET /kozremukodesek/<id>/edit_voices and PATCH /kozremukodesek/<id>/update_voices "
    "are verified, but no sanitized Mentés sample exists and contribution[voice_author_tokens] encoding is unknown."
)
MAIN_CAST_APPLY_REFUSED = (
    "Set main cast apply is refused: GET /filmek/<slug>/fobb-szereplok-megadasa and PATCH /kozremukodesek/<id>/set_main "
    "are verified, but no sanitized set_main request/response sample exists."
)
EPISODES_APPLY_REFUSED = (
    "Set cast episodes apply is refused: GET /kozremukodesek/<id>/edit_episodes and "
    "PATCH /kozremukodesek/<id>/update_episodes are verified, but no sanitized Mentés sample exists."
)
MASS_CAST_APPLY_REFUSED = (
    "Mass cast apply is refused: GET /filmek/<slug>/mass_actors_form shows empty #fields, so the row POST field names "
    "are unknown until a filled-row HTML or Mentés body sample exists."
)
CAST_EDIT_APPLY_REFUSED = (
    "Cast edit apply posts the sampled gear Mentés only for a role change. A name, voice, or episodes change was not in that sample."
)
CAST_DELETE_APPLY_REFUSED = (
    "Cast delete apply posts the sampled Törlés only when the gear form still shows that control. A missing delete control is not "
    "replaced with a guessed POST."
)
CAST_EDIT_REDIRECT = "modalbox.hide(); Turbolinks.visit('https://snitt.hu/')"


class SnittClientError(RuntimeError):
    """Raised for client-side validation or unexpected HTTP failures."""


class SnittClient:
    """HTTP client for verified Snitt sheet read/edit flows.

    Live writes require ``allow_save=True``. Prefer dry-run plans in tests and
    automation unless Balázs explicitly allows a save.
    """

    def __init__(
        self,
        cookie_header: str | None = None,
        config_path: Path | None = None,
        base_url: str = BASE_URL,
        transport: httpx.BaseTransport | None = None,
        source_transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Create a client with session cookies from ENV/config or an explicit header.

        :param str | None cookie_header: Optional raw Cookie header (tests/fixtures).
        :param Path | None config_path: Optional cookie file path override.
        :param str base_url: Site origin.
        :param httpx.BaseTransport | None transport: Optional httpx transport (tests).
        :param httpx.BaseTransport | None source_transport: Optional MAL/MDL/IMDb transport (tests).
        """
        header = cookie_header if cookie_header is not None else load_cookie_header(config_path)
        cookies = cookie_header_to_httpx_cookies(header)
        self.base_url = base_url.rstrip("/")
        self.source_transport = source_transport
        self._client = httpx.Client(
            base_url=self.base_url,
            cookies=cookies,
            headers={"User-Agent": "snitt-client/0.1"},
            follow_redirects=True,
            timeout=40.0,
            transport=transport,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self) -> SnittClient:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def fetch_sheet(self, slug: str) -> SheetSnapshot:
        """GET /filmek/<slug> and parse a sheet snapshot.

        :param str slug: Film slug.
        :rtype: SheetSnapshot
        """
        response = self._client.get(f"/filmek/{slug}")
        response.raise_for_status()
        return parse_sheet_html(response.text, slug=slug, base_url=self.base_url)

    def _sheet_html(self, slug: str) -> str:
        """GET ``/filmek/<slug>`` and return HTML after confirming the response is a film sheet.

        :param str slug: Film slug.
        :rtype: str
        """
        response = self._client.get(f"/filmek/{slug}")
        response.raise_for_status()
        self.require_sheet_resource(slug, response)
        return response.text

    def _list_pages(self, slug: str, name: str) -> list[str]:
        """GET every page of a sheet list, such as ``linkek``. Snitt shows 10 items a page.

        :param str slug: Film slug.
        :param str name: Last path part of the list.
        :returns: HTML of each page, in order.
        :rtype: list[str]
        """
        pages: list[str] = []
        path: str | None = f"/filmek/{slug}/{name}"
        seen: set[str] = set()
        while path:
            if path in seen or len(seen) >= MAX_LIST_PAGES or not path.startswith("/filmek/"):
                raise SnittClientError(f"The pages of /filmek/{slug}/{name} could not be read to the end; stopped at {path}.")
            seen.add(path)
            response = self._client.get(path)
            response.raise_for_status()
            self.require_sheet_resource(slug, response)
            pages.append(response.text)
            path = next_page_path(response.text)
        return pages

    def resolve_sheet(self, slug: str, *, book_id: int | None = None) -> SheetSnapshot:
        """GET /filmek/<slug>, follow redirects, and keep the sheet only when it is a film page.

        A stale slug may redirect to the current sheet. That target is accepted only when the final URL is /filmek/<slug>
        and the page has a book id. When ``book_id`` is given, the landed sheet must be that same book. If the slug no
        longer lands on the sheet and ``book_id`` was already read, GET /filmek/<book_id> may recover the current slug
        from the sheet ``a.favorite`` href. A homepage or other non-sheet URL is refused when that recovery cannot run.

        :param str slug: Requested film slug.
        :param int | None book_id: Expected book id when the sheet was already identified.
        :rtype: SheetSnapshot
        """
        slug_key = slug.strip().strip("/")
        response = self._client.get(f"/filmek/{slug_key}")
        response.raise_for_status()
        final_url = str(response.url)
        resolved = _sheet_slug_from_url(final_url)
        if resolved is None or resolved == "uj":
            return self._recover_or_refuse(slug_key, final_url, book_id)
        sheet = parse_sheet_html(response.text, slug=resolved, base_url=self.base_url)
        if sheet.book_id is None:
            return self._recover_or_refuse(slug_key, final_url, book_id)
        if book_id is not None and sheet.book_id != book_id:
            raise SnittClientError(
                f"Slug {slug_key!r} landed on book {sheet.book_id} at {final_url}, not book {book_id}."
            )
        if resolved == str(sheet.book_id):
            current = _slug_from_favorite_href(sheet.favorite_href)
            if current is None or current == resolved or current == "uj":
                raise SnittClientError(
                    f"/filmek/{sheet.book_id} did not yield the current slug; favorite href is {sheet.favorite_href!r}."
                )
            return self.resolve_sheet(current, book_id=sheet.book_id)
        return sheet

    def _recover_or_refuse(self, slug: str, final_url: str, book_id: int | None) -> SheetSnapshot:
        """Recover via /filmek/<book_id> when that id was already read, otherwise refuse.

        :param str slug: Requested film slug.
        :param str final_url: URL after the failed slug GET.
        :param int | None book_id: Book id read before the slug died.
        :rtype: SheetSnapshot
        """
        if book_id is None:
            raise SnittClientError(_sheet_miss_message(slug, final_url))
        return self._sheet_from_book_id(book_id, requested_slug=slug, miss_url=final_url)

    def _sheet_from_book_id(self, book_id: int, *, requested_slug: str, miss_url: str) -> SheetSnapshot:
        """GET /filmek/<book_id>, confirm the book id, and continue on the favorite-href slug.

        Live GET /filmek/115840 stayed on that numeric URL, and the canonical link was also numeric. The already parsed
        ``a.favorite`` href named the current slug, so recovery continues on that slug only when the book id matches.

        :param int book_id: Book id read before the requested slug died.
        :param str requested_slug: Slug that no longer landed on the sheet.
        :param str miss_url: Final URL of the failed slug GET.
        :rtype: SheetSnapshot
        """
        response = self._client.get(f"/filmek/{book_id}")
        response.raise_for_status()
        final_url = str(response.url)
        sheet = parse_sheet_html(response.text, slug=str(book_id), base_url=self.base_url)
        if sheet.book_id != book_id:
            raise SnittClientError(
                f"Slug {requested_slug!r} did not land on a film sheet; final URL is {miss_url}. "
                f"/filmek/{book_id} landed on book {sheet.book_id} at {final_url}, not book {book_id}."
            )
        current = _slug_from_favorite_href(sheet.favorite_href)
        if current is None or current in {str(book_id), "uj"}:
            raise SnittClientError(
                f"Slug {requested_slug!r} did not land on a film sheet; final URL is {miss_url}. "
                f"/filmek/{book_id} did not yield the current slug; favorite href is {sheet.favorite_href!r}."
            )
        recovered = self.resolve_sheet(current, book_id=book_id)
        return recovered

    def resolve_open_tag(self, query: str, exact_name: str | None = None, csrf_token: str | None = None) -> TagRef:
        """Resolve an open tag via GET /api/open_tags_with_names.json.

        :param str query: Autocomplete query string.
        :param str | None exact_name: Optional exact display name to select.
        :param str | None csrf_token: Optional CSRF token for XHR header.
        :rtype: TagRef
        """
        return self._resolve_catalog(OPEN_TAGS_API, query, exact_name, csrf_token)

    def resolve_tag(self, name: str) -> TagRef:
        """Resolve a tag from the saved catalog, including a warning tag and its usage note.

        When a plain and a warning tag share the name, the plain tag is returned.

        :param str name: Exact tag display name.
        :rtype: TagRef
        """
        try:
            return resolve_catalog_tag(name)
        except TagCatalogError as exc:
            raise SnittClientError(str(exc)) from exc

    def list_tags(self, query: str) -> list[TagRef]:
        """List saved-catalog tags whose name contains the query, including warning tags.

        :param str query: Non-empty name fragment.
        :rtype: list[TagRef]
        """
        try:
            return list_catalog_tags(query)
        except TagCatalogError as exc:
            raise SnittClientError(str(exc)) from exc

    def list_warnings(self, slug: str) -> list[TagRef]:
        """List the warning tags of a sheet via GET /filmek/<slug>/warnings.

        :param str slug: Film slug.
        :rtype: list[TagRef]
        """
        response = self._client.get(
            f"/filmek/{slug}/warnings", headers={"Accept": JS_ACCEPT, "X-Requested-With": "XMLHttpRequest"}
        )
        response.raise_for_status()
        warnings = parse_warnings_html(response.text)
        if warnings is None:
            raise SnittClientError(f"/filmek/{slug}/warnings did not return the warning-tag list.")
        return warnings

    def resolve_genre(self, query: str, exact_name: str | None = None, csrf_token: str | None = None) -> TagRef:
        """Resolve a műfaj via GET /api/genres_with_names.json.

        :param str query: Autocomplete query string.
        :param str | None exact_name: Optional exact display name to select.
        :param str | None csrf_token: Optional CSRF token for XHR header.
        :rtype: TagRef
        """
        return self._resolve_catalog(GENRES_API, query, exact_name, csrf_token)

    def list_open_tags(self, query: str, csrf_token: str | None = None) -> list[TagRef]:
        """List open-tag autocomplete matches via GET /api/open_tags_with_names.json?q=.

        Snitt requires a non-empty ``q`` (empty/whitespace returns 403). Broad prefixes
        may return a capped result set (observed ~20); no pagination params are verified.

        :param str query: Autocomplete query (``q`` API param; non-empty after strip).
        :param str | None csrf_token: Optional CSRF token for XHR header.
        :rtype: list[TagRef]
        """
        return self._list_catalog(OPEN_TAGS_API, query, csrf_token)

    def list_genres(self, query: str, csrf_token: str | None = None) -> list[TagRef]:
        """List műfaj autocomplete matches via GET /api/genres_with_names.json?q=.

        Snitt requires a non-empty ``q`` (empty/whitespace returns 403). No pagination
        params are verified on this endpoint.

        :param str query: Autocomplete query (``q`` API param; non-empty after strip).
        :param str | None csrf_token: Optional CSRF token for XHR header.
        :rtype: list[TagRef]
        """
        return self._list_catalog(GENRES_API, query, csrf_token)

    def plan_add_tag(self, slug: str, name: str, sheet: SheetSnapshot | None = None) -> TaggingPlan:
        """Build a dry-run plan to add an open tag from the saved catalog. A warning tag has its own command.

        :param str slug: Film slug.
        :param str name: Exact tag display name.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: TaggingPlan
        """
        snapshot = sheet or self.fetch_sheet(slug)
        resolved = self.resolve_tag(name)
        if "warning" in resolved.kinds:
            raise SnittClientError(WARNING_NEEDS_OWN_COMMAND.format(name=name))
        return self._tagging_plan(kind="open_tag", slug=slug, name=name, tag_id=resolved.tag_id or 0, sheet=snapshot)

    def plan_add_warning(self, slug: str, name: str, sheet: SheetSnapshot | None = None) -> TaggingPlan:
        """Build a dry-run plan to add a warning tag (figyelmeztető címke) from the saved catalog.

        :param str slug: Film slug.
        :param str name: Exact warning tag display name.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: TaggingPlan
        """
        snapshot = sheet or self.fetch_sheet(slug)
        try:
            resolved = resolve_catalog_tag(name, warning=True)
        except TagCatalogError as exc:
            raise SnittClientError(str(exc)) from exc
        already = any(tag.name == resolved.name for tag in self.list_warnings(snapshot.slug))
        return self._tagging_plan(
            kind="warning", slug=snapshot.slug, name=resolved.name, tag_id=resolved.tag_id or 0, sheet=snapshot, already=already,
        )

    def plan_add_genre(self, slug: str, name: str, sheet: SheetSnapshot | None = None) -> TaggingPlan:
        """Build a dry-run plan to add a műfaj.

        :param str slug: Film slug.
        :param str name: Exact genre display name.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: TaggingPlan
        """
        snapshot = sheet or self.fetch_sheet(slug)
        resolved = self.resolve_genre(name, exact_name=name, csrf_token=snapshot.csrf_token)
        return self._tagging_plan(kind="genre", slug=slug, name=name, tag_id=resolved.tag_id or 0, sheet=snapshot)

    def list_watchings(
        self,
        *,
        username: str = DEFAULT_USERNAME,
        year: int | None = None,
        watching_type: str | None = None,
        tag: str | None = None,
        place: str | None = None,
    ) -> list[WatchingEvent]:
        """GET ``/tagok/<user>/filmnezesek`` and parse watching rows (read-only).

        Verified query params from the page filters: ``year``, ``type``
        (movies|shortfilms|series|miniseries|talkshows), ``tag``, ``place``
        (cinema|other).

        :param str username: Profile slug (default balage).
        :param int | None year: Optional year filter.
        :param str | None watching_type: Optional type filter value.
        :param str | None tag: Optional tag name filter.
        :param str | None place: Optional place filter.
        :rtype: list[WatchingEvent]
        """
        params: dict[str, str] = {}
        if year is not None:
            params["year"] = str(year)
        if watching_type:
            params["type"] = watching_type
        if tag:
            params["tag"] = tag
        if place:
            params["place"] = place
        response = self._client.get(f"/tagok/{username}/filmnezesek", params=params or None)
        response.raise_for_status()
        return parse_filmnezesek_list_html(response.text, year=year)

    def series_watch_span(
        self,
        slug: str,
        *,
        username: str = DEFAULT_USERNAME,
        years: list[int] | None = None,
        watching_type: str = "series",
    ) -> SeriesWatchSpan:
        """Aggregate started/latest watch times for a series slug from filmnézések.

        Fetches one or more year pages (default: current list year pages given in
        ``years``). ``finished_at`` is not exposed by Snitt on these pages.

        :param str slug: Film slug.
        :param str username: Profile slug.
        :param list[int] | None years: Years to scan; required for a useful span.
        :param str watching_type: Type filter (default series).
        :rtype: SeriesWatchSpan
        """
        if not years:
            raise SnittClientError("series_watch_span requires years=[YYYY, …] to scan filmnézések pages.")
        events: list[WatchingEvent] = []
        for year in years:
            events.extend(
                self.list_watchings(username=username, year=year, watching_type=watching_type)
            )
        return build_series_watch_span(events, slug)

    def list_ratings(
        self,
        *,
        username: str = DEFAULT_USERNAME,
        page: int = 1,
        order: str | None = None,
        rating: int | None = None,
        is_reviewed: bool | None = None,
    ) -> tuple[list[RatingEntry], dict[str, Any]]:
        """GET ``/tagok/<user>/ertekelesek`` and parse personal star ratings.

        Filters verified on the form: ``order``, ``rating`` (1–10), ``is_reviewed``
        (1=text reviews only, 0=stars-only), ``page``.

        :param str username: Profile slug.
        :param int page: Pagination page (1-based).
        :param str | None order: Optional order value from the select.
        :param int | None rating: Optional exact star filter.
        :param bool | None is_reviewed: Optional text-review filter.
        :rtype: tuple[list[RatingEntry], dict[str, Any]]
        """
        params: dict[str, str] = {}
        if page and page != 1:
            params["page"] = str(page)
        if order:
            params["order"] = order
        if rating is not None:
            params["rating"] = str(rating)
        if is_reviewed is True:
            params["is_reviewed"] = "1"
        elif is_reviewed is False:
            params["is_reviewed"] = "0"
        response = self._client.get(f"/tagok/{username}/ertekelesek", params=params or None)
        response.raise_for_status()
        return parse_ertekelesek_list_html(response.text)

    def fetch_rating(self, review_id: int) -> RatingEntry:
        """GET ``/ertekelesek/<id>`` for stars, optional review text, and rated_at.

        :param int review_id: Review id from the értékelések list.
        :rtype: RatingEntry
        """
        response = self._client.get(f"/ertekelesek/{review_id}")
        response.raise_for_status()
        try:
            return parse_ertekeles_detail_html(response.text)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc

    def plan_add_description(self, slug: str, text: str) -> DescriptionPlan:
        """Build a dry-run plan to POST a new description.

        :param str slug: Film slug.
        :param str text: Hungarian description body.
        :rtype: DescriptionPlan
        """
        if not text.strip():
            raise SnittClientError("Description text is empty.")
        return DescriptionPlan(
            kind="description",
            slug=slug,
            method="POST",
            path=f"/filmek/{slug}/leirasok",
            fields={
                "utf8": "✓",
                "description[description]": text,
                "commit": "Mentés",
            },
            text_length=len(text),
            notes=(
                "Verified path: POST /filmek/<slug>/leirasok creates a new Description.",
                "Primary sheet synopsis may not switch until editorial approval.",
                "Verify via /filmek/<slug>/leirasok list and /leirasok/<id>.",
            ),
        )

    def list_descriptions(self, slug: str) -> list[DescriptionEntry]:
        """GET ``/filmek/<slug>/leirasok`` and parse description list entries.

        :param str slug: Film slug.
        :rtype: list[DescriptionEntry]
        """
        pages = self._list_pages(slug, "leirasok")
        return list({entry.description_id: entry for html in pages for entry in parse_leirasok_list_html(html)}.values())

    def list_links(self, slug: str) -> list[LinkEntry]:
        """GET ``/filmek/<slug>/linkek`` and parse external link entries.

        :param str slug: Film slug.
        :rtype: list[LinkEntry]
        """
        pages = self._list_pages(slug, "linkek")
        return list({entry.link_id: entry for html in pages for entry in parse_linkek_list_html(html)}.values())

    def list_streaming_services(self, slug: str, *, sheet: SheetSnapshot | None = None) -> list[StreamingRef]:
        """GET szerkesztés Streaming table and merge sheet service ids when present.

        :param str slug: Film slug.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet for ids/csrf.
        :rtype: list[StreamingRef]
        """
        snapshot = sheet or self.fetch_sheet(slug)
        response = self._client.get(f"/filmek/{slug}/szerkesztes")
        response.raise_for_status()
        self.require_sheet_resource(slug, response, book_id=snapshot.book_id)
        catalog = parse_streaming_edit_html(response.text)
        sheet_by_name = {item.name: item for item in snapshot.streaming}
        merged: list[StreamingRef] = []
        for item in catalog:
            sheet_hit = sheet_by_name.get(item.name)
            service_id = item.service_id
            if service_id is None and sheet_hit is not None:
                service_id = sheet_hit.service_id
            already = item.already_present or sheet_hit is not None
            merged.append(
                StreamingRef(
                    name=item.name,
                    service_id=service_id,
                    already_present=already,
                    can_add=item.can_add and not already,
                )
            )
        return merged

    def plan_add_link(self, slug: str, url: str, *, title: str | None = None) -> LinkPlan:
        """Build a dry-run plan to POST a new external link.

        Verified flow: GET ``/filmek/<slug>/linkek/uj`` → POST ``…/linkek/add``
        (``link[link]``, ``commit=Hozzáad``) → often a Mentés confirm form posting
        to ``…/linkek`` with required ``link[title]``.

        :param str slug: Film slug.
        :param str url: Absolute http(s) URL to add.
        :param str | None title: Optional display title for the Mentés step.
        :rtype: LinkPlan
        """
        cleaned = url.strip()
        if not cleaned:
            raise SnittClientError("Link URL is empty.")
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise SnittClientError("Link URL must start with http:// or https://.")
        existing = self.list_links(slug)
        already = any(entry.url.rstrip("/") == cleaned.rstrip("/") for entry in existing)
        explicit = bool((title or "").strip())
        resolved_title = (title or "").strip() or default_link_title(cleaned)
        notes = [
            "Verified GET /filmek/<slug>/linkek/uj → POST /filmek/<slug>/linkek/add.",
            "Fields (step 1): utf8, link[link], commit=Hozzáad (data-remote).",
            "Often followed by Mentés confirm: POST /filmek/<slug>/linkek with link[title].",
            "Mentés link[title] always uses the plan title (user title or host default), never Snitt's scraped page title.",
            "Súgó: only lawful sources; illegal torrent/download links are not tolerated.",
        ]
        if already:
            notes.append("Exact URL already on linkek list; save would be refused.")
        return LinkPlan(
            kind="link",
            slug=slug,
            method="POST",
            path=f"/filmek/{slug}/linkek/add",
            fields={
                "utf8": "✓",
                "link[link]": cleaned,
                "commit": "Hozzáad",
                "link[title]": resolved_title,
            },
            url=cleaned,
            already_present=already,
            title_explicit=explicit,
            notes=tuple(notes),
        )

    def list_trailers(self, slug: str) -> list[TrailerEntry]:
        """GET ``/filmek/<slug>/trailerek`` and parse the trailers.

        :param str slug: Film slug.
        :rtype: list[TrailerEntry]
        """
        found: dict[int, TrailerEntry] = {}
        for html in self._list_pages(slug, "trailerek"):
            trailers = parse_trailers_html(html)
            if trailers is None:
                raise SnittClientError(f"/filmek/{slug}/trailerek did not return the trailer list.")
            found.update((entry.trailer_id, entry) for entry in trailers)
        return list(found.values())

    def list_posters(self, slug: str) -> list[PosterEntry]:
        """GET ``/filmek/<slug>/plakatok`` and parse the posters; the sheet page tells which one is shown there.

        :param str slug: Film slug.
        :rtype: list[PosterEntry]
        """
        sheet_html = self._sheet_html(slug)
        pages = self._list_pages(slug, "plakatok")
        return list({entry.poster_id: entry for html in pages for entry in parse_posters_html(html, sheet_html=sheet_html)}.values())

    def plan_add_trailer(self, slug: str, url: str, voice: str, *, subtitle: str | None = None) -> TrailerPlan:
        """GET the new-trailer form and build a dry-run Mentés plan. Does not POST.

        Verified form (2026-12-28): ``/filmek/<slug>/trailerek/uj`` posts ``trailer[youtube_id]`` (label YouTube-URL),
        ``trailer[voice]``, and ``trailer[subtitle]`` as plain text to ``/filmek/<slug>/trailerek``.

        :param str slug: Film slug.
        :param str url: YouTube URL of the trailer.
        :param str voice: Hungarian name of the spoken language, such as ``japán``.
        :param str | None subtitle: Hungarian name of the subtitle language, when the video has subtitles.
        :rtype: TrailerPlan
        """
        video_id = youtube_video_id(url)
        if video_id is None:
            raise SnittClientError(f"Not a YouTube video URL: {url!r}")
        if not voice.strip():
            raise SnittClientError("Trailer voice language is empty. Give the Hungarian name, such as japán or angol.")
        slug = self.fetch_sheet(slug).slug
        path = f"/filmek/{slug}/trailerek"
        form = parse_trailer_form_html(self._xhr_get(f"{path}/uj").text)
        if form is None:
            raise SnittClientError(f"{path}/uj did not return the new-trailer form.")
        action, fields = form
        if action != path or tuple(fields) != TRAILER_POST_FIELDS:
            raise SnittClientError(f"The new-trailer form changed: action {action!r}, fields {tuple(fields)!r}.")
        fields["trailer[youtube_id]"] = f"https://www.youtube.com/watch?v={video_id}"
        fields["trailer[voice]"] = voice.strip()
        fields["trailer[subtitle]"] = (subtitle or "").strip()
        existing = self.list_trailers(slug)
        already = any(entry.youtube_id == video_id for entry in existing)
        notes = ["The MCP cannot edit a trailer. Check the video and the languages before saving."]
        if already:
            notes.append("This video is already on the trailer list; save would be refused.")
        return TrailerPlan(
            kind="trailer", slug=slug, method="POST", path=path, fields=fields, youtube_id=video_id, already_present=already,
            existing=tuple(existing), notes=tuple(notes),
        )

    def save_trailer(self, plan: TrailerPlan, *, allow_save: bool) -> SaveResult:
        """POST a trailer plan only when allow_save is True, then verify on the trailer list.

        :param TrailerPlan plan: Dry-run trailer plan.
        :param bool allow_save: Explicit write gate.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if plan.already_present:
            raise SnittClientError(f"Refusing save: trailer {plan.youtube_id!r} already present.")
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(plan.path, data=plan.fields, headers=self._write_headers(snapshot.csrf_token))
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            matches = [entry for entry in self.list_trailers(plan.slug) if entry.youtube_id == plan.youtube_id]
            wanted = (plan.fields["trailer[voice]"], plan.fields["trailer[subtitle]"])
            languages_match = any((entry.voice or "", entry.subtitle or "") == wanted for entry in matches)
            verified = bool(matches)
            details = {"matching": [entry.to_dict() for entry in matches], "languages_match": languages_match}
        return SaveResult(
            ok=bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=response.text[:4000],
            verified=verified,
            verify_details=details,
        )

    def plan_delete_trailer(self, slug: str, trailer_id: int) -> DeletePlan:
        """GET the trailer edit popup and build a dry-run Törlés plan. Does not POST.

        Verified popup (2026-12-28): GET ``/trailerek/<id>/szerkesztes`` shows ``a.delete_inplace`` with href ``/trailerek/<id>`` for an
        own trailer. The crew Törlés uses the same control, and its captured request is a POST with body ``_method=delete``.

        :param str slug: Film slug whose trailer list must contain the trailer.
        :param int trailer_id: Trailer id from ``list_trailers``.
        :rtype: DeletePlan
        """
        slug = self.fetch_sheet(slug).slug
        match = next((entry for entry in self.list_trailers(slug) if entry.trailer_id == trailer_id), None)
        if match is None:
            raise SnittClientError(f"Trailer {trailer_id} is not on the trailer list of {slug}.")
        path = f"/trailerek/{trailer_id}"
        if trailer_delete_path(self._xhr_get(f"{path}/szerkesztes").text) != path:
            raise SnittClientError(f"Snitt shows no Törlés button for trailer {trailer_id} (uploader: {match.username}).")
        languages = f"voice {match.voice or '-'}, subtitle {match.subtitle or '-'}"
        return DeletePlan(
            kind="delete_trailer", resource_id=trailer_id, method="POST", path=path, fields={"_method": "delete"}, slug=slug, notes=(
                f"Trailer to delete: https://www.youtube.com/watch?v={match.youtube_id}, {languages}, uploader {match.username}.",
                "Deleting cannot be undone. The trailer can only be added again.",
            ),
        )

    def save_delete_trailer(self, plan: DeletePlan, *, allow_save: bool) -> SaveResult:
        """POST a trailer Törlés only when allow_save is True, then verify on the trailer list.

        :param DeletePlan plan: Dry-run plan from ``plan_delete_trailer``.
        :param bool allow_save: Explicit write gate.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing delete: pass allow_save=True only with explicit permission.")
        if plan.kind != "delete_trailer" or plan.path != f"/trailerek/{plan.resource_id}" or plan.fields != {"_method": "delete"}:
            raise SnittClientError("save_delete_trailer requires a plan from plan_delete_trailer.")
        before = {entry.trailer_id for entry in self.list_trailers(plan.slug)}
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(plan.path, data=plan.fields, headers=self._write_headers(snapshot.csrf_token))
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            after = self.list_trailers(plan.slug)
            after_ids = {entry.trailer_id for entry in after}
            others_kept = before - {plan.resource_id} <= after_ids
            verified = plan.resource_id not in after_ids and others_kept
            details = {
                "still_present": plan.resource_id in after_ids, "other_trailers_kept": others_kept,
                "trailers": [entry.to_dict() for entry in after],
            }
        return SaveResult(
            ok=bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=response.text[:4000],
            verified=verified,
            verify_details=details,
        )

    def plan_add_streaming(
        self,
        slug: str,
        *,
        service_id: int | None = None,
        service_name: str | None = None,
        sheet: SheetSnapshot | None = None,
    ) -> StreamingPlan:
        """Build a dry-run plan to POST a streaming service assignment.

        Verified UI: szerkesztés Streaming table → ``Hozzáadás`` is
        ``POST /filmek/<slug>/streaming?service=<id>`` (``data-remote`` / ``data-method=post``).

        :param str slug: Film slug.
        :param int | None service_id: Numeric service id from ``?service=``.
        :param str | None service_name: Exact display name (e.g. Netflix).
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: StreamingPlan
        """
        if service_id is None and not (service_name and service_name.strip()):
            raise SnittClientError("Pass service_id or service_name for streaming add.")
        snapshot = sheet or self.fetch_sheet(slug)
        catalog = self.list_streaming_services(slug, sheet=snapshot)
        match: StreamingRef | None = None
        if service_id is not None:
            for item in catalog:
                if item.service_id == service_id:
                    match = item
                    break
            if match is None:
                # allow planning by id even if name-only present rows lack id
                for item in snapshot.streaming:
                    if item.service_id == service_id:
                        match = StreamingRef(
                            name=item.name, service_id=service_id, already_present=True, can_add=False
                        )
                        break
            if match is None and service_name:
                pass  # fall through to name
            elif match is None:
                raise SnittClientError(f"Unknown streaming service_id={service_id} on szerkesztés for {slug!r}.")
        if match is None and service_name:
            needle = service_name.strip()
            exact = [item for item in catalog if item.name == needle]
            if len(exact) != 1:
                raise SnittClientError(
                    f"service_name {needle!r} matched {len(exact)} catalog rows; pass service_id instead."
                )
            match = exact[0]
        assert match is not None
        resolved_id = match.service_id if match.service_id is not None else service_id
        if resolved_id is None:
            raise SnittClientError(f"Streaming service {match.name!r} has no service_id (already present without add link).")
        already = match.already_present or snapshot.has_streaming_named(match.name)
        notes = [
            "Verified: szerkesztés Streaming «Hozzáadás» → POST /filmek/<slug>/streaming?service=<id>.",
            "Rails UJS: data-remote=true data-method=post; empty body + X-CSRF-Token.",
            "Plain-user MVP: add only; no verified remove control on present rows.",
        ]
        if already:
            notes.append("Service already on sheet/szerkesztés; save would be refused.")
        return StreamingPlan(
            kind="streaming",
            slug=slug,
            method="POST",
            path=f"/filmek/{slug}/streaming?service={resolved_id}",
            fields={},
            service_id=resolved_id,
            service_name=match.name,
            already_present=already,
            notes=tuple(notes),
        )

    def fetch_watching_form(self, slug: str, *, sheet: SheetSnapshot | None = None) -> WatchingFormSnapshot:
        """GET the mark-watched modal and parse episode options / movie fields.

        :param str slug: Film slug.
        :param SheetSnapshot | None sheet: Optional sheet for CSRF header.
        :rtype: WatchingFormSnapshot
        """
        snapshot = sheet or self.fetch_sheet(slug)
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "X-Modal": "true",
            "Accept": "text/html, */*; q=0.01",
        }
        if snapshot.csrf_token:
            headers["X-CSRF-Token"] = snapshot.csrf_token
        response = self._client.get(f"/filmek/{slug}/filmnezesek/uj", headers=headers)
        response.raise_for_status()
        try:
            return parse_watching_form_html(response.text, slug)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc

    def plan_mark_watched(
        self,
        slug: str,
        *,
        episode_id: int | None = None,
        episode_label: str | None = None,
        season_number: int | None = None,
        episode_number: int | None = None,
        review: str | None = None,
        spoiler: bool = False,
        in_cinema: bool = False,
        sheet: SheetSnapshot | None = None,
        form: WatchingFormSnapshot | None = None,
    ) -> WatchingPlan:
        """Build a dry-run plan for ``Most néztem…`` (POST filmnezesek).

        Series sheets require ``episode_id``, ``episode_label`` substring match, or
        ``season_number``+``episode_number`` free-text fields from the modal.

        :param str slug: Film slug.
        :param int | None episode_id: Exact episode id from the select.
        :param str | None episode_label: Substring to match against option labels.
        :param int | None season_number: Optional free-text season when no select id.
        :param int | None episode_number: Optional free-text episode when no select id.
        :param str | None review: Optional per-episode opinion (series modal).
        :param bool spoiler: Series spoiler checkbox.
        :param bool in_cinema: Movie cinema checkbox.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :param WatchingFormSnapshot | None form: Optional pre-fetched modal.
        :rtype: WatchingPlan
        """
        snapshot = sheet or self.fetch_sheet(slug)
        watching_form = form or self.fetch_watching_form(slug, sheet=snapshot)
        resolved_id = episode_id
        resolved_label = None
        notes = [
            "Verified POST /filmek/<slug>/filmnezesek (data-remote script); commit=Mentés.",
            "UI: series «Most néztem egy részt», movie «Most néztem meg».",
        ]
        fields: dict[str, str] = {
            "utf8": "✓",
            "watching[is_earlier]": "false",
            "enable_stream": "0",
            "commit": "Mentés",
        }
        if watching_form.is_series:
            if resolved_id is None and episode_label:
                needle = episode_label.strip().lower()
                matches = [item for item in watching_form.episodes if needle in item.label.lower()]
                if len(matches) != 1:
                    raise SnittClientError(
                        f"episode_label {episode_label!r} matched {len(matches)} options; pass episode_id instead."
                    )
                resolved_id = matches[0].episode_id
                resolved_label = matches[0].label
            if resolved_id is not None:
                match = next((item for item in watching_form.episodes if item.episode_id == resolved_id), None)
                if match is None:
                    raise SnittClientError(f"episode_id {resolved_id} not in watching modal options.")
                resolved_label = match.label
                fields["watching[episode_id]"] = str(resolved_id)
                fields["watching[season_number]"] = ""
                fields["watching[episode_number]"] = ""
            elif season_number is not None and episode_number is not None:
                fields["watching[episode_id]"] = ""
                fields["watching[season_number]"] = str(season_number)
                fields["watching[episode_number]"] = str(episode_number)
                resolved_label = f"{season_number}. évad {episode_number}. rész"
                notes.append("Using free-text season/episode fields (no select id).")
            else:
                raise SnittClientError("Series mark-watched requires episode_id, episode_label, or season_number+episode_number.")
            fields["watching[review]"] = review or ""
            fields["watching[spoiler]"] = "1" if spoiler else "0"
            fields["watching[cowatchers]"] = ""
        else:
            if episode_id or episode_label or season_number is not None or episode_number is not None:
                raise SnittClientError("Movie mark-watched does not take episode selectors.")
            fields["watching[cowatchers]"] = ""
            fields["watching[in_cinema]"] = "1" if in_cinema else "0"
            notes.append("Movie form fields: watching[in_cinema], watching[cowatchers].")
        return WatchingPlan(
            kind="mark_watched",
            slug=slug,
            method="POST",
            path=watching_form.path,
            fields=fields,
            is_series=watching_form.is_series,
            episode_id=resolved_id,
            episode_label=resolved_label,
            notes=tuple(notes),
        )

    def plan_favorite(self, slug: str, want_favorite: bool, sheet: SheetSnapshot | None = None) -> FavoritePlan:
        """Build a dry-run plan to add or remove the sheet favorite heart.

        Add: POST ``/filmek/<slug>/kedvenc-filmek`` (no ``_method``).
        Remove: POST ``/kedvenc-filmek/<id>`` with ``_method=delete`` (from ``rel=delete``).

        :param str slug: Film slug.
        :param bool want_favorite: Desired heart state after save.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: FavoritePlan
        """
        snapshot = sheet or self.fetch_sheet(slug)
        currently = snapshot.is_favorite
        notes = [
            "Verified JS: click a.favorite → POST href with data._method = rel attr.",
            "Add href=/filmek/<slug>/kedvenc-filmek; remove href=/kedvenc-filmek/<id> rel=delete.",
        ]
        if want_favorite == currently:
            notes.append("Already in desired state; save would be a no-op refuse.")
        if want_favorite:
            path = f"/filmek/{slug}/kedvenc-filmek"
            fields: dict[str, str] = {}
        else:
            if not snapshot.favorite_id or not snapshot.favorite_href:
                raise SnittClientError("Sheet is not favorited; cannot plan favorite remove.")
            path = snapshot.favorite_href
            fields = {"_method": "delete"}
        return FavoritePlan(
            kind="favorite",
            slug=slug,
            method="POST",
            path=path,
            fields=fields,
            want_favorite=want_favorite,
            currently_favorite=currently,
            favorite_id=snapshot.favorite_id,
            notes=tuple(notes),
        )

    def plan_set_rating(self, slug: str, stars: int, sheet: SheetSnapshot | None = None) -> RatingPlan:
        """Build a dry-run plan for the 1–10 personal star rater.

        Verified application.js: POST ``postHref`` with ``_method=patch``,
        ``rating=<1..10>``, ``authenticity_token``.

        :param str slug: Film slug.
        :param int stars: Personal score on the site 10-star scale.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: RatingPlan
        """
        if stars < 1 or stars > 10:
            raise SnittClientError("stars must be an integer from 1 to 10 (Snitt rater units=10).")
        snapshot = sheet or self.fetch_sheet(slug)
        if not snapshot.book_id:
            raise SnittClientError("Missing book_id on sheet; cannot plan set_rating.")
        path = snapshot.set_rating_path or f"/ertekelesek/set_rating?book_id={snapshot.book_id}"
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot plan set_rating.")
        return RatingPlan(
            kind="set_rating",
            slug=slug,
            method="POST",
            path=path,
            fields={
                "_method": "patch",
                "authenticity_token": snapshot.csrf_token,
                "rating": str(stars),
            },
            book_id=snapshot.book_id,
            stars=stars,
            previous_stars=snapshot.personal_stars,
            notes=(
                "Verified $.fn.rater ajax: POST postHref, data=_method:patch + rating + authenticity_token.",
                "Defaults units=10 step=1 size=16px; stars_percent = stars * 10.",
            ),
        )

    def plan_delete_watching(self, watching_id: int) -> DeletePlan:
        """Build a dry-run plan to delete one filmnézés row.

        Verified UI: ``/filmnezesek/<id>/szerkesztes`` → Törlés link
        ``href=/filmnezesek/<id>`` ``data-method=delete``.

        :param int watching_id: Watching id from filmnézések / detail URL.
        :rtype: DeletePlan
        """
        if watching_id <= 0:
            raise SnittClientError("watching_id must be a positive integer.")
        return DeletePlan(
            kind="delete_watching",
            resource_id=watching_id,
            method="POST",
            path=f"/filmnezesek/{watching_id}",
            fields={"_method": "delete"},
            notes=(
                "Verified menu: GET /filmnezesek/<id>/szerkesztes → Törlés data-method=delete.",
                "POST /filmnezesek/<id> with _method=delete (Rails UJS).",
                "Verify: detail GET gone/404 or id absent from filmnézések list.",
            ),
        )

    def plan_delete_review(self, review_id: int) -> DeletePlan:
        """Build a dry-run plan to delete one értékelés / review.

        Verified UI: ``/ertekelesek/<id>/szerkesztes`` → Törlés link
        ``href=/ertekelesek/<id>`` ``data-method=delete``.

        :param int review_id: Review id from értékelések list / detail URL.
        :rtype: DeletePlan
        """
        if review_id <= 0:
            raise SnittClientError("review_id must be a positive integer.")
        return DeletePlan(
            kind="delete_review",
            resource_id=review_id,
            method="POST",
            path=f"/ertekelesek/{review_id}",
            fields={"_method": "delete"},
            notes=(
                "Verified menu: GET /ertekelesek/<id>/szerkesztes → Törlés data-method=delete.",
                "POST /ertekelesek/<id> with _method=delete (Rails UJS).",
                "Verify: detail GET gone/404 or id absent from értékelések list.",
            ),
        )

    def plan_add_review(
        self,
        slug: str,
        text: str,
        *,
        spoiler: bool = False,
        sheet: SheetSnapshot | None = None,
    ) -> ReviewPlan:
        """Build a dry-run plan for «Új értékelés» text review POST ``/ertekelesek``.

        :param str slug: Film slug.
        :param str text: Review body.
        :param bool spoiler: Spoiler checkbox.
        :param SheetSnapshot | None sheet: Optional pre-fetched sheet.
        :rtype: ReviewPlan
        """
        if not text.strip():
            raise SnittClientError("Review text is empty.")
        snapshot = sheet or self.fetch_sheet(slug)
        book_id = snapshot.book_id
        if book_id is None:
            # modal also carries review[book_id]; fetch modal if sheet lacked bookmark/rater
            headers = {
                "X-Requested-With": "XMLHttpRequest",
                "X-Modal": "true",
                "Accept": "text/html, */*; q=0.01",
            }
            if snapshot.csrf_token:
                headers["X-CSRF-Token"] = snapshot.csrf_token
            modal = self._client.get(f"/filmek/{slug}/ertekelesek/uj", headers=headers)
            modal.raise_for_status()
            match = re.search(r'name="review\[book_id\]"[^>]*value="(\d+)"', modal.text)
            if not match:
                raise SnittClientError("Could not resolve review[book_id] from sheet or modal.")
            book_id = int(match.group(1))
        return ReviewPlan(
            kind="review",
            slug=slug,
            method="POST",
            path="/ertekelesek",
            fields={
                "utf8": "✓",
                "review[book_id]": str(book_id),
                "review[review]": text,
                "review[spoiler]": "1" if spoiler else "0",
                "enable_stream": "0",
                "commit": "Mentés",
            },
            book_id=book_id,
            text_length=len(text),
            notes=(
                "Verified GET /filmek/<slug>/ertekelesek/uj → POST /ertekelesek.",
                "Fields: review[book_id], review[review], review[spoiler], commit=Mentés.",
                "Verify via /filmek/<slug>/ertekelesek or /tagok/<user>/ertekelesek.",
            ),
        )

    def save_tagging(self, plan: TaggingPlan, *, allow_save: bool, sheet: SheetSnapshot | None = None) -> SaveResult:
        """POST a tagging plan only when allow_save is True, then re-fetch verify.

        :param TaggingPlan plan: Dry-run tagging plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :param SheetSnapshot | None sheet: Sheet used for CSRF; fetched if omitted.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if plan.already_present:
            raise SnittClientError(f"Refusing save: {plan.name!r} already present on sheet.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            after = self.fetch_sheet(plan.slug)
            tags_after = self.list_warnings(after.slug) if plan.kind == "warning" else after.all_tags
            hrefs = [tag.href for tag in tags_after if tag.name == plan.name]
            verified = bool(hrefs)
            details = {"after_has_name": verified, "matching_hrefs": hrefs}
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_description(
        self,
        plan: DescriptionPlan,
        *,
        allow_save: bool,
        sheet: SheetSnapshot | None = None,
        verify_substring: str | None = None,
    ) -> SaveResult:
        """POST a description plan only when allow_save is True, then verify on leirasok list.

        :param DescriptionPlan plan: Dry-run description plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :param str | None verify_substring: Text that must appear on the leirasok list after save.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            list_html = "\n".join(self._list_pages(plan.slug, "leirasok"))
            needle = verify_substring or plan.fields["description[description]"][:80]
            verified = description_list_contains_text(list_html, needle)
            details = {
                "leirasok_ids": extract_leirasok_ids(list_html),
                "list_contains_verify_substring": verified,
                "sheet_after_nav": self.fetch_sheet(plan.slug).description_nav_text,
            }
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def list_episodes(self, slug: str) -> list[EpisodeEntry]:
        """GET ``/filmek/<slug>/epizodok`` and parse episode rows.

        :param str slug: Film slug.
        :rtype: list[EpisodeEntry]
        """
        return [entry for html in self._list_pages(slug, "epizodok") for entry in parse_epizodok_list_html(html)]

    def list_crew(self, slug: str) -> list[CrewEntry]:
        """GET ``/filmek/<slug>`` and parse coverbox crew credits.

        :param str slug: Film slug.
        :rtype: list[CrewEntry]
        """
        html = self._sheet_html(slug)
        return parse_crew_html(html)

    def list_cast(self, slug: str) -> list[CastEntry]:
        """GET ``/filmek/<slug>`` and parse Szereplők rows.

        :param str slug: Film slug.
        :rtype: list[CastEntry]
        """
        html = self._sheet_html(slug)
        return parse_cast_html(html)

    def fetch_contribution(self, contribution_id: int) -> ContributionSnapshot:
        """GET ``/kozremukodesek/<id>`` and parse the contribution page.

        :param int contribution_id: Snitt contribution id.
        :rtype: ContributionSnapshot
        """
        response = self._client.get(f"/kozremukodesek/{contribution_id}")
        response.raise_for_status()
        landed = urlparse(str(response.url)).path.rstrip("/")
        if landed != f"/kozremukodesek/{contribution_id}":
            raise SnittClientError(
                f"Contribution {contribution_id} did not land on /kozremukodesek/{contribution_id}; final URL is {response.url}."
            )
        snapshot = parse_contribution_html(response.text, contribution_id=contribution_id)
        if not snapshot.role:
            raise SnittClientError(f"No contribution role heading for id={contribution_id}.")
        return snapshot

    def fetch_artist(self, slug: str) -> ArtistSnapshot:
        """GET ``/muveszek/<slug>`` and parse the artist page.

        :param str slug: Artist slug.
        :rtype: ArtistSnapshot
        """
        response = self._client.get(f"/muveszek/{slug}")
        response.raise_for_status()
        landed = urlparse(str(response.url)).path.rstrip("/")
        if landed != f"/muveszek/{slug}":
            raise SnittClientError(f"Artist {slug!r} did not land on /muveszek/{slug}; final URL is {response.url}.")
        snapshot = parse_artist_html(response.text, slug=slug)
        if not snapshot.name:
            raise SnittClientError(f"No artist name heading for slug={slug!r}.")
        return snapshot

    def search_artists(self, query: str, *, surname: str | None = None) -> dict[str, list[ArtistSearchHit]]:
        """Search artists via GET ``/kereses?q=`` and the verified authors autocomplete JSON.

        When nobody has exactly this name, the surname is searched too, because Snitt may store the person with another spelling.

        :param str query: Artist name query. Empty is refused: the authors API returns 403 for it.
        :param str | None surname: Surname in ``query``; the first word by default, as Snitt writes Japanese, Korean, and Chinese names.
        :returns: ``search_hits``, ``api_matches``, and ``surname_matches``.
        :rtype: dict[str, list[ArtistSearchHit]]
        """
        stripped = query.strip()
        if not stripped:
            raise SnittClientError("Artist search requires non-empty q (authors API empty/whitespace returns 403).")
        found = self._search_names(stripped)
        surname = (surname or "").strip() or surname_of(stripped, family_first=True)
        matches: list[ArtistSearchHit] = []
        if surname and not any(exact_matches(stripped, hits) for hits in found.values()):
            more = self._search_names(surname)
            matches = surname_matches(stripped, surname, [*more["search_hits"], *more["api_matches"]])
        return {**found, "surname_matches": matches}

    def _search_names(self, query: str) -> dict[str, list[ArtistSearchHit]]:
        search_response = self._client.get("/kereses", params={"q": query})
        search_response.raise_for_status()
        api_response = self._client.get(
            AUTHORS_API,
            params={"q": query},
            headers={"Accept": JSON_ACCEPT, "X-Requested-With": "XMLHttpRequest"},
        )
        api_response.raise_for_status()
        return {
            "search_hits": parse_kereses_artists_html(search_response.text),
            "api_matches": parse_authors_api_payload(api_response.json()),
        }

    def check_artist(self, slug: str, name: str) -> dict[str, Any]:
        """Tell whether adding ``name`` to a sheet uses a stored artist or creates a new one. A wrong new artist page cannot be deleted.

        :param str slug: Film slug. Its nationality tells whether the surname is the first word or the last.
        :param str name: Artist name to add.
        :returns: ``status`` (existing, ambiguous, possible, new, or unknown), ``message``, and ``candidates``.
        :rtype: dict[str, Any]
        """
        try:
            labels = {tag.name for tag in self.fetch_sheet(slug).header_tags}
            surname = surname_of(name, family_first=not FAMILY_FIRST_LABELS.isdisjoint(labels))
            found = self.search_artists(name, surname=surname)
        except (SnittClientError, httpx.HTTPError, ValueError) as exc:
            return {"status": "unknown", "candidates": [], "message": f"The artist search failed, so nobody may be added now: {exc}"}
        exact = max((exact_matches(name, found[source]) for source in ("search_hits", "api_matches")), key=len)
        if len(exact) > 1:
            status, candidates = "ambiguous", exact
            message = f"Snitt has {len(exact)} artist pages named {name!r}. The save cannot choose between them; add this person on the site."
        elif exact:
            status, candidates = "existing", exact
            message = f"Stored Snitt name {plain_name(exact[0].name)!r} matches the requested name."
        elif found["surname_matches"]:
            status, candidates = "possible", found["surname_matches"][:MAX_CANDIDATES]
            shown = ", ".join(f"{hit.name} ({hit.href or hit.artist_id})" for hit in candidates)
            message = (
                f"Nobody on Snitt is named {name!r}, but the surname {surname!r} is there: {shown}. If one of them is this person in another "
                "spelling, use the stored name. Pass confirm_new_artist=true only when the person is really new."
            )
        else:
            status, candidates = "new", []
            message = f"Snitt has no artist named {name!r} and no surname {surname or name!r}, so the save creates a new artist page."
        return {"status": status, "message": message, "candidates": [hit.to_dict() for hit in candidates]}

    def _xhr_get(self, path: str, *, params: dict[str, str] | None = None) -> httpx.Response:
        """GET a modal form with the verified XHR headers.

        :param str path: Request path.
        :param dict[str, str] | None params: Optional query params.
        :rtype: httpx.Response
        """
        response = self._client.get(
            path,
            params=params,
            headers={"Accept": JS_ACCEPT, "X-Requested-With": "XMLHttpRequest"},
        )
        response.raise_for_status()
        landed = urlparse(str(response.url)).path
        if landed.rstrip("/") == "/belepes" or landed.startswith("/belepes"):
            raise SnittClientError(f"GET {path} redirected to login; final URL is {response.url}.")
        return response

    def plan_add_crew(self, slug: str, name: str, job: str) -> CastCrewWritePlan:
        """GET the new-crew form and build a dry-run Hozzáadás plan. Does not POST.

        :param str slug: Film slug.
        :param str name: Artist name in Snitt order.
        :param str job: Crew job; must match a ``contribution[job]`` option, case-insensitive.
        :rtype: CastCrewWritePlan
        """
        stripped_name = name.strip()
        stripped_job = job.strip()
        if not stripped_name or not stripped_job:
            raise SnittClientError("plan-add-crew requires non-empty name and job.")
        response = self._xhr_get(f"/filmek/{slug}/kozremukodesek/uj", params={"contribution[is_crew]": "true"})
        try:
            parsed = parse_contribution_form_html(response.text, slug=slug, crew=True)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc
        job_value = next((choice for choice in parsed.job_choices if choice.casefold() == stripped_job.casefold()), None)
        if job_value is None:
            raise SnittClientError(f"Unknown crew job {stripped_job!r}. Form choices: {', '.join(parsed.job_choices)}.")
        fields = dict(parsed.fields)
        fields["contribution[name]"] = stripped_name
        fields["contribution[job]"] = job_value
        existing = self.list_crew(slug)
        already = any(row.name.casefold() == stripped_name.casefold() and row.role.casefold() == job_value.casefold() for row in existing)
        artist = self.check_artist(slug, stripped_name)
        notes = [*parsed.notes, *self._artist_notes(stripped_name, artist)]
        if already:
            notes.append("Matching crew name and job already on the sheet; do not add a duplicate blindly.")
        return CastCrewWritePlan(
            kind=parsed.kind, method=parsed.method, path=parsed.path, fields=fields, form_get_path=parsed.form_get_path,
            apply_allowed=False, already_present=already, slug=slug, job_choices=parsed.job_choices, notes=tuple(notes),
            artist=artist,
        )

    def plan_delete_crew(self, slug: str, contribution_id: int) -> DeletePlan:
        """GET the crew edit page and build a dry-run Törlés plan. Does not POST.

        Verified sample: GET ``/kozremukodesek/<id>/szerkesztes`` shows ``a.button.alert.delete_inplace`` href ``/kozremukodesek/<id>``.
        Confirm text is ``Biztosan törlöd?``. Captured request is POST ``/kozremukodesek/<id>`` body ``_method=delete``. CSRF comes from
        the sheet page meta and is not stored.

        :param str slug: Film slug whose crew list must contain the contribution.
        :param int contribution_id: Crew contribution id from ``list_crew``.
        :rtype: DeletePlan
        """
        if contribution_id <= 0:
            raise SnittClientError("contribution_id must be a positive integer.")
        crew = self.list_crew(slug)
        match = next((row for row in crew if row.contribution_id == contribution_id), None)
        if match is None:
            raise SnittClientError(f"Contribution {contribution_id} is not on the crew list of {slug}.")
        edit_path = f"/kozremukodesek/{contribution_id}/szerkesztes"
        response = self._xhr_get(edit_path)
        landed = urlparse(str(response.url)).path.rstrip("/")
        if landed != edit_path:
            raise SnittClientError(f"Crew edit GET {edit_path} landed on {response.url}.")
        html = response.text
        expected_href = f"/kozremukodesek/{contribution_id}"
        sampled_control = f'class="button alert delete_inplace" href="{expected_href}"'
        if sampled_control not in html or "Törlés" not in html:
            raise SnittClientError(f"Crew edit page for {contribution_id} does not show the sampled Törlés control.")
        return DeletePlan(
            kind="delete_crew", resource_id=contribution_id, method="POST", path=expected_href,
            fields={"_method": "delete"}, slug=slug, notes=(
                f"Verified UI: GET {edit_path} → Törlés a.delete_inplace.", f"Browser confirm text: {CREW_DELETE_CONFIRM}",
                "POST /kozremukodesek/<id> with _method=delete, XHR headers, and X-CSRF-Token from the page.",
                "Delete only that contribution id, then re-fetch the sheet crew list.", f"Dry-run row: {match.role} {match.name}.",
            ),
        )

    def apply_delete_crew(self, plan: DeletePlan, allow_save: bool = False) -> SaveResult:
        """POST the sampled crew Törlés only when allow_save is True, then re-fetch the crew list.

        Verified sample: POST ``/kozremukodesek/<id>`` with body ``_method=delete``. Headers are JavaScript Accept and ``X-Requested-With:
        XMLHttpRequest``, sheet ``csrf-token`` meta as ``X-CSRF-Token``. Token is not stored on the result. Success body fades out
        and removes ``.contribution_<id>``.

        :param DeletePlan plan: Dry-run plan from ``plan_delete_crew``.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        if plan.kind != "delete_crew" or plan.method != "POST" or not plan.slug:
            raise SnittClientError("apply-delete-crew requires a delete_crew POST plan.")
        expected_path = f"/kozremukodesek/{plan.resource_id}"
        if plan.path != expected_path or plan.fields != {"_method": "delete"}:
            raise SnittClientError("Crew delete plan differs from the sampled Törlés request.")
        crew_before = self.list_crew(plan.slug)
        before_ids = {row.contribution_id for row in crew_before if row.contribution_id is not None}
        if plan.resource_id not in before_ids:
            raise SnittClientError(f"Contribution {plan.resource_id} is not on the crew list of {plan.slug}.")
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(plan.path, data=plan.fields, headers=self._write_headers(snapshot.csrf_token))
        body = response.text
        crew_after = self.list_crew(plan.slug) if response.status_code == 200 else []
        after_ids = {row.contribution_id for row in crew_after if row.contribution_id is not None}
        still_present = plan.resource_id in after_ids
        expected_body = (
            f"$('.contribution_{plan.resource_id}').fadeOut(500, function(){{"
            f"$('.contribution_{plan.resource_id}').remove()}});"
        )
        others_kept = after_ids == (before_ids - {plan.resource_id})
        verified = response.status_code == 200 and body.strip() == expected_body and not still_present and others_kept
        return SaveResult(
            ok=verified, status_code=response.status_code, response_content_type=response.headers.get("content-type"),
            response_body=body[:4000], verified=verified if response.status_code == 200 else None, verify_details={
                "crew": [row.to_dict() for row in crew_after], "deleted_contribution_id": plan.resource_id,
                "still_present": still_present, "other_crew_ids_kept": others_kept,
            },
        )

    def apply_add_crew(self, plan: CastCrewWritePlan, allow_save: bool = False, *, confirm_new_artist: bool = False) -> SaveResult:
        """POST the sampled crew Hozzáadás only when allow_save is True, then re-fetch the crew list.

        Verified sample: POST ``/filmek/<slug>/kozremukodesek`` with ``utf8``, ``contribution[is_crew]=1``, ``contribution[name]``,
        ``contribution[job]``, and ``commit=Hozzáadás``. Headers are JavaScript Accept, ``X-Requested-With: XMLHttpRequest``, and the
        sheet ``csrf-token`` meta as ``X-CSRF-Token``. The token is not stored on the result.

        :param CastCrewWritePlan plan: Dry-run plan from ``plan_add_crew``.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :param bool confirm_new_artist: The caller made sure that nobody in the plan's ``artist`` candidates is this person.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        if plan.kind != "add_crew" or plan.method != "post" or not plan.slug:
            raise SnittClientError("apply-add-crew requires an add_crew POST plan.")
        if plan.already_present:
            raise SnittClientError("Refusing save: matching crew name and job already on the sheet.")
        if problem := artist_problem(plan.artist, confirm_new_artist=confirm_new_artist):
            raise SnittClientError(f"Refusing save: {problem}")
        expected_path = f"/filmek/{plan.slug}/kozremukodesek"
        if plan.path != expected_path:
            raise SnittClientError(f"Crew POST path {plan.path!r} differs from sampled path {expected_path!r}.")
        if tuple(plan.fields) != CREW_POST_FIELDS:
            raise SnittClientError(f"Crew POST fields {tuple(plan.fields)!r} differ from the sampled field names.")
        if (
            plan.fields.get("utf8") != "✓"
            or plan.fields.get("contribution[is_crew]") != "1"
            or plan.fields.get("commit") != "Hozzáadás"
            or not plan.fields.get("contribution[name]")
            or not plan.fields.get("contribution[job]")
        ):
            raise SnittClientError("Crew POST field values differ from the sampled Hozzáadás form.")
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(plan.path, data=plan.fields, headers=self._write_headers(snapshot.csrf_token))
        body = response.text
        crew_after = self.list_crew(plan.slug) if response.status_code == 200 else []
        name = plan.fields["contribution[name]"]
        job = plan.fields["contribution[job]"]
        matched = [row for row in crew_after if row.name.casefold() == name.casefold() and row.role.casefold() == job.casefold()]
        verified = response.status_code == 200 and body.strip() == CREW_HOZZAADAS_OK and bool(matched)
        return SaveResult(
            ok=verified,
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified if response.status_code == 200 else None,
            verify_details={
                "crew": [row.to_dict() for row in crew_after],
                "matched": [row.to_dict() for row in matched],
            },
        )

    def plan_add_cast(self, slug: str, name: str, role: str) -> CastCrewWritePlan:
        """GET the single new-cast form and build a dry-run Hozzáadás plan. Does not POST.

        :param str slug: Film slug.
        :param str name: Actor name in Snitt order.
        :param str role: Role text, including ``(hang)`` when the help requires it.
        :rtype: CastCrewWritePlan
        """
        stripped_name = name.strip()
        stripped_role = role.strip()
        if not stripped_name or not stripped_role:
            raise SnittClientError("plan-add-cast requires non-empty name and role.")
        response = self._xhr_get(f"/filmek/{slug}/kozremukodesek/uj")
        try:
            parsed = parse_contribution_form_html(response.text, slug=slug, crew=False)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc
        fields = dict(parsed.fields)
        fields["contribution[name]"] = stripped_name
        fields["contribution[role]"] = stripped_role
        existing = self.list_cast(slug)
        own_rows = [row for row in existing if row.actor_name.casefold() == stripped_name.casefold()]
        without_role = [row for row in own_rows if not row.role]
        already = bool(without_role) or any(row.role.casefold() == stripped_role.casefold() for row in own_rows)
        notes = list(parsed.notes)
        artist = self.check_artist(slug, stripped_name)
        notes.extend(self._artist_notes(stripped_name, artist))
        if without_role:
            notes.append(
                f"{stripped_name} is already on the sheet without a role (contribution {without_role[0].contribution_id}). A new row would "
                "be a duplicate. Fill in the role on that row instead (snitt_plan_edit_cast with role)."
            )
        elif own_rows and not already:
            shown = ", ".join(f"{row.role!r} ({row.contribution_id})" for row in own_rows)
            notes.append(f"{stripped_name} already has another role on the sheet: {shown}. Add this one only when both roles are real.")
        if "(hang)" not in stripped_role.casefold():
            notes.append("Help: a voice-only anime role is written with (hang) after the role. The plan keeps the role text given.")
        if already and not without_role:
            notes.append("Matching cast name and role already on the sheet; do not add a duplicate blindly.")
        fields.pop("authenticity_token", None)
        return CastCrewWritePlan(
            kind=parsed.kind, method=parsed.method, path=parsed.path, fields=fields, form_get_path=parsed.form_get_path,
            apply_allowed=False, already_present=already, slug=slug, notes=tuple(notes), artist=artist,
        )

    @staticmethod
    def _artist_notes(name: str, artist: dict[str, Any]) -> list[str]:
        """Return the plan notes about the name. Stored Snitt order wins."""
        notes = [artist["message"]]
        if artist["status"] != "existing":
            if "," in name:
                notes.append("The requested name contains a comma. A new artist name has no comma.")
            notes.append("A new Japanese, Korean, or Chinese name is written family name first.")
        return notes

    def _cast_row(self, slug: str, contribution_id: int) -> CastEntry:
        """Return the cast row for ``contribution_id`` on ``slug``, or raise when that id is not a cast row there.

        :param str slug: Film slug.
        :param int contribution_id: Contribution id from ``list_cast``.
        :rtype: CastEntry
        """
        if contribution_id <= 0:
            raise SnittClientError("contribution_id must be a positive integer.")
        match = next((row for row in self.list_cast(slug) if row.contribution_id == contribution_id), None)
        if match is None:
            raise SnittClientError(f"Contribution {contribution_id} is not on the cast list of {slug}.")
        return match

    def _cast_modal_html(self, path: str) -> str | None:
        """GET a cast modal. A failed GET means that page is absent, not a command error.

        :param str path: Modal path.
        :rtype: str | None
        """
        try:
            response = self._xhr_get(path)
        except (SnittClientError, httpx.HTTPError):
            return None
        return response.text

    def _cast_gear_form(self, slug: str, contribution_id: int) -> tuple[str | None, str | None]:
        """Read the cast-row gear href from the sheet and GET that modal. A missing gear is not a command error.

        :param str slug: Film slug.
        :param int contribution_id: Cast contribution id.
        :rtype: tuple[str | None, str | None]
        """
        response = self._client.get(f"/filmek/{slug}")
        response.raise_for_status()
        self.require_sheet_resource(slug, response)
        href = parse_cast_gear_href(response.text, contribution_id) or ""
        if not href.startswith(f"/kozremukodesek/{contribution_id}/"):
            return None, None
        return href, self._cast_modal_html(href)

    def plan_edit_cast(
        self, slug: str, contribution_id: int, *, name: str | None = None, role: str | None = None, voice: str | None = None,
        episodes_pattern: str | None = None,
    ) -> CastEditPlan:
        """GET the cast-row gear form and plan only the fields that are still on that form. Does not POST.

        The gear is the sheet link ``a[title=Menü]`` on the cast row. On the live Joshikou sample row the gear href is this own path
        ``/kozremukodesek/<id>/szerkesztes``. The form title is Közreműködés szerkesztése. A requested field with no input on that form
        is listed in ``not_editable_fields``. The plan does not submit Mentés or hibajavitas.

        :param str slug: Film slug whose cast list must contain the contribution.
        :param int contribution_id: Cast contribution id.
        :param str | None name: Requested actor name, planned only when a name input is on a fetched form.
        :param str | None role: Requested role, planned only when a role input is on a fetched form.
        :param str | None voice: Requested Hungarian voice, planned only when ``contribution[voice_author_tokens]`` is on the form.
        :param str | None episodes_pattern: Requested episodes pattern, planned only when that textarea is on the form.
        :rtype: CastEditPlan
        """
        requested = {
            key: value.strip()
            for key, value in (
                ("name", name or ""), ("role", role or ""), ("voice", voice or ""), ("episodes_pattern", episodes_pattern or ""),
            )
            if value and value.strip()
        }
        if not requested:
            raise SnittClientError("plan-edit-cast requires at least one of name, role, voice, or episodes_pattern.")
        row = self._cast_row(slug, contribution_id)
        gear_path, html = self._cast_gear_form(slug, contribution_id)
        editable: list[str] = []
        blocked: list[str] = []
        planned: dict[str, str] = {}
        notes = [
            "Dry-run only. A requested field missing from the live cast form is not editable, not a command error.",
            "The plan does not submit Mentés or hibajavitas.",
            "Apply POSTs the sampled gear Mentés only when allow_save is true, and only a role change.",
        ]
        if gear_path is None:
            notes.append("The cast row has no Menü gear, so no edit form was opened.")
            html = ""
        else:
            notes.append(f"The cast row gear opens GET {gear_path}.")
            html = html or ""
        if html and CAST_EDIT_REDIRECT in html:
            notes.append(f"GET {gear_path} returned the homepage redirect script and no cast edit form.")
            html = ""
        if html and "commit" in html and "Mentés" in html:
            notes.append("The gear form has commit=Mentés.")
        if (gear_path or "").endswith("/edit_voices") and "role" in requested and not row.role:
            notes.append("This fills in the empty role of another user's row. Snitt locks the role after that, so check the spelling first.")
        field_for = {
            "name": "contribution[author_id]",
            "role": "contribution[role]",
            "voice": "contribution[voice_author_tokens]",
            "episodes_pattern": "contribution[episodes_pattern]",
        }
        for key, value in requested.items():
            form_name = field_for[key]
            if f'name="{form_name}"' not in html and f"name='{form_name}'" not in html:
                blocked.append(key)
                notes.append(f"{key} is not editable: no {form_name} input is on the gear form.")
                continue
            editable.append(key)
            if key == "voice":
                planned[form_name] = ""
                notes.append(
                    f"Voice {value!r} is on the Mentés form. contribution[voice_author_tokens] POST encoding is unknown without a "
                    "Mentés sample, so the planned token stays empty."
                )
            elif key == "name":
                planned[form_name] = ""
                notes.append(
                    f"Name {value!r} is edited through contribution[author_id]. The planned author id stays empty until a Mentés sample "
                    "shows how the form posts that field."
                )
            else:
                planned[form_name] = value
        return CastEditPlan(
            kind="edit_cast", slug=slug, contribution_id=contribution_id, actor_name=row.actor_name, role=row.role,
            requested=requested, editable_fields=tuple(editable), not_editable_fields=tuple(blocked), planned_fields=planned,
            apply_allowed=False, notes=tuple(notes),
        )

    def apply_edit_cast(self, plan: CastEditPlan, allow_save: bool = False) -> SaveResult:
        """POST the sampled cast gear Mentés only when allow_save is True, then re-read the role.

        Verified sample: POST ``/kozremukodesek/<id>`` sends ``utf8``, ``_method=patch``, ``contribution[author_id]``, and the current
        ``contribution[role]``, empty ``contribution[voice_author_tokens]``, ``contribution[is_main]=0``, empty ``contribution[note]``,
        empty ``contribution[episodes_pattern]``, and ``commit=Mentés``. Success body is ``modalbox.reloadParent()``. A requested name,
        voice, or episodes change is refused because that Mentés was not sampled. The episode form is not posted. When the gear opens
        ``edit_voices``, only an empty role can be filled in.

        :param CastEditPlan plan: Dry-run plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        if plan.kind != "edit_cast" or not plan.slug:
            raise SnittClientError("apply-edit-cast requires an edit_cast plan.")
        if plan.not_editable_fields:
            raise SnittClientError("apply-edit-cast refuses a field that is not on the gear form.")
        extra = [key for key in plan.requested if key != "role"]
        if extra or "role" not in plan.requested:
            raise SnittClientError(CAST_EDIT_APPLY_REFUSED)
        row = self._cast_row(plan.slug, plan.contribution_id)
        gear_path, html = self._cast_gear_form(plan.slug, plan.contribution_id)
        if gear_path is None or not html:
            raise SnittClientError("Cast row has no Menü gear form to Mentés.")
        if gear_path == f"/kozremukodesek/{plan.contribution_id}/edit_voices":
            return self._save_missing_role(plan, row, html)
        try:
            fields = parse_cast_edit_form_fields(html, contribution_id=plan.contribution_id)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc
        if tuple(fields) != CAST_EDIT_POST_FIELDS:
            raise SnittClientError(f"Cast Mentés fields {tuple(fields)!r} differ from the sampled field names.")
        if (
            fields.get("utf8") != "✓"
            or fields.get("_method") != "patch"
            or fields.get("commit") != "Mentés"
            or fields.get("contribution[is_main]") != "0"
            or fields.get("contribution[voice_author_tokens]")
            or fields.get("contribution[note]")
            or fields.get("contribution[episodes_pattern]")
            or not fields.get("contribution[author_id]")
        ):
            raise SnittClientError("Cast Mentés field values differ from the sampled gear form.")
        fields["contribution[role]"] = plan.requested["role"]
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        path = f"/kozremukodesek/{plan.contribution_id}"
        response = self._client.post(path, data=fields, headers=self._write_headers(snapshot.csrf_token))
        body = response.text
        _gear_path, after_html = self._cast_gear_form(plan.slug, plan.contribution_id)
        after_fields = parse_cast_edit_form_fields(after_html or "", contribution_id=plan.contribution_id) if after_html else {}
        cast_after = self.list_cast(plan.slug) if response.status_code == 200 else []
        matched = [item for item in cast_after if item.contribution_id == plan.contribution_id]
        verified = (
            response.status_code == 200
            and body.strip() == CAST_EDIT_OK
            and after_fields.get("contribution[role]") == plan.requested["role"]
            and bool(matched)
            and matched[0].actor_name == row.actor_name
        )
        return SaveResult(
            ok=verified, status_code=response.status_code, response_content_type=response.headers.get("content-type"),
            response_body=body[:4000], verified=verified if response.status_code == 200 else None, verify_details={
                "cast": [item.to_dict() for item in cast_after], "role": after_fields.get("contribution[role]"),
                "contribution_id": plan.contribution_id,
            },
        )

    def _save_missing_role(self, plan: CastEditPlan, row: CastEntry, html: str) -> SaveResult:
        """POST the edit-voices popup with a role for a cast row that has none, then verify on the cast list.

        The form was read live on 2026-12-28: it posts to ``/kozremukodesek/<id>/update_voices`` with ``_method=patch``.

        :param CastEditPlan plan: Role plan already checked by ``apply_edit_cast``.
        :param CastEntry row: Current cast row.
        :param str html: Edit-voices popup HTML.
        :rtype: SaveResult
        """
        if row.role:
            raise SnittClientError(f"Contribution {plan.contribution_id} already has the role {row.role!r}.")
        try:
            fields = parse_missing_role_form_fields(html, contribution_id=plan.contribution_id)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc
        if tuple(fields) != CAST_MISSING_ROLE_POST_FIELDS or fields["_method"] != "patch":
            raise SnittClientError(f"The Szerep form changed: fields {tuple(fields)!r}.")
        fields["contribution[role]"] = plan.requested["role"]
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        path = f"/kozremukodesek/{plan.contribution_id}/update_voices"
        response = self._client.post(path, data=fields, headers=self._write_headers(snapshot.csrf_token))
        verified = None
        details: dict[str, Any] = {"contribution_id": plan.contribution_id}
        if response.status_code == 200:
            after = next((item for item in self.list_cast(plan.slug) if item.contribution_id == plan.contribution_id), None)
            verified = after is not None and after.role == plan.requested["role"] and after.actor_name == row.actor_name
            details["row_after"] = after.to_dict() if after else None
        return SaveResult(
            ok=bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=response.text[:4000],
            verified=verified,
            verify_details=details,
        )

    def plan_delete_cast(self, slug: str, contribution_id: int) -> CastDeletePlan:
        """GET the cast-row gear form and report whether that form shows the Törlés control. Does not POST.

        The gear is the sheet link ``a[title=Menü]`` on the cast row. On the live Joshikou sample row the gear form shows this own
        control ``a.button.alert.delete_inplace`` with href ``/kozremukodesek/<id>`` and the text Törlés. The sampled request is POST
        that href with body ``_method=delete``. When that control is absent, ``delete_available`` is false and the path stays empty.

        :param str slug: Film slug whose cast list must contain the contribution.
        :param int contribution_id: Cast contribution id.
        :rtype: CastDeletePlan
        """
        row = self._cast_row(slug, contribution_id)
        gear_path, html = self._cast_gear_form(slug, contribution_id)
        expected_href = f"/kozremukodesek/{contribution_id}"
        notes = [
            f"Dry-run row: {row.actor_name} / {row.role}.",
            "The plan does not submit Törlés or hibajavitas.",
            f"The sampled browser confirm text is {CAST_DELETE_CONFIRM}",
            "Apply POSTs the sampled Törlés only when allow_save is true.",
        ]
        html = html or ""
        if gear_path is None:
            notes.append("The cast row has no Menü gear, so no edit form was opened.")
        else:
            notes.append(f"The cast row gear opens GET {gear_path}.")
        if html and CAST_EDIT_REDIRECT in html:
            notes.append(f"GET {gear_path} returned the homepage redirect script and no Törlés control.")
            html = ""
        found = bool(html) and f'href="{expected_href}"' in html and "delete_inplace" in html and "Törlés" in html
        if not found:
            notes.append("No Törlés control is on the gear form. Delete is not available for this row.")
            return CastDeletePlan(
                kind="delete_cast", slug=slug, contribution_id=contribution_id, actor_name=row.actor_name, role=row.role,
                delete_available=False, method="", path="", fields={}, apply_allowed=False, notes=tuple(notes),
            )
        notes.append(f"The gear form shows Törlés a.delete_inplace href {expected_href}.")
        notes.append("Sampled request: POST that href with body _method=delete.")
        return CastDeletePlan(
            kind="delete_cast", slug=slug, contribution_id=contribution_id, actor_name=row.actor_name, role=row.role,
            delete_available=True, method="POST", path=expected_href, fields={"_method": "delete"}, apply_allowed=False,
            notes=tuple(notes),
        )

    def apply_delete_cast(self, plan: CastDeletePlan, allow_save: bool = False) -> SaveResult:
        """POST the sampled cast Törlés only when allow_save is True, then re-fetch the cast list.

        Verified sample: the gear form Törlés asks ``Biztosan törlöd?``, then POST ``/kozremukodesek/<id>`` with body ``_method=delete``.
        Headers are JavaScript Accept, ``X-Requested-With: XMLHttpRequest``, and the sheet ``csrf-token`` meta as ``X-CSRF-Token``.
        Success body fades out and removes ``.contribution_<id>``.

        :param CastDeletePlan plan: Dry-run plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        if plan.kind != "delete_cast" or not plan.slug or not plan.delete_available:
            raise SnittClientError(CAST_DELETE_APPLY_REFUSED)
        expected_path = f"/kozremukodesek/{plan.contribution_id}"
        if plan.method != "POST" or plan.path != expected_path or plan.fields != {"_method": "delete"}:
            raise SnittClientError("Cast delete plan differs from the sampled Törlés request.")
        cast_before = self.list_cast(plan.slug)
        before_ids = {row.contribution_id for row in cast_before if row.contribution_id is not None}
        if plan.contribution_id not in before_ids:
            raise SnittClientError(f"Contribution {plan.contribution_id} is not on the cast list of {plan.slug}.")
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(plan.path, data=plan.fields, headers=self._write_headers(snapshot.csrf_token))
        body = response.text
        cast_after = self.list_cast(plan.slug) if response.status_code == 200 else []
        after_ids = {row.contribution_id for row in cast_after if row.contribution_id is not None}
        still_present = plan.contribution_id in after_ids
        expected_body = (
            f"$('.contribution_{plan.contribution_id}').fadeOut(500, function(){{"
            f"$('.contribution_{plan.contribution_id}').remove()}});"
        )
        others_kept = after_ids == (before_ids - {plan.contribution_id})
        verified = response.status_code == 200 and body.strip() == expected_body and not still_present and others_kept
        return SaveResult(
            ok=verified, status_code=response.status_code, response_content_type=response.headers.get("content-type"),
            response_body=body[:4000], verified=verified if response.status_code == 200 else None, verify_details={
                "cast": [row.to_dict() for row in cast_after], "deleted_contribution_id": plan.contribution_id,
                "still_present": still_present, "other_cast_ids_kept": others_kept,
            },
        )

    def apply_add_cast(self, plan: CastCrewWritePlan, allow_save: bool = False, *, confirm_new_artist: bool = False) -> SaveResult:
        """POST the sampled cast Hozzáadás only when allow_save is True, then re-fetch the cast list.

        Verified sample: POST ``/filmek/<slug>/kozremukodesek`` with ``utf8``, ``contribution[is_crew]=0``, ``contribution[name]``,
        ``contribution[role]``, and ``commit=Hozzáadás``. Headers are JavaScript Accept, ``X-Requested-With: XMLHttpRequest``, and the
        sheet ``csrf-token`` meta as ``X-CSRF-Token``. The token is not stored on the result. Success body is ``modalbox.reloadParent()``.

        :param CastCrewWritePlan plan: Dry-run plan from ``plan_add_cast``.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :param bool confirm_new_artist: The caller made sure that nobody in the plan's ``artist`` candidates is this person.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        if plan.kind != "add_cast" or plan.method != "post" or not plan.slug:
            raise SnittClientError("apply-add-cast requires an add_cast POST plan.")
        if plan.already_present:
            raise SnittClientError("Refusing save: the actor is already on the sheet with this role or without a role.")
        if problem := artist_problem(plan.artist, confirm_new_artist=confirm_new_artist):
            raise SnittClientError(f"Refusing save: {problem}")
        expected_path = f"/filmek/{plan.slug}/kozremukodesek"
        if plan.path != expected_path:
            raise SnittClientError(f"Cast POST path {plan.path!r} differs from sampled path {expected_path!r}.")
        if tuple(plan.fields) != CAST_POST_FIELDS:
            raise SnittClientError(f"Cast POST fields {tuple(plan.fields)!r} differ from the sampled field names.")
        if (
            plan.fields.get("utf8") != "✓"
            or plan.fields.get("contribution[is_crew]") != "0"
            or plan.fields.get("commit") != "Hozzáadás"
            or not plan.fields.get("contribution[name]")
            or not plan.fields.get("contribution[role]")
        ):
            raise SnittClientError("Cast POST field values differ from the sampled Hozzáadás form.")
        snapshot = self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(plan.path, data=plan.fields, headers=self._write_headers(snapshot.csrf_token))
        body = response.text
        cast_after = self.list_cast(plan.slug) if response.status_code == 200 else []
        name = plan.fields["contribution[name]"]
        role = plan.fields["contribution[role]"]
        matched = [
            row for row in cast_after if row.actor_name.casefold() == name.casefold() and row.role.casefold() == role.casefold()
        ]
        verified = response.status_code == 200 and body.strip() == CAST_HOZZAADAS_OK and bool(matched)
        return SaveResult(
            ok=verified,
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified if response.status_code == 200 else None,
            verify_details={
                "cast": [row.to_dict() for row in cast_after],
                "matched": [row.to_dict() for row in matched],
            },
        )

    def plan_set_cast_voices(self, contribution_id: int, voices: list[str]) -> CastCrewWritePlan:
        """GET the voices form and resolve artist ids. Leaves the token field empty because encoding is unknown.

        :param int contribution_id: Contribution id.
        :param list[str] voices: Hungarian voice names to look up.
        :rtype: CastCrewWritePlan
        """
        names = [item.strip() for item in voices if item.strip()]
        if not names:
            raise SnittClientError("plan-set-cast-voices requires at least one non-empty voice name.")
        response = self._xhr_get(f"/kozremukodesek/{contribution_id}/edit_voices")
        try:
            parsed = parse_edit_voices_form_html(response.text, contribution_id=contribution_id)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc
        notes = list(parsed.notes)
        for voice in names:
            found = self._search_names(voice)
            matches = found["api_matches"]
            if len(matches) != 1:
                notes.append(f"Voice {voice!r} matched {len(matches)} authors API rows; plan stops short of a token value.")
            else:
                notes.append(f"Voice {voice!r} authors API id {matches[0].artist_id}; token encoding still unknown.")
        return CastCrewWritePlan(
            kind=parsed.kind, method=parsed.method, path=parsed.path, fields=dict(parsed.fields),
            form_get_path=parsed.form_get_path, apply_allowed=False, contribution_id=contribution_id, notes=tuple(notes),
        )

    def apply_set_cast_voices(self, plan: CastCrewWritePlan, allow_save: bool = False) -> SaveResult:
        """Refuse voices Mentés until a sanitized sample exists.

        :param CastCrewWritePlan plan: Dry-run plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        raise SnittClientError(VOICES_APPLY_REFUSED)

    def plan_set_main_cast(self, slug: str, contribution_id: int) -> CastCrewWritePlan:
        """GET the main-cast page and plan the observed ``set_main`` PATCH. Does not PATCH.

        :param str slug: Film slug.
        :param int contribution_id: Contribution id that must appear on the page.
        :rtype: CastCrewWritePlan
        """
        response = self._client.get(f"/filmek/{slug}/fobb-szereplok-megadasa")
        response.raise_for_status()
        self.require_sheet_resource(slug, response)
        rows = parse_main_cast_form_html(response.text, slug=slug)
        match = next((row for row in rows if row["contribution_id"] == contribution_id), None)
        if match is None:
            raise SnittClientError(f"Contribution {contribution_id} has no set_main link on /filmek/{slug}/fobb-szereplok-megadasa.")
        return CastCrewWritePlan(
            kind="set_main_cast",
            method=str(match["method"]),
            path=str(match["path"]),
            fields={},
            form_get_path=f"/filmek/{slug}/fobb-szereplok-megadasa",
            apply_allowed=False,
            slug=slug,
            contribution_id=contribution_id,
            notes=("Dry-run only. Apply refuses until a sanitized set_main sample exists.", str(match["text"])),
        )

    def apply_set_main_cast(self, plan: CastCrewWritePlan, allow_save: bool = False) -> SaveResult:
        """Refuse set_main until a sanitized sample exists.

        :param CastCrewWritePlan plan: Dry-run plan.
        :param bool allow_save: Explicit write gate; False refuses the PATCH.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        raise SnittClientError(MAIN_CAST_APPLY_REFUSED)

    def plan_set_cast_episodes(self, contribution_id: int, pattern: str) -> CastCrewWritePlan:
        """GET the episodes form and build a dry-run Mentés plan. Does not POST.

        :param int contribution_id: Contribution id.
        :param str pattern: ``contribution[episodes_pattern]`` text.
        :rtype: CastCrewWritePlan
        """
        stripped = pattern.strip()
        if not stripped:
            raise SnittClientError("plan-set-cast-episodes requires a non-empty pattern.")
        response = self._xhr_get(f"/kozremukodesek/{contribution_id}/edit_episodes")
        try:
            parsed = parse_edit_episodes_form_html(response.text, contribution_id=contribution_id)
        except ValueError as exc:
            raise SnittClientError(str(exc)) from exc
        fields = dict(parsed.fields)
        fields["contribution[episodes_pattern]"] = stripped
        return CastCrewWritePlan(
            kind=parsed.kind, method=parsed.method, path=parsed.path, fields=fields, form_get_path=parsed.form_get_path,
            apply_allowed=False, contribution_id=contribution_id, notes=parsed.notes,
        )

    def apply_set_cast_episodes(self, plan: CastCrewWritePlan, allow_save: bool = False) -> SaveResult:
        """Refuse episodes Mentés until a sanitized sample exists.

        :param CastCrewWritePlan plan: Dry-run plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        raise SnittClientError(EPISODES_APPLY_REFUSED)

    def apply_add_cast_mass(self, slug: str, allow_save: bool = False) -> SaveResult:
        """Refuse mass cast Mentés while ``#fields`` row names are unknown.

        :param str slug: Film slug.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing write without allow_save=true")
        response = self._client.get(f"/filmek/{slug}/mass_actors_form")
        response.raise_for_status()
        self.require_sheet_resource(slug, response)
        names = mass_actors_field_names(response.text)
        if not names:
            raise SnittClientError(MASS_CAST_APPLY_REFUSED)
        raise SnittClientError(MASS_CAST_APPLY_REFUSED)

    def fetch_episode(self, episode_id: int) -> EpisodeFormSnapshot:
        """GET ``/epizodok/<id>/szerkesztes`` (XHR modal) and parse editable fields.

        :param int episode_id: Snitt episode id.
        :rtype: EpisodeFormSnapshot
        """
        response = self._client.get(
            f"/epizodok/{episode_id}/szerkesztes",
            headers={
                "Accept": JS_ACCEPT,
                "X-Requested-With": "XMLHttpRequest",
            },
        )
        response.raise_for_status()
        form = parse_episode_edit_form(response.text, episode_id=episode_id)
        if form is None:
            raise SnittClientError(f"No edit_episode form for episode_id={episode_id}.")
        return form

    def _check_original_title(self, episode_id: int, original_title: str | None, asian: bool | None) -> list[str]:
        """Refuse an ``Eredeti cím`` in the wrong form, because the field locks after the save.

        :param int episode_id: Snitt episode id.
        :param str | None original_title: Requested title.
        :param bool | None asian: Caller's answer, or None to read it from the sheet.
        :returns: Notes for the plan.
        :rtype: list[str]
        """
        if not original_title or not original_title.strip():
            return []
        if not has_non_latin(original_title):
            # The same rule for every sheet, so the sheet is not read.
            return ["Eredeti cím has Latin letters only. That is right only when the original title is in Latin letters, not for a transcription."]
        notes: list[str] = []
        if asian is None:
            slug = self._episode_sheet_slug(episode_id)
            asian = is_asian_sheet(tag.name for tag in self.fetch_sheet(slug).header_tags)
            notes.append(
                f"{slug} counts as {'an Asian' if asian else 'not an Asian'} work by its genres and nationalities. Pass asian to override it."
            )
        if not asian and "(" not in original_title:
            notes.append("Eredeti cím in other than Latin letters: the help asks for the transcription in parentheses when there is a Hungarian title.")
        if problem := validate_original_title(original_title, asian):
            raise SnittClientError(f"Eredeti cím {original_title!r} refused. {problem} {' '.join(notes)}".rstrip())
        return notes

    def _episode_sheet_slug(self, episode_id: int) -> str:
        """Return the slug of the sheet that an episode belongs to, read from the menu of the episode page."""
        response = self._client.get(f"/epizodok/{episode_id}")
        response.raise_for_status()
        slugs = set(re.findall(r'href="/filmek/([^/"?#]+)/(?:ertekelesek|leirasok|linkek|epizodok)"', response.text))
        if len(slugs) != 1:
            raise SnittClientError(f"The sheet of episode {episode_id} could not be read. Pass asian=true or asian=false.")
        return slugs.pop()

    def plan_update_episode(
        self,
        episode_id: int,
        *,
        title: str | None = None,
        english_title: str | None = None,
        original_title: str | None = None,
        written_by: str | None = None,
        directed_by: str | None = None,
        original_air_date: date | str | None = None,
        asian: bool | None = None,
    ) -> EpisodeUpdatePlan:
        """Build a dry-run plan for the episode's Mentés (``_method=patch``).

        The address is the form's own: ``/epizodok/<id>/setup``, or ``/epizodok/<id>`` for an episode that the user may still edit fully.

        Only fields present on the live Mentés form are planned. When English /
        original / air date are already set, Snitt omits those inputs and shows
        hibajavítás links instead — those keys are reported in ``skipped_keys``.

        :param int episode_id: Snitt episode id.
        :param str | None title: Magyar cím (empty string clears when editable).
        :param str | None english_title: Angol cím.
        :param str | None original_title: Eredeti cím, checked with ``validate_original_title``; build it with ``format_original_title``.
        :param str | None written_by: Írta.
        :param str | None directed_by: Rendezte.
        :param date | str | None original_air_date: ``YYYY-MM-DD`` or ``date``.
        :param bool | None asian: Whether the sheet is an Asian work; None reads it from the sheet's genres and nationalities.
        :rtype: EpisodeUpdatePlan
        :raises SnittClientError: If the original title does not have the form that the Snitt help asks for.
        """
        form = self.fetch_episode(episode_id)
        editable = set(form.editable_keys)
        # A locked title is not saved, so its form does not matter here.
        title_notes = self._check_original_title(episode_id, original_title, asian) if "episode[original_title]" in editable else []
        notes = [
            "Verified GET /epizodok/<id>/szerkesztes → POST the form's own address (/epizodok/<id>/setup, or /epizodok/<id> for an "
            "episode the user may still edit fully; _method=patch, commit=Mentés).",
            "Field set depends on whether english/original/air date are already filled.",
            "Írta/Rendezte are optional; MVP focuses on titles + air date.",
            *title_notes,
        ]
        if form.hibajavitas_keys:
            notes.append(
                "Locked fields via hibajavítás: " + ", ".join(form.hibajavitas_keys)
                + " (direct Mentés inputs absent; hibajavitasok/uj currently not automated)."
            )
        requested: dict[str, str | None] = {
            "title": title,
            "english_title": english_title,
            "original_title": original_title,
            "written_by": written_by,
            "directed_by": directed_by,
            "original_air_date": (
                original_air_date.isoformat()
                if isinstance(original_air_date, date)
                else (str(original_air_date) if original_air_date is not None else None)
            ),
        }
        fields: dict[str, str] = {
            "utf8": form.fields.get("utf8", "✓"),
            "_method": form.fields.get("_method", "patch"),
            "commit": form.fields.get("commit", "Mentés"),
        }
        # start from current form values for every episode[*] input so omitted keys keep prior values
        for key, value in form.fields.items():
            if key.startswith("episode["):
                fields[key] = value
        skipped: list[str] = []

        def _apply_text(form_key: str, logical: str, value: str | None) -> None:
            if value is None:
                return
            if form_key not in editable:
                skipped.append(logical)
                return
            fields[form_key] = value

        _apply_text("episode[title]", "title", None if title is None else title)
        _apply_text("episode[english_title]", "english_title", None if english_title is None else english_title)
        _apply_text("episode[original_title]", "original_title", None if original_title is None else original_title)
        _apply_text("episode[written_by]", "written_by", None if written_by is None else written_by)
        _apply_text("episode[directed_by]", "directed_by", None if directed_by is None else directed_by)
        if original_air_date is not None:
            if isinstance(original_air_date, date):
                air = original_air_date
            else:
                try:
                    air = date.fromisoformat(str(original_air_date).strip()[:10])
                except ValueError as exc:
                    raise SnittClientError(f"Invalid original_air_date {original_air_date!r}; use YYYY-MM-DD.") from exc
            date_fields = air_date_to_form_fields(air)
            if "episode[original_air_date(1i)]" not in editable:
                skipped.append("original_air_date")
            else:
                fields.update(date_fields)
        changed = any(
            key.startswith("episode[") and fields.get(key) != form.fields.get(key)
            for key in fields
        )
        if not changed and not skipped:
            notes.append("No field changes requested.")
        if skipped:
            notes.append("Skipped (not on Mentés form): " + ", ".join(skipped))
        return EpisodeUpdatePlan(
            kind="episode_update",
            episode_id=episode_id,
            method="POST",
            path=form.action or f"/epizodok/{episode_id}/setup",
            fields=fields,
            requested=requested,
            skipped_keys=tuple(skipped),
            editable=bool(editable),
            notes=tuple(notes),
        )

    def save_update_episode(
        self,
        plan: EpisodeUpdatePlan,
        *,
        allow_save: bool,
        csrf_token: str | None = None,
        slug: str | None = None,
    ) -> SaveResult:
        """POST an episode update plan only when allow_save is True.

        Nothing is posted when every requested field is locked. When only some are locked, the rest is saved and ``ok`` is False.

        :param EpisodeUpdatePlan plan: Dry-run update plan.
        :param bool allow_save: Explicit write gate.
        :param str | None csrf_token: Optional CSRF from a sheet fetch.
        :param str | None slug: Optional slug to fetch CSRF when token omitted.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if not plan.editable or not any(k.startswith("episode[") for k in plan.fields):
            raise SnittClientError(f"Refusing save: episode {plan.episode_id} has no editable Mentés fields.")
        asked = [key for key, value in plan.requested.items() if value is not None]
        if plan.skipped_keys and not set(asked) - set(plan.skipped_keys):
            raise SnittClientError(
                f"Refusing save: episode {plan.episode_id} has none of the requested fields on the Mentés form, so nothing was "
                f"posted. Locked: {', '.join(plan.skipped_keys)}. A locked field can change only by hibabejelentés."
            )
        token = csrf_token
        if not token and slug:
            token = self.fetch_sheet(slug).csrf_token
        if not token:
            # list page carries csrf-token meta
            list_guess = self._client.get(f"/epizodok/{plan.episode_id}")
            token = parse_sheet_html(list_guess.text, slug="episode-detail").csrf_token
        if not token:
            raise SnittClientError("Missing csrf-token meta; cannot PATCH episode.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {
            "episode_id": plan.episode_id,
            "skipped_keys": list(plan.skipped_keys),
        }
        if response.status_code == 200:
            form_after = self.fetch_episode(plan.episode_id)
            details["editable_keys_after"] = list(form_after.editable_keys)
            checks: list[bool] = []
            mapping = {
                "episode[title]": plan.requested.get("title"),
                "episode[english_title]": plan.requested.get("english_title"),
                "episode[original_title]": plan.requested.get("original_title"),
                "episode[written_by]": plan.requested.get("written_by"),
                "episode[directed_by]": plan.requested.get("directed_by"),
            }
            for form_key, expected in mapping.items():
                if expected is None or form_key not in form_after.fields:
                    continue
                checks.append(form_after.fields.get(form_key) == expected)
                details[form_key] = form_after.fields.get(form_key)
            air_req = plan.requested.get("original_air_date")
            if air_req is not None and "episode[original_air_date(1i)]" in form_after.fields:
                air_after = form_fields_to_air_date(form_after.fields)
                checks.append(air_after.isoformat() == str(air_req)[:10] if air_after else False)
                details["original_air_date"] = air_after.isoformat() if air_after else None
            verified = all(checks) if checks else True
            # A field that nobody asked for must keep the value it had before the save.
            asked_keys = {f"episode[{key}" for key in asked}
            changed = {
                key: {"before": value, "after": form_after.fields[key]}
                for key, value in plan.fields.items()
                if key.startswith("episode[") and key in form_after.fields and form_after.fields[key].strip() != value.strip()
                and re.split(r"[\](]", key)[0] not in asked_keys
            }
            if changed:
                verified = False
                details["unrequested_changes"] = changed
                details["reason"] = f"Fields that were not requested changed in this save: {', '.join(changed)}. Check the episode on Snitt."
        if plan.skipped_keys:
            details["reason"] = (f"{details['reason']} " if details.get("reason") else "") + (
                "These requested fields are locked and were not written: "
                + ", ".join(plan.skipped_keys)
                + ". They can change only by hibabejelentés."
            )
        return SaveResult(
            ok=response.status_code == 200 and bool(verified) and not plan.skipped_keys,
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def plan_update_link(self, link_id: int, title: str, *, url: str | None = None) -> LinkUpdatePlan:
        """Build a dry-run plan to PATCH an existing link title (own links only).

        Verified UI: gear → ``GET /linkek/<id>/szerkesztes`` → ``form.edit_link``
        posts ``PATCH /linkek/<id>`` with ``link[link]``, ``link[title]``,
        ``commit=Mentés``. Other users' links have no edit form (not editable).

        :param int link_id: Snitt link id.
        :param str title: New display title.
        :param str | None url: Optional URL override; default keeps current.
        :rtype: LinkUpdatePlan
        """
        cleaned_title = (title or "").strip()
        if not cleaned_title:
            raise SnittClientError("Link title is empty.")
        response = self._client.get(f"/linkek/{link_id}/szerkesztes")
        response.raise_for_status()
        form = parse_link_edit_form(response.text)
        notes = [
            "Verified GET /linkek/<id>/szerkesztes → PATCH /linkek/<id> (_method=patch).",
            "Only links you added are editable (edit_link form missing otherwise).",
        ]
        if form is None:
            notes.append("No edit_link form — refusing (not owner / not editable).")
            return LinkUpdatePlan(
                kind="link_update",
                link_id=link_id,
                method="POST",
                path=f"/linkek/{link_id}",
                fields={},
                url=(url or "").strip(),
                current_title=None,
                title=cleaned_title,
                editable=False,
                notes=tuple(notes),
            )
        current_url = form["link[link]"]
        resolved_url = (url or "").strip() or current_url
        if not (resolved_url.startswith("http://") or resolved_url.startswith("https://")):
            raise SnittClientError("Link URL must start with http:// or https://.")
        return LinkUpdatePlan(
            kind="link_update",
            link_id=link_id,
            method="POST",
            path=form["action"] or f"/linkek/{link_id}",
            fields={
                "utf8": form.get("utf8", "✓"),
                "_method": form.get("_method", "patch"),
                "link[link]": resolved_url,
                "link[title]": cleaned_title,
                "commit": form.get("commit", "Mentés"),
            },
            url=resolved_url,
            current_title=form.get("link[title]") or None,
            title=cleaned_title,
            editable=True,
            notes=tuple(notes),
        )

    def save_update_link(
        self, plan: LinkUpdatePlan, *, allow_save: bool, sheet: SheetSnapshot | None = None
    ) -> SaveResult:
        """PATCH a link update plan only when allow_save is True.

        :param LinkUpdatePlan plan: Dry-run update plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Optional sheet for CSRF (fetched if needed).
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if not plan.editable or not plan.fields:
            raise SnittClientError(
                f"Refusing save: link {plan.link_id} is not editable (only own added links)."
            )
        if sheet is not None and sheet.csrf_token:
            csrf_token = sheet.csrf_token
        else:
            # edit page also carries csrf-token meta
            edit_html = self._client.get(f"/linkek/{plan.link_id}/szerkesztes").text
            csrf_token = parse_sheet_html(edit_html, slug="link-edit").csrf_token
        if not csrf_token:
            raise SnittClientError("Missing csrf-token meta; cannot PATCH link.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {"link_id": plan.link_id, "title": plan.title}
        if response.status_code == 200:
            # re-fetch edit form or list is slug-dependent; verify via edit page title
            edit_after = self._client.get(f"/linkek/{plan.link_id}/szerkesztes")
            form_after = parse_link_edit_form(edit_after.text) if edit_after.status_code == 200 else None
            if form_after is not None:
                verified = form_after.get("link[title]") == plan.title and form_after.get("link[link]") == plan.url
                details["current_title_after"] = form_after.get("link[title]")
            else:
                verified = False
                details["error"] = "edit form missing after save"
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_link(self, plan: LinkPlan, *, allow_save: bool, sheet: SheetSnapshot | None = None) -> SaveResult:
        """POST a link plan only when allow_save is True, then verify on linkek list.

        Step 1 posts ``…/linkek/add``. If Snitt returns the Mentés confirm form,
        step 2 posts ``…/linkek`` with ``link[title]`` set to the **plan title**
        (explicit user title or host default) — never Snitt's scraped page title.

        :param LinkPlan plan: Dry-run link plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if plan.already_present:
            raise SnittClientError(f"Refusing save: link URL already present: {plan.url!r}")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        preferred_title = (plan.fields.get("link[title]") or "").strip() or default_link_title(plan.url)
        step1_fields = {
            "utf8": plan.fields.get("utf8", "✓"),
            "link[link]": plan.fields.get("link[link]", plan.url),
            "commit": plan.fields.get("commit", "Hozzáad"),
        }
        response = self._client.post(
            plan.path,
            data=step1_fields,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        confirm = parse_link_confirm_form(body) if response.status_code == 200 else None
        snitt_suggested = None
        if confirm is not None:
            snitt_suggested = (confirm.get("link[title]") or "").strip() or None
            # always overwrite scraped Mentés title with the plan/user preference
            response = self._client.post(
                confirm["action"],
                data={
                    "utf8": confirm.get("utf8", "✓"),
                    "link[link]": confirm["link[link]"],
                    "link[title]": preferred_title,
                    "commit": confirm.get("commit", "Mentés"),
                },
                headers=self._write_headers(snapshot.csrf_token),
            )
            body = response.text
        verified = None
        details: dict[str, Any] = {
            "preferred_title": preferred_title,
            "title_explicit": plan.title_explicit,
            "snitt_suggested_title": snitt_suggested,
            "used_confirm_step": confirm is not None,
        }
        if response.status_code == 200:
            after = self.list_links(plan.slug)
            matches = [entry for entry in after if entry.url.rstrip("/") == plan.url.rstrip("/")]
            verified = bool(matches)
            details["link_count"] = len(after)
            details["matching_ids"] = [entry.link_id for entry in matches]
            details["links_nav_after"] = self.fetch_sheet(plan.slug).links_nav_text
            if matches and matches[0].title != preferred_title:
                # safety net: own newly-added link still shows scraped title → PATCH
                # The list keeps the old title when the PATCH lands in the same second as the create (seen 2026-12-24).
                time.sleep(LINK_TITLE_FIX_WAIT)
                try:
                    fix_plan = self.plan_update_link(matches[0].link_id, preferred_title, url=plan.url)
                    if fix_plan.editable:
                        fix = self.save_update_link(fix_plan, allow_save=True, sheet=snapshot)
                        details["title_fix_applied"] = True
                        details["title_fix_ok"] = fix.ok
                        if fix.ok:
                            after = self.list_links(plan.slug)
                            matches = [entry for entry in after if entry.url.rstrip("/") == plan.url.rstrip("/")]
                    else:
                        details["title_fix_applied"] = False
                        details["title_fix_error"] = "not editable"
                except SnittClientError as exc:
                    details["title_fix_applied"] = False
                    details["title_fix_error"] = str(exc)
            if matches:
                details["title_after"] = matches[0].title
                if plan.title_explicit:
                    # The edit form is the stored title. The list can lag behind it.
                    details["list_title_stale"] = matches[0].title != preferred_title and bool(details.get("title_fix_ok"))
                    verified = matches[0].title == preferred_title or details["list_title_stale"]
                else:
                    verified = True
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_streaming(
        self, plan: StreamingPlan, *, allow_save: bool, sheet: SheetSnapshot | None = None
    ) -> SaveResult:
        """POST a streaming plan only when allow_save is True, then verify on sheet.

        :param StreamingPlan plan: Dry-run streaming plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if plan.already_present:
            raise SnittClientError(f"Refusing save: streaming {plan.service_name!r} already present.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields or None,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            after = self.fetch_sheet(plan.slug)
            verified = after.has_streaming_named(plan.service_name)
            details = {
                "streaming_after": [item.to_dict() for item in after.streaming],
                "expected_name": plan.service_name,
                "expected_service_id": plan.service_id,
            }
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_watching(
        self,
        plan: WatchingPlan,
        *,
        allow_save: bool,
        sheet: SheetSnapshot | None = None,
        verify_year: int | None = None,
    ) -> SaveResult:
        """POST a mark-watched plan only when allow_save is True, then verify filmnézések.

        :param WatchingPlan plan: Dry-run watching plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :param int | None verify_year: Year page to scan after save (default: current year).
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            year = verify_year or date.today().year
            events = self.list_watchings(year=year)
            matched = [event for event in events if event.slug == plan.slug]
            if plan.episode_label:
                matched = [
                    event
                    for event in matched
                    if event.episode and plan.episode_label.split(" · ")[0].lower() in event.episode.lower()
                ]
            verified = bool(matched)
            details = {
                "verify_year": year,
                "matched_count": len(matched),
                "matched_watching_ids": [event.watching_id for event in matched[:5]],
            }
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_favorite(self, plan: FavoritePlan, *, allow_save: bool, sheet: SheetSnapshot | None = None) -> SaveResult:
        """POST a favorite plan only when allow_save is True, then re-fetch heart state.

        :param FavoritePlan plan: Dry-run favorite plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        if plan.want_favorite == plan.currently_favorite:
            raise SnittClientError("Refusing save: favorite already in desired state.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields or None,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            after = self.fetch_sheet(plan.slug)
            verified = after.is_favorite == plan.want_favorite
            details = {
                "is_favorite": after.is_favorite,
                "favorite_href": after.favorite_href,
                "favorite_id": after.favorite_id,
            }
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_rating(self, plan: RatingPlan, *, allow_save: bool, sheet: SheetSnapshot | None = None) -> SaveResult:
        """POST a set_rating plan only when allow_save is True, then re-fetch stars.

        :param RatingPlan plan: Dry-run rating plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            after = self.fetch_sheet(plan.slug)
            verified = after.personal_stars is not None and float(after.personal_stars) == float(plan.stars)
            details = {
                "personal_stars": after.personal_stars,
                "set_rating_path": after.set_rating_path,
                "book_id": after.book_id,
            }
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_review(
        self,
        plan: ReviewPlan,
        *,
        allow_save: bool,
        sheet: SheetSnapshot | None = None,
        verify_substring: str | None = None,
    ) -> SaveResult:
        """POST a review plan only when allow_save is True, then verify on film értékelések.

        :param ReviewPlan plan: Dry-run review plan.
        :param bool allow_save: Explicit write gate.
        :param SheetSnapshot | None sheet: Sheet used for CSRF.
        :param str | None verify_substring: Text that must appear after save.
        :rtype: SaveResult
        """
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        snapshot = sheet or self.fetch_sheet(plan.slug)
        if not snapshot.csrf_token:
            raise SnittClientError("Missing csrf-token meta on sheet; cannot POST.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(snapshot.csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code == 200:
            list_response = self._client.get(f"/filmek/{plan.slug}/ertekelesek")
            list_response.raise_for_status()
            needle = verify_substring or plan.fields["review[review]"][:80]
            verified = needle in list_response.text
            details = {
                "list_contains_verify_substring": verified,
                "sheet_ertekelesek_path": f"/filmek/{plan.slug}/ertekelesek",
            }
        return SaveResult(
            ok=response.status_code == 200 and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def save_delete_watching(self, plan: DeletePlan, *, allow_save: bool) -> SaveResult:
        """POST a watching delete only when allow_save is True, then verify detail is gone.

        :param DeletePlan plan: Dry-run delete plan (kind delete_watching).
        :param bool allow_save: Explicit write gate.
        :rtype: SaveResult
        """
        if plan.kind != "delete_watching":
            raise SnittClientError(f"Expected delete_watching plan, got {plan.kind!r}.")
        return self._save_delete(plan, allow_save=allow_save, csrf_path=plan.path)

    def save_delete_review(self, plan: DeletePlan, *, allow_save: bool) -> SaveResult:
        """POST a review delete only when allow_save is True, then verify detail is gone.

        :param DeletePlan plan: Dry-run delete plan (kind delete_review).
        :param bool allow_save: Explicit write gate.
        :rtype: SaveResult
        """
        if plan.kind != "delete_review":
            raise SnittClientError(f"Expected delete_review plan, got {plan.kind!r}.")
        return self._save_delete(plan, allow_save=allow_save, csrf_path=plan.path)

    def _save_delete(self, plan: DeletePlan, *, allow_save: bool, csrf_path: str) -> SaveResult:
        if not allow_save:
            raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
        csrf_token = self._csrf_from_path(csrf_path)
        if not csrf_token:
            raise SnittClientError(f"Missing csrf-token on {csrf_path}; cannot POST delete.")
        response = self._client.post(
            plan.path,
            data=plan.fields,
            headers=self._write_headers(csrf_token),
        )
        body = response.text
        verified = None
        details: dict[str, Any] = {}
        if response.status_code in (200, 302):
            check = self._client.get(plan.path)
            # after destroy Snitt typically 404 or redirects away from the resource
            gone = check.status_code == 404 or (
                check.status_code == 200 and f"/{plan.resource_id}" not in check.url.path and plan.path not in str(check.url)
            )
            if check.status_code == 200 and plan.path.rstrip("/") in str(check.url):
                # still on detail URL — treat as not deleted unless body clearly missing resource chrome
                gone = False
            verified = gone or check.status_code == 404
            details = {
                "verify_get_status": check.status_code,
                "verify_get_url": str(check.url),
                "resource_gone": verified,
            }
        return SaveResult(
            ok=response.status_code in (200, 302) and bool(verified),
            status_code=response.status_code,
            response_content_type=response.headers.get("content-type"),
            response_body=body[:4000],
            verified=verified,
            verify_details=details,
        )

    def _csrf_from_path(self, path: str) -> str | None:
        """GET a page and return meta csrf-token content.

        :param str path: Absolute path that should include CSRF meta when logged in.
        :rtype: str | None
        """
        response = self._client.get(path)
        if response.status_code != 200:
            # try szerkesztes modal parent list is not needed; sheet home as fallback
            return None
        match = re.search(r'name="csrf-token"\s+content="([^"]+)"', response.text)
        if match:
            return match.group(1)
        match = re.search(r'content="([^"]+)"\s+name="csrf-token"', response.text)
        return match.group(1) if match else None

    def _list_catalog(self, api_path: str, query: str, csrf_token: str | None) -> list[TagRef]:
        # Snitt autocomplete: GET …_with_names.json?q=<query>; empty/whitespace q → 403.
        stripped = query.strip()
        if not stripped:
            raise SnittClientError(
                f"Autocomplete catalog requires non-empty q (empty/whitespace returns 403): {api_path}"
            )
        headers = {"Accept": JSON_ACCEPT, "X-Requested-With": "XMLHttpRequest"}
        if csrf_token:
            headers["X-CSRF-Token"] = csrf_token
        response = self._client.get(api_path, params={"q": stripped}, headers=headers)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise SnittClientError(f"Unexpected autocomplete payload from {api_path}")
        results: list[TagRef] = []
        for item in payload:
            if not isinstance(item, dict) or "id" not in item or "name" not in item:
                continue
            results.append(TagRef(name=str(item["name"]), tag_id=int(item["id"]), href=None))
        return results

    def _resolve_catalog(self, api_path: str, query: str, exact_name: str | None, csrf_token: str | None) -> TagRef:
        matches = self._list_catalog(api_path, query, csrf_token)
        target = exact_name or query.strip()
        exact = [item for item in matches if item.name == target]
        if not exact:
            raise SnittClientError(f"No exact autocomplete match for {target!r} in {api_path}?q={quote(query.strip())}")
        return exact[0]

    def _tagging_plan(
        self, *, kind: str, slug: str, name: str, tag_id: int, sheet: SheetSnapshot, already: bool | None = None,
    ) -> TaggingPlan:
        if not tag_id:
            raise SnittClientError(f"Missing tag id for {name!r}")
        already = sheet.has_tag_named(name) if already is None else already
        notes = [
            "Verified POST path: /filmek/<slug>/cimkezesek with tagging[tag_id] and commit=Hozzáadás.",
            "CSRF via X-CSRF-Token from sheet meta csrf-token (no authenticity_token in modal).",
            "No tag/genre remove in plain-user MVP.",
        ]
        if kind == "genre":
            notes.append("Genre UI uses /cimkezesek/uj-mufaj and /api/genres_with_names.json.")
        elif kind == "warning":
            notes.append("Warning tag id comes from the saved catalog. UI uses /cimkezesek/uj-figyelmezteto-cimke, same POST.")
            notes.append("Warning tags are listed at /filmek/<slug>/warnings, not on the sheet page.")
        else:
            notes.append("Open tag id comes from the saved catalog. UI uses /cimkezesek/uj.")
        if already:
            notes.append("Name already visible on sheet; save would be refused.")
        return TaggingPlan(
            kind=kind,
            slug=slug,
            name=name,
            tag_id=tag_id,
            method="POST",
            path=f"/filmek/{slug}/cimkezesek",
            fields={
                "utf8": "✓",
                "tagging[tag_id]": str(tag_id),
                "commit": "Hozzáadás",
            },
            already_present=already,
            notes=tuple(notes),
        )

    def plan_create_sheet(
        self,
        *,
        kind: str,
        mal_id: int | None = None,
        mdl_id: str | None = None,
        imdb_id: str | None = None,
        hungarian_title: str | None = None,
        english_titles: list[str] | None = None,
    ) -> CreateSheetPlan:
        """Dry-run a new sheet from the form-named public source. No POST.

        :param str kind: ``anime``, ``asian``, or ``english``.
        :param int | None mal_id: MAL anime id.
        :param str | None mdl_id: MyDramaList id-slug.
        :param str | None imdb_id: Optional IMDb title id.
        :param str | None hungarian_title: Hungarian title when one exists.
        :param list[str] | None english_titles: Further English titles for Angol cím.
        :rtype: CreateSheetPlan
        """
        from snitt_client.create_plan import plan_create_sheet

        return plan_create_sheet(
            self,
            kind=kind,
            mal_id=mal_id,
            mdl_id=mdl_id,
            imdb_id=imdb_id,
            hungarian_title=hungarian_title,
            english_titles=english_titles,
        )

    def apply_create_sheet(self, plan: CreateSheetPlan, allow_save: bool = False) -> SaveResult:
        """POST /filmek only when allow_save is True, then re-fetch the Location sheet.

        :param CreateSheetPlan plan: Previously built create plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        from snitt_client.create_plan import apply_create_sheet

        return apply_create_sheet(self, plan, allow_save=allow_save)

    def plan_poster(
        self,
        *,
        slug: str,
        mal_id: int | None = None,
        image_url: str | None = None,
        image_file: str | None = None,
    ) -> PosterPlan:
        """Dry-run a poster upload from the verified GET form. No POST.

        :param str slug: Existing sheet slug.
        :param int | None mal_id: Optional MAL anime id for an image_url candidate.
        :param str | None image_url: Caller-chosen candidate URL.
        :param str | None image_file: Caller-chosen local file path.
        :rtype: PosterPlan
        """
        from snitt_client.poster_plan import plan_poster

        return plan_poster(self, slug=slug, mal_id=mal_id, image_url=image_url, image_file=image_file)

    def apply_poster(self, plan: PosterPlan, allow_save: bool = False) -> SaveResult:
        """POST a poster only when allow_save is True, then re-fetch the sheet cover.

        :param PosterPlan plan: Previously built poster plan.
        :param bool allow_save: Explicit write gate; False refuses the POST.
        :rtype: SaveResult
        """
        from snitt_client.poster_plan import apply_poster

        return apply_poster(self, plan, allow_save=allow_save)

    def plan_full_create(
        self,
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
    ) -> FullCreatePlan:
        """Dry-run full create. No sheet, poster, link, or episode POST.

        :rtype: FullCreatePlan
        """
        from snitt_client.full_create import plan_full_create

        return plan_full_create(
            self,
            kind=kind,
            mal_id=mal_id,
            mdl_id=mdl_id,
            imdb_id=imdb_id,
            hungarian_title=hungarian_title,
            english_titles=english_titles,
            image_file=image_file,
            description=description,
            genres=genres,
            tags=tags,
            streaming=streaming,
        )

    def apply_full_create(self, plan: FullCreatePlan, allow_save: bool = False) -> SaveResult:
        """Apply full create only when allow_save is True. Episode create still refuses.

        :param FullCreatePlan plan: Previously built full-create plan.
        :param bool allow_save: Explicit write gate.
        :rtype: SaveResult
        """
        from snitt_client.full_create import apply_full_create

        return apply_full_create(self, plan, allow_save=allow_save)

    def plan_repair(
        self,
        *,
        slug: str,
        mal_id: int | None = None,
        image_file: str | None = None,
        description: str | None = None,
        genres: list[str] | None = None,
        tags: list[str] | None = None,
        streaming: list[str] | None = None,
        imdb_id: str | None = None,
        only: list[str] | None = None,
        premiere: str | None = None,
    ) -> dict[str, Any]:
        """Dry-run repair of an existing sheet. Does not create a sheet or POST.

        :param str | None imdb_id: IMDb id or title URL found on IMDb.
        :param list[str] | None only: Repair steps to keep, see ``repair_plan.REPAIR_STEPS``. Omit for all steps.
        :param str | None premiere: Original premiere as ``YYYY-MM-DD``, found on AniDB or another source.
        :rtype: dict[str, Any]
        """
        from snitt_client.repair_plan import plan_repair

        return plan_repair(
            self,
            slug=slug,
            mal_id=mal_id,
            image_file=image_file,
            description=description,
            genres=genres,
            tags=tags,
            streaming=streaming,
            imdb_id=imdb_id,
            only=only,
            premiere=premiere,
        )

    def apply_repair(self, plan: dict[str, Any], allow_save: bool = False) -> SaveResult:
        """Apply repair only when allow_save is True. Never creates a sheet or episode.

        :param dict[str, Any] plan: Previously built repair plan.
        :param bool allow_save: Explicit write gate.
        :rtype: SaveResult
        """
        from snitt_client.repair_plan import apply_repair

        return apply_repair(self, plan, allow_save=allow_save)

    def require_sheet_resource(self, slug: str, response: httpx.Response, *, book_id: int | None = None) -> str:
        """Refuse a sheet subpage GET whose final URL left the film sheet.

        :param str slug: Requested film slug.
        :param httpx.Response response: Response after redirects.
        :param int | None book_id: Expected book id when the sheet was already identified.
        :rtype: str
        """
        final_url = str(response.url)
        landed = _film_slug_from_url(final_url)
        if landed is None or landed == "uj":
            raise SnittClientError(f"Slug {slug!r} did not land on a film sheet; final URL is {final_url}.")
        if landed == slug and book_id is None:
            return landed
        sheet = self.resolve_sheet(landed, book_id=book_id)
        return sheet.slug

    def _write_headers(self, csrf_token: str) -> dict[str, str]:
        return {
            "X-Requested-With": "XMLHttpRequest",
            "X-CSRF-Token": csrf_token,
            "Accept": JS_ACCEPT,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }


def _sheet_miss_message(slug: str, final_url: str) -> str:
    """Return the refuse text when a slug does not land on a film sheet and no book id was read yet.

    :param str slug: Requested film slug.
    :param str final_url: URL after redirects.
    :rtype: str
    """
    return (
        f"Slug {slug!r} did not land on a film sheet; final URL is {final_url}. "
        "Book-id recovery needs the book id read before the slug died."
    )


def _slug_from_favorite_href(href: str | None) -> str | None:
    """Return the sheet slug from the already parsed ``a.favorite`` href.

    :param str | None href: Favorite heart href from the sheet.
    :rtype: str | None
    """
    if not href:
        return None
    match = re.match(r"^/filmek/([^/?#]+)/kedvenc-filmek/?$", urlparse(href).path)
    if match is None:
        return None
    return match.group(1)


def _sheet_slug_from_url(url: str) -> str | None:
    """Return the slug when ``url`` is exactly a film sheet path.

    :param str url: Absolute URL after redirects.
    :rtype: str | None
    """
    match = _SHEET_PATH_RE.match(urlparse(url).path)
    if match is None:
        return None
    return match.group(1)


def _film_slug_from_url(url: str) -> str | None:
    """Return the slug from a film sheet or sheet subpage URL.

    :param str url: Absolute URL after redirects.
    :rtype: str | None
    """
    match = re.match(r"^/filmek/([^/?#]+)(?:/|$)", urlparse(url).path)
    if match is None:
        return None
    return match.group(1)


def absolute_url(base_url: str, path: str) -> str:
    """Join base URL and path.

    :param str base_url: Origin.
    :param str path: Absolute path.
    :rtype: str
    """
    return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))
