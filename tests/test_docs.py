# -*- coding: utf-8 -*-
"""The English and Hungarian guides must keep the same structure, commands, and code names. Prose is not compared."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
GUIDES = sorted(path for path in (ROOT / "docs").glob("*.md") if not path.name.endswith(".hu.md"))
BLOCK_RE = re.compile(r"^ *```(\w*)\n(.*?)^ *```$", re.MULTILINE | re.DOTALL)


def _blocks(text: str) -> list[tuple[str, list[str]]]:
    """Return the code blocks without comments, which are translated."""
    result = []
    for language, body in BLOCK_RE.findall(text):
        lines = [re.sub(r"(^|\s+)#.*", "", line).strip() for line in body.splitlines()]
        result.append((language, [line for line in lines if line]))
    return result


def _outline(text: str) -> list[int]:
    return [len(marks) for marks in re.findall(r"^(#+) ", BLOCK_RE.sub("", text), re.MULTILINE)]


def _code_names(text: str) -> set[str]:
    return set(re.findall(r"`([^`\n]+)`", BLOCK_RE.sub("", text)))


def test_every_guide_has_both_languages() -> None:
    assert GUIDES
    assert {path.name for path in (ROOT / "docs").glob("*.hu.md")} == {f"{path.stem}.hu.md" for path in GUIDES}


@pytest.mark.parametrize("english", GUIDES, ids=lambda path: path.stem)
def test_languages_match(english: Path) -> None:
    hungarian = english.with_name(f"{english.stem}.hu.md")
    first, second = english.read_text(encoding="utf-8"), hungarian.read_text(encoding="utf-8")
    assert f"]({hungarian.name})" in first and f"]({english.name})" in second
    assert _outline(first) == _outline(second)
    assert _blocks(first) == _blocks(second)
    assert _code_names(first) ^ _code_names(second) == set()


def test_short_hungarian_readme_uses_commands_of_the_full_one() -> None:
    full = {line for _language, lines in _blocks((ROOT / "README.md").read_text(encoding="utf-8")) for line in lines}
    short = (ROOT / "README.hu.md").read_text(encoding="utf-8")
    assert [line for _language, lines in _blocks(short) for line in lines if line not in full] == []


@pytest.mark.parametrize("path", [ROOT / "README.md", *sorted(ROOT.glob("*.hu.md")), *sorted((ROOT / "docs").glob("*.md"))], ids=lambda path: path.name)
def test_relative_links_exist(path: Path) -> None:
    links = re.findall(r"\]\((?!https?:|#)([^)#]+)", path.read_text(encoding="utf-8"))
    assert [link for link in links if not (path.parent / link).exists()] == []
