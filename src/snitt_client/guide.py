"""The sheet workflow (SKILL.md) for MCP clients that do not load skill files."""

from __future__ import annotations

import re
from pathlib import Path

SKILL_NAME = "snitt-adatlap-javitas"
SKILL_PATH = Path(__file__).resolve().parent / "data" / "skills" / SKILL_NAME / "SKILL.md"
_HEADING_RE = re.compile(r"^(#{2,3}) (.+)$", re.MULTILINE)
_SHEET_URL_RE = re.compile(r"https?://(?:www\.)?snitt\.hu/filmek/[^/?#\s]+/?")


def guide_text() -> str:
    """Return SKILL.md without its header block.

    :rtype: str
    """
    return re.sub(r"\A---\n.*?\n---\n", "", SKILL_PATH.read_text(encoding="utf-8"), flags=re.DOTALL).strip()


def guide_sections() -> list[str]:
    """Return the section headings in order.

    :rtype: list[str]
    """
    return [match[2] for match in _HEADING_RE.finditer(guide_text())]


def guide_section(section: str) -> str:
    """Return one section with its subsections.

    :param str section: Section number (``4``) or a part of the heading (``Névkeresés``).
    :rtype: str
    :raises ValueError: If no heading matches.
    """
    text, wanted = guide_text(), section.strip().rstrip(".").casefold()
    headings = list(_HEADING_RE.finditer(text))
    found = next((match for match in headings if match[2].casefold().startswith(f"{wanted}.")), None) if wanted.isdigit() else next(
        (match for match in headings if wanted and wanted in match[2].casefold()), None
    )
    if found is None:
        raise ValueError(f"No section {section!r}. Sections: {'; '.join(guide_sections())}")
    end = next((match.start() for match in headings if match.start() > found.start() and len(match[1]) <= len(found[1])), len(text))
    return text[found.start():end].strip()


def guide_prompt(url: str) -> str:
    """Return the workflow together with the sheet to work on.

    :param str url: Sheet address, ``https://snitt.hu/filmek/<slug>``.
    :rtype: str
    :raises ValueError: If the address is not a sheet.
    """
    if _SHEET_URL_RE.fullmatch(url.strip()) is None:
        raise ValueError("Adj meg egy adatlapcímet: https://snitt.hu/filmek/<slug>")
    return f"{guide_text()}\n\n---\n\nA javítandó adatlap: {url.strip()}"
