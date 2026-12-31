"""Local stdio MCP server over SnittClient (thin adapter)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from snitt_client.artist_names import artist_problem
from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import SourceReadError
from snitt_client.guide import SKILL_NAME, guide_prompt, guide_section, guide_sections, guide_text
from snitt_client.session import SessionConfigError
from snitt_client.source_links import OTHER_STREAMING_RULE

ClientFactory = Callable[[], SnittClient]
_TOOL_ERRORS = (SessionConfigError, SnittClientError, SourceReadError, OSError, httpx.HTTPError)

TOOL_NAMES: tuple[str, ...] = (
    "snitt_guide",
    "snitt_fetch_sheet",
    "snitt_resolve_tag",
    "snitt_resolve_genre",
    "snitt_list_tags",
    "snitt_list_genres",
    "snitt_plan_add_tag",
    "snitt_plan_add_genre",
    "snitt_plan_add_description",
    "snitt_apply_tag",
    "snitt_list_warnings",
    "snitt_plan_add_warning",
    "snitt_apply_warning",
    "snitt_apply_genre",
    "snitt_apply_description",
    "snitt_list_descriptions",
    "snitt_list_links",
    "snitt_list_streaming",
    "snitt_list_episodes",
    "snitt_list_crew",
    "snitt_list_cast",
    "snitt_fetch_episode",
    "snitt_fetch_contribution",
    "snitt_fetch_artist",
    "snitt_search_artists",
    "snitt_plan_add_crew",
    "snitt_apply_add_crew",
    "snitt_plan_delete_crew",
    "snitt_apply_delete_crew",
    "snitt_plan_add_cast",
    "snitt_apply_add_cast",
    "snitt_plan_edit_cast",
    "snitt_apply_edit_cast",
    "snitt_plan_delete_cast",
    "snitt_apply_delete_cast",
    "snitt_apply_add_cast_mass",
    "snitt_plan_set_cast_voices",
    "snitt_apply_set_cast_voices",
    "snitt_plan_set_main_cast",
    "snitt_apply_set_main_cast",
    "snitt_plan_set_cast_episodes",
    "snitt_apply_set_cast_episodes",
    "snitt_plan_add_link",
    "snitt_apply_link",
    "snitt_list_posters",
    "snitt_list_trailers",
    "snitt_plan_add_trailer",
    "snitt_apply_trailer",
    "snitt_plan_delete_trailer",
    "snitt_apply_delete_trailer",
    "snitt_plan_update_link",
    "snitt_apply_update_link",
    "snitt_plan_update_episode",
    "snitt_apply_update_episode",
    "snitt_plan_add_streaming",
    "snitt_apply_streaming",
    "snitt_verify_sheet",
    "snitt_list_watchings",
    "snitt_series_watch_span",
    "snitt_list_ratings",
    "snitt_fetch_rating",
    "snitt_fetch_watching_form",
    "snitt_plan_mark_watched",
    "snitt_apply_mark_watched",
    "snitt_plan_favorite",
    "snitt_apply_favorite",
    "snitt_plan_set_rating",
    "snitt_apply_set_rating",
    "snitt_plan_add_review",
    "snitt_apply_review",
    "snitt_plan_delete_watching",
    "snitt_apply_delete_watching",
    "snitt_plan_delete_review",
    "snitt_apply_delete_review",
    "snitt_plan_create_sheet",
    "snitt_apply_create_sheet",
    "snitt_plan_poster",
    "snitt_apply_poster",
    "snitt_plan_full_create",
    "snitt_apply_full_create",
    "snitt_plan_repair",
    "snitt_apply_repair",
)

# MCP clients (e.g. Cursor) may skip approval prompts for tools with this hint.
_READ_ONLY = ToolAnnotations(readOnlyHint=True)

# Sheet rules shown to other chats in the tool descriptions.
SHEET_RULE_ANIME = (
    "Anime sheet data comes from MAL; show the IMDb link when one exists. "
    "The help line do not use IMDb is for Asian live-action sheets sourced from MyDramaList, DramaWiki, and AsianWiki, "
    "not for that anime IMDb link."
)
SHEET_RULE_GYARTO = (
    "Anime Gyártó is the MAL studios list. Any other sheet uses IMDb Production Companies. "
    "Do not copy MAL producers or OMDb Production. If the chosen source cannot be read, leave Gyártó empty and say so. "
    "IMDb Company Credits URL: take the title IMDb URL and append companycredits/?ref_=tt_dt_cmpy#production. "
    "The fragment is not sent; request https://www.imdb.com/title/<id>/companycredits/?ref_=tt_dt_cmpy. "
    "If that GET returns a challenge or an unreadable page, open the same URL in a background browser and read only the "
    "Production Companies names. If the browser shows a challenge or captcha, stop, leave Gyártó empty, and say so. "
    "Do not solve a captcha, bypass a challenge, or use a hidden API."
)
SHEET_RULE_DURATION = (
    "Series duration stays empty: Snitt has no episode-length field. "
    "Fill duration only when the sheet is not a series."
)
SHEET_RULE_LOCKED = (
    "A filled field missing from form.edit_book is locked and can change only by hibabejelentés. Repair reports that field as locked "
    "and does not treat the missing form field as a hard error. Repair does not submit hibajavitas. An empty field still on the form "
    "can still be planned."
)
SHEET_RULE_BOOK_MENTES = (
    "Apply-repair POSTs the sampled form.edit_book Mentés only when allow_save is true, and only for fields still present on the "
    "form. Locked fields absent from the form are not posted. Repair does not submit hibajavitas."
)
REPAIR_OPTIONS = (
    "imdb_id takes an id or title URL found on IMDb; when the plan has no IMDb id, search IMDb and pass it. IMDb can list an OVA or "
    "special as an episode of the series, with its own id. only limits the repair to the named steps: links, genres, tags, "
    "streaming, poster, description, imdb_id, end_year, publisher, duration, premiere. Omit only to repair everything. "
    "An empty original premiere (Eredeti bemutató) is planned from the MAL Aired start date, unless the sheet's year, episode 1, or a "
    "second MAL link speaks against it. When it is not planned, look it up on AniDB and pass premiere as YYYY-MM-DD. It locks after the save. "
)
SHEET_RULE_FULL_CREATE = "Full-create is create, then the same repair."
SHEET_RULE_LINKS = (
    "Add links only when the source gives the URL: MAL, AniDB, AniList, Crunchyroll if available, Wikipedia, "
    "official site, IMDb. " + OTHER_STREAMING_RULE
)
SHEET_RULE_SOROZAT = "A series gets the sorozat genre."
SHEET_RULE_SUGO = (
    "Follow https://snitt.hu/sugo/filmadatlap, https://snitt.hu/sugo/cimkek, https://snitt.hu/sugo/alapok, and "
    "https://snitt.hu/sugo/hibak-az-oldalon."
)
SHEET_RULE_ARTIST = (
    "Artist pages https://snitt.hu/sugo/filmadatlap-muveszek and https://snitt.hu/sugo/muveszek: read tools list crew "
    "and cast and fetch artist pages; artist writes are later work. Anime cast order source is Anime News Network, "
    "and only for order."
)
DONGHUA_SOURCE_RULE = (
    "For a Chinese anime (donghua) cast and crew also come from Bangumi (bangumi.tv, among the external links of the MAL page) and "
    "AniList; say that there is no source only when all three are empty. "
)
SHEET_RULE_CAST = (
    "Cast commands are query, create, edit while a field is still on the live form, and delete. Anime cast data comes from MAL. "
    + DONGHUA_SOURCE_RULE +
    "Before adding a person, read how Snitt already stores that name. Stored Snitt order wins. A new artist is family name first, "
    "with no comma. A voice-only anime role is written with (hang). Plan first. Apply-add-cast POSTs the sampled Hozzáadás only "
    "when allow_save is true, and only the sampled fields utf8, contribution[is_crew]=0, contribution[name], contribution[role], "
    "and commit=Hozzáadás. Apply refuses without allow_save. Apply-edit-cast POSTs the sampled gear Mentés only for a role change, "
    "and on another user's row it can only fill in an empty role. "
    "A name, voice, or episodes change was not in that sample. Apply-delete-cast POSTs the sampled Törlés, body _method=delete. "
    "A requested edit field missing from the live form is not editable, not a command error. Do not submit hibajavitas. Edit and "
    "delete read the cast-row Menü gear and the form that gear opens. Delete is planned only when that form shows Törlés. Do not "
    "invent a delete endpoint. The episode form is a separate edit and is not posted by these commands. After an allowed write, "
    "re-read the cast list and verify."
)
SHEET_RULE_CREW = (
    DONGHUA_SOURCE_RULE +
    "Crew job must be one of these form values: alkotó, rendező, forgatókönyvíró, író, operatőr, zeneszerző, "
    "executive producer, producer, gyártásvezető, vágó, hangmérnök, hang, karaktertervező, főanimátor, animátor, "
    "díszlettervező, jelmeztervező, látványtervező, speciális effektusok, vizuális effektusok, művészeti rendező, "
    "sminkes, fodrász, kaszkadőr, szerkesztő, koreográfus, feliratozó (némafilm), casting. "
    "Unambiguous MAL mappings: Director → rendező; Original Creator → alkotó; Music → zeneszerző; "
    "Character Design → karaktertervező; Producer → producer; Editing → vágó; Director of Photography → operatőr; "
    "Special Effects → speciális effektusok; Key Animation → animátor; In-Between Animation → animátor; "
    "Animation Director → főanimátor; Chief Animation Director → főanimátor. "
    "2nd Key Animation → animátor only when treated as animation drawing; if unsure, skip. "
    "Skip a MAL role that maps to more than one job or to none, including Script, Series Composition, Sound Director, "
    "Art Director, Assistant Producer, Associate Producer, Planning, Background Art, Color Design, Sound Effects, "
    "Storyboard, Episode Director, and theme-song roles. "
    "Snitt stored name order wins. When the artist is new, use family name first without a comma. "
    "Add one person and one job at a time. If one person has two unambiguous jobs, add both rows. "
    "Do not re-add a person already on the sheet for the same job."
)
SHEET_RULE_CREW_DELETE = (
    "Crew delete uses the sampled Törlés control: POST /kozremukodesek/<id> with body _method=delete, XHR headers, and "
    "X-CSRF-Token from the page. The browser confirm text is Biztosan törlöd? Refuse without allow_save. With allow_save, "
    "delete only that contribution id, then re-fetch the sheet crew list. Do not store or log cookies or the token."
)
FETCH_SHEET_DESCRIPTION = (
    "Fetch and parse a Snitt film sheet by slug (GET only). basic_data has the title, other titles (English before original; Snitt does "
    "not label them), years, premiere dates, length, age rating, producers (Gyártó), and the sheet's IMDb id; null or an empty list "
    "means the sheet does not show it."
)
TRAILER_RULE = (
    "Only a YouTube URL works. Give voice (spoken language) and subtitle (only when the video has subtitles) as Hungarian language "
    "names, such as japán or angol. Do not guess the video or its languages."
)
POSTER_IMAGE_RULE = (
    "image_file (a local path) or image_url (https only), else the large MAL image of mal_id. It is not checked whether it is an official "
    "poster, so look at it first."
)
ARTIST_CHECK_RULE = (
    "The name is searched first. When nobody has exactly this name but the surname is on Snitt, nothing is saved and candidates lists the "
    "possible other spellings; pass confirm_new_artist=true only when none of them is this person. Two artist pages with the same name are "
    "always refused. "
)
EPISODE_TITLE_RULE = (
    "original_title is checked before the save, because the field locks. On an Asian sheet (japán, koreai, kínai, tajvani, thai, ...; also "
    "anime and donghua) it is <original script> (<transcription>), such as 鑑定士は不遇職 (Kanteishi wa Fuguushoku); an original title in "
    "Latin letters stands alone. On any other sheet the transcription is needed only beside a Hungarian title, in the "
    "same order, such as Матрица (Matritsa). The sheet's genres and nationalities decide; asian overrides them."
)
SHEET_RULE_TAGS = (
    "Tag lookup reads the saved catalog, including warning tags. The catalog comes from https://snitt.hu/cimkek/osszes and "
    "https://snitt.hu/cimkek/figyelmezteto. The usage note is the text shown on the tag page; a tag with no note stays empty. When a plain "
    "and a warning tag share a name, lookup by name and tag add use the plain tag; the tag list shows both. Warning tags "
    "have their own tools: snitt_list_warnings, snitt_plan_add_warning, snitt_apply_warning. The sheet page does not list them."
)
# Every tool description repeats the rules of its own step, so the text that a client loads first stays short.
INSTRUCTIONS = (
    "Snitt.hu sheet tools. Before you fix or edit a snitt.hu sheet, call snitt_guide first: it has the workflow and the rules. "
    "Prefer plan_* dry-runs first. Writes require allow_save=true and only when Balázs explicitly allowed the change. "
    "Session comes from SNITT_COOKIE or ~/.snitt-hu-downloader.cfg — never from tool args."
)
SHEET_RULE_ASIAN_CREATE = (
    "An anime or other Asian sheet is created only when the source gives the full premiere date. Its Angol cím lists every English title: "
    "pass the ones that the source page does not label as English in english_titles; the plan notes show the candidates."
)
CREATE_SHEET_RULES = " ".join((
    SHEET_RULE_ANIME, SHEET_RULE_ASIAN_CREATE, SHEET_RULE_GYARTO, SHEET_RULE_DURATION, SHEET_RULE_SOROZAT, SHEET_RULE_SUGO, SHEET_RULE_ARTIST,
))
REPAIR_SHEET_RULES = " ".join((
    SHEET_RULE_ANIME, SHEET_RULE_GYARTO, SHEET_RULE_DURATION, SHEET_RULE_LOCKED, SHEET_RULE_BOOK_MENTES, SHEET_RULE_LINKS,
    SHEET_RULE_SOROZAT, SHEET_RULE_SUGO, SHEET_RULE_ARTIST,
))
FULL_CREATE_SHEET_RULES = " ".join((
    SHEET_RULE_FULL_CREATE, CREATE_SHEET_RULES, SHEET_RULE_LOCKED, SHEET_RULE_BOOK_MENTES, SHEET_RULE_LINKS,
))


def _client_factory(config_path: Path | None = None) -> ClientFactory:
    def factory() -> SnittClient:
        return SnittClient(config_path=config_path)

    return factory


def _error_payload(exc: Exception) -> dict[str, Any]:
    return {"ok": False, "error": str(exc), "error_type": type(exc).__name__}


def create_mcp(
    client_factory: ClientFactory | None = None, config_path: Path | None = None, *, instructions_prefix: str = "", **server_options: Any,
) -> FastMCP:
    """Create a FastMCP server exposing SnittClient operations as tools.

    Session cookies come from ENV/config via SnittClient (never from tool args).

    :param ClientFactory | None client_factory: Optional factory for tests.
    :param Path | None config_path: Optional cookie file override for the default factory.
    :param str instructions_prefix: Text put before the server instructions (remote server).
    :param Any server_options: Extra ``FastMCP`` options, such as the auth settings of the remote server.
    :rtype: FastMCP
    """
    factory = client_factory or _client_factory(config_path)
    mcp = FastMCP(
        name="snitt",
        instructions=instructions_prefix + INSTRUCTIONS,
        **server_options,
    )

    @mcp.tool(
        name="snitt_guide",
        description=(
            "Egy snitt.hu adatlap javítása vagy szerkesztése előtt először ezt hívd meg. Visszaadja a munkafolyamatot és a szabályokat (SKILL.md). "
            "A section egy szakaszt ad vissza, számmal (4) vagy a címe részletével (Névkeresés). Read-only."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_guide(section: str | None = None) -> dict[str, Any]:
        try:
            return {"ok": True, "guide": guide_section(section) if section else guide_text(), "sections": guide_sections()}
        except (OSError, ValueError) as exc:
            return _error_payload(exc)

    @mcp.prompt(name=SKILL_NAME, title="Snitt-adatlap javítása", description="Egy snitt.hu adatlap szokásos javítása, a végén önellenőrzéssel.")
    def snitt_repair_prompt(url: str) -> str:
        return guide_prompt(url)

    @mcp.tool(name="snitt_fetch_sheet", description=FETCH_SHEET_DESCRIPTION, annotations=_READ_ONLY)
    def snitt_fetch_sheet(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                sheet = client.fetch_sheet(slug)
                return {"ok": True, "sheet": sheet.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_resolve_tag",
        description=(
            "Resolve a tag from the saved catalog, including a warning tag and its usage note. " + SHEET_RULE_TAGS
        ),
        annotations=_READ_ONLY,
    )
    def snitt_resolve_tag(name: str) -> dict[str, Any]:
        try:
            with factory() as client:
                tag = client.resolve_tag(name)
                return {"ok": True, "tag": tag.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(name="snitt_resolve_genre", description="Resolve a műfaj id via /api/genres_with_names.json.", annotations=_READ_ONLY)
    def snitt_resolve_genre(name: str) -> dict[str, Any]:
        try:
            with factory() as client:
                genre = client.resolve_genre(name, exact_name=name)
                return {"ok": True, "genre": genre.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_tags",
        description=(
            "List saved-catalog tags whose name contains q, including warning tags and usage notes. Non-empty q required. "
            + SHEET_RULE_TAGS
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_tags(q: str) -> dict[str, Any]:
        try:
            with factory() as client:
                tags = client.list_tags(q)
                return {"ok": True, "q": q.strip(), "count": len(tags), "tags": [tag.to_dict() for tag in tags]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_genres",
        description=(
            "List műfaj autocomplete matches (GET /api/genres_with_names.json?q=). "
            "Non-empty q required (empty → 403). No verified pagination params."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_genres(q: str) -> dict[str, Any]:
        try:
            with factory() as client:
                genres = client.list_genres(q)
                return {
                    "ok": True,
                    "q": q.strip(),
                    "count": len(genres),
                    "genres": [genre.to_dict() for genre in genres],
                }
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_tag",
        description=(
            "Dry-run plan to add an open tag from the saved catalog (no POST). For a warning tag use snitt_plan_add_warning. " + SHEET_RULE_TAGS
        ),
    )
    def snitt_plan_add_tag(slug: str, name: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_tag(slug, name)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(name="snitt_plan_add_genre", description="Dry-run plan to add a műfaj (no POST).")
    def snitt_plan_add_genre(slug: str, name: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_genre(slug, name)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(name="snitt_plan_add_description", description="Dry-run plan to add a description (no POST).")
    def snitt_plan_add_description(slug: str, text: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_description(slug, text)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_tag",
        description=(
            "POST an open tag only when allow_save=true, then re-fetch verify. Default refuses writes. "
            "For a warning tag use snitt_apply_warning. " + SHEET_RULE_TAGS
        ),
    )
    def snitt_apply_tag(slug: str, name: str, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_tag first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_tag(slug, name)
                result = client.save_tagging(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_warnings",
        description="List the warning tags (figyelmeztető címkék) of a sheet from GET /filmek/<slug>/warnings (read-only).",
        annotations=_READ_ONLY,
    )
    def snitt_list_warnings(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                warnings = client.list_warnings(client.fetch_sheet(slug).slug)
                return {"ok": True, "slug": slug, "count": len(warnings), "warnings": [tag.to_dict() for tag in warnings]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_warning",
        description="Dry-run plan to add a warning tag (figyelmeztető címke) from the saved catalog (no POST). " + SHEET_RULE_TAGS,
    )
    def snitt_plan_add_warning(slug: str, name: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_warning(slug, name)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_warning",
        description=(
            "POST a warning tag (figyelmeztető címke) only when allow_save=true, then verify on the sheet's warning list. "
            "Default refuses writes. " + SHEET_RULE_TAGS
        ),
    )
    def snitt_apply_warning(slug: str, name: str, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_warning first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_warning(slug, name)
                result = client.save_tagging(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_genre",
        description="POST a műfaj only when allow_save=true, then re-fetch verify. Default refuses writes.",
    )
    def snitt_apply_genre(slug: str, name: str, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_genre first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_genre(slug, name)
                result = client.save_tagging(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_description",
        description="POST a description only when allow_save=true, then verify on leirasok list. Default refuses writes.",
    )
    def snitt_apply_description(slug: str, text: str, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_description first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_description(slug, text)
                result = client.save_description(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_descriptions",
        description="List descriptions from GET /filmek/<slug>/leirasok (read-only HTML parse).",
        annotations=_READ_ONLY,
    )
    def snitt_list_descriptions(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                descriptions = client.list_descriptions(slug)
                return {
                    "ok": True,
                    "count": len(descriptions),
                    "descriptions": [entry.to_dict() for entry in descriptions],
                }
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_links",
        description="List external links from GET /filmek/<slug>/linkek (read-only).",
        annotations=_READ_ONLY,
    )
    def snitt_list_links(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                links = client.list_links(slug)
                return {"ok": True, "count": len(links), "links": [entry.to_dict() for entry in links]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_streaming",
        description=(
            "List Streaming catalog from szerkesztés (Hozzáadás ?service= ids) merged with sheet coverbox. "
            "Read-only GET."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_streaming(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                services = client.list_streaming_services(slug)
                return {"ok": True, "count": len(services), "streaming": [item.to_dict() for item in services]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_link",
        description="Dry-run plan to add an external link (POST …/linkek/add; no POST until apply).",
    )
    def snitt_plan_add_link(slug: str, url: str, title: str | None = None) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_link(slug, url, title=title)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_link",
        description=(
            "POST a link only when allow_save=true, then verify on linkek list. "
            "Mentés confirm always uses the provided title (or host default), never Snitt's scraped page title. "
            "Default refuses writes."
        ),
    )
    def snitt_apply_link(
        slug: str, url: str, allow_save: bool = False, title: str | None = None
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_link first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_link(slug, url, title=title)
                result = client.save_link(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_posters",
        description=(
            "List the posters of a sheet with id, full-size image URL, uploader and date (GET /filmek/<slug>/plakatok). on_sheet marks "
            "the one shown on the sheet page. Read-only."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_posters(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                posters = client.list_posters(client.fetch_sheet(slug).slug)
                return {"ok": True, "slug": slug, "count": len(posters), "posters": [entry.to_dict() for entry in posters]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_trailers",
        description="List the trailers of a sheet with YouTube id, voice and subtitle language (GET /filmek/<slug>/trailerek). Read-only.",
        annotations=_READ_ONLY,
    )
    def snitt_list_trailers(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                trailers = client.list_trailers(client.fetch_sheet(slug).slug)
                return {"ok": True, "slug": slug, "count": len(trailers), "trailers": [entry.to_dict() for entry in trailers]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_trailer",
        description="Dry-run plan to add a trailer (POST /filmek/<slug>/trailerek; no POST until apply). " + TRAILER_RULE,
    )
    def snitt_plan_add_trailer(slug: str, url: str, voice: str, subtitle: str | None = None) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_trailer(slug, url, voice, subtitle=subtitle)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_trailer",
        description=(
            "POST a trailer only when allow_save=true, then verify on the trailer list. Default refuses writes. " + TRAILER_RULE
        ),
    )
    def snitt_apply_trailer(
        slug: str, url: str, voice: str, subtitle: str | None = None, allow_save: bool = False
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_trailer first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_trailer(slug, url, voice, subtitle=subtitle)
                result = client.save_trailer(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_delete_trailer",
        description=(
            "Dry-run plan to delete a trailer by the trailer_id from snitt_list_trailers (no POST). Snitt offers Törlés only for the "
            "user's own trailer; for any other the plan is refused."
        ),
    )
    def snitt_plan_delete_trailer(slug: str, trailer_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_delete_trailer(slug, trailer_id)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_delete_trailer",
        description=(
            "Delete the user's own trailer only when allow_save=true, then verify on the trailer list. Cannot be undone. "
            "Default refuses writes."
        ),
    )
    def snitt_apply_delete_trailer(slug: str, trailer_id: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_delete_trailer first",
            }
        try:
            with factory() as client:
                plan = client.plan_delete_trailer(slug, trailer_id)
                result = client.save_delete_trailer(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_episodes",
        description=(
            "List episodes for a sheet in page order (GET /filmek/<slug>/epizodok): id, season, number, title (Hungarian), english/original "
            "titles, air date, and Írta/Rendezte when those cells are present. An episode has no title only when title, english_title and "
            "original_title are all null. number_text shows specials (spec) and numbers such as 7.5, where episode_number is null. Read-only."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_episodes(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                rows = client.list_episodes(slug)
                return {"ok": True, "slug": slug, "episodes": [row.to_dict() for row in rows]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_crew",
        description=(
            "List coverbox crew credits from GET /filmek/<slug> (role, name, artist path, contribution id). Read-only. "
            + SHEET_RULE_CREW
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_crew(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                rows = client.list_crew(slug)
                return {"ok": True, "slug": slug, "count": len(rows), "crew": [row.to_dict() for row in rows]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_cast",
        description=(
            "List Szereplők rows from GET /filmek/<slug>: actor, role, contribution id, and Hungarian voice when the "
            "microphone title is present. An empty role means the actor is on the sheet but the role is not filled in; do not add that "
            "actor again. Read-only. " + SHEET_RULE_CAST
        ),
        annotations=_READ_ONLY,
    )
    def snitt_list_cast(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                rows = client.list_cast(slug)
                return {"ok": True, "slug": slug, "count": len(rows), "cast": [row.to_dict() for row in rows]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_fetch_contribution",
        description="GET /kozremukodesek/<id>: role, artist, and film. Read-only.",
        annotations=_READ_ONLY,
    )
    def snitt_fetch_contribution(contribution_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                snapshot = client.fetch_contribution(contribution_id)
                return {"ok": True, "contribution": snapshot.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_fetch_artist",
        description=(
            "GET /muveszek/<slug>: name, nationality label, author_data rows. The roles and works are not returned, so do not call an artist "
            "page empty from this answer; open the page itself. Read-only."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_fetch_artist(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                snapshot = client.fetch_artist(slug)
                return {"ok": True, "artist": snapshot.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_search_artists",
        description=(
            "Search artists with GET /kereses?q= and GET /api/authors_with_names_and_birthdays_deathdays.json?q=. "
            "Non-empty q required (empty authors API → 403). Read-only. "
            "When nobody has exactly this name, surname_matches lists the artists with the same surname, the most similar first: Snitt may store "
            "the person in another spelling. The surname is the first word of q; for a name in given-name-first order pass surname. "
            "Snitt stored name order wins. When the artist is new, use family name first without a comma."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_search_artists(q: str, surname: str | None = None) -> dict[str, Any]:
        try:
            with factory() as client:
                found = client.search_artists(q, surname=surname)
                return {
                    "ok": True,
                    "q": q.strip(),
                    "search_hits": [hit.to_dict() for hit in found["search_hits"]],
                    "api_matches": [hit.to_dict() for hit in found["api_matches"]],
                    "surname_matches": [hit.to_dict() for hit in found["surname_matches"]],
                }
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_crew",
        description=(
            "Dry-run GET /filmek/<slug>/kozremukodesek/uj?contribution[is_crew]=true. Returns known form fields. No POST. "
            "Apply POSTs the sampled Hozzáadás fields only when allow_save=true. " + SHEET_RULE_CREW
        ),
    )
    def snitt_plan_add_crew(slug: str, name: str, job: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_crew(slug, name, job)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_add_crew",
        description=(
            "POST sampled crew Hozzáadás to /filmek/<slug>/kozremukodesek only when allow_save=true, then re-fetch the crew list. "
            "Default refuses writes. " + ARTIST_CHECK_RULE + SHEET_RULE_CREW
        ),
    )
    def snitt_apply_add_crew(
        slug: str, name: str, job: str, allow_save: bool = False, confirm_new_artist: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {"ok": False, "error": "Refusing write without allow_save=true", "dry_run_hint": "Use snitt_plan_add_crew first"}
        try:
            with factory() as client:
                plan = client.plan_add_crew(slug, name, job)
                if not plan.already_present and (problem := artist_problem(plan.artist, confirm_new_artist=confirm_new_artist)):
                    return {"ok": False, "error": problem, "candidates": plan.artist["candidates"], "plan": plan.to_dict()}
                result = client.apply_add_crew(plan, allow_save=True, confirm_new_artist=confirm_new_artist)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_delete_crew",
        description=(
            "Dry-run GET /kozremukodesek/<id>/szerkesztes and confirm the sampled Törlés control. No POST. "
            + SHEET_RULE_CREW_DELETE
        ),
    )
    def snitt_plan_delete_crew(slug: str, contribution_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_delete_crew(slug, contribution_id)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_delete_crew",
        description=(
            "POST sampled crew Törlés only when allow_save=true, then re-fetch the crew list. Default refuses writes. "
            + SHEET_RULE_CREW_DELETE
        ),
    )
    def snitt_apply_delete_crew(slug: str, contribution_id: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_delete_crew first",
            }
        try:
            with factory() as client:
                plan = client.plan_delete_crew(slug, contribution_id)
                result = client.apply_delete_crew(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_cast",
        description=(
            "Dry-run GET /filmek/<slug>/kozremukodesek/uj single cast form. Returns known form fields. No POST. "
            "Apply POSTs the sampled Hozzáadás fields only when allow_save is true. " + SHEET_RULE_CAST
        ),
    )
    def snitt_plan_add_cast(slug: str, name: str, role: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_cast(slug, name, role)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_add_cast",
        description=(
            "POST sampled cast Hozzáadás to /filmek/<slug>/kozremukodesek only when allow_save=true, then re-fetch the cast list. "
            "Default refuses writes. Only the sampled fields are sent. " + ARTIST_CHECK_RULE + SHEET_RULE_CAST
        ),
    )
    def snitt_apply_add_cast(
        slug: str, name: str, role: str, allow_save: bool = False, confirm_new_artist: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {"ok": False, "error": "Refusing write without allow_save=true", "dry_run_hint": "Use snitt_plan_add_cast first"}
        try:
            with factory() as client:
                plan = client.plan_add_cast(slug, name, role)
                if not plan.already_present and (problem := artist_problem(plan.artist, confirm_new_artist=confirm_new_artist)):
                    return {"ok": False, "error": problem, "candidates": plan.artist["candidates"], "plan": plan.to_dict()}
                result = client.apply_add_cast(plan, allow_save=True, confirm_new_artist=confirm_new_artist)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_edit_cast",
        description=(
            "Dry-run cast edit. GETs the cast-row Menü gear form and plans only fields still on that form. A missing field is not "
            "editable. No POST. " + SHEET_RULE_CAST
        ),
    )
    def snitt_plan_edit_cast(
        slug: str, contribution_id: int, name: str | None = None, role: str | None = None, voice: str | None = None,
        episodes_pattern: str | None = None,
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_edit_cast(
                    slug, contribution_id, name=name, role=role, voice=voice, episodes_pattern=episodes_pattern,
                )
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_edit_cast",
        description=(
            "POST the sampled cast gear Mentés for a role change only when allow_save=true, then re-read the role. On another "
            "user's row it can fill in an empty role, but not change one. Default refuses writes. A name, voice, or episodes change is refused. " + SHEET_RULE_CAST
        ),
    )
    def snitt_apply_edit_cast(
        slug: str, contribution_id: int, name: str | None = None, role: str | None = None, voice: str | None = None,
        episodes_pattern: str | None = None, allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False, "error": "Refusing write without allow_save=true", "dry_run_hint": "Use snitt_plan_edit_cast first",
            }
        try:
            with factory() as client:
                plan = client.plan_edit_cast(
                    slug, contribution_id, name=name, role=role, voice=voice, episodes_pattern=episodes_pattern,
                )
                result = client.apply_edit_cast(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_delete_cast",
        description=(
            "Dry-run cast delete. Reports whether the cast-row Menü gear form shows Törlés. No POST. " + SHEET_RULE_CAST
        ),
    )
    def snitt_plan_delete_cast(slug: str, contribution_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_delete_cast(slug, contribution_id)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_delete_cast",
        description=(
            "POST the sampled cast Törlés to /kozremukodesek/<id> with body _method=delete only when allow_save=true, then re-fetch "
            "the cast list. Default refuses writes. " + SHEET_RULE_CAST
        ),
    )
    def snitt_apply_delete_cast(slug: str, contribution_id: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False, "error": "Refusing write without allow_save=true", "dry_run_hint": "Use snitt_plan_delete_cast first",
            }
        try:
            with factory() as client:
                plan = client.plan_delete_cast(slug, contribution_id)
                result = client.apply_delete_cast(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_add_cast_mass",
        description="Refuse mass cast Mentés while GET mass_actors_form #fields row names are unknown. No invented fields.",
    )
    def snitt_apply_add_cast_mass(slug: str, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {"ok": False, "error": "Refusing write without allow_save=true"}
        try:
            with factory() as client:
                client.apply_add_cast_mass(slug, allow_save=True)
                return {"ok": False, "error": "unreachable"}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_set_cast_voices",
        description=(
            "Dry-run GET /kozremukodesek/<id>/edit_voices. Known field contribution[voice_author_tokens]; POST encoding "
            "unknown without a Mentés sample. No PATCH."
        ),
    )
    def snitt_plan_set_cast_voices(contribution_id: int, voices: list[str]) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_set_cast_voices(contribution_id, voices)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_set_cast_voices",
        description="Refuse voices Mentés until a sanitized sample exists. Default refuses writes.",
    )
    def snitt_apply_set_cast_voices(contribution_id: int, voices: list[str], allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {"ok": False, "error": "Refusing write without allow_save=true"}
        try:
            with factory() as client:
                plan = client.plan_set_cast_voices(contribution_id, voices)
                client.apply_set_cast_voices(plan, allow_save=True)
                return {"ok": False, "error": "unreachable"}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_set_main_cast",
        description="Dry-run GET /filmek/<slug>/fobb-szereplok-megadasa set_main PATCH href. No PATCH.",
    )
    def snitt_plan_set_main_cast(slug: str, contribution_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_set_main_cast(slug, contribution_id)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_set_main_cast",
        description="Refuse set_main until a sanitized sample exists. Default refuses writes.",
    )
    def snitt_apply_set_main_cast(slug: str, contribution_id: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {"ok": False, "error": "Refusing write without allow_save=true"}
        try:
            with factory() as client:
                plan = client.plan_set_main_cast(slug, contribution_id)
                client.apply_set_main_cast(plan, allow_save=True)
                return {"ok": False, "error": "unreachable"}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_set_cast_episodes",
        description="Dry-run GET /kozremukodesek/<id>/edit_episodes field contribution[episodes_pattern]. No PATCH.",
    )
    def snitt_plan_set_cast_episodes(contribution_id: int, pattern: str) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_set_cast_episodes(contribution_id, pattern)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_set_cast_episodes",
        description="Refuse episodes Mentés until a sanitized sample exists. Default refuses writes.",
    )
    def snitt_apply_set_cast_episodes(contribution_id: int, pattern: str, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {"ok": False, "error": "Refusing write without allow_save=true"}
        try:
            with factory() as client:
                plan = client.plan_set_cast_episodes(contribution_id, pattern)
                client.apply_set_cast_episodes(plan, allow_save=True)
                return {"ok": False, "error": "unreachable"}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_fetch_episode",
        description=(
            "GET /epizodok/<id>/szerkesztes modal fields (title/english/original/air date when editable). "
            "Read-only; field set shrinks after titles are filled."
        ),
        annotations=_READ_ONLY,
    )
    def snitt_fetch_episode(episode_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                form = client.fetch_episode(episode_id)
                return {"ok": True, "episode": form.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_update_episode",
        description=(
            "Dry-run Mentés plan for episode titles/air date. "
            "Omit unchanged fields; magyar only when a Hungarian title exists. "
            "Skipped keys = not on current Mentés form (use hibajavítás manually). " + EPISODE_TITLE_RULE
        ),
    )
    def snitt_plan_update_episode(
        episode_id: int,
        title: str | None = None,
        english_title: str | None = None,
        original_title: str | None = None,
        written_by: str | None = None,
        directed_by: str | None = None,
        original_air_date: str | None = None,
        asian: bool | None = None,
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_update_episode(
                    episode_id,
                    title=title,
                    english_title=english_title,
                    original_title=original_title,
                    written_by=written_by,
                    directed_by=directed_by,
                    original_air_date=original_air_date,
                    asian=asian,
                )
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_update_episode",
        description=(
            "POST episode Mentés only when allow_save=true, then re-fetch verify. "
            "Default refuses writes. Prefer snitt_plan_update_episode first. "
            "A locked field is not written: ok is false when any requested field is locked, and nothing is posted when all are. "
            "ok is also false when a field that was not requested changed. " + EPISODE_TITLE_RULE
        ),
    )
    def snitt_apply_update_episode(
        episode_id: int,
        allow_save: bool = False,
        title: str | None = None,
        english_title: str | None = None,
        original_title: str | None = None,
        written_by: str | None = None,
        directed_by: str | None = None,
        original_air_date: str | None = None,
        asian: bool | None = None,
        slug: str | None = None,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_update_episode first",
            }
        try:
            with factory() as client:
                plan = client.plan_update_episode(
                    episode_id,
                    title=title,
                    english_title=english_title,
                    original_title=original_title,
                    written_by=written_by,
                    directed_by=directed_by,
                    original_air_date=original_air_date,
                    asian=asian,
                )
                result = client.save_update_episode(plan, allow_save=True, slug=slug)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_update_link",
        description=(
            "Dry-run plan to PATCH an existing link title via /linkek/<id>/szerkesztes. "
            "Only links you added are editable (no edit form otherwise)."
        ),
    )
    def snitt_plan_update_link(link_id: int, title: str, url: str | None = None) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_update_link(link_id, title, url=url)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_update_link",
        description=(
            "PATCH link title/url only when allow_save=true (own added links only). "
            "Default refuses writes."
        ),
    )
    def snitt_apply_update_link(
        link_id: int, title: str, allow_save: bool = False, url: str | None = None
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_update_link first",
            }
        try:
            with factory() as client:
                plan = client.plan_update_link(link_id, title, url=url)
                result = client.save_update_link(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_streaming",
        description=(
            "Dry-run plan to add a Streaming service (POST …/streaming?service=<id>). "
            "Pass service_id and/or exact service_name from snitt_list_streaming."
        ),
    )
    def snitt_plan_add_streaming(
        slug: str, service_id: int | None = None, service_name: str | None = None
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_streaming(slug, service_id=service_id, service_name=service_name)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_streaming",
        description="POST streaming only when allow_save=true, then verify on sheet. Default refuses writes.",
    )
    def snitt_apply_streaming(
        slug: str,
        service_id: int | None = None,
        service_name: str | None = None,
        allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_streaming first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_streaming(slug, service_id=service_id, service_name=service_name)
                result = client.save_streaming(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_verify_sheet",
        description="Re-fetch a sheet and optionally check that an expected tag/műfaj name is present (GET only).",
        annotations=_READ_ONLY,
    )
    def snitt_verify_sheet(slug: str, expected_tag: str | None = None) -> dict[str, Any]:
        try:
            with factory() as client:
                sheet = client.fetch_sheet(slug)
                payload: dict[str, Any] = {"ok": True, "sheet": sheet.to_dict()}
                if expected_tag is not None:
                    present = sheet.has_tag_named(expected_tag)
                    payload["expected_tag"] = expected_tag
                    payload["expected_tag_present"] = present
                    payload["ok"] = present
                return payload
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_watchings",
        description="List Balázs filmnézések rows (GET /tagok/<user>/filmnezesek). Optional year/type/tag/place filters.",
        annotations=_READ_ONLY,
    )
    def snitt_list_watchings(
        year: int | None = None,
        watching_type: str | None = None,
        tag: str | None = None,
        place: str | None = None,
        username: str = "balage",
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                events = client.list_watchings(
                    username=username,
                    year=year,
                    watching_type=watching_type,
                    tag=tag,
                    place=place,
                )
                return {"ok": True, "count": len(events), "watchings": [event.to_dict() for event in events]}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_series_watch_span",
        description="First/latest watch times for a series slug from filmnézések year pages. finished_at not available on site.",
    )
    def snitt_series_watch_span(
        slug: str,
        years: list[int],
        watching_type: str = "series",
        username: str = "balage",
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                span = client.series_watch_span(
                    slug,
                    username=username,
                    years=years,
                    watching_type=watching_type,
                )
                return {"ok": True, "span": span.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_list_ratings",
        description="List Balázs értékelések: personal stars (and stars_percent=stars*10) plus review text when present.",
        annotations=_READ_ONLY,
    )
    def snitt_list_ratings(
        page: int = 1,
        order: str | None = None,
        rating: int | None = None,
        is_reviewed: bool | None = None,
        username: str = "balage",
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                entries, meta = client.list_ratings(
                    username=username,
                    page=page,
                    order=order,
                    rating=rating,
                    is_reviewed=is_reviewed,
                )
                return {
                    "ok": True,
                    "count": len(entries),
                    "meta": meta,
                    "ratings": [entry.to_dict() for entry in entries],
                }
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_fetch_rating",
        description="Fetch one értékelés by id: stars, optional review text, rated_at; community_average_percent is site average.",
        annotations=_READ_ONLY,
    )
    def snitt_fetch_rating(review_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                entry = client.fetch_rating(review_id)
                return {"ok": True, "rating": entry.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_fetch_watching_form",
        description="GET mark-watched modal: series episode options or movie in_cinema fields (no POST).",
        annotations=_READ_ONLY,
    )
    def snitt_fetch_watching_form(slug: str) -> dict[str, Any]:
        try:
            with factory() as client:
                form = client.fetch_watching_form(slug)
                return {"ok": True, "form": form.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_mark_watched",
        description="Dry-run plan for Most néztem… (POST filmnezesek). Series needs episode_id or episode_label.",
    )
    def snitt_plan_mark_watched(
        slug: str,
        episode_id: int | None = None,
        episode_label: str | None = None,
        season_number: int | None = None,
        episode_number: int | None = None,
        review: str | None = None,
        spoiler: bool = False,
        in_cinema: bool = False,
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_mark_watched(
                    slug,
                    episode_id=episode_id,
                    episode_label=episode_label,
                    season_number=season_number,
                    episode_number=episode_number,
                    review=review,
                    spoiler=spoiler,
                    in_cinema=in_cinema,
                )
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_mark_watched",
        description="POST mark-watched only when allow_save=true, then verify filmnézések. Default refuses writes.",
    )
    def snitt_apply_mark_watched(
        slug: str,
        episode_id: int | None = None,
        episode_label: str | None = None,
        season_number: int | None = None,
        episode_number: int | None = None,
        review: str | None = None,
        spoiler: bool = False,
        in_cinema: bool = False,
        allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_mark_watched first",
            }
        try:
            with factory() as client:
                plan = client.plan_mark_watched(
                    slug,
                    episode_id=episode_id,
                    episode_label=episode_label,
                    season_number=season_number,
                    episode_number=episode_number,
                    review=review,
                    spoiler=spoiler,
                    in_cinema=in_cinema,
                )
                result = client.save_watching(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_favorite",
        description="Dry-run favorite heart plan (add POST …/kedvenc-filmek or remove POST /kedvenc-filmek/<id> _method=delete).",
    )
    def snitt_plan_favorite(slug: str, want_favorite: bool) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_favorite(slug, want_favorite)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_favorite",
        description="POST favorite heart only when allow_save=true, then re-fetch verify. Default refuses writes.",
    )
    def snitt_apply_favorite(slug: str, want_favorite: bool, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_favorite first",
            }
        try:
            with factory() as client:
                plan = client.plan_favorite(slug, want_favorite)
                result = client.save_favorite(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_set_rating",
        description="Dry-run personal 1–10 star rating via POST /ertekelesek/set_rating?book_id=… (_method=patch).",
    )
    def snitt_plan_set_rating(slug: str, stars: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_set_rating(slug, stars)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_set_rating",
        description="POST personal stars only when allow_save=true, then re-fetch verify. Default refuses writes.",
    )
    def snitt_apply_set_rating(slug: str, stars: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_set_rating first",
            }
        try:
            with factory() as client:
                plan = client.plan_set_rating(slug, stars)
                result = client.save_rating(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_add_review",
        description="Dry-run Új értékelés text review (POST /ertekelesek). No POST.",
    )
    def snitt_plan_add_review(slug: str, text: str, spoiler: bool = False) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_add_review(slug, text, spoiler=spoiler)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_review",
        description="POST text review only when allow_save=true, then verify film értékelések list. Default refuses writes.",
    )
    def snitt_apply_review(slug: str, text: str, spoiler: bool = False, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_add_review first",
            }
        try:
            with factory() as client:
                plan = client.plan_add_review(slug, text, spoiler=spoiler)
                result = client.save_review(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_delete_watching",
        description="Dry-run delete one filmnézés (POST /filmnezesek/<id> _method=delete). No POST.",
    )
    def snitt_plan_delete_watching(watching_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_delete_watching(watching_id)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_delete_watching",
        description="Delete filmnézés only when allow_save=true, then verify detail gone. Default refuses writes.",
    )
    def snitt_apply_delete_watching(watching_id: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_delete_watching first",
            }
        try:
            with factory() as client:
                plan = client.plan_delete_watching(watching_id)
                result = client.save_delete_watching(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_delete_review",
        description="Dry-run delete one értékelés (POST /ertekelesek/<id> _method=delete). No POST.",
    )
    def snitt_plan_delete_review(review_id: int) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_delete_review(review_id)
                return {"ok": True, "dry_run": True, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_delete_review",
        description="Delete értékelés only when allow_save=true, then verify detail gone. Default refuses writes.",
    )
    def snitt_apply_delete_review(review_id: int, allow_save: bool = False) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_delete_review first",
            }
        try:
            with factory() as client:
                plan = client.plan_delete_review(review_id)
                result = client.save_delete_review(plan, allow_save=True)
                return {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_create_sheet",
        description=(
            "Dry-run plan for a new Snitt sheet from the form-named source "
            "(anime MAL, Asian MyDramaList, English IMDb). No POST. "
            + CREATE_SHEET_RULES
        ),
    )
    def snitt_plan_create_sheet(
        kind: str,
        mal_id: int | None = None,
        mdl_id: str | None = None,
        imdb_id: str | None = None,
        hungarian_title: str | None = None,
        english_titles: list[str] | None = None,
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_create_sheet(
                    kind=kind,
                    mal_id=mal_id,
                    mdl_id=mdl_id,
                    imdb_id=imdb_id,
                    hungarian_title=hungarian_title,
                    english_titles=english_titles,
                )
                return {"ok": True, "dry_run": True, "saved": False, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_create_sheet",
        description=(
            "POST /filmek only when allow_save=true, after search finds no existing title, "
            "then re-fetch the 302 Location sheet. Default refuses writes. "
            + CREATE_SHEET_RULES
        ),
    )
    def snitt_apply_create_sheet(
        kind: str,
        mal_id: int | None = None,
        mdl_id: str | None = None,
        imdb_id: str | None = None,
        hungarian_title: str | None = None,
        english_titles: list[str] | None = None,
        allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "saved": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_create_sheet first",
            }
        try:
            with factory() as client:
                plan = client.plan_create_sheet(
                    kind=kind,
                    mal_id=mal_id,
                    mdl_id=mdl_id,
                    imdb_id=imdb_id,
                    hungarian_title=hungarian_title,
                    english_titles=english_titles,
                )
                result = client.apply_create_sheet(plan, allow_save=True)
                return {"ok": result.ok, "saved": bool(result.ok), "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_poster",
        description=(
            "Dry-run poster plan for an existing sheet slug. GET form only; no download and no upload. chosen is the image that apply would "
            "use: " + POSTER_IMAGE_RULE
        ),
    )
    def snitt_plan_poster(
        slug: str,
        mal_id: int | None = None,
        image_url: str | None = None,
        image_file: str | None = None,
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_poster(slug=slug, mal_id=mal_id, image_url=image_url, image_file=image_file)
                return {"ok": True, "dry_run": True, "saved": False, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_poster",
        description=(
            "POST a poster only when allow_save=true, if the sheet has no poster yet. The image is " + POSTER_IMAGE_RULE + " A URL is "
            "downloaded to a temporary file, checked by its content (JPG, PNG, or WEBP, up to 5 MB), and deleted at the end. "
            "Success is 302 to the sheet and a /system/covers/ image. Default refuses writes."
        ),
    )
    def snitt_apply_poster(
        slug: str,
        mal_id: int | None = None,
        image_url: str | None = None,
        image_file: str | None = None,
        allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "saved": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_poster first",
            }
        try:
            with factory() as client:
                plan = client.plan_poster(slug=slug, mal_id=mal_id, image_url=image_url, image_file=image_file)
                result = client.apply_poster(plan, allow_save=True)
                return {"ok": result.ok, "saved": bool(result.ok), "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_full_create",
        description=(
            "Dry-run create, then the same repair plan for the sheet that create would produce, including book[imdb_id], "
            "book[end_year], and Gyártó. Links only when the source gives the URL. No POST. "
            + FULL_CREATE_SHEET_RULES
        ),
    )
    def snitt_plan_full_create(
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
    ) -> dict[str, Any]:
        try:
            with factory() as client:
                plan = client.plan_full_create(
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
                return {"ok": True, "dry_run": True, "saved": False, "plan": plan.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_full_create",
        description=(
            "Apply create, then the existing repair path, only when allow_save=true. Refuses when the title already exists. "
            "Episode create refuses until a sanitized Mentés sample exists. Default refuses writes. "
            + FULL_CREATE_SHEET_RULES
        ),
    )
    def snitt_apply_full_create(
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
        allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            return {
                "ok": False,
                "saved": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_full_create first",
            }
        try:
            with factory() as client:
                plan = client.plan_full_create(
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
                result = client.apply_full_create(plan, allow_save=True)
                return {"ok": result.ok, "saved": bool(result.ok), "plan": plan.to_dict(), "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_plan_repair",
        description=(
            "Dry-run repair of an existing sheet. Does not create a sheet. Links only when the source gives the URL: "
            "MAL, AniDB, AniList, Crunchyroll if available, Wikipedia, official site, IMDb. "
            "Lists missing links. Episode create is planned only; apply refuses it. No POST. "
            + REPAIR_OPTIONS
            + REPAIR_SHEET_RULES
        ),
    )
    def snitt_plan_repair(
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
        try:
            with factory() as client:
                plan = client.plan_repair(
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
                return {"ok": True, "dry_run": True, "saved": False, "plan": plan}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    @mcp.tool(
        name="snitt_apply_repair",
        description=(
            "Apply repair of an existing sheet only when allow_save=true. Never creates a sheet. "
            "Episode create refuses until a sanitized Mentés sample exists. Default refuses writes. "
            + REPAIR_OPTIONS
            + REPAIR_SHEET_RULES
        ),
    )
    def snitt_apply_repair(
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
        allow_save: bool = False,
    ) -> dict[str, Any]:
        if not allow_save:
            from snitt_client.source_links import GYARTO_RULE

            return {
                "ok": False,
                "saved": False,
                "error": "Refusing write without allow_save=true",
                "dry_run_hint": "Use snitt_plan_repair first",
                "warnings": [GYARTO_RULE],
            }
        try:
            with factory() as client:
                plan = client.plan_repair(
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
                result = client.apply_repair(plan, allow_save=True)
                return {"ok": result.ok, "saved": bool(result.ok), "plan": plan, "result": result.to_dict()}
        except _TOOL_ERRORS as exc:
            return _error_payload(exc)

    return mcp


def list_tool_names(mcp: FastMCP | None = None) -> list[str]:
    """Return registered tool names for docs/tests.

    :param FastMCP | None mcp: Optional server; creates a default one when omitted.
    :rtype: list[str]
    """
    server = mcp or create_mcp(client_factory=lambda: SnittClient(cookie_header="browser=test"))
    return sorted(tool.name for tool in server._tool_manager.list_tools())


def main() -> None:
    """Run the Snitt MCP server on stdio."""
    create_mcp().run(transport="stdio")


if __name__ == "__main__":
    main()
