"""Several saves behind one question.

Every save first runs as a rehearsal: the gate writes down the exact request and does not send it. The owner sees the whole list once. After approval
each save runs again, and the gate lets it through only when it is the same request, field by field. Deletes are left out; each has its own question.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from snitt_client.client import SnittClientError
from snitt_client.repair_plan import BOOK_STEPS
from snitt_client.save_approval import Approver, PlannedWrite, SaveJob, current_job, visible

_logger = logging.getLogger("snitt_agent")

MAX_BATCH = 40
MAX_FAILURES = 3
REPAIR_TOOL = "snitt_apply_repair"


@dataclass(frozen=True)
class SaveTool:
    """A save tool that a batch may use."""

    function: Callable[..., Any]
    arguments: Any  # pydantic model of the arguments


@dataclass
class _Step:
    tool: str
    arguments: dict[str, Any]
    write: PlannedWrite | None = None
    error: str = ""
    ok: bool = False

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {"tool": self.tool, "arguments": self.arguments, "ok": self.ok}
        return row if self.ok else {**row, "error": self.error or "Not sent."}


class SaveBatch:
    """Rehearses a list of saves, asks once, and then sends exactly that list."""

    def __init__(self, approver: Approver, tools: dict[str, SaveTool], plan_repair: Callable[..., Any]) -> None:
        """Create the runner.

        :param Approver approver: Owner's answer.
        :param dict[str, SaveTool] tools: Save tools by name.
        :param Callable plan_repair: Read-only repair plan, used to take a repair apart.
        """
        self._approver = approver
        self._tools = tools
        self._plan_repair = plan_repair

    def check(self, saves: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Validate the agent's list, so a mistake comes back at once.

        :param list[dict[str, Any]] saves: Rows with ``tool`` and ``arguments``.
        :returns: The same rows with checked argument types.
        :rtype: list[dict[str, Any]]
        :raises SnittClientError: If a row is not usable.
        """
        if not 1 <= len(saves) <= MAX_BATCH:
            raise SnittClientError(f"A batch holds 1 to {MAX_BATCH} saves.")
        checked = []
        for number, save in enumerate(saves, start=1):
            name, arguments = save.get("tool"), save.get("arguments")
            tool = self._tools.get(str(name))
            if tool is None or not isinstance(arguments, dict) or set(save) != {"tool", "arguments"}:
                raise SnittClientError(f"Save {number} needs a snitt_apply_* tool of this server and its arguments: {str(name)[:100]}")
            allowed = set(tool.arguments.model_fields) - {"allow_save", "image_file"}
            if unknown := set(arguments) - allowed:
                raise SnittClientError(f"Save {number}, {name}: unknown arguments {sorted(map(str, unknown))}. Allowed: {sorted(allowed)}.")
            try:
                values = tool.arguments.model_validate(arguments).model_dump(include=set(arguments))
            except ValueError as exc:
                raise SnittClientError(f"Save {number}, {name}: {exc}") from exc
            checked.append({"tool": name, "arguments": {key: value for key, value in values.items() if value not in (None, "", [])}})
        return checked

    def run(self, saves: list[dict[str, Any]], allow_save: bool = False) -> dict[str, Any]:
        """Rehearse, ask once, and send what was approved. Runs inside a save job.

        :param list[dict[str, Any]] saves: Checked rows.
        :param bool allow_save: Set by the job runner.
        :rtype: dict[str, Any]
        """
        job = current_job.get()
        if not allow_save or job is None:
            raise SnittClientError("Refusing write outside an open save.")
        steps = [step for save in saves for step in self._expand(save["tool"], save["arguments"])]
        if len(steps) > MAX_BATCH:
            raise SnittClientError(f"This is {len(steps)} saves; a batch holds at most {MAX_BATCH}. Split it.")
        for step in steps:
            self._rehearse(step)
        planned = [step for step in steps if step.write]
        if not planned:
            return self._result(steps, "There was nothing to save.")
        if not self._approver.ask(self._question(job, steps)):
            job.rejected = True
            raise SnittClientError("Balázs did not approve these saves on Telegram. Nothing was sent. Do not retry them unasked.")
        job.state = "saving"
        failures = 0
        for step in planned:
            child = SaveJob(step.tool, step.arguments, mode="approved", approved=step.write.signature)
            answer = self._call(child, step)
            job.sent = job.sent or child.sent
            step.ok = child.sent and bool(answer.get("ok"))
            step.error = "" if step.ok else str(answer.get("error") or "Sent, but the result could not be verified. Check the sheet.")
            failures += not step.ok
            if child.rejected or failures >= MAX_FAILURES:
                break
        return self._result(steps, "")

    def _expand(self, tool: str, arguments: dict[str, Any]) -> list[_Step]:
        """Take a repair apart into single saves. Any other save is one step."""
        if tool != REPAIR_TOOL:
            return [_Step(tool, arguments)]
        answer = self._plan_repair(**arguments)
        if not answer.get("ok"):
            raise SnittClientError(f"The repair could not be planned: {answer.get('error')}")
        plan = answer["plan"]
        slug = plan["slug"]
        steps = []
        book = [step for step, name in BOOK_STEPS.items() if (plan["book_fields"].get(name) or {}).get("planned") is not None]
        if book:
            # First, so that the form is still the one that was rehearsed.
            steps.append(_Step(REPAIR_TOOL, {**{key: arguments[key] for key in ("mal_id", "imdb_id", "premiere") if key in arguments}, "slug": slug, "only": book}))
        steps += [_Step("snitt_apply_link", {"slug": slug, "url": row["url"], "title": row.get("title")}) for row in plan["missing_links"]]
        if plan["description"]["planned"]:
            steps.append(_Step("snitt_apply_description", {"slug": slug, "text": plan["description"]["caller"]}))
        steps += [_Step("snitt_apply_genre", {"slug": slug, "name": name}) for name in plan["missing_genres"]]
        steps += [_Step("snitt_apply_tag", {"slug": slug, "name": name}) for name in plan["missing_tags"]]
        steps += [_Step("snitt_apply_streaming", {"slug": slug, "service_name": name}) for name in plan["missing_streaming"]]
        return steps

    def _rehearse(self, step: _Step) -> None:
        child = SaveJob(step.tool, step.arguments, mode="rehearse")
        answer = self._call(child, step)
        if len(child.writes) == 1 and not child.writes[0].is_delete:
            step.write = child.writes[0]
        elif child.writes:
            step.error = "A delete needs its own call." if child.writes[0].is_delete else "This save sends more than one request; call it on its own."
        else:
            step.error = str(answer.get("error") or "Nothing to save, it is already there.")

    def _call(self, child: SaveJob, step: _Step) -> dict[str, Any]:
        token = current_job.set(child)
        try:
            answer = self._tools[step.tool].function(**step.arguments, allow_save=True)
        except Exception as exc:
            _logger.warning("Batch step %s failed: %s", step.tool, type(exc).__name__)
            answer = {"ok": False, "error": str(exc)}
        finally:
            current_job.reset(token)
        return answer if isinstance(answer, dict) else {}

    @staticmethod
    def _question(job: SaveJob, steps: list[_Step]) -> str:
        writes = [step.write for step in steps if step.write]
        sheets = {write.sheet for write in writes}
        common = next(iter(sheets)) if len(sheets) == 1 else None
        rows = [f"Művelet: {len(writes)} mentés egyben"]
        if common:
            rows.append(f"Adatlap: {common}")
        for number, write in enumerate(writes, start=1):
            rows += ["", f"{number}. {write.action}"]
            if write.sheet and not common:
                rows.append(f"Adatlap: {write.sheet}")
            rows += [f"• {line}" for title, lines in write.sections for line in (lines if title != write.ASKED else [f"(kérés) {line}" for line in lines])]
            rows.append(write.address)
        skipped = [step for step in steps if not step.write]
        if skipped:
            rows += ["", "Kimarad, nem mentem:"]
            rows += [f"• {step.tool} {visible(step.arguments)[:200]}: {visible(step.error)[:200]}" for step in skipped]
        return "\n".join([*rows, "", f"Azonosító: {job.job_id} · {job.tool}"])

    @staticmethod
    def _result(steps: list[_Step], error: str) -> dict[str, Any]:
        planned = [step for step in steps if step.write]
        saved = sum(step.ok for step in planned)
        answer: dict[str, Any] = {
            "ok": bool(planned) and saved == len(planned), "saved": saved, "approved": len(planned), "steps": [step.to_dict() for step in steps],
        }
        if not answer["ok"]:
            bad = [f"{number}. {step.write.action}" for number, step in enumerate(planned, start=1) if not step.ok]
            answer["error"] = error or f"{saved}/{len(planned)} kész. Hiányzik vagy ellenőrizendő: {', '.join(bad)}"
        return answer
