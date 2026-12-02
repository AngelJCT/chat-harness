"""T60 single-file iterative HTML edit parsing and application."""
from __future__ import annotations

import dataclasses, difflib, re, unicodedata
from typing import Literal, Sequence

from chat_harness.blocks import fenced_blocks_info
from chat_harness.domain import Message
from chat_harness.storage.combined_files import filename


def is_complete_html_document(body: str) -> bool:
    low = body.lower()
    return ("<!doctype html" in low or "<html" in low) and "</html>" in low


def has_closed_complete_html_block(answer_text: str) -> tuple[int, str] | None:
    found = None
    for i, block in enumerate(fenced_blocks_info(answer_text)):
        if block.closed and block.lang == "html" and is_complete_html_document(block.body):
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
Offline preview libraries available: Three.js 0.180.0 (ES modules via `import ... from 'three'`), Chart.js 4.4.7, Mermaid 11.4.1, KaTeX 0.16.21, p5.js 1.11.3 (classic `<script src="https://cdn.jsdelivr.net/...">` tags, rewritten offline).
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
    # CommonMark (D50): a backtick fence opener holds no backtick after its run ("```html``` is prose").
    opener = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)$")
    while i < len(lines):
        match = opener.match(lines[i].rstrip("\r\n"))
        if not match:
            out.append(lines[i]); i += 1; continue
        run, info, start = match.group(1), match.group(2), i
        close = re.compile(rf"^ {{0,3}}{re.escape(run[0])}{{{len(run)},}}[ \t]*\r?$")
        i += 1; body: list[str] = []
        closed = False
        while i < len(lines):
            if close.fullmatch(lines[i].rstrip("\n")):
                closed = True; i += 1; break
            body.append(lines[i]); i += 1
        plain = "".join(body).replace("\r\n", "\n")
        if re.match(r"\s*html(?:\s|$)", info, re.I) and (is_complete_html_document(plain) or len(plain.splitlines()) >= 20):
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


def truncated_code_block(answer_text: str) -> tuple[int, str, str] | None:
    """The last fenced block when it is visibly cut off, or an HTML document missing its close."""
    blocks = fenced_blocks_info(answer_text)
    if not blocks:
        return None
    idx, block = len(blocks) - 1, blocks[-1]
    low = block.body.lower()
    htmlish = "<!doctype html" in low or "<html" in low
    lang = block.lang or ("html" if htmlish else "")
    html_cut = lang == "html" and htmlish and "</html>" not in low
    if not block.closed or html_cut:
        return idx, lang, block.body
    return None


def code_continuation_block(lang: str, partial_body: str, *, tail_lines: int = 80, max_full_chars: int = 6000) -> str:
    """Required input for a continuation: enough exact tail context, without restarting the document."""
    label = lang or "code"
    lines = partial_body.splitlines()
    if len(partial_body) <= max_full_chars and len(lines) <= tail_lines + 40:
        header = "Code written so far (ending at the exact cutoff):"
        shown = partial_body
    else:
        header = "Opening and final lines written so far (ending at the exact cutoff):"
        shown = "\n".join(lines[:25]) + "\n... [middle omitted] ...\n" + "\n".join(lines[-tail_lines:])
    return f"""[Continue truncated {label} code]
{header}
```{lang}
{shown}
```
Continue writing ONLY the remaining code immediately after the last characters shown. Do not restart from
<!DOCTYPE html>, do not repeat earlier lines, and do not explain. Output only the remaining code inside one
```{lang} block (or raw code), ending with the closing tags or braces needed by the document.
[End of continuation context]"""


def _compact_truncated_fences(text: str, placeholder: str) -> str:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    opener = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)$")
    while i < len(lines):
        match = opener.match(lines[i].rstrip("\r\n"))
        if not match:
            out.append(lines[i]); i += 1; continue
        run, info, start = match.group(1), match.group(2), i
        close = re.compile(rf"^ {{0,3}}{re.escape(run[0])}{{{len(run)},}}[ \t]*\r?$")
        i += 1; body: list[str] = []
        closed = False
        while i < len(lines):
            if close.fullmatch(lines[i].rstrip("\n")):
                closed = True; i += 1; break
            body.append(lines[i]); i += 1
        plain = "".join(body).replace("\r\n", "\n")
        large_html = re.match(r"\s*html(?:\s|$)", info, re.I) and (is_complete_html_document(plain) or len(plain.splitlines()) >= 20)
        unclosed_code = not closed and len(plain.splitlines()) >= 10
        if large_html or unclosed_code:
            newline = "\r\n" if lines[start].endswith("\r\n") else "\n"
            out.append(placeholder + newline)
        else:
            out.extend(lines[start:i])
        if not closed:
            break
    return "".join(out)


def compact_truncated_history(history: Sequence[tuple[Message, Message]]) -> tuple[tuple[Message, Message], ...]:
    placeholder = "[Earlier truncated code omitted — the exact code to continue is provided in the current continuation context]"
    return tuple((user, Message(assistant.role, _compact_truncated_fences(assistant.content, placeholder)))
                 for user, assistant in history)


@dataclasses.dataclass(frozen=True)
class StitchOutcome:
    kind: Literal["complete", "partial", "replace", "none"]
    body: str | None = None
    lines_added: int = 0
    overlap_chars: int = 0
    error: str | None = None


def _merge_continuation(partial_body: str, fragment: str) -> tuple[str, int]:
    partial = partial_body.replace("\r\n", "\n")
    frag = fragment.replace("\r\n", "\n")
    limit = min(len(partial), len(frag), 2000)
    for k in range(limit, 7, -1):
        if partial.endswith(frag[:k]):
            return partial + frag[k:], k
    p_lines, f_lines = partial.splitlines(), frag.splitlines()
    for m in range(min(12, len(p_lines), len(f_lines)), 0, -1):
        overlap = [x.strip() for x in p_lines[-m:]]
        if overlap == [x.strip() for x in f_lines[:m]] and sum(len(x) for x in overlap) >= 8:
            return "\n".join(p_lines + f_lines[m:]), sum(len(x) for x in overlap)
    if p_lines and f_lines:
        last = p_lines[-1]
        if len(last.strip()) >= 8 and f_lines[0].lstrip().startswith(last.lstrip()):
            indent = last[:len(last) - len(last.lstrip())]
            return "\n".join([*p_lines[:-1], indent + f_lines[0].lstrip(), *f_lines[1:]]), len(last.strip())
    if partial.endswith("\n") or frag.startswith("\n"):
        return partial + frag, 0
    if partial.rstrip(" \t").endswith((";", "{", "}", ">")):
        return partial + "\n" + frag, 0
    return partial + frag, 0


def stitch_code_continuation(partial_body: str, continuation_answer: str, *, lang: str = "html") -> StitchOutcome:
    """Append continuation code to the exact partial body, removing repeated overlap when present."""
    if lang == "html" and (found := has_closed_complete_html_block(continuation_answer)):
        return StitchOutcome(kind="replace", body=found[1],
                             lines_added=max(0, len(found[1].splitlines()) - len(partial_body.splitlines())))
    blocks = fenced_blocks_info(continuation_answer)
    if blocks:
        matching = [b for b in blocks if b.lang == lang]
        frag = (matching[-1] if matching else blocks[-1]).body
    else:
        frag = continuation_answer.strip("\r\n")
    if not frag.strip():
        return StitchOutcome(kind="none")
    if lang == "html" and re.match(r"^\s*(?:<!doctype\s+html|<html\b)", frag, re.I):
        if is_complete_html_document(frag):
            return StitchOutcome(kind="replace", body=frag,
                                 lines_added=max(0, len(frag.splitlines()) - len(partial_body.splitlines())))
        return StitchOutcome(kind="none",
                             error="The model restarted from <!DOCTYPE html> and stopped before </html>; no duplicate code was saved.")
    stitched, overlap = _merge_continuation(partial_body, frag)
    if lang == "html":
        kind = "complete" if is_complete_html_document(stitched) else "partial"
    else:
        kind = "partial" if blocks and not blocks[-1].closed else "complete"
    return StitchOutcome(kind=kind, body=stitched,
                         lines_added=max(0, len(stitched.splitlines()) - len(partial_body.splitlines())),
                         overlap_chars=overlap)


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


_PATCH_FENCE_LANGS = frozenset({"", "diff", "patch", "text", "search", "search-replace"})


def _parse_patch_blocks(text: str) -> tuple[list[tuple[str, str]], bool]:
    lines = text.splitlines()
    out: list[tuple[str, str]] = []
    incomplete = False
    opener = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)$")
    fence_close: re.Pattern[str] | None = None
    skip_fence = False
    i = 0
    while i < len(lines):
        if fence_close is not None:
            if fence_close.fullmatch(lines[i]):
                fence_close = None
                skip_fence = False
                i += 1
                continue
            if skip_fence:
                i += 1
                continue
        else:
            fm = opener.match(lines[i])
            if fm:
                run = fm.group(1)
                lang_m = re.match(r"[\w#+.-]+", fm.group(2).strip())
                lang = lang_m.group(0).lower() if lang_m else ""
                fence_close = re.compile(rf" {{0,3}}{re.escape(run[0])}{{{len(run)},}}[ \t]*")
                skip_fence = lang not in _PATCH_FENCE_LANGS
                i += 1
                continue
        if re.match(r"^\s*<{4,}\s*SEARCH\s*$", lines[i]):
            i += 1; search = []
            while i < len(lines) and not re.match(r"^\s*={4,}\s*$", lines[i]):
                if re.match(r"^\s*<{4,}\s*SEARCH\s*$", lines[i]) or (fence_close is not None and fence_close.fullmatch(lines[i])):
                    break
                search.append(lines[i]); i += 1
            if i >= len(lines) or not re.match(r"^\s*={4,}\s*$", lines[i]):
                incomplete = True
                if fence_close is not None and i < len(lines) and fence_close.fullmatch(lines[i]):
                    fence_close = None; skip_fence = False; i += 1
                continue
            i += 1; replace = []
            while i < len(lines) and not re.match(r"^\s*>{4,}\s*REPLACE\s*$", lines[i]):
                if re.match(r"^\s*<{4,}\s*SEARCH\s*$", lines[i]) or (fence_close is not None and fence_close.fullmatch(lines[i])):
                    break
                replace.append(lines[i]); i += 1
            if i >= len(lines) or not re.match(r"^\s*>{4,}\s*REPLACE\s*$", lines[i]):
                incomplete = True
                if fence_close is not None and i < len(lines) and fence_close.fullmatch(lines[i]):
                    fence_close = None; skip_fence = False; i += 1
                continue
            out.append(("\n".join(search), "\n".join(replace)))
        i += 1
    return out, incomplete


def _patch_blocks(text: str) -> list[tuple[str, str]]:
    return _parse_patch_blocks(text)[0]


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
                        line_indent = line[:len(line) - len(line.lstrip())]
                        if search_indent and line.startswith(search_indent):
                            line = target_indent + line[len(search_indent):]
                        elif not search_indent:
                            line = target_indent + line
                        elif len(target_indent) >= len(search_indent):
                            delta = target_indent[:len(target_indent) - len(search_indent)]
                            line = delta + line
                        else:
                            drop = len(search_indent) - len(target_indent)
                            line = line[min(len(line_indent), drop):]
                    adjusted.append(line)
                return put(start, "\n".join(adjusted))
            matches = indent_matches
        return None, f"Patch block {idx} did not match {len(matches)} unique location(s) in the current file; no changes were applied."
    return None, f"Patch block {idx} did not match 0 unique location(s) in the current file; no changes were applied."


def apply_model_edit(current_body: str, answer_text: str) -> EditOutcome:
    blocks, incomplete = _parse_patch_blocks(answer_text)
    if blocks:
        working = current_body
        for idx, (search, replace) in enumerate(blocks, 1):
            working, error = _replace_once(working, search, replace, idx)
            if error:
                return EditOutcome(kind="failed", error=error)
        if incomplete:
            return EditOutcome(kind="failed", error="A SEARCH/REPLACE block was incomplete or truncated; no changes were applied.")
        assert working is not None
        add, rem = _diff_counts(current_body, working)
        return EditOutcome(kind="patch", new_body=working, blocks_applied=len(blocks), lines_added=add, lines_removed=rem, diff=_bounded_diff(current_body, working))
    if incomplete:
        return EditOutcome(kind="failed", error="A SEARCH/REPLACE block was incomplete or truncated; no changes were applied.")
    found = has_closed_complete_html_block(answer_text)
    if found and found[1] != current_body:
        add, rem = _diff_counts(current_body, found[1])
        return EditOutcome(kind="replace", new_body=found[1], blocks_applied=1, lines_added=add, lines_removed=rem, diff=_bounded_diff(current_body, found[1]))
    return EditOutcome(kind="none")
