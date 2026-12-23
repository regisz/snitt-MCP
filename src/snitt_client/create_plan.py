"""Create-sheet plan and gated POST /filmek apply from the verified Mentés sample."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import (
    ImdbCompanyCreditsResult,
    MalAnimeRecord,
    MdlTitleRecord,
    SourceClient,
    SourceReadError,
    imdb_id_from_mal_url,
    normalize_imdb_id,
    parse_mal_aired_start,
    parse_mdl_movie_duration_minutes,
    parse_mdl_release_date,
)
from snitt_client.models import CreateSheetPlan, SaveResult
from snitt_client.source_links import is_series

CREATE_KINDS = ("anime", "asian", "english")
CREATE_POST_VERIFIED = (
    "Verified POST /filmek (2026-12-22 Mentés sample): GET /filmek/uj, form fields + commit=Mentés, "
    "success is 302 Location /filmek/<slug>. Apply requires allow_save and refuses if search finds the title."
)
_YEAR_SUFFIX_RE = re.compile(r"\s*\(\d{4}(?:[–-]\d{4})?\)\s*$")
_SLUG_RE = re.compile(r"^/filmek/([^/?#]+)/?$")
_EMPTY_ALWAYS = {
    "book[port_id]": "Port.hu is not named as a create source on the form banner, and MAL/MDL pages used here do not provide it.",
    "book[released_on]": "Hungarian theatrical date is not on MAL/MDL/IMDb banner sources.",
    "book[tv_released_on]": "Hungarian TV date is not on MAL/MDL/IMDb banner sources.",
    "book[web_released_on]": "Hungarian streaming date is not on MAL/MDL/IMDb banner sources.",
    "book[rereleased_on]": "Hungarian re-release date is not on MAL/MDL/IMDb banner sources.",
    "book[warning]": "Snitt warning tags are not provided by MAL, MyDramaList, or the IMDb banner source.",
    "book[age]": "Hungarian age rating is not provided by MAL/MDL; help says leave empty when unknown.",
}


def plan_create_sheet(
    client: SnittClient,
    *,
    kind: str,
    mal_id: int | None = None,
    mdl_id: str | None = None,
    imdb_id: str | None = None,
    hungarian_title: str | None = None,
    source_transport: httpx.BaseTransport | None = None,
) -> CreateSheetPlan:
    """Build a create-sheet preview from the source the form names for ``kind``.

    :param SnittClient client: Snitt client used only for genre autocomplete GET.
    :param str kind: ``anime``, ``asian``, or ``english``.
    :param int | None mal_id: MAL anime id (required for anime).
    :param str | None mdl_id: MyDramaList id-slug (required for asian).
    :param str | None imdb_id: Optional IMDb id for publisher / English-film source.
    :param str | None hungarian_title: Official Hungarian title when one exists.
    :param httpx.BaseTransport | None source_transport: Optional source HTTP transport.
    :rtype: CreateSheetPlan
    """
    kind_key = kind.strip().lower()
    if kind_key not in CREATE_KINDS:
        raise SnittClientError(f"kind must be one of {CREATE_KINDS}, got {kind!r}")
    hungarian = (hungarian_title or "").strip() or None
    transport = source_transport if source_transport is not None else client.source_transport
    fields: dict[str, str] = {}
    filled_from: dict[str, str] = {}
    empty: dict[str, str] = dict(_EMPTY_ALWAYS)
    notes = [
        "Form banner: English-language films IMDb, Asian films MyDramaList, anime MyAnimeList.",
        "Publisher source named by the form: IMDb Company Credits, Production Companies, comma-separated.",
        "MAL studios/producers are recorded on the source snapshot and are not copied into book[publisher].",
        "Gyártó (book[publisher]) stays empty and needs a manual IMDb Company Credits check. "
        "Company Credits cannot be read. Do not copy MAL studios or OMDb Production.",
        CREATE_POST_VERIFIED,
        "Poster upload is a separate later command.",
    ]
    sources: dict[str, Any] = {"kind": kind_key}

    with SourceClient(transport=transport) as sources_http:
        if kind_key == "anime":
            if mal_id is None:
                raise SnittClientError("anime create plan requires mal_id")
            mal = sources_http.fetch_mal_anime(mal_id)
            sources["mal"] = mal.to_dict()
            _fill_from_mal(mal, hungarian, fields, filled_from, empty)
            resolved_imdb = imdb_id or imdb_id_from_mal_url(mal.imdb_url)
            _fill_imdb_fields(sources_http, resolved_imdb, fields, filled_from, empty, sources)
            _fill_anime_genres(client, mal, fields, filled_from, empty)
        elif kind_key == "asian":
            if not mdl_id:
                raise SnittClientError("asian create plan requires mdl_id with slug, e.g. 713669-the-goblin")
            mdl = sources_http.fetch_mdl_title(mdl_id)
            sources["mdl"] = mdl.to_dict()
            _fill_from_mdl(mdl, hungarian, fields, filled_from, empty)
            _fill_imdb_fields(sources_http, imdb_id, fields, filled_from, empty, sources)
            empty["book[genre]"] = (
                "MyDramaList genres are English; no verified MDL→Snitt genre table. Left empty."
            )
            empty["book[nationality]"] = (
                "MyDramaList Country is English; Snitt nationality needs a Hungarian catalog name. Left empty."
            )
        else:
            sources["imdb_id"] = imdb_id
            if hungarian:
                fields["book[title]"] = hungarian
                filled_from["book[title]"] = "caller hungarian_title (Hungarian title exists)"
            else:
                empty["book[title]"] = (
                    "English-language films use IMDb as the form source. IMDb title HTML was not readable "
                    "with the library GET (AWS WAF). Title left empty unless hungarian_title is given."
                )
            empty["book[english_title]"] = "IMDb English title page was not readable with a verified library GET."
            empty["book[original_title]"] = "IMDb original title was not readable with a verified library GET."
            empty["book[year]"] = "IMDb year was not readable with a verified library GET."
            empty["book[duration]"] = "IMDb duration was not readable with a verified library GET."
            empty["book[original_released_on]"] = "IMDb release date was not readable with a verified library GET."
            empty["book[genre]"] = "IMDb genres were not readable; no unverified genre mapping."
            empty["book[nationality]"] = "IMDb country was not readable with a verified library GET."
            _fill_imdb_fields(sources_http, imdb_id, fields, filled_from, empty, sources)

    if "book[title]" in fields:
        empty.pop("book[title]", None)
    for key in list(empty):
        if key in fields:
            empty.pop(key, None)
        elif key not in fields and key not in empty:
            empty[key] = "Left empty."

    form_fields = _blank_form_fields()
    form_fields.update(fields)
    if _sources_are_series(sources):
        form_fields["book[duration]"] = ""
        filled_from.pop("book[duration]", None)
        empty.setdefault(
            "book[duration]",
            "Series duration stays empty. Snitt has no episode-length field, so book[duration] is not recorded for a series.",
        )
    return CreateSheetPlan(
        kind="create_sheet",
        work_kind=kind_key,
        method="POST",
        path="/filmek",
        dry_run=True,
        saved=False,
        apply_allowed=True,
        fields=form_fields,
        filled_from=filled_from,
        empty=empty,
        sources=sources,
        notes=tuple(notes),
    )


def apply_create_sheet(client: SnittClient, plan: CreateSheetPlan, *, allow_save: bool) -> SaveResult:
    """POST /filmek from a create plan, then re-fetch the Location sheet.

    Search runs first. A matching existing film refuses the POST. Publisher is
    forced empty. Success is the verified 302 Location sheet URL.

    :param SnittClient client: Logged-in Snitt client.
    :param CreateSheetPlan plan: Dry-run create plan.
    :param bool allow_save: Explicit write gate.
    :rtype: SaveResult
    """
    if not allow_save:
        raise SnittClientError("Refusing save: pass allow_save=True only with explicit permission.")
    title = (plan.fields.get("book[title]") or "").strip()
    if not title:
        raise SnittClientError("Refusing create: book[title] is empty.")
    existing = find_existing_sheet_for_plan(client, plan)
    if existing:
        raise SnittClientError(
            f"Refusing create: search found existing sheet {existing['url']} for {existing['title']!r}."
        )
    form_fields = _create_post_fields(client, plan)
    if _sources_are_series(plan.sources):
        form_fields["book[duration]"] = ""
    response = client._client.post("/filmek", data=form_fields, follow_redirects=False)
    location = response.headers.get("location")
    slug = _slug_from_location(location, client.base_url)
    details: dict[str, Any] = {
        "location": location,
        "slug": slug,
        "url": urljoin(client.base_url + "/", f"filmek/{slug}") if slug else None,
    }
    verified = False
    if response.status_code == 302 and slug:
        verified, verify_extra = _verify_created_sheet(client, plan, slug)
        details.update(verify_extra)
    return SaveResult(
        ok=response.status_code == 302 and bool(slug) and verified,
        status_code=response.status_code,
        response_content_type=response.headers.get("content-type"),
        response_body=response.text[:4000],
        verified=verified,
        verify_details=details,
    )


def find_existing_sheet_for_plan(client: SnittClient, plan: CreateSheetPlan) -> dict[str, str] | None:
    """GET /kereses for plan titles and return the first matching film hit.

    :param SnittClient client: Snitt client.
    :param CreateSheetPlan plan: Create plan with title fields.
    :rtype: dict[str, str] | None
    """
    wanted = _plan_search_titles(plan)
    seen_queries: set[str] = set()
    for query in _plan_search_queries(plan):
        key = query.casefold()
        if key in seen_queries:
            continue
        seen_queries.add(key)
        response = client._client.get("/kereses", params={"q": query})
        response.raise_for_status()
        for hit in parse_search_film_hits(response.text):
            if _normalize_film_title(hit["title"]) in wanted:
                return hit
    return None


def parse_search_film_hits(html: str) -> list[dict[str, str]]:
    """Parse film hits from GET /kereses HTML.

    Empty pages contain ``Nincsen találat.`` Hits use ``a.book_selector`` under ``#content``.

    :param str html: Search result HTML.
    :rtype: list[dict[str, str]]
    """
    soup = BeautifulSoup(html, "html.parser")
    content = soup.select_one("#content") or soup
    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for anchor in content.select("a.book_selector[href^='/filmek/']"):
        href = anchor.get("href") or ""
        slug_match = _SLUG_RE.match(href)
        if not slug_match or slug_match.group(1) == "uj":
            continue
        slug = slug_match.group(1)
        if slug in seen:
            continue
        seen.add(slug)
        hits.append(
            {
                "slug": slug,
                "url": href,
                "title": anchor.get_text(" ", strip=True),
                "book_id": anchor.get("data-id") or "",
            }
        )
    return hits


def _create_post_fields(client: SnittClient, plan: CreateSheetPlan) -> dict[str, str]:
    response = client._client.get("/filmek/uj")
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.select_one("form#new_book")
    if form is None:
        raise SnittClientError("GET /filmek/uj did not return form#new_book.")
    token_el = form.select_one('input[name="authenticity_token"]')
    token = token_el.get("value") if token_el else None
    if not token:
        raise SnittClientError("Missing authenticity_token on GET /filmek/uj.")
    utf8_el = form.select_one('input[name="utf8"]')
    commit_el = form.select_one('input[name="commit"]')
    fields = _blank_form_fields()
    fields.update({key: plan.fields.get(key, "") for key in fields})
    fields["book[publisher]"] = ""
    return {
        "utf8": utf8_el.get("value") if utf8_el and utf8_el.get("value") else "✓",
        "authenticity_token": token,
        **fields,
        "commit": commit_el.get("value") if commit_el and commit_el.get("value") else "Mentés",
    }


def _verify_created_sheet(client: SnittClient, plan: CreateSheetPlan, slug: str) -> tuple[bool, dict[str, Any]]:
    response = client._client.get(f"/filmek/{slug}")
    response.raise_for_status()
    sheet = client.fetch_sheet(slug)
    html = response.text
    title_ok = plan.fields["book[title]"] in (sheet.title or "") or plan.fields["book[title]"] in html
    english = plan.fields.get("book[english_title]") or ""
    original = plan.fields.get("book[original_title]") or ""
    english_ok = (not english) or english in html
    original_ok = (not original) or original in html
    publisher_empty = "Gyártó" not in html
    genre_ok = True
    if plan.fields.get("book[genre]"):
        genre_ok = bool(sheet.header_tags)
    details = {
        "sheet_title": sheet.title,
        "title_ok": title_ok,
        "english_ok": english_ok,
        "original_ok": original_ok,
        "publisher_empty": publisher_empty,
        "genre_ok": genre_ok,
        "header_tags": [tag.name for tag in sheet.header_tags],
        "book_id": sheet.book_id,
    }
    return bool(title_ok and english_ok and original_ok and publisher_empty and genre_ok), details


def _slug_from_location(location: str | None, base_url: str) -> str | None:
    if not location:
        return None
    path = urlparse(urljoin(base_url + "/", location)).path
    match = _SLUG_RE.match(path)
    if not match or match.group(1) == "uj":
        return None
    return match.group(1)


def _plan_search_queries(plan: CreateSheetPlan) -> list[str]:
    queries: list[str] = []
    for key in ("book[title]", "book[english_title]", "book[original_title]"):
        value = (plan.fields.get(key) or "").strip()
        if value:
            queries.append(value)
            spaced = value.replace("-", " ")
            if spaced != value:
                queries.append(spaced)
    return queries


def _plan_search_titles(plan: CreateSheetPlan) -> set[str]:
    titles = set()
    for key in ("book[title]", "book[english_title]", "book[original_title]"):
        value = (plan.fields.get(key) or "").strip()
        if value:
            titles.add(_normalize_film_title(value))
    return titles


def _normalize_film_title(title: str) -> str:
    stripped = _YEAR_SUFFIX_RE.sub("", title or "")
    collapsed = re.sub(r"\s+", " ", stripped).strip()
    collapsed = collapsed.replace(" : ", ": ").replace(" :", ":").replace(": ", ": ")
    collapsed = collapsed.replace(" -", "-").replace("- ", "-")
    return collapsed.casefold()


def _fill_from_mal(
    mal: MalAnimeRecord,
    hungarian: str | None,
    fields: dict[str, str],
    filled_from: dict[str, str],
    empty: dict[str, str],
) -> None:
    english = mal.english_title
    original = mal.japanese_title
    if hungarian:
        title = hungarian
        filled_from["book[title]"] = "caller hungarian_title (Hungarian title exists)"
    else:
        title = mal.main_title
        filled_from["book[title]"] = (
            f"MAL {mal.mal_id} h1.title-name (no Hungarian title on MAL; form: original/main title)"
        )
    fields["book[title]"] = title
    if english and english != title:
        fields["book[english_title]"] = english
        filled_from["book[english_title]"] = f"MAL {mal.mal_id} Alternative Titles English"
    else:
        empty["book[english_title]"] = "English title missing or equal to Cím; form says leave empty."
    transcription = mal.main_title if mal.main_title != (english or "") else None
    original_value = _original_title_value(
        original, title, fields.get("book[english_title]"), hungarian, transcription
    )
    if original_value:
        fields["book[original_title]"] = original_value
        filled_from["book[original_title]"] = f"MAL {mal.mal_id} Alternative Titles Japanese"
    else:
        empty["book[original_title]"] = "Original title missing or equal to Cím / Angol cím; form says leave empty."
    aired = parse_mal_aired_start(mal.aired_text)
    if aired:
        year, month, day = aired
        fields["book[year]"] = str(year)
        filled_from["book[year]"] = f"MAL {mal.mal_id} Aired start year"
        fields["book[original_released_on(1i)]"] = str(year)
        fields["book[original_released_on(2i)]"] = str(month)
        fields["book[original_released_on(3i)]"] = str(day)
        filled_from["book[original_released_on]"] = f"MAL {mal.mal_id} Aired start date"
    else:
        empty["book[year]"] = f"MAL Aired start date not parseable: {mal.aired_text!r}"
        empty["book[original_released_on]"] = f"MAL Aired start date not parseable: {mal.aired_text!r}"
    if is_series(mal):
        empty["book[duration]"] = (
            "Series duration stays empty. Snitt has no episode-length field, so book[duration] is not recorded for a series."
        )
    else:
        empty["book[duration]"] = (
            f"MAL Duration is {mal.duration_text!r}; create fills duration only for a verified movie minute value."
            if mal.duration_text
            else "MAL Duration missing."
        )
    empty["book[nationality]"] = "MAL anime HTML used here has no country field; japán is not inferred."
    if mal.imdb_url:
        filled_from.setdefault("book[imdb_id]", f"MAL {mal.mal_id} Resources IMDb link")
    else:
        empty.setdefault(
            "book[imdb_id]",
            "MAL page Resources had no IMDb link on the verified sample; IMDb id left empty unless --imdb-id is given.",
        )


def _fill_from_mdl(
    mdl: MdlTitleRecord,
    hungarian: str | None,
    fields: dict[str, str],
    filled_from: dict[str, str],
    empty: dict[str, str],
) -> None:
    english = mdl.details_title or _strip_mdl_year(mdl.display_title)
    original = mdl.native_title
    if hungarian:
        title = hungarian
        filled_from["book[title]"] = "caller hungarian_title (Hungarian title exists)"
    else:
        title = english
        filled_from["book[title]"] = (
            f"MyDramaList {mdl.mdl_id} Details Title (help: MDL often lacks romanization; use highlighted English title)"
        )
    fields["book[title]"] = title
    if english and english != title:
        fields["book[english_title]"] = english
        filled_from["book[english_title]"] = f"MyDramaList {mdl.mdl_id} Details Title"
    else:
        empty["book[english_title]"] = "English title missing or equal to Cím; form says leave empty."
    original_value = _original_title_value(original, title, fields.get("book[english_title]"), hungarian, english)
    if original_value:
        fields["book[original_title]"] = original_value
        filled_from["book[original_title]"] = f"MyDramaList {mdl.mdl_id} Native Title"
    else:
        empty["book[original_title]"] = "Native title missing or equal to Cím / Angol cím; form says leave empty."
    released = parse_mdl_release_date(mdl.release_date_text, mdl.release_date_iso)
    if released:
        year, month, day = released
        fields["book[year]"] = str(year)
        filled_from["book[year]"] = f"MyDramaList {mdl.mdl_id} Release Date"
        fields["book[original_released_on(1i)]"] = str(year)
        fields["book[original_released_on(2i)]"] = str(month)
        fields["book[original_released_on(3i)]"] = str(day)
        filled_from["book[original_released_on]"] = f"MyDramaList {mdl.mdl_id} Release Date"
    else:
        empty["book[year]"] = f"MyDramaList Release Date not parseable: {mdl.release_date_text!r}"
        empty["book[original_released_on]"] = f"MyDramaList Release Date not parseable: {mdl.release_date_text!r}"
    minutes = parse_mdl_movie_duration_minutes(mdl.duration_text, mdl.media_type)
    if minutes:
        fields["book[duration]"] = str(minutes)
        filled_from["book[duration]"] = f"MyDramaList {mdl.mdl_id} Duration (movie)"
    elif (mdl.media_type or "").strip().lower() != "movie":
        empty["book[duration]"] = (
            "Series duration stays empty. Snitt has no episode-length field, so book[duration] is not recorded for a series."
        )
    else:
        empty["book[duration]"] = (
            f"MyDramaList Duration {mdl.duration_text!r} / Type {mdl.media_type!r} is not a verified movie minute value."
        )
    empty["book[imdb_id]"] = "MyDramaList page sample has no IMDb id; left empty unless --imdb-id is given."


def _fill_imdb_fields(
    sources_http: SourceClient,
    imdb_id: str | None,
    fields: dict[str, str],
    filled_from: dict[str, str],
    empty: dict[str, str],
    sources: dict[str, Any],
) -> None:
    if not imdb_id:
        empty["book[publisher]"] = (
            "Publisher must come from IMDb Company Credits / Production Companies. No IMDb id was available."
        )
        empty.setdefault("book[imdb_id]", "No IMDb id from the named work source or caller.")
        sources["imdb"] = None
        return
    try:
        normalized = normalize_imdb_id(imdb_id)
    except SourceReadError as exc:
        empty["book[publisher]"] = str(exc)
        empty["book[imdb_id]"] = str(exc)
        sources["imdb"] = {"error": str(exc)}
        return
    fields["book[imdb_id]"] = normalized
    filled_from["book[imdb_id]"] = filled_from.get("book[imdb_id]") or "caller imdb_id"
    result: ImdbCompanyCreditsResult = sources_http.fetch_imdb_company_credits(normalized)
    sources["imdb"] = result.to_dict()
    if result.readable and result.production_companies:
        fields["book[publisher]"] = ", ".join(result.production_companies)
        filled_from["book[publisher]"] = f"IMDb {normalized} Company Credits / Production Companies"
        empty.pop("book[publisher]", None)
        return
    empty["book[publisher]"] = (
        result.reason
        or "IMDb Company Credits could not be read; publisher left empty. MAL studios were not substituted."
    )


def _fill_anime_genres(
    client: SnittClient,
    mal: MalAnimeRecord,
    fields: dict[str, str],
    filled_from: dict[str, str],
    empty: dict[str, str],
) -> None:
    names = ["anime"]
    media_type = (mal.media_type or "").strip().lower()
    if media_type == "tv":
        names.append("sorozat")
    ids: list[str] = []
    resolved: list[str] = []
    try:
        for name in names:
            tag = client.resolve_genre(name, exact_name=name)
            if tag.tag_id is None:
                raise SnittClientError(f"Genre {name!r} has no id")
            ids.append(str(tag.tag_id))
            resolved.append(f"{name}={tag.tag_id}")
    except (SnittClientError, httpx.HTTPError) as exc:
        empty["book[genre]"] = f"Snitt genre catalog GET failed ({exc}); MAL English genres were not translated."
        return
    fields["book[genre]"] = ",".join(ids)
    filled_from["book[genre]"] = (
        "Snitt /api/genres_with_names.json exact names "
        + ", ".join(resolved)
        + f"; MAL Type {mal.media_type!r}. Other MAL genres not mapped."
    )


def _original_title_value(
    original: str | None,
    title: str,
    english_title: str | None,
    hungarian: str | None,
    transcription: str | None,
) -> str | None:
    if not original:
        return None
    if original == title or (english_title and original == english_title):
        return None
    if hungarian and transcription and transcription != hungarian and transcription != original:
        return f"{original} ({transcription})"
    return original


def _strip_mdl_year(display_title: str) -> str:
    if display_title.endswith(")") and "(" in display_title:
        head, tail = display_title.rsplit("(", 1)
        if tail[:-1].isdigit():
            return head.strip()
    return display_title


def _sources_are_series(sources: dict[str, Any]) -> bool:
    """Return whether the create source snapshot is a series, so duration must stay empty.

    :param dict[str, Any] sources: Create plan source snapshot.
    :rtype: bool
    """
    mal = sources.get("mal")
    if isinstance(mal, dict):
        media_type = (mal.get("media_type") or "").strip().upper()
        if media_type == "TV":
            return True
        episodes = str(mal.get("episodes_text") or "").strip()
        return episodes.isdigit() and int(episodes) > 1
    mdl = sources.get("mdl")
    if isinstance(mdl, dict):
        return (mdl.get("media_type") or "").strip().lower() != "movie"
    return False


def _blank_form_fields() -> dict[str, str]:
    return {
        "book[title]": "",
        "book[english_title]": "",
        "book[original_title]": "",
        "book[imdb_id]": "",
        "book[port_id]": "",
        "book[year]": "",
        "book[duration]": "",
        "book[genre]": "",
        "book[original_released_on(1i)]": "",
        "book[original_released_on(2i)]": "",
        "book[original_released_on(3i)]": "",
        "book[released_on(1i)]": "",
        "book[released_on(2i)]": "",
        "book[released_on(3i)]": "",
        "book[tv_released_on(1i)]": "",
        "book[tv_released_on(2i)]": "",
        "book[tv_released_on(3i)]": "",
        "book[web_released_on(1i)]": "",
        "book[web_released_on(2i)]": "",
        "book[web_released_on(3i)]": "",
        "book[rereleased_on(1i)]": "",
        "book[rereleased_on(2i)]": "",
        "book[rereleased_on(3i)]": "",
        "book[nationality]": "",
        "book[publisher]": "",
        "book[warning]": "",
        "book[age]": "",
    }
