"""T60 single-file iterative HTML edit parsing and application."""
from __future__ import annotations

import dataclasses, difflib, re, unicodedata
from typing import Literal, Sequence

from chat_harness.blocks import fenced_blocks
from chat_harness.domain import Message
from chat_harness.storage.combined_files import filename


def is_complete_html_document(body: str) -> bool:
    low = body.lower()
    return ("<!doctype html" in low or "<html" in low) and "</html>" in low


def has_closed_complete_html_block(answer_text: str) -> tuple[int, str] | None:
    blocks = fenced_blocks(answer_text)
    found = None
    for i, block in enumerate(blocks):
        if block.lang != "html" or not is_complete_html_document(block.body):
            continue
        # fenced_blocks may surface an unclosed trailing fence; require a later closing ``` line.
        where = answer_text.find(block.body)
        tail = answer_text[where + len(block.body):] if where >= 0 else answer_text
        if re.search(r"(?m)^\s*(?:`{3,}|~{3,})\s*$", tail):
            found = (i, block.body)
    return found


def suggest_filename(html_body: str, default: str = "scene.html") -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", html_body, re.I | re.S)
    words = []
    if match:
        for part in re.split(r"[^\w]+", unicodedata.normalize("NFKD", match.group(1)), flags=re.U):
            part = part.strip("_").lower()
            if part and all(ch.isalnum() for ch in part):
                words.append(part)
    stem = "-".join(words)[:42].strip("-") or default[:-5]
    candidate = stem + ".html"
    try:
        return filename(candidate)
    except Exception:
        return default


def workspace_file_block(name: str, revision: int, body: str) -> str:
    return f"""[Active workspace file: {name} (revision {revision})]
The user is editing this existing HTML file in this conversation.
Modify this file rather than starting a separate unrelated file from scratch.
Offline preview libraries available: Three.js 0.180.0 (ES modules), Chart.js 4.4.7, Mermaid 11.4.1, KaTeX 0.16.21, p5.js 1.11.3.
For targeted changes, reply using one or more exact SEARCH/REPLACE blocks:
<<<<<<< SEARCH
exact lines from the current file
=======
replacement lines
>>>>>>> REPLACE
If a full rewrite is simpler, reply with one complete ```html code block instead.
Current file content:
```html
{body}
```
[End of active workspace file]"""


def _compact_html_fences(text: str, placeholder: str) -> str:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    opener = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
    while i < len(lines):
        match = opener.match(lines[i].rstrip("\r\n"))
        if not match or not re.match(r"\s*html(?:\s|$)", match.group(2), re.I):
            out.append(lines[i]); i += 1; continue
        run, start = match.group(1), i
        i += 1; body: list[str] = []
        close = re.compile(rf"^ {{0,3}}{re.escape(run[0])}{{{len(run)},}}[ \t]*\r?$")
        closed = False
        while i < len(lines):
            if close.fullmatch(lines[i].rstrip("\n")):
                closed = True; i += 1; break
            body.append(lines[i]); i += 1
        plain = "".join(body).replace("\r\n", "\n")
        if is_complete_html_document(plain) or len(plain.splitlines()) >= 20:
            newline = "\r\n" if lines[start].endswith("\r\n") else "\n"
            out.append(placeholder + newline)
        else:
            out.extend(lines[start:i])
        if not closed:
            break
    return "".join(out)


def compact_workspace_history(
    history: Sequence[tuple[Message, Message]], *, name: str, revision: int,
) -> tuple[tuple[Message, Message], ...]:
    placeholder = f"[Earlier HTML code omitted — current version is in Active workspace file: {name} (revision {revision})]"
    return tuple((user, Message(assistant.role, _compact_html_fences(assistant.content, placeholder)))
                 for user, assistant in history)


@dataclasses.dataclass(frozen=True)
class EditOutcome:
    kind: Literal["none", "patch", "replace", "failed"]
    new_body: str | None = None
    blocks_applied: int = 0
    lines_added: int = 0
    lines_removed: int = 0
    error: str | None = None
    diff: str = ""


def _diff_counts(before: str, after: str) -> tuple[int, int]:
    add = rem = 0
    for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm=""):
        if line.startswith("+") and not line.startswith("+++"): add += 1
        elif line.startswith("-") and not line.startswith("---"): rem += 1
    return add, rem


def _patch_blocks(text: str) -> list[tuple[str, str]]:
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        if re.match(r"^\s*<{4,}\s*SEARCH\s*$", lines[i]):
            i += 1; search = []
            while i < len(lines) and not re.match(r"^\s*={4,}\s*$", lines[i]): search.append(lines[i]); i += 1
            if i >= len(lines): break
            i += 1; replace = []
            while i < len(lines) and not re.match(r"^\s*>{4,}\s*REPLACE\s*$", lines[i]): replace.append(lines[i]); i += 1
            if i < len(lines): out.append(("\n".join(search), "\n".join(replace)))
        i += 1
    return out


def _bounded_diff(before: str, after: str) -> str:
    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), fromfile="before", tofile="after", lineterm="", n=2))
    if len(lines) > 200:
        return "\n".join(lines[:200]) + f"\n... ({len(lines) - 200} more diff lines omitted)"
    return "\n".join(lines)


def _replace_once(working: str, search: str, replace: str, idx: int) -> tuple[str | None, str | None]:
    if not search:
        return None, f"Patch block {idx} has an empty SEARCH section"
    count = working.count(search)
    if count == 1:
        return working.replace(search, replace, 1), None
    if count > 1:
        return None, f"Patch block {idx} did not match {count} unique location(s) in the current file; no changes were applied."
    # line-ending normalization, then trailing-whitespace-insensitive exact line-sequence matching
    normalized_working = working.replace("\r\n", "\n")
    normalized_search = search.replace("\r\n", "\n")
    if normalized_working != working or normalized_search != search:
        count = normalized_working.count(normalized_search)
        if count == 1:
            replacement = replace.replace("\r\n", "\n")
            edited = normalized_working.replace(normalized_search, replacement, 1)
            if "\r\n" in working:
                edited = edited.replace("\n", "\r\n")
            return edited, None
        if count > 1:
            return None, f"Patch block {idx} did not match {count} unique location(s) in the current file; no changes were applied."
    wl, sl = working.splitlines(keepends=True), search.splitlines()
    if sl:
        matches = []
        width = len(sl)
        for start in range(0, len(wl) - width + 1):
            if [x.rstrip() for x in working.splitlines()[start:start+width]] == [x.rstrip() for x in sl]:
                matches.append(start)
        def put(start: int, replacement: str) -> tuple[str, None]:
            lines = working.splitlines(keepends=True)
            newline = "\r\n" if lines[start].endswith("\r\n") else "\n"
            replacement = replacement.replace("\r\n", "\n").replace("\n", newline)
            terminal = bool(replacement) and (start + width < len(lines) or lines[start + width - 1].endswith(("\n", "\r\n")))
            lines[start:start+width] = [replacement + (newline if terminal else "")]
            return "".join(lines), None
        if len(matches) == 1:
            return put(matches[0], replace)
        # Tier 4: one unique indentation-tolerant match. It never applies when ambiguous.
        if any(x.strip() for x in sl):
            plain = working.splitlines()
            indent_matches = [start for start in range(0, len(plain) - width + 1)
                              if [x.strip() for x in plain[start:start+width]] == [x.strip() for x in sl]]
            if len(indent_matches) == 1:
                start = indent_matches[0]
                target_line = next((x for x in plain[start:start+width] if x.strip()), "")
                search_line = next((x for x in sl if x.strip()), "")
                target_indent = target_line[:len(target_line) - len(target_line.lstrip())]
                search_indent = search_line[:len(search_line) - len(search_line.lstrip())]
                adjusted = []
                for line in replace.split("\n"):
                    if line.strip():
                        if search_indent and line.startswith(search_indent):
                            line = target_indent + line[len(search_indent):]
                        elif target_indent:
                            line = target_indent + line
                    adjusted.append(line)
                return put(start, "\n".join(adjusted))
            matches = indent_matches
        return None, f"Patch block {idx} did not match {len(matches)} unique location(s) in the current file; no changes were applied."
    return None, f"Patch block {idx} did not match 0 unique location(s) in the current file; no changes were applied."


def apply_model_edit(current_body: str, answer_text: str) -> EditOutcome:
    blocks = _patch_blocks(answer_text)
    if blocks:
        working = current_body
        for idx, (search, replace) in enumerate(blocks, 1):
            working, error = _replace_once(working, search, replace, idx)
            if error:
                return EditOutcome(kind="failed", error=error)
        assert working is not None
        add, rem = _diff_counts(current_body, working)
        return EditOutcome(kind="patch", new_body=working, blocks_applied=len(blocks), lines_added=add, lines_removed=rem, diff=_bounded_diff(current_body, working))
    found = has_closed_complete_html_block(answer_text)
    if found and found[1] != current_body:
        add, rem = _diff_counts(current_body, found[1])
        return EditOutcome(kind="replace", new_body=found[1], blocks_applied=1, lines_added=add, lines_removed=rem, diff=_bounded_diff(current_body, found[1]))
    return EditOutcome(kind="none")
