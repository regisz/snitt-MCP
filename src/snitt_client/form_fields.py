"""Read from a Snitt form what a browser would post when nobody touches it."""

from __future__ import annotations

import json
import re
from typing import Any

_TOKEN_INPUT_RE = re.compile(r"""\$\(\s*(['"])#([\w-]+)\1\s*\)\.tokenInput\(""")
_PRE_POPULATE_RE = re.compile(r"\bprePopulate:\s*")
_NOT_POSTED_TYPES = frozenset({"submit", "button", "image", "reset", "file"})


def browser_form_fields(form: Any, *, page_html: str = "") -> dict[str, str]:
    """Return the fields a browser posts for an unchanged form.

    An unchecked checkbox or radio is not posted, so the hidden ``0`` that Rails puts before a checkbox stays. The only button that counts is
    ``commit``. A disabled control is left out.

    Some text fields (műfaj, nemzetiség, figyelmeztetés, magyar hang) are empty in the HTML, and the page's script fills them in the browser.
    Posting the empty text would erase the stored values, so pass ``page_html`` whenever the page has scripts.

    :param Any form: Parsed ``form`` element.
    :param str page_html: HTML that holds the ``tokenInput`` scripts of the form.
    :rtype: dict[str, str]
    :raises ValueError: If a script fills a field and its values cannot be read.
    """
    tokens = token_input_values(page_html)
    fields: dict[str, str] = {}
    for element in form.find_all(["input", "select", "textarea"]):
        name = (element.get("name") or "").strip()
        if not name or element.has_attr("disabled"):
            continue
        input_type = (element.get("type") or "text").lower() if element.name == "input" else element.name
        if input_type in _NOT_POSTED_TYPES and not (input_type == "submit" and name == "commit"):
            continue
        if input_type in {"checkbox", "radio"}:
            if element.has_attr("checked"):
                fields[name] = element.get("value", "on")
            continue
        if element.name == "select":
            option = element.find("option", selected=True) or element.find("option")
            fields[name] = "" if option is None else option.get("value", option.get_text(strip=True))
        elif element.name == "textarea":
            # The HTML parser of a browser drops one newline right after the opening tag.
            fields[name] = re.sub(r"\A\r?\n", "", element.get_text())
        elif (element.get("id") or "") in tokens:
            values = tokens[element["id"]]
            if values is None:
                raise ValueError(f"The page fills {name} with a script, and its current values could not be read. Saving could erase them.")
            fields[name] = ",".join(values)
        else:
            fields[name] = element.get("value") or ""
    return fields


def token_input_values(page_html: str) -> dict[str, list[str] | None]:
    """Return the stored ids of every ``tokenInput`` field that comes with stored values, by element id.

    Checked in the site's own script on 2026-12-31: the field is posted as the ``id`` values joined with a comma.

    :param str page_html: Page or popup HTML.
    :returns: Ids by element id; None when the values are there but cannot be read.
    :rtype: dict[str, list[str] | None]
    """
    found: dict[str, list[str] | None] = {}
    calls = list(_TOKEN_INPUT_RE.finditer(page_html))
    for index, call in enumerate(calls):
        end = calls[index + 1].start() if index + 1 < len(calls) else len(page_html)
        options = page_html[call.end():end]
        start = _PRE_POPULATE_RE.search(options)
        if start is None:
            # Nothing is stored in this field, such as on a form for a new item.
            continue
        try:
            found[call[2]] = [str(row["id"]) for row in json.JSONDecoder().raw_decode(options, start.end())[0]]
        except (ValueError, TypeError, KeyError):
            found[call[2]] = None
    return found
