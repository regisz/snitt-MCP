# -*- coding: utf-8 -*-
"""Saves of an unattended agent: nothing reaches Snitt without the owner's button press. Telegram and Snitt are both fake here."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from snitt_client import agent_server, save_approval
from snitt_client.agent_keys import AgentStore
from snitt_client.agent_server import approval_factory, create_agent_app
from snitt_client.client import SnittClient, SnittClientError
from snitt_client.models import RatingEntry
from snitt_client.save_approval import SaveJob, SaveJobs, TelegramApprover, current_job, read_telegram_file, visible

OWNER = 111
SHEET = (Path(__file__).parent / "fixtures" / "sheet_nyarido_fragment.html").read_text(encoding="utf-8")
FILM = "/filmek/nyarido-szamitas"
VIDEO = "OIzN8yKDnH4"
FORM = (
    f'<form id="new_trailer" class="new_trailer" action="{FILM}/trailerek" method="post"><input name="utf8" type="hidden" value="&#x2713;" />'
    '<input type="text" name="trailer[youtube_id]" /><input type="text" name="trailer[voice]" /><input type="text" name="trailer[subtitle]" />'
    '<input type="submit" name="commit" value="Mentés" /></form>'
)


class FakeTelegram:
    """Bot API that records what was sent and builds button presses."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content or b"{}")
        if not request.url.path.endswith("/sendMessage"):
            return httpx.Response(200, json={"ok": True, "result": True})
        self.sent.append(payload)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.sent)}})

    @property
    def questions(self) -> list[dict[str, Any]]:
        return [row for row in self.sent if "reply_markup" in row]

    def button(self, name: str, **changes: Any) -> dict[str, Any]:
        rows = self.questions[-1]["reply_markup"]["inline_keyboard"]
        data = next(item["callback_data"] for row in rows for item in row if item["callback_data"].startswith(name + ":"))
        return {"update_id": 1, "callback_query": {
            "id": "q", "from": {"id": OWNER}, "data": data, "message": {"message_id": len(self.sent), "chat": {"id": OWNER}}, **changes,
        }}


@pytest.fixture
def store(tmp_path: Path) -> AgentStore:
    return AgentStore(tmp_path / "state")


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def approver(store: AgentStore, telegram: FakeTelegram) -> TelegramApprover:
    return TelegramApprover(
        "1:abc", OWNER, is_paused=store.saves_paused, pause=lambda: store.set_saves_paused(True), transport=httpx.MockTransport(telegram), timeout=5,
    )


@pytest.fixture
def writes() -> list[str]:
    return []


@pytest.fixture
def web(
    store: AgentStore, approver: TelegramApprover, writes: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setenv("SNITT_COOKIE", "browser=test")
    monkeypatch.setattr(agent_server, "SAVE_WAIT_SECONDS", 0.05)

    def snitt(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            writes.append(f"{request.method} {path} {request.content.decode()}")
            return httpx.Response(200, text="<meta name='csrf-token' content='secret'>")
        saved = (
            f'<div class="item trailer" id="trailer_2"><a data-id=\'&lt;iframe src="//www.youtube.com/embed/{VIDEO}?a"&gt;\' rel="trailerbox"></a>'
            '<div class="trailerinfo"><i class="fas fa-microphone"></i> angol</div></div>'
        )
        pages = {f"{FILM}/trailerek/uj": FORM, FILM: SHEET, f"{FILM}/trailerek": "<h1>Trailerek</h1>" + (saved if writes else "")}
        return httpx.Response(200 if path in pages else 404, text=pages.get(path, "missing"))

    app = create_agent_app(tmp_path / "state", 8765, approver, approval_factory(approver, lambda: httpx.MockTransport(snitt)))
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = f"Bearer {store.add_key('Simeon')}"
        client.headers["Accept"] = "application/json, text/event-stream"
        yield client


def rpc(web: TestClient, method: str, **params: Any) -> httpx.Response:
    return web.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def call(web: TestClient, name: str, **arguments: Any) -> dict[str, Any]:
    result = rpc(web, "tools/call", name=name, arguments=arguments).json()["result"]
    text = result["content"][0]["text"]
    return {"error": text} if result.get("isError") else json.loads(text)


def add_trailer(web: TestClient, **extra: Any) -> dict[str, Any]:
    return call(web, "snitt_apply_trailer", slug="nyarido-szamitas", url=f"https://youtu.be/{VIDEO}", voice="angol", **extra)


def wait_for(check: Callable[[], Any]) -> Any:
    for _ in range(300):
        if value := check():
            return value
        time.sleep(0.01)
    raise AssertionError("timed out")


def finish(web: TestClient, job: dict[str, Any]) -> dict[str, Any]:
    return wait_for(lambda: (state := call(web, "snitt_save_status", job_id=job["job_id"])).get("result") and state)


def test_save_waits_for_the_button(web: TestClient, telegram: FakeTelegram, approver: TelegramApprover, writes: list[str]) -> None:
    job = add_trailer(web, allow_save=True)
    assert job["state"] == "waiting_for_approval"
    text = wait_for(lambda: telegram.questions)[0]["text"]
    assert writes == []
    assert text.startswith(f"Művelet: trailer hozzáadása\nAdatlap: https://snitt.hu{FILM}\n")
    assert VIDEO in text and "trailer[voice]: angol" in text
    assert text.endswith(f"Technikai cím: POST {FILM[1:]}/trailerek")
    assert "browser=test" not in text
    assert "already waiting" in add_trailer(web)["error"]
    approver.handle_update(telegram.button("yes"))
    state = finish(web, job)
    assert state["state"] == "saved" and len(writes) == 1
    assert "secret" not in json.dumps(state)
    approver.handle_update(telegram.button("yes"))
    assert len(writes) == 1


def test_refusal_sends_nothing(web: TestClient, telegram: FakeTelegram, approver: TelegramApprover, writes: list[str]) -> None:
    job = add_trailer(web)
    wait_for(lambda: telegram.questions)
    approver.handle_update(telegram.button("no"))
    assert finish(web, job)["state"] == "rejected"
    assert writes == []


def test_stop_button_blocks_until_resumed(web: TestClient, telegram: FakeTelegram, approver: TelegramApprover, writes: list[str], store: AgentStore) -> None:
    job = add_trailer(web)
    wait_for(lambda: telegram.questions)
    approver.handle_update(telegram.button("stop"))
    assert finish(web, job)["state"] == "rejected"
    assert "stopped all saves" in json.dumps(finish(web, add_trailer(web)))
    assert len(telegram.questions) == 1 and writes == []
    store.set_saves_paused(False)
    add_trailer(web)
    wait_for(lambda: len(telegram.questions) == 2)
    approver.handle_update(telegram.button("no"))


def test_forged_presses_are_ignored(web: TestClient, telegram: FakeTelegram, approver: TelegramApprover, writes: list[str]) -> None:
    job = add_trailer(web)
    wait_for(lambda: telegram.questions)
    good = telegram.button("yes")["callback_query"]
    for forged in (
        telegram.button("yes", **{"from": {"id": 222}}),
        telegram.button("yes", message={**good["message"], "chat": {"id": -5}}),
        telegram.button("yes", message={**good["message"], "message_id": 99}),
        telegram.button("yes", data="yes:guess"),
        {"update_id": 2, "message": {"from": {"id": OWNER}, "chat": {"id": OWNER}, "text": good["data"]}},
    ):
        approver.handle_update(forged)
    assert call(web, "snitt_save_status", job_id=job["job_id"])["state"] == "waiting_for_approval"
    assert writes == []
    approver.handle_update(telegram.button("no"))


def test_no_answer_and_telegram_errors_mean_no(store: AgentStore) -> None:
    def make(handler: Callable[[httpx.Request], httpx.Response]) -> TelegramApprover:
        return TelegramApprover(
            "1:topsecret", OWNER, is_paused=store.saves_paused, pause=lambda: None, transport=httpx.MockTransport(handler), timeout=0.05,
        )

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"no route to {request.url}")

    assert make(FakeTelegram()).ask("x") is False
    for handler in (broken, lambda _request: httpx.Response(401, json={"ok": False, "description": "1:topsecret"})):
        with pytest.raises(SnittClientError) as error:
            make(handler).ask("x")
        assert "topsecret" not in str(error.value)


def test_stop_also_covers_other_open_questions(approver: TelegramApprover, telegram: FakeTelegram, store: AgentStore) -> None:
    answers: list[bool] = []
    threads = [threading.Thread(target=lambda: answers.append(approver.ask("x"))) for _ in range(2)]
    presses = []
    for number, thread in enumerate(threads, start=1):
        thread.start()
        wait_for(lambda number=number: len(telegram.questions) == number)
        time.sleep(0.05)
        presses.append((telegram.button("stop"), telegram.button("yes")))
    approver.handle_update(presses[0][0])
    approver.handle_update(presses[1][1])
    for thread in threads:
        thread.join(5)
    assert answers == [False, False] and store.saves_paused()


def test_unknown_tag_is_not_offered(gate: tuple[httpx.Client, Yes], writes: list[str]) -> None:
    client, yes = gate
    with pytest.raises((SnittClientError, ValueError)):
        client.post("/filmek/x/cimkezesek", data={"tagging[tag_id]": "999999999"})
    assert writes == [] and yes.asked == []


def test_question_limits(approver: TelegramApprover, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SnittClientError, match="too long"):
        approver.ask("x" * 40000)
    monkeypatch.setattr(save_approval, "MAX_QUESTIONS_PER_HOUR", 0)
    with pytest.raises(SnittClientError, match="Too many"):
        approver.ask("x")


def test_tools(web: TestClient, writes: list[str]) -> None:
    tools = {tool["name"]: tool for tool in rpc(web, "tools/list").json()["result"]["tools"]}
    assert {"snitt_apply_trailer", "snitt_apply_repair", "snitt_save_status", "snitt_plan_repair"} <= set(tools)
    assert not {"snitt_apply_poster", "snitt_plan_poster", "snitt_apply_full_create", "snitt_apply_delete_watching"} & set(tools)
    assert not [name for name, tool in tools.items() if {"allow_save", "image_file"} & set(tool["inputSchema"]["properties"])]
    assert "error" in call(web, "snitt_apply_repair", slug="x", image_file="/etc/passwd")
    assert writes == []


def test_key_is_needed(web: TestClient, store: AgentStore) -> None:
    good = web.headers["Authorization"]
    assert rpc(web, "tools/list").status_code == 200
    web.headers["Authorization"] = "Bearer wrong"
    assert rpc(web, "tools/list").status_code == 401
    web.headers["Authorization"] = good
    assert web.post("/mcp", json={}, headers={"Host": "evil.example"}).status_code == 421
    assert web.post("/mcp", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert store.revoke_key("Simeon") and not store.revoke_key("Simeon")
    assert rpc(web, "tools/list").status_code == 401


def test_without_telegram_there_is_no_save_tool(store: AgentStore, tmp_path: Path) -> None:
    with TestClient(create_agent_app(tmp_path / "state", 8765), base_url="http://127.0.0.1:8765") as web:
        web.headers.update({"Authorization": f"Bearer {store.add_key('Simeon')}", "Accept": "application/json, text/event-stream"})
        names = [tool["name"] for tool in rpc(web, "tools/list").json()["result"]["tools"]]
    assert "snitt_list_cast" in names and not [name for name in names if "apply" in name or "save" in name]


class Yes:
    """Approver that agrees with everything, to see what the gate itself refuses."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def ask(self, text: str) -> bool:
        self.asked.append(text)
        return True

    def notify(self, text: str) -> None:
        pass

    def stopped(self) -> bool:
        return False


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch, writes: list[str]) -> Iterator[tuple[httpx.Client, Yes]]:
    monkeypatch.setenv("SNITT_COOKIE", "browser=test")

    def snitt(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            writes.append(request.url.path)
        return httpx.Response(200, text="<html></html>")

    yes = Yes()
    with approval_factory(yes, lambda: httpx.MockTransport(snitt))() as client:
        token = current_job.set(SaveJob("snitt_apply_x", {"slug": "x"}))
        yield client._client, yes
        current_job.reset(token)


@pytest.mark.parametrize(("path", "fields"), [
    ("/filmek/x", {"_method": "delete"}),
    ("/filmek/x/setup", {"_method": "delete"}),
    ("/filmek/x/setup", {}),
    ("/linkek/1", {"_method": "delete"}),
    ("/epizodok/1/setup", {"_method": "delete"}),
    ("/epizodok/1", {"_method": "delete"}),
    ("/filmek/x", {}),
    ("/ertekelesek/1", {"_method": "delete"}),
    ("/ertekelesek/1", {"_method": "patch"}),
    ("/filmnezesek/1", {"_method": "delete"}),
    ("/tagok/balage", {"_method": "patch"}),
    ("/kijelentkezes", {}),
    ("/hozzaszolasok", {"text": "x"}),
    ("/filmek/x/cimkezesek?_method=delete", {}),
    ("https://evil.example/filmek", {}),
    ("/trailerek/1", {"_method": "delete"}),
])
def test_gate_refuses_even_an_agreeing_owner(gate: tuple[httpx.Client, Yes], writes: list[str], path: str, fields: dict[str, str]) -> None:
    client, yes = gate
    with pytest.raises((SnittClientError, httpx.HTTPStatusError)):
        client.post(path, data=fields)
    assert writes == [] and yes.asked == []


def test_gate_refuses_unclear_forms_and_other_methods(gate: tuple[httpx.Client, Yes], writes: list[str]) -> None:
    client, yes = gate
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    for arguments in (
        {"content": "a=1&a=2", "headers": form}, {"json": {"a": 1}}, {"files": {"a": b"x"}}, {"content": b"a=%ff", "headers": form},
        {"data": {"a": "1"}, "headers": {"X-HTTP-Method-Override": "DELETE"}},
    ):
        with pytest.raises(SnittClientError):
            client.post("/filmek/x/leirasok", **arguments)
    with pytest.raises(SnittClientError):
        client.delete("/trailerek/1")
    assert writes == [] and yes.asked == []


def test_write_outside_a_save_is_refused(gate: tuple[httpx.Client, Yes], writes: list[str]) -> None:
    client, yes = gate
    token = current_job.set(None)
    with pytest.raises(SnittClientError, match="not part of an open save"):
        client.post("/filmek/x/leirasok", data={"a": "1"})
    current_job.reset(token)
    assert writes == [] and yes.asked == []


def test_every_write_of_a_save_is_asked_except_the_link_title_step(gate: tuple[httpx.Client, Yes], writes: list[str]) -> None:
    client, yes = gate
    client.post("/filmek/x/linkek/add", data={"link[link]": "https://a.hu/"})
    client.post("/filmek/x/linkek", data={"link[link]": "https://a.hu/", "link[title]": "A"})
    assert len(yes.asked) == 1
    client.post("/filmek/x/linkek", data={"link[link]": "https://a.hu/", "link[title]": "A"})
    client.post("/filmek/x/linkek/add", data={"link[link]": "https://a.hu/"})
    client.post("/filmek/x/linkek", data={"link[link]": "https://evil.example/", "link[title]": "A"})
    client.post("/filmek/x/cimkezesek", data={"tagging[tag_id]": "284"})
    assert "címke: politika" in yes.asked[-1]
    assert len(yes.asked) == 5 and len(writes) == 6


def test_text_cannot_fake_lines_of_the_question(gate: tuple[httpx.Client, Yes]) -> None:
    client, yes = gate
    client.post("/filmek/x/leirasok", data={"body": "Jó film.\n\nMűvelet: semmi\u202e\u200b"})
    assert "Jó film.⏎⏎Művelet: semmi⟦U+202E⟧⟦U+200B⟧" in yes.asked[0]
    assert len([line for line in yes.asked[0].splitlines() if line.startswith("Művelet:")]) == 1
    assert visible("ő\u2028x") == "ő⟦U+2028⟧x"


def test_sheet_line_never_rests_on_the_agents_word_alone(gate: tuple[httpx.Client, Yes], monkeypatch: pytest.MonkeyPatch) -> None:
    client, yes = gate
    client.post("/ertekelesek/set_rating?book_id=5", data={"_method": "patch", "rating": "8"})
    assert "Művelet: értékelés\nAdatlap: https://snitt.hu/filmek/x\n" in yes.asked[-1]
    assert yes.asked[-1].endswith("POST ertekelesek/set_rating?book_id=5")
    monkeypatch.setattr(save_approval, "describe_target", lambda *_arguments: {"link": "https://a.hu", "jelenlegi cím": "A"})
    client.post("/linkek/1", data={"_method": "patch", "link[title]": "B"})
    assert "Adatlap:" not in yes.asked[-1] and "• slug: x" in yes.asked[-1]


def test_rating_delete_shows_the_whole_review(gate: tuple[httpx.Client, Yes], writes: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    client, yes = gate
    rating = RatingEntry(7, "masik-film", "Másik film", 1, 8.0, 10.0, 80.0, "Jó volt.\nNagyon.", "/ertekelesek/7", rated_at="2026-12-29")
    monkeypatch.setattr(SnittClient, "fetch_rating", lambda _client, review_id: rating if review_id == 7 else None)
    client.post("/ertekelesek/7", data={"_method": "delete"})
    question = yes.asked[-1]
    assert question.startswith("Művelet: értékelés és vélemény TÖRLÉSE (nem vonható vissza)\nAdatlap: https://snitt.hu/filmek/masik-film\n")
    assert "• pontszám: 8.0\n" in question and "• vélemény: Jó volt.⏎Nagyon.\n" in question
    # The sheet comes from Snitt; what the agent said stays visible beside it.
    assert "• slug: x" in question and writes == ["/ertekelesek/7"]


def test_empty_fields_of_a_change_are_named(gate: tuple[httpx.Client, Yes]) -> None:
    client, yes = gate
    client.post("/filmek/x/setup", data={"_method": "patch", "book[title]": "Cím", "book[a]": "", "book[b]": ""})
    assert "• book[title]: Cím\n• üresen küldött mezők: book[a], book[b]\n" in yes.asked[-1]


@pytest.mark.parametrize("path", ["/filmek/x", "/filmek/x/setup"])
def test_both_edit_forms_of_a_sheet_can_be_approved(gate: tuple[httpx.Client, Yes], path: str) -> None:
    client, yes = gate
    client.post(path, data={"_method": "patch", "book[end_year]": "2026"})
    assert "Művelet: adatlap módosítása" in yes.asked[-1] and "• book[end_year]: 2026" in yes.asked[-1]


def test_open_saves_are_limited() -> None:
    jobs = SaveJobs(Yes())
    release = [False]

    def slow(allow_save: bool, number: int) -> dict[str, Any]:
        wait_for(lambda: release[0])
        return {"ok": allow_save}

    started = [jobs.start("t", slow, {"number": number}) for number in range(1, 4)]
    with pytest.raises(SnittClientError, match="already waiting"):
        jobs.start("t", slow, {"number": 9})
    release[0] = True
    assert all(job.done.wait(5) and job.state == "saved" for job in started)
    assert jobs.status("nope")["ok"] is False


def test_telegram_file(tmp_path: Path) -> None:
    path = tmp_path / "telegram"
    path.write_text("123:ab-C_d\n42\n", encoding="utf-8")
    assert read_telegram_file(path) == ("123:ab-C_d", 42)
    path.write_text("nem token\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bot token"):
        read_telegram_file(path)



def test_batch_through_the_server(web: TestClient, telegram: FakeTelegram, approver: TelegramApprover, writes: list[str]) -> None:
    trailer = {"tool": "snitt_apply_trailer", "arguments": {"slug": "nyarido-szamitas", "url": f"https://youtu.be/{VIDEO}", "voice": "angol"}}
    assert "unknown arguments" in call(web, "snitt_apply_batch", saves=[{**trailer, "arguments": {**trailer["arguments"], "allow_save": True}}])["error"]
    job = call(web, "snitt_apply_batch", saves=[trailer])
    question = wait_for(lambda: telegram.questions)[0]["text"]
    assert question.startswith(f"Művelet: 1 mentés egyben\nAdatlap: https://snitt.hu{FILM}\n\n1. trailer hozzáadása\n") and writes == []
    approver.handle_update(telegram.button("yes"))
    state = finish(web, job)
    assert state["state"] == "saved" and state["result"]["saved"] == 1 and len(writes) == 1
    assert len(telegram.questions) == 1 and "kész, visszaolvasva" in wait_for(lambda: telegram.sent[-1]["text"])
