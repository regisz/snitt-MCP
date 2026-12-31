"""Thin JSON CLI over SnittClient (stdio-friendly)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from snitt_client.argparse_compat import argument_parser
from snitt_client.client import SnittClient, SnittClientError
from snitt_client.create_sources import SourceReadError
from snitt_client.session import SessionConfigError


def _print_json(payload: dict[str, Any], *, exit_code: int = 0) -> int:
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return exit_code


def _load_text_arg(text: str | None, text_file: str | None) -> str:
    if text_file:
        return Path(text_file).read_text(encoding="utf-8")
    if text is None:
        raise SystemExit("Provide --text or --text-file")
    return text


def build_parser() -> argparse.ArgumentParser:
    """Return the CLI argument parser.

    :rtype: argparse.ArgumentParser
    """
    parser = argument_parser(prog="snitt", description="Snitt.hu sheet client (JSON output)")
    parser.add_argument("--config", help="Cookie file path (default: ~/.snitt-hu-downloader.cfg or SNITT_COOKIE)")
    sub = parser.add_subparsers(dest="command", required=True)

    fetch_parser = sub.add_parser("fetch", help="GET and parse a film sheet")
    fetch_parser.add_argument("--slug", required=True)

    resolve_tag = sub.add_parser("resolve-tag", help="Resolve a tag from the saved catalog, including warning tags")
    resolve_tag.add_argument("--name", required=True)

    resolve_genre = sub.add_parser("resolve-genre", help="Resolve műfaj via genres API")
    resolve_genre.add_argument("--name", required=True)

    list_tags = sub.add_parser("list-tags", help="List saved-catalog tags matching --q, including warning tags")
    list_tags.add_argument("--q", required=True, help="Name fragment (empty/whitespace refused)")

    list_genres = sub.add_parser("list-genres", help="List műfaj autocomplete matches (requires non-empty --q)")
    list_genres.add_argument("--q", required=True, help="Autocomplete query (API q; empty/whitespace refused)")

    plan_tag = sub.add_parser("plan-tag", help="Dry-run plan for open tag add from the saved catalog")
    plan_tag.add_argument("--slug", required=True)
    plan_tag.add_argument("--name", required=True)

    plan_genre = sub.add_parser("plan-genre", help="Dry-run plan for műfaj add")
    plan_genre.add_argument("--slug", required=True)
    plan_genre.add_argument("--name", required=True)

    plan_description = sub.add_parser("plan-description", help="Dry-run plan for description add")
    plan_description.add_argument("--slug", required=True)
    plan_description.add_argument("--text")
    plan_description.add_argument("--text-file")

    apply_tag = sub.add_parser("apply-tag", help="Save open tag from the saved catalog (requires --allow-save)")
    apply_tag.add_argument("--slug", required=True)
    apply_tag.add_argument("--name", required=True)
    apply_tag.add_argument("--allow-save", action="store_true")

    list_warnings = sub.add_parser("list-warnings", help="List the warning tags of a sheet")
    list_warnings.add_argument("--slug", required=True)

    plan_warning = sub.add_parser("plan-warning", help="Dry-run plan for warning tag add from the saved catalog")
    plan_warning.add_argument("--slug", required=True)
    plan_warning.add_argument("--name", required=True)

    apply_warning = sub.add_parser("apply-warning", help="Save warning tag (requires --allow-save)")
    apply_warning.add_argument("--slug", required=True)
    apply_warning.add_argument("--name", required=True)
    apply_warning.add_argument("--allow-save", action="store_true")

    apply_genre = sub.add_parser("apply-genre", help="Save műfaj (requires --allow-save)")
    apply_genre.add_argument("--slug", required=True)
    apply_genre.add_argument("--name", required=True)
    apply_genre.add_argument("--allow-save", action="store_true")

    apply_description = sub.add_parser("apply-description", help="Save description (requires --allow-save)")
    apply_description.add_argument("--slug", required=True)
    apply_description.add_argument("--text")
    apply_description.add_argument("--text-file")
    apply_description.add_argument("--allow-save", action="store_true")

    list_descriptions = sub.add_parser(
        "list-descriptions", help="List descriptions on /filmek/<slug>/leirasok"
    )
    list_descriptions.add_argument("--slug", required=True)

    list_links = sub.add_parser("list-links", help="List external links on /filmek/<slug>/linkek")
    list_links.add_argument("--slug", required=True)

    list_streaming = sub.add_parser("list-streaming", help="List Streaming services from szerkesztés (+ sheet ids)")
    list_streaming.add_argument("--slug", required=True)

    plan_link = sub.add_parser("plan-link", help="Dry-run plan for link add")
    plan_link.add_argument("--slug", required=True)
    plan_link.add_argument("--url", required=True)
    plan_link.add_argument("--title", help="Optional Mentés-step display title")

    apply_link = sub.add_parser("apply-link", help="Save link (requires --allow-save)")
    apply_link.add_argument("--slug", required=True)
    apply_link.add_argument("--url", required=True)
    apply_link.add_argument("--title", help="Mentés-step display title (preferred over Snitt scrape)")
    apply_link.add_argument("--allow-save", action="store_true")

    list_posters = sub.add_parser("list-posters", help="List the posters of a sheet")
    list_posters.add_argument("--slug", required=True)

    list_trailers = sub.add_parser("list-trailers", help="List the trailers of a sheet")
    list_trailers.add_argument("--slug", required=True)

    plan_trailer = sub.add_parser("plan-trailer", help="Dry-run plan for trailer add")
    apply_trailer = sub.add_parser("apply-trailer", help="Save trailer (requires --allow-save)")
    for trailer_parser in (plan_trailer, apply_trailer):
        trailer_parser.add_argument("--slug", required=True)
        trailer_parser.add_argument("--url", required=True, help="YouTube URL")
        trailer_parser.add_argument("--voice", required=True, help="Spoken language in Hungarian, such as japán")
        trailer_parser.add_argument("--subtitle", help="Subtitle language in Hungarian, when the video has subtitles")
    apply_trailer.add_argument("--allow-save", action="store_true")

    plan_del_trailer = sub.add_parser("plan-delete-trailer", help="Dry-run plan to delete an own trailer")
    apply_del_trailer = sub.add_parser("apply-delete-trailer", help="Delete an own trailer (requires --allow-save)")
    for trailer_parser in (plan_del_trailer, apply_del_trailer):
        trailer_parser.add_argument("--slug", required=True)
        trailer_parser.add_argument("--trailer-id", type=int, required=True, help="Id from list-trailers")
    apply_del_trailer.add_argument("--allow-save", action="store_true")

    plan_update_link = sub.add_parser("plan-update-link", help="Dry-run plan to PATCH own link title")
    plan_update_link.add_argument("--link-id", type=int, required=True)
    plan_update_link.add_argument("--title", required=True)
    plan_update_link.add_argument("--url", help="Optional URL override (default: keep current)")

    apply_update_link = sub.add_parser("apply-update-link", help="PATCH own link title (requires --allow-save)")
    apply_update_link.add_argument("--link-id", type=int, required=True)
    apply_update_link.add_argument("--title", required=True)
    apply_update_link.add_argument("--url", help="Optional URL override (default: keep current)")
    apply_update_link.add_argument("--allow-save", action="store_true")

    list_episodes = sub.add_parser("list-episodes", help="List episodes for a sheet (read-only)")
    list_episodes.add_argument("--slug", required=True)

    list_crew = sub.add_parser("list-crew", help="List coverbox crew credits for a sheet (read-only)")
    list_crew.add_argument("--slug", required=True)

    list_cast = sub.add_parser("list-cast", help="List Szereplők rows for a sheet (read-only)")
    list_cast.add_argument("--slug", required=True)

    fetch_contribution = sub.add_parser("fetch-contribution", help="GET /kozremukodesek/<id> (read-only)")
    fetch_contribution.add_argument("--id", type=int, required=True, dest="contribution_id")

    fetch_artist = sub.add_parser("fetch-artist", help="GET /muveszek/<slug> (read-only)")
    fetch_artist.add_argument("--slug", required=True)

    search_artists = sub.add_parser("search-artists", help="Search artists via /kereses and authors API (read-only)")
    search_artists.add_argument("--q", required=True, help="Artist name query (empty/whitespace refused)")
    search_artists.add_argument("--surname", help="Surname in --q when it is not the first word")

    plan_add_crew = sub.add_parser("plan-add-crew", help="Dry-run new crew form (GET only; no POST)")
    plan_add_crew.add_argument("--slug", required=True)
    plan_add_crew.add_argument("--name", required=True)
    plan_add_crew.add_argument("--job", required=True)

    apply_add_crew = sub.add_parser("apply-add-crew", help="POST sampled crew Hozzáadás (requires --allow-save)")
    apply_add_crew.add_argument("--slug", required=True)
    apply_add_crew.add_argument("--name", required=True)
    apply_add_crew.add_argument("--job", required=True)
    apply_add_crew.add_argument("--allow-save", action="store_true")
    apply_add_crew.add_argument("--confirm-new-artist", action="store_true", help="Nobody with the same surname on Snitt is this person")

    plan_del_crew = sub.add_parser("plan-delete-crew", help="Dry-run crew Törlés (GET only; no POST)")
    plan_del_crew.add_argument("--slug", required=True)
    plan_del_crew.add_argument("--contribution-id", type=int, required=True)

    apply_del_crew = sub.add_parser("apply-delete-crew", help="POST sampled crew Törlés (requires --allow-save)")
    apply_del_crew.add_argument("--slug", required=True)
    apply_del_crew.add_argument("--contribution-id", type=int, required=True)
    apply_del_crew.add_argument("--allow-save", action="store_true")

    plan_add_cast = sub.add_parser("plan-add-cast", help="Dry-run single new-cast form (GET only; no POST)")
    plan_add_cast.add_argument("--slug", required=True)
    plan_add_cast.add_argument("--name", required=True)
    plan_add_cast.add_argument("--role", required=True)

    apply_add_cast = sub.add_parser("apply-add-cast", help="POST sampled cast Hozzáadás (requires --allow-save)")
    apply_add_cast.add_argument("--slug", required=True)
    apply_add_cast.add_argument("--name", required=True)
    apply_add_cast.add_argument("--role", required=True)
    apply_add_cast.add_argument("--allow-save", action="store_true")
    apply_add_cast.add_argument("--confirm-new-artist", action="store_true", help="Nobody with the same surname on Snitt is this person")

    plan_edit_cast = sub.add_parser("plan-edit-cast", help="Dry-run cast edit for fields still on the live form (GET only)")
    plan_edit_cast.add_argument("--slug", required=True)
    plan_edit_cast.add_argument("--contribution-id", type=int, required=True)
    plan_edit_cast.add_argument("--name")
    plan_edit_cast.add_argument("--role")
    plan_edit_cast.add_argument("--voice")
    plan_edit_cast.add_argument("--episodes-pattern")

    apply_edit_cast = sub.add_parser("apply-edit-cast", help="POST sampled cast gear Mentés for a role change (requires --allow-save)")
    apply_edit_cast.add_argument("--slug", required=True)
    apply_edit_cast.add_argument("--contribution-id", type=int, required=True)
    apply_edit_cast.add_argument("--name")
    apply_edit_cast.add_argument("--role")
    apply_edit_cast.add_argument("--voice")
    apply_edit_cast.add_argument("--episodes-pattern")
    apply_edit_cast.add_argument("--allow-save", action="store_true")

    plan_del_cast = sub.add_parser("plan-delete-cast", help="Dry-run cast delete from the pages the cast row actually shows")
    plan_del_cast.add_argument("--slug", required=True)
    plan_del_cast.add_argument("--contribution-id", type=int, required=True)

    apply_del_cast = sub.add_parser("apply-delete-cast", help="POST sampled cast Törlés (requires --allow-save)")
    apply_del_cast.add_argument("--slug", required=True)
    apply_del_cast.add_argument("--contribution-id", type=int, required=True)
    apply_del_cast.add_argument("--allow-save", action="store_true")

    apply_add_cast_mass = sub.add_parser("apply-add-cast-mass", help="Refuse mass cast Mentés while #fields names are unknown")
    apply_add_cast_mass.add_argument("--slug", required=True)
    apply_add_cast_mass.add_argument("--allow-save", action="store_true")

    plan_set_voices = sub.add_parser("plan-set-cast-voices", help="Dry-run voices form (GET only; token encoding unknown)")
    plan_set_voices.add_argument("--id", type=int, required=True, dest="contribution_id")
    plan_set_voices.add_argument("--voice", action="append", required=True, dest="voices")

    apply_set_voices = sub.add_parser("apply-set-cast-voices", help="Refuse voices Mentés until a sample exists")
    apply_set_voices.add_argument("--id", type=int, required=True, dest="contribution_id")
    apply_set_voices.add_argument("--voice", action="append", required=True, dest="voices")
    apply_set_voices.add_argument("--allow-save", action="store_true")

    plan_set_main = sub.add_parser("plan-set-main-cast", help="Dry-run set_main PATCH (GET only; no PATCH)")
    plan_set_main.add_argument("--slug", required=True)
    plan_set_main.add_argument("--id", type=int, required=True, dest="contribution_id")

    apply_set_main = sub.add_parser("apply-set-main-cast", help="Refuse set_main until a sample exists")
    apply_set_main.add_argument("--slug", required=True)
    apply_set_main.add_argument("--id", type=int, required=True, dest="contribution_id")
    apply_set_main.add_argument("--allow-save", action="store_true")

    plan_set_episodes = sub.add_parser("plan-set-cast-episodes", help="Dry-run episodes_pattern form (GET only; no POST)")
    plan_set_episodes.add_argument("--id", type=int, required=True, dest="contribution_id")
    plan_set_episodes.add_argument("--pattern", required=True)

    apply_set_episodes = sub.add_parser("apply-set-cast-episodes", help="Refuse episodes Mentés until a sample exists")
    apply_set_episodes.add_argument("--id", type=int, required=True, dest="contribution_id")
    apply_set_episodes.add_argument("--pattern", required=True)
    apply_set_episodes.add_argument("--allow-save", action="store_true")

    fetch_episode = sub.add_parser("fetch-episode", help="GET episode edit modal fields (read-only)")
    fetch_episode.add_argument("--episode-id", type=int, required=True)

    plan_episode = sub.add_parser("plan-update-episode", help="Dry-run Mentés plan for episode titles/air date")
    plan_episode.add_argument("--episode-id", type=int, required=True)
    plan_episode.add_argument("--title", help="Magyar cím (only when a Hungarian title exists)")
    plan_episode.add_argument("--english-title")
    plan_episode.add_argument("--original-title")
    plan_episode.add_argument("--written-by")
    plan_episode.add_argument("--directed-by")
    plan_episode.add_argument("--original-air-date", help="YYYY-MM-DD")
    plan_episode.add_argument("--asian", action=argparse.BooleanOptionalAction, help="Override what the sheet's labels say about the title rules")

    apply_episode = sub.add_parser("apply-update-episode", help="Save episode Mentés (requires --allow-save)")
    apply_episode.add_argument("--episode-id", type=int, required=True)
    apply_episode.add_argument("--title")
    apply_episode.add_argument("--english-title")
    apply_episode.add_argument("--original-title")
    apply_episode.add_argument("--written-by")
    apply_episode.add_argument("--directed-by")
    apply_episode.add_argument("--original-air-date", help="YYYY-MM-DD")
    apply_episode.add_argument("--asian", action=argparse.BooleanOptionalAction, help="Override what the sheet's labels say about the title rules")
    apply_episode.add_argument("--slug", help="Optional slug for CSRF from sheet")
    apply_episode.add_argument("--allow-save", action="store_true")

    plan_streaming = sub.add_parser("plan-streaming", help="Dry-run plan for streaming service add")
    plan_streaming.add_argument("--slug", required=True)
    plan_streaming.add_argument("--service-id", type=int)
    plan_streaming.add_argument("--service-name")

    apply_streaming = sub.add_parser("apply-streaming", help="Save streaming service (requires --allow-save)")
    apply_streaming.add_argument("--slug", required=True)
    apply_streaming.add_argument("--service-id", type=int)
    apply_streaming.add_argument("--service-name")
    apply_streaming.add_argument("--allow-save", action="store_true")

    watchings = sub.add_parser("list-watchings", help="List filmnézések (read-only)")
    watchings.add_argument("--username", default="balage")
    watchings.add_argument("--year", type=int)
    watchings.add_argument("--type", dest="watching_type", choices=["movies", "shortfilms", "series", "miniseries", "talkshows"])
    watchings.add_argument("--tag")
    watchings.add_argument("--place", choices=["cinema", "other"])

    series_span = sub.add_parser("series-watch-span", help="First/latest watch times for a series slug")
    series_span.add_argument("--slug", required=True)
    series_span.add_argument("--username", default="balage")
    series_span.add_argument("--years", required=True, help="Comma-separated years to scan, e.g. 2024,2025")
    series_span.add_argument("--type", dest="watching_type", default="series")

    ratings = sub.add_parser("list-ratings", help="List értékelések with stars and optional review text")
    ratings.add_argument("--username", default="balage")
    ratings.add_argument("--page", type=int, default=1)
    ratings.add_argument("--order")
    ratings.add_argument("--rating", type=int)
    ratings.add_argument("--is-reviewed", dest="is_reviewed", choices=["1", "0"])

    rating_detail = sub.add_parser("fetch-rating", help="Fetch one értékelés detail by id")
    rating_detail.add_argument("--review-id", type=int, required=True)

    watching_form = sub.add_parser("fetch-watching-form", help="GET mark-watched modal (episodes / movie fields)")
    watching_form.add_argument("--slug", required=True)

    plan_watched = sub.add_parser("plan-mark-watched", help="Dry-run plan for Most néztem…")
    plan_watched.add_argument("--slug", required=True)
    plan_watched.add_argument("--episode-id", type=int)
    plan_watched.add_argument("--episode-label")
    plan_watched.add_argument("--season-number", type=int)
    plan_watched.add_argument("--episode-number", type=int)
    plan_watched.add_argument("--review")
    plan_watched.add_argument("--spoiler", action="store_true")
    plan_watched.add_argument("--in-cinema", action="store_true")

    apply_watched = sub.add_parser("apply-mark-watched", help="Save mark-watched (requires --allow-save)")
    apply_watched.add_argument("--slug", required=True)
    apply_watched.add_argument("--episode-id", type=int)
    apply_watched.add_argument("--episode-label")
    apply_watched.add_argument("--season-number", type=int)
    apply_watched.add_argument("--episode-number", type=int)
    apply_watched.add_argument("--review")
    apply_watched.add_argument("--spoiler", action="store_true")
    apply_watched.add_argument("--in-cinema", action="store_true")
    apply_watched.add_argument("--allow-save", action="store_true")

    plan_fav = sub.add_parser("plan-favorite", help="Dry-run favorite heart add/remove")
    plan_fav.add_argument("--slug", required=True)
    plan_fav.add_argument("--want-favorite", required=True, choices=["true", "false"])

    apply_fav = sub.add_parser("apply-favorite", help="Save favorite heart (requires --allow-save)")
    apply_fav.add_argument("--slug", required=True)
    apply_fav.add_argument("--want-favorite", required=True, choices=["true", "false"])
    apply_fav.add_argument("--allow-save", action="store_true")

    plan_rating = sub.add_parser("plan-set-rating", help="Dry-run 1–10 personal star rating")
    plan_rating.add_argument("--slug", required=True)
    plan_rating.add_argument("--stars", type=int, required=True)

    apply_rating = sub.add_parser("apply-set-rating", help="Save personal stars (requires --allow-save)")
    apply_rating.add_argument("--slug", required=True)
    apply_rating.add_argument("--stars", type=int, required=True)
    apply_rating.add_argument("--allow-save", action="store_true")

    plan_review = sub.add_parser("plan-add-review", help="Dry-run Új értékelés text review")
    plan_review.add_argument("--slug", required=True)
    plan_review.add_argument("--text")
    plan_review.add_argument("--text-file")
    plan_review.add_argument("--spoiler", action="store_true")

    apply_review = sub.add_parser("apply-review", help="Save text review (requires --allow-save)")
    apply_review.add_argument("--slug", required=True)
    apply_review.add_argument("--text")
    apply_review.add_argument("--text-file")
    apply_review.add_argument("--spoiler", action="store_true")
    apply_review.add_argument("--allow-save", action="store_true")

    plan_del_w = sub.add_parser("plan-delete-watching", help="Dry-run delete one filmnézés")
    plan_del_w.add_argument("--watching-id", type=int, required=True)

    apply_del_w = sub.add_parser("apply-delete-watching", help="Delete filmnézés (requires --allow-save)")
    apply_del_w.add_argument("--watching-id", type=int, required=True)
    apply_del_w.add_argument("--allow-save", action="store_true")

    plan_del_r = sub.add_parser("plan-delete-review", help="Dry-run delete one értékelés")
    plan_del_r.add_argument("--review-id", type=int, required=True)

    apply_del_r = sub.add_parser("apply-delete-review", help="Delete értékelés (requires --allow-save)")
    apply_del_r.add_argument("--review-id", type=int, required=True)
    apply_del_r.add_argument("--allow-save", action="store_true")

    plan_create = sub.add_parser("plan-create", help="Dry-run plan for a new sheet (no POST)")
    plan_create.add_argument("--kind", required=True, choices=("anime", "asian", "english"))
    plan_create.add_argument("--mal-id", type=int)
    plan_create.add_argument("--mdl-id", help="MyDramaList id-slug, e.g. 713669-the-goblin")
    plan_create.add_argument(
        "--imdb-id",
        help="IMDb title id or URL. Non-anime Gyártó reads companycredits/?ref_=tt_dt_cmpy, then a background browser if needed",
    )
    plan_create.add_argument("--hungarian-title", help="Official Hungarian title when one exists")
    plan_create.add_argument("--english-title", action="append", default=[], help="Further English title; repeatable")

    apply_create = sub.add_parser("apply-create", help="Create a new sheet (requires --allow-save)")
    apply_create.add_argument("--kind", required=True, choices=("anime", "asian", "english"))
    apply_create.add_argument("--mal-id", type=int)
    apply_create.add_argument("--mdl-id")
    apply_create.add_argument("--imdb-id")
    apply_create.add_argument("--hungarian-title")
    apply_create.add_argument("--english-title", action="append", default=[], help="Further English title; repeatable")
    apply_create.add_argument("--allow-save", action="store_true")

    plan_poster = sub.add_parser("plan-poster", help="Dry-run poster plan for an existing sheet (no upload)")
    plan_poster.add_argument("--slug", required=True)
    plan_poster.add_argument("--mal-id", type=int, help="MAL anime id; its large image is used when no URL or file is given")
    plan_poster.add_argument("--image-url", help="https image URL; downloaded only by apply-poster")
    plan_poster.add_argument("--image-file", help="Caller-chosen local image file")

    apply_poster = sub.add_parser("apply-poster", help="Upload a poster (requires --allow-save)")
    apply_poster.add_argument("--slug", required=True)
    apply_poster.add_argument("--mal-id", type=int)
    apply_poster.add_argument("--image-url")
    apply_poster.add_argument("--image-file")
    apply_poster.add_argument("--allow-save", action="store_true")

    plan_full = sub.add_parser("plan-full-create", help="Dry-run full create (no POST)")
    _add_full_create_args(plan_full)
    apply_full = sub.add_parser("apply-full-create", help="Apply full create (requires --allow-save)")
    _add_full_create_args(apply_full)
    apply_full.add_argument("--allow-save", action="store_true")

    plan_repair = sub.add_parser("plan-repair", help="Dry-run repair of an existing sheet (no POST, no new sheet)")
    _add_repair_args(plan_repair)
    apply_repair = sub.add_parser("apply-repair", help="Apply repair (requires --allow-save; no new sheet)")
    _add_repair_args(apply_repair)
    apply_repair.add_argument("--allow-save", action="store_true")
    return parser


def _add_full_create_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--kind", required=True, choices=("anime", "asian", "english"))
    parser.add_argument("--mal-id", type=int)
    parser.add_argument("--mdl-id")
    parser.add_argument("--imdb-id")
    parser.add_argument("--hungarian-title")
    parser.add_argument("--english-title", action="append", default=[], help="Further English title; repeatable")
    parser.add_argument("--image-file", help="Caller-chosen local poster file")
    parser.add_argument("--description", help="Caller-supplied Hungarian description")
    parser.add_argument("--genre", action="append", default=[], help="Caller genre name; repeatable")
    parser.add_argument("--tag", action="append", default=[], help="Caller open tag name; repeatable")
    parser.add_argument("--streaming", action="append", default=[], help="Caller Snitt streaming service; repeatable")


def _add_repair_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--slug", required=True)
    parser.add_argument("--mal-id", type=int, help="MAL id when the sheet has no MAL link yet")
    parser.add_argument("--image-file")
    parser.add_argument("--description")
    parser.add_argument("--genre", action="append", default=[])
    parser.add_argument("--tag", action="append", default=[])
    parser.add_argument("--streaming", action="append", default=[])
    parser.add_argument("--imdb-id", help="IMDb id or title URL found on IMDb")
    parser.add_argument("--premiere", help="Original premiere as YYYY-MM-DD, for example from AniDB")
    parser.add_argument("--only", action="append", help="Repair only this step, such as links or imdb_id; repeatable")


def main(argv: list[str] | None = None) -> int:
    """Run the CLI entrypoint.

    :param list[str] | None argv: Optional argument vector.
    :rtype: int
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    config_path = Path(args.config) if getattr(args, "config", None) else None
    try:
        with SnittClient(config_path=config_path) as client:
            if args.command == "fetch":
                sheet = client.fetch_sheet(args.slug)
                return _print_json({"ok": True, "sheet": sheet.to_dict()})
            if args.command == "resolve-tag":
                tag = client.resolve_tag(args.name)
                return _print_json({"ok": True, "tag": tag.to_dict()})
            if args.command == "resolve-genre":
                tag = client.resolve_genre(args.name, exact_name=args.name)
                return _print_json({"ok": True, "genre": tag.to_dict()})
            if args.command == "list-tags":
                tags = client.list_tags(args.q)
                return _print_json({"ok": True, "q": args.q.strip(), "count": len(tags), "tags": [tag.to_dict() for tag in tags]})
            if args.command == "list-genres":
                genres = client.list_genres(args.q)
                return _print_json(
                    {"ok": True, "q": args.q.strip(), "count": len(genres), "genres": [genre.to_dict() for genre in genres]}
                )
            if args.command == "plan-tag":
                plan = client.plan_add_tag(args.slug, args.name)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "list-warnings":
                warnings = client.list_warnings(client.fetch_sheet(args.slug).slug)
                return _print_json({"ok": True, "count": len(warnings), "warnings": [tag.to_dict() for tag in warnings]})
            if args.command == "plan-warning":
                plan = client.plan_add_warning(args.slug, args.name)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-warning":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_warning(args.slug, args.name)
                result = client.save_tagging(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-genre":
                plan = client.plan_add_genre(args.slug, args.name)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "plan-description":
                text = _load_text_arg(args.text, args.text_file)
                plan = client.plan_add_description(args.slug, text)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-tag":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_tag(args.slug, args.name)
                result = client.save_tagging(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "apply-genre":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_genre(args.slug, args.name)
                result = client.save_tagging(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "apply-description":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                text = _load_text_arg(args.text, args.text_file)
                plan = client.plan_add_description(args.slug, text)
                result = client.save_description(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "list-descriptions":
                descriptions = client.list_descriptions(args.slug)
                return _print_json(
                    {
                        "ok": True,
                        "count": len(descriptions),
                        "descriptions": [entry.to_dict() for entry in descriptions],
                    }
                )
            if args.command == "list-links":
                links = client.list_links(args.slug)
                return _print_json({"ok": True, "count": len(links), "links": [entry.to_dict() for entry in links]})
            if args.command == "list-streaming":
                services = client.list_streaming_services(args.slug)
                return _print_json(
                    {"ok": True, "count": len(services), "streaming": [item.to_dict() for item in services]}
                )
            if args.command == "plan-link":
                plan = client.plan_add_link(args.slug, args.url, title=args.title)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-link":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_link(args.slug, args.url, title=args.title)
                result = client.save_link(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "list-posters":
                posters = client.list_posters(client.fetch_sheet(args.slug).slug)
                return _print_json({"ok": True, "count": len(posters), "posters": [entry.to_dict() for entry in posters]})
            if args.command == "list-trailers":
                trailers = client.list_trailers(client.fetch_sheet(args.slug).slug)
                return _print_json({"ok": True, "count": len(trailers), "trailers": [entry.to_dict() for entry in trailers]})
            if args.command == "plan-trailer":
                plan = client.plan_add_trailer(args.slug, args.url, args.voice, subtitle=args.subtitle)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-trailer":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_trailer(args.slug, args.url, args.voice, subtitle=args.subtitle)
                result = client.save_trailer(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-delete-trailer":
                plan = client.plan_delete_trailer(args.slug, args.trailer_id)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-delete-trailer":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_delete_trailer(args.slug, args.trailer_id)
                result = client.save_delete_trailer(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-update-link":
                plan = client.plan_update_link(args.link_id, args.title, url=args.url)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-update-link":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_update_link(args.link_id, args.title, url=args.url)
                result = client.save_update_link(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "list-episodes":
                episodes = client.list_episodes(args.slug)
                return _print_json(
                    {"ok": True, "count": len(episodes), "episodes": [row.to_dict() for row in episodes]}
                )
            if args.command == "list-crew":
                crew = client.list_crew(args.slug)
                return _print_json({"ok": True, "slug": args.slug, "count": len(crew), "crew": [row.to_dict() for row in crew]})
            if args.command == "list-cast":
                cast = client.list_cast(args.slug)
                return _print_json({"ok": True, "slug": args.slug, "count": len(cast), "cast": [row.to_dict() for row in cast]})
            if args.command == "fetch-contribution":
                contribution = client.fetch_contribution(args.contribution_id)
                return _print_json({"ok": True, "contribution": contribution.to_dict()})
            if args.command == "fetch-artist":
                artist = client.fetch_artist(args.slug)
                return _print_json({"ok": True, "artist": artist.to_dict()})
            if args.command == "search-artists":
                found = client.search_artists(args.q, surname=args.surname)
                return _print_json({
                    "ok": True,
                    "q": args.q.strip(),
                    "search_count": len(found["search_hits"]),
                    "api_count": len(found["api_matches"]),
                    "search_hits": [hit.to_dict() for hit in found["search_hits"]],
                    "api_matches": [hit.to_dict() for hit in found["api_matches"]],
                    "surname_matches": [hit.to_dict() for hit in found["surname_matches"]],
                })
            if args.command == "plan-add-crew":
                plan = client.plan_add_crew(args.slug, args.name, args.job)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-add-crew":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_crew(args.slug, args.name, args.job)
                result = client.apply_add_crew(plan, allow_save=True, confirm_new_artist=args.confirm_new_artist)
                return _print_json(
                    {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "plan-delete-crew":
                plan = client.plan_delete_crew(args.slug, args.contribution_id)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-delete-crew":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_delete_crew(args.slug, args.contribution_id)
                result = client.apply_delete_crew(plan, allow_save=True)
                return _print_json(
                    {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "plan-add-cast":
                plan = client.plan_add_cast(args.slug, args.name, args.role)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-add-cast":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_cast(args.slug, args.name, args.role)
                result = client.apply_add_cast(plan, allow_save=True, confirm_new_artist=args.confirm_new_artist)
                return _print_json(
                    {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "plan-edit-cast":
                plan = client.plan_edit_cast(
                    args.slug, args.contribution_id, name=args.name, role=args.role, voice=args.voice,
                    episodes_pattern=args.episodes_pattern,
                )
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-edit-cast":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_edit_cast(
                    args.slug, args.contribution_id, name=args.name, role=args.role, voice=args.voice,
                    episodes_pattern=args.episodes_pattern,
                )
                result = client.apply_edit_cast(plan, allow_save=True)
                return _print_json(
                    {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "plan-delete-cast":
                plan = client.plan_delete_cast(args.slug, args.contribution_id)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-delete-cast":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_delete_cast(args.slug, args.contribution_id)
                result = client.apply_delete_cast(plan, allow_save=True)
                return _print_json(
                    {"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "apply-add-cast-mass":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                client.apply_add_cast_mass(args.slug, allow_save=True)
            if args.command == "plan-set-cast-voices":
                plan = client.plan_set_cast_voices(args.contribution_id, args.voices)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-set-cast-voices":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_set_cast_voices(args.contribution_id, args.voices)
                client.apply_set_cast_voices(plan, allow_save=True)
            if args.command == "plan-set-main-cast":
                plan = client.plan_set_main_cast(args.slug, args.contribution_id)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-set-main-cast":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_set_main_cast(args.slug, args.contribution_id)
                client.apply_set_main_cast(plan, allow_save=True)
            if args.command == "plan-set-cast-episodes":
                plan = client.plan_set_cast_episodes(args.contribution_id, args.pattern)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-set-cast-episodes":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_set_cast_episodes(args.contribution_id, args.pattern)
                client.apply_set_cast_episodes(plan, allow_save=True)
            if args.command == "fetch-episode":
                form = client.fetch_episode(args.episode_id)
                return _print_json({"ok": True, "episode": form.to_dict()})
            if args.command == "plan-update-episode":
                plan = client.plan_update_episode(
                    args.episode_id,
                    title=args.title,
                    english_title=args.english_title,
                    original_title=args.original_title,
                    written_by=args.written_by,
                    directed_by=args.directed_by,
                    original_air_date=args.original_air_date,
                    asian=args.asian,
                )
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-update-episode":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_update_episode(
                    args.episode_id,
                    title=args.title,
                    english_title=args.english_title,
                    original_title=args.original_title,
                    written_by=args.written_by,
                    directed_by=args.directed_by,
                    original_air_date=args.original_air_date,
                    asian=args.asian,
                )
                result = client.save_update_episode(plan, allow_save=True, slug=args.slug)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-streaming":
                plan = client.plan_add_streaming(
                    args.slug, service_id=args.service_id, service_name=args.service_name
                )
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-streaming":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_add_streaming(
                    args.slug, service_id=args.service_id, service_name=args.service_name
                )
                result = client.save_streaming(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "list-watchings":
                events = client.list_watchings(
                    username=args.username,
                    year=args.year,
                    watching_type=args.watching_type,
                    tag=args.tag,
                    place=args.place,
                )
                return _print_json({"ok": True, "count": len(events), "watchings": [event.to_dict() for event in events]})
            if args.command == "series-watch-span":
                years = [int(part.strip()) for part in args.years.split(",") if part.strip()]
                span = client.series_watch_span(
                    args.slug,
                    username=args.username,
                    years=years,
                    watching_type=args.watching_type,
                )
                return _print_json({"ok": True, "span": span.to_dict()})
            if args.command == "list-ratings":
                is_reviewed = None
                if args.is_reviewed == "1":
                    is_reviewed = True
                elif args.is_reviewed == "0":
                    is_reviewed = False
                entries, meta = client.list_ratings(
                    username=args.username,
                    page=args.page,
                    order=args.order,
                    rating=args.rating,
                    is_reviewed=is_reviewed,
                )
                return _print_json(
                    {
                        "ok": True,
                        "count": len(entries),
                        "meta": meta,
                        "ratings": [entry.to_dict() for entry in entries],
                    }
                )
            if args.command == "fetch-rating":
                entry = client.fetch_rating(args.review_id)
                return _print_json({"ok": True, "rating": entry.to_dict()})
            if args.command == "fetch-watching-form":
                form = client.fetch_watching_form(args.slug)
                return _print_json({"ok": True, "form": form.to_dict()})
            if args.command == "plan-mark-watched":
                plan = client.plan_mark_watched(
                    args.slug,
                    episode_id=args.episode_id,
                    episode_label=args.episode_label,
                    season_number=args.season_number,
                    episode_number=args.episode_number,
                    review=args.review,
                    spoiler=args.spoiler,
                    in_cinema=args.in_cinema,
                )
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-mark-watched":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_mark_watched(
                    args.slug,
                    episode_id=args.episode_id,
                    episode_label=args.episode_label,
                    season_number=args.season_number,
                    episode_number=args.episode_number,
                    review=args.review,
                    spoiler=args.spoiler,
                    in_cinema=args.in_cinema,
                )
                result = client.save_watching(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-favorite":
                plan = client.plan_favorite(args.slug, args.want_favorite == "true")
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-favorite":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_favorite(args.slug, args.want_favorite == "true")
                result = client.save_favorite(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-set-rating":
                plan = client.plan_set_rating(args.slug, args.stars)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-set-rating":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_set_rating(args.slug, args.stars)
                result = client.save_rating(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-add-review":
                text = _load_text_arg(args.text, args.text_file)
                plan = client.plan_add_review(args.slug, text, spoiler=args.spoiler)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-review":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                text = _load_text_arg(args.text, args.text_file)
                plan = client.plan_add_review(args.slug, text, spoiler=args.spoiler)
                result = client.save_review(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-delete-watching":
                plan = client.plan_delete_watching(args.watching_id)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-delete-watching":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_delete_watching(args.watching_id)
                result = client.save_delete_watching(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-delete-review":
                plan = client.plan_delete_review(args.review_id)
                return _print_json({"ok": True, "dry_run": True, "plan": plan.to_dict()})
            if args.command == "apply-delete-review":
                if not args.allow_save:
                    return _print_json({"ok": False, "error": "Refusing write without --allow-save"}, exit_code=2)
                plan = client.plan_delete_review(args.review_id)
                result = client.save_delete_review(plan, allow_save=True)
                return _print_json({"ok": result.ok, "plan": plan.to_dict(), "result": result.to_dict()}, exit_code=0 if result.ok else 1)
            if args.command == "plan-create":
                plan = client.plan_create_sheet(
                    kind=args.kind,
                    mal_id=args.mal_id,
                    mdl_id=args.mdl_id,
                    imdb_id=args.imdb_id,
                    hungarian_title=args.hungarian_title,
                    english_titles=args.english_title,
                )
                return _print_json({"ok": True, "dry_run": True, "saved": False, "plan": plan.to_dict()})
            if args.command == "apply-create":
                if not args.allow_save:
                    return _print_json(
                        {"ok": False, "saved": False, "error": "Refusing write without --allow-save"},
                        exit_code=2,
                    )
                plan = client.plan_create_sheet(
                    kind=args.kind,
                    mal_id=args.mal_id,
                    mdl_id=args.mdl_id,
                    imdb_id=args.imdb_id,
                    hungarian_title=args.hungarian_title,
                    english_titles=args.english_title,
                )
                try:
                    result = client.apply_create_sheet(plan, allow_save=True)
                except SnittClientError as exc:
                    return _print_json(
                        {"ok": False, "saved": False, "error": str(exc), "plan": plan.to_dict()},
                        exit_code=2,
                    )
                return _print_json(
                    {"ok": result.ok, "saved": bool(result.ok), "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "plan-poster":
                plan = client.plan_poster(
                    slug=args.slug,
                    mal_id=args.mal_id,
                    image_url=args.image_url,
                    image_file=args.image_file,
                )
                return _print_json({"ok": True, "dry_run": True, "saved": False, "plan": plan.to_dict()})
            if args.command == "plan-full-create":
                plan = client.plan_full_create(
                    kind=args.kind,
                    mal_id=args.mal_id,
                    mdl_id=args.mdl_id,
                    imdb_id=args.imdb_id,
                    hungarian_title=args.hungarian_title,
                    english_titles=args.english_title,
                    image_file=args.image_file,
                    description=args.description,
                    genres=args.genre,
                    tags=args.tag,
                    streaming=args.streaming,
                )
                return _print_json({"ok": True, "dry_run": True, "saved": False, "plan": plan.to_dict()})
            if args.command == "apply-full-create":
                if not args.allow_save:
                    return _print_json(
                        {"ok": False, "saved": False, "error": "Refusing write without --allow-save"},
                        exit_code=2,
                    )
                plan = client.plan_full_create(
                    kind=args.kind,
                    mal_id=args.mal_id,
                    mdl_id=args.mdl_id,
                    imdb_id=args.imdb_id,
                    hungarian_title=args.hungarian_title,
                    english_titles=args.english_title,
                    image_file=args.image_file,
                    description=args.description,
                    genres=args.genre,
                    tags=args.tag,
                    streaming=args.streaming,
                )
                try:
                    result = client.apply_full_create(plan, allow_save=True)
                except SnittClientError as exc:
                    return _print_json(
                        {"ok": False, "saved": False, "error": str(exc), "plan": plan.to_dict()},
                        exit_code=2,
                    )
                return _print_json(
                    {"ok": result.ok, "saved": bool(result.ok), "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "plan-repair":
                plan = client.plan_repair(
                    slug=args.slug,
                    mal_id=args.mal_id,
                    image_file=args.image_file,
                    description=args.description,
                    genres=args.genre,
                    tags=args.tag,
                    streaming=args.streaming,
                    imdb_id=args.imdb_id,
                    only=args.only,
                    premiere=args.premiere,
                )
                return _print_json({"ok": True, "dry_run": True, "saved": False, "plan": plan})
            if args.command == "apply-repair":
                if not args.allow_save:
                    from snitt_client.source_links import GYARTO_RULE

                    return _print_json(
                        {
                            "ok": False,
                            "saved": False,
                            "error": "Refusing write without --allow-save",
                            "warnings": [GYARTO_RULE],
                        },
                        exit_code=2,
                    )
                plan = client.plan_repair(
                    slug=args.slug,
                    mal_id=args.mal_id,
                    image_file=args.image_file,
                    description=args.description,
                    genres=args.genre,
                    tags=args.tag,
                    streaming=args.streaming,
                    imdb_id=args.imdb_id,
                    only=args.only,
                    premiere=args.premiere,
                )
                try:
                    result = client.apply_repair(plan, allow_save=True)
                except SnittClientError as exc:
                    return _print_json(
                        {"ok": False, "saved": False, "error": str(exc), "plan": plan},
                        exit_code=2,
                    )
                return _print_json(
                    {"ok": result.ok, "saved": bool(result.ok), "plan": plan, "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            if args.command == "apply-poster":
                if not args.allow_save:
                    return _print_json(
                        {"ok": False, "saved": False, "error": "Refusing write without --allow-save"},
                        exit_code=2,
                    )
                plan = client.plan_poster(
                    slug=args.slug,
                    mal_id=args.mal_id,
                    image_url=args.image_url,
                    image_file=args.image_file,
                )
                try:
                    result = client.apply_poster(plan, allow_save=True)
                except SnittClientError as exc:
                    return _print_json(
                        {"ok": False, "saved": False, "error": str(exc), "plan": plan.to_dict()},
                        exit_code=2,
                    )
                return _print_json(
                    {"ok": result.ok, "saved": bool(result.ok), "plan": plan.to_dict(), "result": result.to_dict()},
                    exit_code=0 if result.ok else 1,
                )
            return _print_json({"ok": False, "error": f"Unknown command {args.command}"}, exit_code=2)
    except (SessionConfigError, SnittClientError, SourceReadError, *httpx_error_types()) as exc:
        return _print_json({"ok": False, "error": str(exc)}, exit_code=1)


def httpx_error_types() -> tuple:
    """Return httpx exception types for CLI catch.

    :rtype: tuple
    """
    import httpx

    return (httpx.HTTPError,)


if __name__ == "__main__":
    raise SystemExit(main())
