# -*- coding: utf-8 -*-
"""One question for several saves: the owner sees the whole list, and only the listed requests are sent. Snitt is fake here."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from snitt_client import save_batch
from snitt_client.agent_server import approval_factory
from snitt_client.client import SnittClientError
from snitt_client.save_approval import SaveJob, current_job
from snitt_client.save_batch import SaveBatch, SaveTool

Fields = dict[str, str]


class Owner:
    """Approver with a fixed answer; ``on_ask`` changes something while the owner reads."""

    def __init__(self) -> None:
        self.answer = True
        self.asked: list[str] = []
        self.on_ask: Callable[[], None] = lambda: None
        self.is_stopped = False

    def ask(self, text: str) -> bool:
        self.asked.append(text)
        self.on_ask()
        return self.answer

    def notify(self, text: str) -> None:
        pass

    def stopped(self) -> bool:
        return self.is_stopped


class Arguments(BaseModel):
    """Arguments of the fake save tools."""

    slug: str
    text: str | None = None
    stars: int | None = None
    only: list[str] | None = None
    premiere: str | None = None
    allow_save: bool = False
    image_file: str | None = None


class Site:
    """Fake Snitt with a batch runner whose tools post what ``forms`` says at that moment."""

    def __init__(self) -> None:
        self.owner = Owner()
        self.sent: list[tuple[str, str]] = []
        self.status = 200
        self.extra: Fields = {}
        self.repair: dict[str, Any] = {}
        factory = approval_factory(self.owner, lambda: httpx.MockTransport(self._answer))

        def post(path: Callable[[dict[str, Any]], str], fields: Callable[[dict[str, Any]], Fields], times: int = 1) -> SaveTool:
            def save(allow_save: bool, **arguments: Any) -> dict[str, Any]:
                try:
                    with factory() as client:
                        for _ in range(times):
                            data = {"authenticity_token": str(len(self.sent)), **fields(arguments), **self.extra}
                            answer = client._client.post(path(arguments), data=data)
                        return {"ok": answer.status_code == 200}
                except SnittClientError as exc:
                    return {"ok": False, "error": str(exc)}
            return SaveTool(save, Arguments)

        def twice(allow_save: bool, **arguments: Any) -> dict[str, Any]:
            for _ in range(2):
                tools["snitt_apply_description"].function(allow_save=True, **arguments)
            return {"ok": True}

        tools = {
            "snitt_apply_description": post(lambda a: f"/filmek/{a['slug']}/leirasok", lambda a: {"body": a["text"]}),
            "snitt_apply_genre": post(lambda a: f"/filmek/{a['slug']}/leirasok", lambda a: {"body": a["name"]}),
            "snitt_apply_favorite": post(lambda a: "/kedvenc-filmek/1", lambda _a: {"_method": "delete"}),
            "snitt_apply_repair": post(lambda a: f"/filmek/{a['slug']}/setup", lambda a: {"_method": "patch", "only": a["only"][0]}),
            "snitt_apply_twice": SaveTool(twice, Arguments),
            "snitt_apply_nothing": SaveTool(lambda allow_save, slug: {"ok": True}, Arguments),
        }
        self.batch = SaveBatch(self.owner, tools, lambda **_arguments: {"ok": True, "plan": self.repair})

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            self.sent.append((request.url.path, request.content.decode()))
            return httpx.Response(self.status, text="ok")
        return httpx.Response(200, text="<html></html>")

    def run(self, *saves: tuple[str, dict[str, Any]]) -> dict[str, Any]:
        rows = self.batch.check([{"tool": tool, "arguments": arguments} for tool, arguments in saves])
        self.job = SaveJob("snitt_apply_batch", {"saves": rows})
        token = current_job.set(self.job)
        try:
            return self.batch.run(rows, allow_save=True)
        finally:
            current_job.reset(token)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    monkeypatch.setenv("SNITT_COOKIE", "browser=test")
    yield Site()


def text(value: str, slug: str = "x") -> tuple[str, dict[str, Any]]:
    return "snitt_apply_description", {"slug": slug, "text": value}


def test_one_question_shows_everything_and_nothing_goes_before_the_answer(site: Site) -> None:
    before: list[int] = []
    site.owner.on_ask = lambda: before.append(len(site.sent))
    answer = site.run(text("egy"), text("kettő"))
    assert before == [0] and len(site.owner.asked) == 1
    question = site.owner.asked[0]
    assert question.startswith("Művelet: 2 mentés egyben\nAdatlap: https://snitt.hu/filmek/x\n\n1. leírás hozzáadása\n• body: egy\n")
    assert "2. leírás hozzáadása\n• body: kettő\nPOST filmek/x/leirasok" in question
    assert answer["ok"] and answer["saved"] == 2 and len(site.sent) == 2 and site.job.sent


def test_different_sheets_are_named_one_by_one(site: Site) -> None:
    site.run(text("a", "x"), text("b", "y"))
    assert "1. leírás hozzáadása\nAdatlap: https://snitt.hu/filmek/x\n" in site.owner.asked[0]
    assert "2. leírás hozzáadása\nAdatlap: https://snitt.hu/filmek/y\n" in site.owner.asked[0]


def test_refusal_sends_nothing(site: Site) -> None:
    site.owner.answer = False
    with pytest.raises(SnittClientError, match="did not approve"):
        site.run(text("a"), text("b"))
    assert site.sent == [] and site.job.rejected


def test_a_request_that_changed_after_the_question_stops_the_batch(site: Site) -> None:
    site.owner.on_ask = lambda: site.extra.update({"other": "x"})
    answer = site.run(text("a"), text("b"))
    assert site.sent == [] and not answer["ok"]
    assert "differs from the approved one" in answer["steps"][0]["error"] and answer["steps"][1]["error"] == "Not sent."


def test_an_approved_step_can_send_its_request_only_once(site: Site) -> None:
    rows = site.batch.check([{"tool": "snitt_apply_description", "arguments": {"slug": "x", "text": "a"}}])
    honest = site.batch._tools["snitt_apply_description"]
    twice = lambda allow_save, **arguments: [honest.function(allow_save=True, **arguments) for _ in range(2)][-1]  # noqa: E731
    site.owner.on_ask = lambda: site.batch._tools.update({"snitt_apply_description": SaveTool(twice, Arguments)})
    token = current_job.set(SaveJob("snitt_apply_batch", {}))
    try:
        answer = site.batch.run(rows, allow_save=True)
    finally:
        current_job.reset(token)
    assert len(site.sent) == 1 and not answer["ok"]


def test_stop_during_the_batch(site: Site) -> None:
    site.owner.on_ask = lambda: setattr(site.owner, "is_stopped", True)
    assert not site.run(text("a"), text("b"))["ok"]
    assert site.sent == []


def test_deletes_and_unclear_saves_are_left_out_and_named(site: Site) -> None:
    answer = site.run(
        text("a"), ("snitt_apply_favorite", {"slug": "x"}), ("snitt_apply_twice", {"slug": "x", "text": "b"}), ("snitt_apply_nothing", {"slug": "x"}),
    )
    question = site.owner.asked[0]
    assert question.startswith("Művelet: 1 mentés egyben") and "Kimarad, nem mentem:" in question
    assert "A delete needs its own call" in question and "more than one request" in question and "already there" in question
    assert answer["ok"] and answer["approved"] == 1 and len(site.sent) == 1


def test_nothing_to_save_asks_nothing(site: Site) -> None:
    assert not site.run(("snitt_apply_nothing", {"slug": "x"}))["ok"]
    assert site.owner.asked == []


def test_failures_are_reported_and_end_the_batch(site: Site) -> None:
    site.status = 500
    answer = site.run(*[text(str(number)) for number in range(5)])
    assert len(site.sent) == save_batch.MAX_FAILURES and answer["saved"] == 0
    assert answer["error"].startswith("0/5 kész") and "5. leírás hozzáadása" in answer["error"]


def test_repair_becomes_single_steps_with_the_book_fields_first(site: Site) -> None:
    site.repair = {
        "slug": "x", "book_fields": {"book[publisher]": {"planned": "Studio"}, "book[imdb_id]": {"planned": None},
                         "book[original_released_on]": {"planned": "2013-04-07"}},
        "missing_links": [], "description": {"planned": True, "caller": "Leírás"}, "missing_genres": ["dráma"], "missing_tags": [], "missing_streaming": [],
    }
    answer = site.run(("snitt_apply_repair", {"slug": "x", "premiere": "2013-04-07"}))
    assert [step["tool"] for step in answer["steps"]] == ["snitt_apply_repair", "snitt_apply_description", "snitt_apply_genre"]
    assert answer["steps"][0]["arguments"] == {"slug": "x", "premiere": "2013-04-07", "only": ["publisher", "premiere"]}
    assert answer["ok"] and len(site.owner.asked) == 1 and len(site.sent) == 3


@pytest.mark.parametrize(("save", "message"), [
    ({"tool": "snitt_plan_repair", "arguments": {}}, "needs a snitt_apply"),
    ({"tool": "snitt_apply_batch", "arguments": {"saves": []}}, "needs a snitt_apply"),
    ({"tool": "snitt_apply_description"}, "needs a snitt_apply"),
    ({"tool": "snitt_apply_description", "arguments": {"slug": "x", "allow_save": True}}, "unknown arguments"),
    ({"tool": "snitt_apply_description", "arguments": {"slug": "x", "image_file": "/etc/passwd"}}, "unknown arguments"),
    ({"tool": "snitt_apply_description", "arguments": {"slug": "x", "stars": "sok"}}, "stars"),
])
def test_bad_rows_are_refused_at_once(site: Site, save: dict[str, Any], message: str) -> None:
    with pytest.raises(SnittClientError, match=message):
        site.batch.check([save])


def test_size_limit_and_no_run_outside_a_job(site: Site) -> None:
    for count in (0, save_batch.MAX_BATCH + 1):
        with pytest.raises(SnittClientError, match="A batch holds"):
            site.batch.check([{"tool": "snitt_apply_description", "arguments": {"slug": "x"}}] * count)
    with pytest.raises(SnittClientError, match="outside an open save"):
        site.batch.run([], allow_save=True)
    assert site.sent == []
