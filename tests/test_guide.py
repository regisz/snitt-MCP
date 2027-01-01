"""The sheet workflow reaches every MCP client from one file."""

from __future__ import annotations

import asyncio
import tomllib
from pathlib import Path

import pytest

from snitt_client.guide import SKILL_NAME, SKILL_PATH, guide_section, guide_sections, guide_text
from snitt_client.mcp_server import create_mcp

ROOT = Path(__file__).resolve().parents[1]
URL = "https://snitt.hu/filmek/fangkai-nage-nuwu"


def test_the_project_skill_points_to_the_packaged_file() -> None:
    """A symlink would be a broken skill on Windows, where Git checks it out as a text file."""
    skill = ROOT / ".claude" / "skills" / SKILL_NAME / "SKILL.md"
    assert not skill.is_symlink()
    text, packaged = skill.read_text(encoding="utf-8"), SKILL_PATH.read_text(encoding="utf-8")
    header = packaged[: packaged.index("\n---\n") + len("\n---\n")]
    assert header.startswith("---\nname: ") and text.startswith(header)
    assert f"`{SKILL_PATH.relative_to(ROOT).as_posix()}`" in text and "`snitt_guide`" in text
    package_data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]["snitt_client"]
    package = ROOT / "src" / "snitt_client"
    assert SKILL_PATH in {path for pattern in package_data for path in package.glob(pattern)}


def test_sections_by_number_and_by_title() -> None:
    assert guide_text().startswith("# snitt.hu adatlap")
    assert guide_section("1").startswith("## 1. Linkek")
    assert guide_section("10.").startswith("## 10. ")
    assert "### Névkeresés" in guide_section("4")
    names = guide_section("névkeresés")
    assert names.startswith("### Névkeresés")
    assert "## 5." not in names
    with pytest.raises(ValueError, match="1. Linkek"):
        guide_section("nincs ilyen")


def test_a_client_sees_the_guide_the_prompt_and_the_short_instructions() -> None:
    mcp = create_mcp()
    assert "snitt_guide" in (mcp.instructions or "")
    assert len(mcp.instructions or "") < 600
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert "először ezt hívd meg" in (tools["snitt_guide"].description or "")
    assert tools["snitt_guide"].annotations is not None and tools["snitt_guide"].annotations.readOnlyHint is True
    [prompt] = asyncio.run(mcp.list_prompts())
    assert prompt.name == SKILL_NAME
    assert [(argument.name, argument.required) for argument in prompt.arguments or []] == [("url", True)]
    text = asyncio.run(mcp.get_prompt(SKILL_NAME, {"url": URL})).messages[0].content.text
    assert guide_text() in text and text.endswith(URL)
    with pytest.raises(ValueError):
        asyncio.run(mcp.get_prompt(SKILL_NAME, {"url": "https://example.com/filmek/x"}))


def test_guide_tool_answers() -> None:
    mcp = create_mcp()

    def call(**arguments: str) -> dict:
        return asyncio.run(mcp._tool_manager.call_tool("snitt_guide", arguments))

    assert call()["guide"] == guide_text()
    assert call()["sections"] == guide_sections()
    assert call(section="6")["guide"].startswith("## 6. Epizódok")
    assert call(section="99")["ok"] is False
