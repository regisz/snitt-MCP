"""Saves for an unattended agent: every write request waits until the owner approves that exact request on Telegram.

The gate sits in the HTTP transport, below every tool. The agent cannot approve: the bot token belongs to this service's own user, and only a button
press by the owner's Telegram account counts. No answer, an error, or a restart means nothing is sent.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import secrets
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal, Protocol
from urllib.parse import parse_qsl

import httpx

from snitt_client.client import SnittClient, SnittClientError
from snitt_client.tag_catalog import load_tag_catalog

_logger = logging.getLogger("snitt_agent")

APPROVAL_SECONDS = 15 * 60
MAX_OPEN_JOBS = 3
MAX_QUESTIONS_PER_HOUR = 60
MAX_KEPT_JOBS = 50
CHUNK = 3500
MAX_CHUNKS = 6
HIDDEN_FIELDS = frozenset({"utf8", "authenticity_token", "commit", "_method", "enable_stream"})
# Address -> allowed ``_method`` values ("" is a plain POST), each with the name of the action in the question. Deleting a sheet, a link, an
# episode, or a watching is not in the list.
WRITE_PATHS: tuple[tuple[re.Pattern[str], dict[str, str]], ...] = tuple(
    (re.compile(pattern), actions) for pattern, actions in (
        (r"/filmek", {"": "ÚJ ADATLAP létrehozása"}),
        (r"/filmek/[^/]+/cimkezesek", {"": "címke vagy műfaj hozzáadása"}),
        (r"/filmek/[^/]+/leirasok", {"": "leírás hozzáadása"}),
        (r"/filmek/[^/]+/linkek(?:/add)?", {"": "link hozzáadása"}),
        (r"/filmek/[^/]+/streaming", {"": "streaming hozzáadása"}),
        (r"/filmek/[^/]+/filmnezesek", {"": "megnézettnek jelölés"}),
        (r"/filmek/[^/]+/kedvenc-filmek", {"": "kedvencnek jelölés"}),
        (r"/filmek/[^/]+/trailerek", {"": "trailer hozzáadása"}),
        (r"/filmek/[^/]+/kozremukodesek", {"": "szereplő vagy stábtag hozzáadása"}),
        (r"/filmek/[^/]+(?:/setup)?", {"patch": "adatlap módosítása"}),
        (r"/ertekelesek", {"": "vélemény írása"}),
        (r"/ertekelesek/set_rating", {"patch": "értékelés"}),
        (r"/ertekelesek/\d+", {"delete": "értékelés és vélemény TÖRLÉSE (nem vonható vissza)"}),
        (r"/kedvenc-filmek/\d+", {"delete": "kivétel a kedvencek közül"}),
        (r"/trailerek/\d+", {"delete": "trailer TÖRLÉSE (nem vonható vissza)"}),
        (r"/kozremukodesek/\d+", {
            "delete": "szereplő vagy stábtag TÖRLÉSE (nem vonható vissza)", "patch": "szereplő vagy stábtag módosítása",
        }),
        (r"/kozremukodesek/\d+/update_voices", {"patch": "szerep vagy hang módosítása"}),
        (r"/epizodok/\d+(?:/setup)?", {"patch": "epizód módosítása"}),
        (r"/linkek/\d+", {"patch": "link módosítása"}),
    )
)
_ID_PATH_RE = re.compile(r"/(trailerek|kozremukodesek|epizodok|linkek|ertekelesek)/(\d+)(?:/\w+)?")


def _action(path: str, method: str) -> str | None:
    """Return the name of an allowed write, or None when it is not allowed."""
    return next((actions[method] for pattern, actions in WRITE_PATHS if pattern.fullmatch(path) and method in actions), None)


def _sheet_path(path: str, target: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    """Return the sheet that the save changes, or None when only the agent's word would name it."""
    if match := re.match(r"/filmek/[^/]+", path):
        return match[0]
    if "adatlap" in target:
        return str(target["adatlap"])
    if re.match(r"/(?:ertekelesek|kedvenc-filmek)", path) and arguments.get("slug"):
        return f"/filmek/{arguments['slug']}"
    return None


class Approver(Protocol):
    """Asks the owner."""

    def ask(self, text: str) -> bool:
        """Return True only when the owner approved this text."""
        ...

    def notify(self, text: str) -> None:
        """Send a message without a question."""
        ...

    def stopped(self) -> bool:
        """Return True when the owner stopped all saves."""
        ...


def visible(value: Any) -> str:
    """Return text on one line with control, invisible, and direction-changing characters spelled out, so it cannot fake other lines.

    :param Any value: Value from the agent or from a web page.
    :rtype: str
    """
    return "".join(
        "⏎" if char == "\n" else f"⟦U+{ord(char):04X}⟧" if unicodedata.category(char) in {"Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"} else char
        for char in str(value).replace("\r\n", "\n")
    )


def describe_target(client: SnittClient, path: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Read from Snitt what a numeric address points at.

    :param SnittClient client: Read-only client.
    :param str path: Address of the write.
    :param dict[str, Any] arguments: Tool arguments.
    :returns: The item, or None when the address has no item id.
    :rtype: dict[str, Any] | None
    :raises SnittClientError: If the item could not be found.
    """
    match = _ID_PATH_RE.fullmatch(path)
    if match is None:
        return None
    kind, item_id = match[1], int(match[2])
    if kind == "kozremukodesek":
        item = client.fetch_contribution(item_id).to_dict()
        return {"adatlap": item["film_path"], "film": item["film_title"], "név": item["artist_name"], "szerep": item["role"]}
    if kind == "ertekelesek":
        rating = client.fetch_rating(item_id)
        # The whole text is shown, so the owner's Telegram keeps a copy of a deleted review.
        return {
            "adatlap": f"/filmek/{rating.slug}", "film": rating.title, "pontszám": rating.stars, "mikor": rating.rated_at,
            "vélemény": rating.review_text or "nincs",
        }
    if kind == "epizodok":
        return {"epizód": item_id, "jelenlegi mezők": client.fetch_episode(item_id).to_dict()["fields"]}
    if kind == "trailerek":
        for trailer in client.list_trailers(str(arguments.get("slug") or "")):
            if trailer.trailer_id == item_id:
                return {
                    "adatlap": f"/filmek/{arguments['slug']}", "trailer": f"https://youtu.be/{trailer.youtube_id}", "hang": trailer.voice,
                    "felirat": trailer.subtitle or "nincs",
                }
    if kind == "linkek":
        plan = client.plan_update_link(item_id, str(arguments.get("title") or ""))
        if plan.url:
            return {"link": plan.url, "jelenlegi cím": plan.current_title}
    raise SnittClientError(f"The item behind {path} could not be read, so the save was not offered for approval.")


def describe_tag(client: SnittClient, tag_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Name the tag or genre behind an id, so the owner does not approve a bare number.

    :param SnittClient client: Read-only client.
    :param str tag_id: Id in the form.
    :param dict[str, Any] arguments: Tool arguments; genre names are looked up from here.
    :rtype: dict[str, Any]
    :raises SnittClientError: If the id has no known name.
    """
    for row in load_tag_catalog()["tags"]:
        if str(row.get("id")) == tag_id:
            return {"figyelmeztető címke" if "warning" in (row.get("kinds") or []) else "címke": row["name"]}
    for name in (arguments.get("name"), *(arguments.get("genres") or []), "sorozat"):
        if name:
            for genre in client.list_genres(str(name)):
                if str(genre.tag_id) == tag_id:
                    return {"műfaj": genre.name}
    raise SnittClientError(f"The name of tag {tag_id} is unknown, so the save was not offered for approval.")


WriteSignature = tuple[str, frozenset[tuple[str, str]]]


@dataclass(frozen=True)
class PlannedWrite:
    """One write request in the form the owner sees it, with a signature that recognizes the same request later."""

    ASKED: ClassVar[str] = "Az ügynök kérése"

    signature: WriteSignature
    action: str
    is_delete: bool
    sheet: str | None
    sections: tuple[tuple[str, tuple[str, ...]], ...]
    address: str

    def question(self, job: SaveJob) -> str:
        """Return the question for this write alone.

        :param SaveJob job: Save that sends it.
        :rtype: str
        """
        rows = [f"Művelet: {self.action}", *([f"Adatlap: {self.sheet}"] if self.sheet else [])]
        for title, lines in self.sections:
            rows += ["", f"{title}:", *(f"• {line}" for line in lines)]
        return "\n".join([*rows, "", f"Azonosító: {job.job_id} · {job.tool}", f"Technikai cím: {self.address}"])


@dataclass
class SaveJob:
    """One save tool call, or one step of a batch."""

    tool: str
    arguments: dict[str, Any]
    job_id: str = field(default_factory=lambda: secrets.token_hex(4))
    state: str = "waiting_for_approval"
    result: Any = None
    rejected: bool = False
    sent: bool = False
    approved_link: tuple[str, str] | None = None
    # "ask": every write is a question. "rehearse": a write is only noted. "approved": only the one noted write may go, once.
    mode: Literal["ask", "rehearse", "approved"] = "ask"
    writes: list[PlannedWrite] = field(default_factory=list)
    approved: WriteSignature | None = None
    done: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, Any]:
        """Return the state for the agent.

        :rtype: dict[str, Any]
        """
        answer: dict[str, Any] = {"job_id": self.job_id, "tool": self.tool, "state": self.state}
        if self.done.is_set():
            answer["result"] = self.result
        else:
            answer["note"] = "Balázs has not answered every question on Telegram yet. Do not call the save again; check snitt_save_status later."
        return answer


current_job: contextvars.ContextVar[SaveJob | None] = contextvars.ContextVar("current_job", default=None)


class ApprovalTransport(httpx.BaseTransport):
    """Pass reads to the read-only transport, and send a write only from a save job and only after approval."""

    def __init__(
        self, reader: httpx.BaseTransport, writer: httpx.BaseTransport, approver: Approver, reader_factory: Callable[[], SnittClient],
    ) -> None:
        """Create the transport.

        :param httpx.BaseTransport reader: Read-only transport.
        :param httpx.BaseTransport writer: Transport that sends an approved write.
        :param Approver approver: Owner's answer.
        :param Callable reader_factory: Makes a read-only client, used to name the changed item.
        """
        self._reader = reader
        self._writer = writer
        self._approver = approver
        self._reader_factory = reader_factory

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Send a read at once; hold a write until it is approved."""
        if request.method == "GET":
            return self._reader.handle_request(request)
        job = current_job.get()
        path, fields = self._checked_write(request)
        if job is None or job.rejected:
            raise SnittClientError("This request is not part of an open save, so it was not sent.")
        shown = {key: value for key, value in fields if key not in HIDDEN_FIELDS}
        if not self._is_approved_link_step(job, path, shown):
            if job.mode == "approved":
                approved, job.approved = job.approved, None
                if approved != self._signature(request, fields):
                    job.rejected = True
                    raise SnittClientError("This request differs from the approved one, so it and the rest of the batch were not sent.")
            else:
                write = self._planned_write(job, request, path, fields, shown)
                if job.mode == "rehearse":
                    job.writes.append(write)
                    raise SnittClientError("Rehearsal: noted, not sent.")
                if not self._approver.ask(write.question(job)):
                    job.rejected = True
                    raise SnittClientError("Balázs did not approve this save on Telegram. Nothing was sent. Do not retry it unasked.")
            job.approved_link = (path.removesuffix("/add"), shown.get("link[link]", "")) if path.endswith("/linkek/add") else None
        if self._approver.stopped():
            job.rejected = True
            raise SnittClientError("Balázs stopped all saves. They can be resumed only on the server.")
        job.state, job.sent = "saving", True
        _logger.info("Approved write sent, job %s: %s %s", job.job_id, request.method, path)
        return self._writer.handle_request(request)

    @staticmethod
    def _checked_write(request: httpx.Request) -> tuple[str, list[tuple[str, str]]]:
        url, path = request.url, request.url.path
        body = request.read()
        content_type = request.headers.get("content-type", "")
        if body and not content_type.startswith("application/x-www-form-urlencoded"):
            raise SnittClientError("Only plain form saves are available here.")
        try:
            fields = parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=bool(body), errors="strict")
        except ValueError as exc:
            raise SnittClientError("The save form could not be read, so it was not sent.") from exc
        names = [key for key, _value in fields]
        method = dict(fields).get("_method", "")
        allowed = (
            request.method == "POST" and url.scheme == "https" and url.host == "snitt.hu" and url.port is None
            and "\\" not in path and not {".", ".."} & set(path.split("/")) and len(names) == len(set(names))
            and "x-http-method-override" not in request.headers and "_method" not in url.params
            and _action(path, method) is not None
        )
        if not allowed:
            raise SnittClientError(f"This save is not available here: {request.method} {url.host}{path[:200]} {method}".rstrip())
        return path, fields

    @staticmethod
    def _is_approved_link_step(job: SaveJob, path: str, shown: dict[str, str]) -> bool:
        # Snitt adds a link in two steps. The second repeats the approved address and only adds the title.
        approved, job.approved_link = job.approved_link, None
        return approved is not None and approved == (path, shown.get("link[link]", "")) and set(shown) == {"link[link]", "link[title]"}

    def _planned_write(self, job: SaveJob, request: httpx.Request, path: str, fields: list[tuple[str, str]], shown: dict[str, str]) -> PlannedWrite:
        method = dict(fields).get("_method", "")
        with self._reader_factory() as reader:
            target = describe_target(reader, path, job.arguments) or {}
            if "tagging[tag_id]" in shown:
                target = describe_tag(reader, shown["tagging[tag_id]"], job.arguments)
        if not method:
            # An empty field of a new item says nothing. In a change it can erase something, so there it is shown.
            shown = {key: value for key, value in shown.items() if value}
        elif empty := [key for key, value in shown.items() if not value]:
            # One line instead of a dozen empty date fields, but every name is there.
            shown = {**{key: value for key, value in shown.items() if value}, "üresen küldött mezők": ", ".join(empty)}
        sheet = _sheet_path(path, target, job.arguments)
        target.pop("adatlap", None)
        # Everything is shown once: arguments that already stand above are left out.
        shown_values = {*shown.values(), *map(str, target.values()), (sheet or "").removeprefix("/filmek/")}
        asked = {key: value for key, value in job.arguments.items() if str(value) not in shown_values}
        sections = tuple(
            (title, tuple(
                f"{visible(key)}: {visible(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)}"
                for key, value in values.items() if value is not None
            ))
            for title, values in (("Mit érint", target), ("Elküldött adatok", shown), (PlannedWrite.ASKED, asked)) if values
        )
        # Without the leading slash and the host Telegram does not turn the address into a link; it is not a page to open.
        address = f"{request.method} {visible(request.url.raw_path.decode('ascii')).lstrip('/')}"
        return PlannedWrite(
            self._signature(request, fields), _action(path, method) or "", method == "delete",
            f"https://snitt.hu{visible(sheet)}" if sheet else None, sections, address,
        )

    @staticmethod
    def _signature(request: httpx.Request, fields: list[tuple[str, str]]) -> WriteSignature:
        # The form token changes with every page load and says nothing about the save.
        return str(request.url), frozenset(row for row in fields if row[0] != "authenticity_token")

    def close(self) -> None:
        """Close both transports."""
        self._reader.close()
        self._writer.close()


class SaveJobs:
    """Runs save tools in the background, because an answer can take minutes."""

    def __init__(self, approver: Approver) -> None:
        """Create the runner.

        :param Approver approver: Used to report the outcome.
        """
        self._approver = approver
        self._jobs: dict[str, SaveJob] = {}
        self._lock = threading.Lock()

    def start(self, tool: str, function: Callable[..., Any], arguments: dict[str, Any]) -> SaveJob:
        """Start a save.

        :param str tool: Tool name.
        :param Callable function: Tool function.
        :param dict[str, Any] arguments: Arguments, without ``allow_save``.
        :rtype: SaveJob
        """
        job = SaveJob(tool, {key: value for key, value in arguments.items() if value not in (None, "", [])})
        with self._lock:
            open_jobs = [row for row in self._jobs.values() if not row.done.is_set()]
            if any(row.tool == job.tool and row.arguments == job.arguments for row in open_jobs):
                raise SnittClientError("The same save is already waiting for Balázs.")
            if len(open_jobs) >= MAX_OPEN_JOBS:
                raise SnittClientError(f"{MAX_OPEN_JOBS} saves are already waiting for Balázs. Wait until they are answered.")
            for key in [key for key, row in self._jobs.items() if row.done.is_set()][: max(0, len(self._jobs) - MAX_KEPT_JOBS + 1)]:
                del self._jobs[key]
            self._jobs[job.job_id] = job
        threading.Thread(target=self._run, args=(job, function, arguments), name=f"save-{job.job_id}", daemon=True).start()
        return job

    def _run(self, job: SaveJob, function: Callable[..., Any], arguments: dict[str, Any]) -> None:
        current_job.set(job)
        try:
            job.result = function(**arguments, allow_save=True)
        except Exception as exc:
            _logger.exception("Save job %s failed", job.job_id)
            job.result = {"ok": False, "error": str(exc), "error_type": type(exc).__name__}
        ok = isinstance(job.result, dict) and bool(job.result.get("ok"))
        job.state = "rejected" if job.rejected else "saved" if ok else "failed"
        job.done.set()
        if job.sent:
            error = "" if ok or not isinstance(job.result, dict) else f": {visible(job.result.get('error') or 'nézd meg az adatlapot')[:500]}"
            self._approver.notify(f"{job.job_id}: {'kész, visszaolvasva' if ok else 'nem sikerült vagy nem ellenőrizhető' + error}")

    def status(self, job_id: str) -> dict[str, Any]:
        """Return the state of a save.

        :param str job_id: Id from the save tool.
        :rtype: dict[str, Any]
        """
        job = self._jobs.get(job_id)
        return job.to_dict() if job else {"ok": False, "error": "Unknown job. After a restart, open saves are dropped without saving."}


@dataclass
class _Question:
    message_id: int | None = None
    approved: bool = False
    answered: threading.Event = field(default_factory=threading.Event)


class TelegramApprover:
    """Asks the owner with buttons from a bot that only this service controls. All traffic is outgoing."""

    def __init__(
        self, token: str, owner_id: int, *, is_paused: Callable[[], bool], pause: Callable[[], None],
        transport: httpx.BaseTransport | None = None, timeout: float = APPROVAL_SECONDS,
    ) -> None:
        """Create the approver.

        :param str token: Bot token.
        :param int owner_id: Telegram user id whose button press counts.
        :param Callable is_paused: Tells whether the owner stopped all saves.
        :param Callable pause: Stops all saves until the owner resumes them on the server.
        :param httpx.BaseTransport | None transport: Optional transport (tests).
        :param float timeout: Seconds to wait for an answer.
        """
        self._http = httpx.Client(base_url=f"https://api.telegram.org/bot{token}/", timeout=40, transport=transport)
        self._owner_id = owner_id
        self._is_paused = is_paused
        self._pause = pause
        self._timeout = timeout
        self._questions: dict[str, _Question] = {}
        self._asked: list[float] = []
        self._lock = threading.Lock()

    def call(self, method: str, **payload: Any) -> Any:
        """Call the Bot API. Errors never contain the address, because it holds the token.

        :param str method: Bot API method.
        :param Any payload: JSON fields.
        :raises SnittClientError: If the call failed.
        """
        try:
            answer = self._http.post(method, json=payload).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SnittClientError(f"Telegram {method} failed: {type(exc).__name__}") from None
        if not isinstance(answer, dict) or not answer.get("ok"):
            raise SnittClientError(f"Telegram {method} was refused.")
        return answer["result"]

    def start(self) -> None:
        """Check the bot and start reading button presses."""
        self.call("getMe")
        threading.Thread(target=self._poll, name="telegram", daemon=True).start()

    def notify(self, text: str) -> None:
        """Send a message; a failure is only logged."""
        try:
            self._send(text[:CHUNK])
        except SnittClientError as exc:
            _logger.warning("%s", exc)

    def stopped(self) -> bool:
        """Return True when the owner stopped all saves."""
        return self._is_paused()

    def _send(self, text: str, **extra: Any) -> int:
        message = self.call("sendMessage", chat_id=self._owner_id, text=text, link_preview_options={"is_disabled": True}, **extra)
        return int(message["message_id"])

    def ask(self, text: str) -> bool:
        """Show the request with buttons and wait for the owner."""
        chunks = [text[start:start + CHUNK] for start in range(0, len(text), CHUNK)]
        if len(chunks) > MAX_CHUNKS:
            raise SnittClientError("This save is too long to show on Telegram, so it was not offered for approval.")
        with self._lock:
            now = time.time()
            self._asked = [moment for moment in self._asked if moment > now - 3600]
            if self._is_paused():
                raise SnittClientError("Balázs stopped all saves. They can be resumed only on the server.")
            if len(self._asked) >= MAX_QUESTIONS_PER_HOUR:
                raise SnittClientError("Too many save requests in the last hour.")
            self._asked.append(now)
        nonce = secrets.token_urlsafe(16)
        question = _Question()
        self._questions[nonce] = question
        buttons = [
            [{"text": "Mentés", "callback_data": f"yes:{nonce}"}, {"text": "Elutasítom", "callback_data": f"no:{nonce}"}],
            [{"text": "Minden mentés leállítása", "callback_data": f"stop:{nonce}"}],
        ]
        try:
            for chunk in chunks[:-1]:
                self._send(chunk)
            question.message_id = self._send(chunks[-1], reply_markup={"inline_keyboard": buttons})
            question.answered.wait(self._timeout)
        finally:
            with self._lock:
                self._questions.pop(nonce, None)
                approved = question.answered.is_set() and question.approved
        if not question.answered.is_set():
            self._close_buttons(question.message_id, "Lejárt, nem mentettem.")
        return approved

    def _close_buttons(self, message_id: int | None, note: str) -> None:
        try:
            self.call("editMessageReplyMarkup", chat_id=self._owner_id, message_id=message_id)
            self.call("sendMessage", chat_id=self._owner_id, text=note, reply_parameters={"message_id": message_id})
        except SnittClientError as exc:
            _logger.warning("%s", exc)

    def handle_update(self, update: dict[str, Any]) -> None:
        """Take a button press. Anything that is not the owner's press on an open question is ignored.

        :param dict[str, Any] update: Bot API update.
        """
        press = update.get("callback_query") or {}
        message = press.get("message") or {}
        if (press.get("from") or {}).get("id") != self._owner_id or (message.get("chat") or {}).get("id") != self._owner_id:
            _logger.warning("Button press from another account ignored")
            return
        action, _separator, nonce = str(press.get("data") or "").partition(":")
        note = "Ez a kérés már lejárt."
        with self._lock:
            question = self._questions.get(nonce)
            if question and question.message_id == message.get("message_id") and not question.answered.is_set():
                if action == "stop":
                    self._pause()
                stopped = self._is_paused()
                question.approved = action == "yes" and not stopped
                question.answered.set()
                note = "A mentések le vannak állítva. Újraindítani csak a szerveren lehet." if stopped else (
                    "Jóváhagyva." if question.approved else "Elutasítva."
                )
        try:
            self.call("answerCallbackQuery", callback_query_id=press.get("id"), text=note)
        except SnittClientError as exc:
            _logger.warning("%s", exc)
        self._close_buttons(message.get("message_id"), note)

    def _poll(self) -> None:
        offset = 0
        while True:
            try:
                for update in self.call("getUpdates", offset=offset, timeout=25, allowed_updates=["callback_query"]):
                    offset = update["update_id"] + 1
                    self.handle_update(update)
            except Exception as exc:
                # Without this thread no save can be approved, so it keeps going after any error.
                _logger.warning("Telegram poll: %s", type(exc).__name__)
                time.sleep(5)


def read_telegram_file(path: Path) -> tuple[str, int | None]:
    """Read the bot token (first line) and the owner's user id (second line).

    :param Path path: Private file.
    :rtype: tuple[str, int | None]
    """
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines or not re.fullmatch(r"\d+:[\w-]+", lines[0]):
        raise ValueError(f"The first line of {path} must be the bot token.")
    return lines[0], int(lines[1]) if len(lines) > 1 else None
