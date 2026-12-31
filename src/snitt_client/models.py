"""Dataclasses for sheet snapshots and save plans."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class TagRef:
    """One Snitt cimke/műfaj reference resolved from HTML or autocomplete JSON."""

    name: str
    href: str | None = None
    tag_id: int | None = None
    note: str = ""
    kinds: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class StreamingRef:
    """One streaming service shown on a sheet or szerkesztés Streaming table."""

    name: str
    service_id: int | None = None
    already_present: bool = False
    can_add: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class LinkEntry:
    """One external link from GET /filmek/<slug>/linkek."""

    link_id: int
    url: str
    title: str | None = None
    username: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class TrailerEntry:
    """One trailer from GET /filmek/<slug>/trailerek."""

    trailer_id: int
    youtube_id: str | None
    voice: str | None = None
    subtitle: str | None = None
    username: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class PosterEntry:
    """One poster from GET /filmek/<slug>/plakatok. ``on_sheet`` marks the one shown on the sheet page."""

    poster_id: int
    image_url: str
    username: str | None = None
    created_at: str | None = None
    on_sheet: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class DescriptionEntry:
    """One description from GET /filmek/<slug>/leirasok."""

    description_id: int
    text: str
    path: str
    username: str | None = None
    created_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class CrewEntry:
    """One crew credit from the film sheet coverbox."""

    role: str
    name: str
    artist_path: str
    contribution_id: int | None = None
    in_more_crew: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class CastEntry:
    """One cast row from the film sheet Szereplők block. ``role`` is empty when the sheet has none for that row."""

    actor_name: str
    actor_path: str
    role: str
    contribution_id: int | None = None
    contribution_path: str | None = None
    hungarian_voice_name: str | None = None
    hungarian_voice_path: str | None = None
    in_more_actors: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class ArtistDataRow:
    """One label/value row from ``table.author_data`` on a művész page."""

    label: str
    value: str
    href: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class ArtistSnapshot:
    """Parsed GET ``/muveszek/<slug>`` artist page."""

    slug: str
    name: str
    nationality: str | None = None
    data_rows: tuple[ArtistDataRow, ...] = ()
    roles_heading: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "slug": self.slug,
            "name": self.name,
            "nationality": self.nationality,
            "data_rows": [row.to_dict() for row in self.data_rows],
            "roles_heading": self.roles_heading,
        }


@dataclass(frozen=True)
class ContributionSnapshot:
    """Parsed GET ``/kozremukodesek/<id>`` contribution page."""

    contribution_id: int
    role: str
    artist_name: str | None = None
    artist_path: str | None = None
    artist_id: int | None = None
    film_slug: str | None = None
    film_title: str | None = None
    film_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class CastCrewWritePlan:
    """Dry-run plan for a verified crew/cast write form. Crew apply needs allow_save and the Hozzáadás sample."""

    kind: str
    method: str
    path: str
    fields: dict[str, str]
    form_get_path: str
    apply_allowed: bool = False
    already_present: bool = False
    slug: str | None = None
    contribution_id: int | None = None
    job_choices: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    artist: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "form_get_path": self.form_get_path,
            "apply_allowed": self.apply_allowed,
            "already_present": self.already_present,
            "slug": self.slug,
            "contribution_id": self.contribution_id,
            "job_choices": list(self.job_choices),
            "notes": list(self.notes),
            "artist": self.artist,
        }


@dataclass(frozen=True)
class CastEditPlan:
    """Dry-run plan for a cast edit. A requested field missing from the live form is not editable, not a command error."""

    kind: str
    slug: str
    contribution_id: int
    actor_name: str
    role: str
    requested: dict[str, str]
    editable_fields: tuple[str, ...]
    not_editable_fields: tuple[str, ...]
    planned_fields: dict[str, str]
    apply_allowed: bool = False
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "contribution_id": self.contribution_id,
            "actor_name": self.actor_name,
            "role": self.role,
            "requested": dict(self.requested),
            "editable_fields": list(self.editable_fields),
            "not_editable_fields": list(self.not_editable_fields),
            "planned_fields": dict(self.planned_fields),
            "apply_allowed": self.apply_allowed,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class CastDeletePlan:
    """Dry-run plan for cast delete. ``delete_available`` is true only when the sampled Törlés control is on a fetched page."""

    kind: str
    slug: str
    contribution_id: int
    actor_name: str
    role: str
    delete_available: bool
    method: str
    path: str
    fields: dict[str, str]
    apply_allowed: bool = False
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "contribution_id": self.contribution_id,
            "actor_name": self.actor_name,
            "role": self.role,
            "delete_available": self.delete_available,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "apply_allowed": self.apply_allowed,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ArtistSearchHit:
    """One artist match from GET ``/kereses`` or the authors autocomplete JSON."""

    name: str
    artist_id: int | None = None
    slug: str | None = None
    href: str | None = None
    source: str = "authors_api"

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass
class SheetSnapshot:
    """Parsed film sheet state from GET /filmek/<slug>."""

    slug: str
    url: str
    title: str
    csrf_token: str | None
    header_tags: list[TagRef] = field(default_factory=list)
    open_tags: list[TagRef] = field(default_factory=list)
    all_tags: list[TagRef] = field(default_factory=list)
    description_nav_text: str | None = None
    links_nav_text: str | None = None
    streaming: list[StreamingRef] = field(default_factory=list)
    has_add_tag_link: bool = False
    has_add_genre_link: bool = False
    has_add_description_link: bool = False
    has_add_link_link: bool = False
    book_id: int | None = None
    is_favorite: bool = False
    favorite_href: str | None = None
    favorite_id: int | None = None
    personal_stars: float | None = None
    set_rating_path: str | None = None
    has_mark_watched_link: bool = False
    has_add_review_link: bool = False
    basic_data: dict[str, Any] = field(default_factory=dict)

    def has_tag_named(self, name: str) -> bool:
        """Return whether any visible /cimkek link uses this display name.

        :param str name: Exact display name as on the sheet.
        :rtype: bool
        """
        return any(tag.name == name for tag in self.all_tags)

    def has_streaming_named(self, name: str) -> bool:
        """Return whether the coverbox Streaming block lists this service name.

        :param str name: Exact service display name (e.g. Disney+).
        :rtype: bool
        """
        return any(item.name == name for item in self.streaming)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict without CSRF secret values.

        :rtype: dict[str, Any]
        """
        return {
            "slug": self.slug,
            "url": self.url,
            "title": self.title,
            "basic_data": dict(self.basic_data),
            "csrf_token_present": bool(self.csrf_token),
            "header_tags": [tag.to_dict() for tag in self.header_tags],
            "open_tags": [tag.to_dict() for tag in self.open_tags],
            "all_tags": [tag.to_dict() for tag in self.all_tags],
            "description_nav_text": self.description_nav_text,
            "links_nav_text": self.links_nav_text,
            "streaming": [item.to_dict() for item in self.streaming],
            "has_add_tag_link": self.has_add_tag_link,
            "has_add_genre_link": self.has_add_genre_link,
            "has_add_description_link": self.has_add_description_link,
            "has_add_link_link": self.has_add_link_link,
            "book_id": self.book_id,
            "is_favorite": self.is_favorite,
            "favorite_href": self.favorite_href,
            "favorite_id": self.favorite_id,
            "personal_stars": self.personal_stars,
            "set_rating_path": self.set_rating_path,
            "has_mark_watched_link": self.has_mark_watched_link,
            "has_add_review_link": self.has_add_review_link,
        }


@dataclass(frozen=True)
class TaggingPlan:
    """Dry-run plan for POST /filmek/<slug>/cimkezesek (open tag, műfaj, or warning tag)."""

    kind: str
    slug: str
    name: str
    tag_id: int
    method: str
    path: str
    fields: dict[str, str]
    already_present: bool
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "name": self.name,
            "tag_id": self.tag_id,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "already_present": self.already_present,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class DescriptionPlan:
    """Dry-run plan for POST /filmek/<slug>/leirasok."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    text_length: int
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict with description text redacted by default.

        :rtype: dict[str, Any]
        """
        fields = dict(self.fields)
        if "description[description]" in fields:
            fields["description[description]"] = f"[text len={self.text_length}]"
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": fields,
            "text_length": self.text_length,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class LinkPlan:
    """Dry-run plan for POST /filmek/<slug>/linkek/add."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    url: str
    already_present: bool
    title_explicit: bool = False
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "url": self.url,
            "already_present": self.already_present,
            "title_explicit": self.title_explicit,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class TrailerPlan:
    """Dry-run plan for POST /filmek/<slug>/trailerek."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    youtube_id: str
    already_present: bool
    existing: tuple[TrailerEntry, ...] = ()
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "youtube_id": self.youtube_id,
            "already_present": self.already_present,
            "existing": [entry.to_dict() for entry in self.existing],
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class LinkUpdatePlan:
    """Dry-run plan for PATCH /linkek/<id> (own links only)."""

    kind: str
    link_id: int
    method: str
    path: str
    fields: dict[str, str]
    url: str
    current_title: str | None
    title: str
    editable: bool
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "link_id": self.link_id,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "url": self.url,
            "current_title": self.current_title,
            "title": self.title,
            "editable": self.editable,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class StreamingPlan:
    """Dry-run plan for POST /filmek/<slug>/streaming?service=<id> (Rails UJS add)."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    service_id: int
    service_name: str
    already_present: bool
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "service_id": self.service_id,
            "service_name": self.service_name,
            "already_present": self.already_present,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class EpisodeOption:
    """One ``watching[episode_id]`` select option from the watching modal."""

    episode_id: int
    label: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass
class WatchingFormSnapshot:
    """Parsed GET ``/filmek/<slug>/filmnezesek/uj`` modal form."""

    slug: str
    title: str | None
    path: str
    is_series: bool
    episodes: list[EpisodeOption] = field(default_factory=list)
    has_in_cinema: bool = False
    has_episode_review: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "slug": self.slug,
            "title": self.title,
            "path": self.path,
            "is_series": self.is_series,
            "episodes": [episode.to_dict() for episode in self.episodes],
            "has_in_cinema": self.has_in_cinema,
            "has_episode_review": self.has_episode_review,
        }


@dataclass(frozen=True)
class WatchingPlan:
    """Dry-run plan for POST ``/filmek/<slug>/filmnezesek`` (mark watched)."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    is_series: bool
    episode_id: int | None
    episode_label: str | None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        fields = dict(self.fields)
        if "watching[review]" in fields and fields["watching[review]"]:
            fields["watching[review]"] = f"[text len={len(self.fields['watching[review]'])}]"
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": fields,
            "is_series": self.is_series,
            "episode_id": self.episode_id,
            "episode_label": self.episode_label,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class FavoritePlan:
    """Dry-run plan for favorite heart toggle (POST kedvenc-filmek)."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    want_favorite: bool
    currently_favorite: bool
    favorite_id: int | None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "want_favorite": self.want_favorite,
            "currently_favorite": self.currently_favorite,
            "favorite_id": self.favorite_id,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class RatingPlan:
    """Dry-run plan for personal 1–10 star rating via set_rating."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    book_id: int
    stars: int
    previous_stars: float | None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict (authenticity_token redacted).

        :rtype: dict[str, Any]
        """
        fields = dict(self.fields)
        if "authenticity_token" in fields:
            fields["authenticity_token"] = "[redacted]"
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": fields,
            "book_id": self.book_id,
            "stars": self.stars,
            "previous_stars": self.previous_stars,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ReviewPlan:
    """Dry-run plan for POST ``/ertekelesek`` text review."""

    kind: str
    slug: str
    method: str
    path: str
    fields: dict[str, str]
    book_id: int
    text_length: int
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict with review text redacted.

        :rtype: dict[str, Any]
        """
        fields = dict(self.fields)
        if "review[review]" in fields:
            fields["review[review]"] = f"[text len={self.text_length}]"
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "fields": fields,
            "book_id": self.book_id,
            "text_length": self.text_length,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class DeletePlan:
    """Dry-run plan for Rails UJS destroy (POST path + ``_method=delete``)."""

    kind: str
    resource_id: int
    method: str
    path: str
    fields: dict[str, str]
    notes: tuple[str, ...] = ()
    slug: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        payload = {
            "kind": self.kind,
            "resource_id": self.resource_id,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "notes": list(self.notes),
        }
        if self.slug:
            payload["slug"] = self.slug
        return payload


@dataclass(frozen=True)
class SaveResult:
    """Outcome of an explicitly allowed save plus optional re-fetch verify."""

    ok: bool
    status_code: int
    response_content_type: str | None
    response_body: str
    verified: bool | None
    verify_details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "ok": self.ok,
            "status_code": self.status_code,
            "response_content_type": self.response_content_type,
            "response_body": self.response_body,
            "verified": self.verified,
            "verify_details": dict(self.verify_details),
        }


@dataclass(frozen=True)
class WatchingEvent:
    """One row from ``/tagok/<user>/filmnezesek`` (movie watch or episode)."""

    watching_id: int
    slug: str
    title: str
    book_id: int | None
    episode: str | None
    watched_at: str | None
    watched_at_display: str | None
    detail_path: str
    year: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class SeriesWatchSpan:
    """First/latest watch bounds for a slug derived from filmnézések events."""

    slug: str
    title: str | None
    book_id: int | None
    started_at: str | None
    latest_watched_at: str | None
    finished_at: str | None
    finished_at_available: bool
    watching_count: int
    episode_labels: list[str] = field(default_factory=list)
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "slug": self.slug,
            "title": self.title,
            "book_id": self.book_id,
            "started_at": self.started_at,
            "latest_watched_at": self.latest_watched_at,
            "finished_at": self.finished_at,
            "finished_at_available": self.finished_at_available,
            "watching_count": self.watching_count,
            "episode_labels": list(self.episode_labels),
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class RatingEntry:
    """Balázs rating from ``/tagok/<user>/ertekelesek`` or ``/ertekelesek/<id>``."""

    review_id: int
    slug: str
    title: str
    book_id: int | None
    stars: float | None
    max_stars: float
    stars_percent: float | None
    review_text: str | None
    detail_path: str
    rated_at: str | None = None
    community_average_percent: int | None = None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "review_id": self.review_id,
            "slug": self.slug,
            "title": self.title,
            "book_id": self.book_id,
            "stars": self.stars,
            "max_stars": self.max_stars,
            "stars_percent": self.stars_percent,
            "review_text": self.review_text,
            "detail_path": self.detail_path,
            "rated_at": self.rated_at,
            "community_average_percent": self.community_average_percent,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class EpisodeEntry:
    """One row from GET ``/filmek/<slug>/epizodok``.

    ``title`` is the sheet's own (Hungarian) title. ``number_text`` is the number as shown, such as ``7. rész``, ``7.5. rész``, or
    ``spec``; ``episode_number`` is set only for a whole number.
    """

    episode_id: int
    episode_number: int | None
    english_title: str | None
    original_title: str | None
    original_air_date: str | None
    edit_path: str
    detail_path: str
    written_by: str | None = None
    directed_by: str | None = None
    title: str | None = None
    season_number: int | None = None
    number_text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return asdict(self)


@dataclass(frozen=True)
class EpisodeFormSnapshot:
    """Parsed GET ``/epizodok/<id>/szerkesztes`` edit modal (field set varies)."""

    episode_id: int
    action: str
    fields: dict[str, str]
    editable_keys: tuple[str, ...]
    hibajavitas_keys: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "episode_id": self.episode_id,
            "action": self.action,
            "fields": dict(self.fields),
            "editable_keys": list(self.editable_keys),
            "hibajavitas_keys": list(self.hibajavitas_keys),
        }


@dataclass(frozen=True)
class EpisodeUpdatePlan:
    """Dry-run plan for POST ``/epizodok/<id>/setup`` (``_method=patch``)."""

    kind: str
    episode_id: int
    method: str
    path: str
    fields: dict[str, str]
    requested: dict[str, str | None]
    skipped_keys: tuple[str, ...]
    editable: bool
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "episode_id": self.episode_id,
            "method": self.method,
            "path": self.path,
            "fields": dict(self.fields),
            "requested": dict(self.requested),
            "skipped_keys": list(self.skipped_keys),
            "editable": self.editable,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class CreateSheetPlan:
    """Dry-run plan for a new sheet. POST /filmek is not applied."""

    kind: str
    work_kind: str
    method: str
    path: str
    dry_run: bool
    saved: bool
    apply_allowed: bool
    fields: dict[str, str]
    filled_from: dict[str, str]
    empty: dict[str, str]
    sources: dict[str, Any]
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "work_kind": self.work_kind,
            "method": self.method,
            "path": self.path,
            "dry_run": self.dry_run,
            "saved": self.saved,
            "apply_allowed": self.apply_allowed,
            "fields": dict(self.fields),
            "filled_from": dict(self.filled_from),
            "empty": dict(self.empty),
            "sources": dict(self.sources),
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class PosterPlan:
    """Dry-run plan for a poster upload. Apply is a separate gated POST."""

    kind: str
    slug: str
    method: str
    path: str
    form_path: str
    dry_run: bool
    saved: bool
    apply_allowed: bool
    csrf_token_present: bool
    form: dict[str, Any]
    fields: dict[str, str]
    candidate: dict[str, Any] | None
    chosen: dict[str, Any] | None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "slug": self.slug,
            "method": self.method,
            "path": self.path,
            "form_path": self.form_path,
            "dry_run": self.dry_run,
            "saved": self.saved,
            "apply_allowed": self.apply_allowed,
            "csrf_token_present": self.csrf_token_present,
            "form": dict(self.form),
            "fields": dict(self.fields),
            "candidate": dict(self.candidate) if self.candidate is not None else None,
            "chosen": dict(self.chosen) if self.chosen is not None else None,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class FullCreatePlan:
    """Dry-run plan for a new sheet, then the repair plan for the sheet that create would produce."""

    kind: str
    work_kind: str
    dry_run: bool
    saved: bool
    apply_allowed: bool
    episode_apply_allowed: bool
    create: dict[str, Any]
    poster: dict[str, Any] | None
    links: tuple[dict[str, Any], ...]
    empty_links: dict[str, str]
    caller: dict[str, Any]
    episodes: tuple[dict[str, Any], ...]
    existing_sheet: dict[str, str] | None
    link_rule: tuple[str, ...]
    repair: dict[str, Any]
    mal_id: int | None = None
    image_file: str | None = None
    description: str | None = None
    genres: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    streaming: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict.

        :rtype: dict[str, Any]
        """
        return {
            "kind": self.kind,
            "work_kind": self.work_kind,
            "dry_run": self.dry_run,
            "saved": self.saved,
            "apply_allowed": self.apply_allowed,
            "episode_apply_allowed": self.episode_apply_allowed,
            "create": dict(self.create),
            "poster": dict(self.poster) if self.poster is not None else None,
            "links": [dict(item) for item in self.links],
            "empty_links": dict(self.empty_links),
            "caller": dict(self.caller),
            "episodes": [dict(item) for item in self.episodes],
            "existing_sheet": dict(self.existing_sheet) if self.existing_sheet is not None else None,
            "link_rule": list(self.link_rule),
            "repair": dict(self.repair),
            "notes": list(self.notes),
        }
