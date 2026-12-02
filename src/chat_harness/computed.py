"""Answers the controller computes itself (T25, plan 2026-11-08 step 7). No model call.

Three kinds, each on only when `[computed] kinds` lists it:

- **arithmetic**: a message that is nothing but an expression on its own
  numbers ("what is 15 + 27", "cuánto es 12 por 8", "15% of 240"). Computed
  with `decimal`; the answer is the expression and its result.
- **dates**: day counts and weekdays against the turn's own clock ("how many
  days until December 25", "what day of the week is 2027-01-01", "what is
  the date in 30 days", "what is today's date").
- **recall**: "what did I say about X" finds the conversation's earlier user
  messages that contain X's words and quotes them with their turn numbers.

A message is computed only when the whole of it is one of these forms. Anything
else, and anything that could be read two ways, returns None and goes to the
model as before:

- a number whose separators can mean two values is not computed ("1,500" is
  1500 in English and 1.5 in Spanish);
- a date written with slashes is not computed (3/4 is March or April);
- a bare percent sign outside "N% of M" is not computed;
- division by zero, a fractional power and a very large power are not computed.

The word lists and forms are design choices, in English and Spanish, not
measurements. The answer's language follows the form that matched.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal, DivisionByZero, Inexact, InvalidOperation, Rounded, localcontext
from typing import Callable, Sequence

from chat_harness.attempt import AttemptStream, DiagnosticsBuilder
from chat_harness.domain import ChatRequest, Completed, FinishReason, TextDelta
from chat_harness.grounding import _MONTHS as _MONTH_NAMES
from chat_harness.grounding import _value
from chat_harness.memory import content_words, plain

KINDS = ("arithmetic", "dates", "recall")


@dataclass(frozen=True)
class Computed:
    kind: str  # one of KINDS
    text: str  # the answer, as it is stored and shown


class ComputedAdapter:
    """Stands in for the model on one attempt: it delivers the computed text through the same stream an
    adapter's answer takes, so the attempt is recorded, counted against the turn's ceiling and shown like
    any other. It sends nothing anywhere."""

    def __init__(self, adapter, answer: Computed) -> None:
        self._adapter = adapter
        self.binding = adapter.binding
        self.answer = answer

    def capabilities(self):
        return self._adapter.capabilities()

    async def prepare(self) -> list[str]:
        return []

    async def count_input(self, messages):
        return await self._adapter.count_input(messages)

    def start(self, request: ChatRequest) -> AttemptStream:
        text = self.answer.text

        async def produce():
            yield TextDelta(request.attempt_id, text)
            yield Completed(request.attempt_id, FinishReason.STOP, None)

        return AttemptStream(request.attempt_id, produce(), DiagnosticsBuilder(), request.budget.attempt_deadline_s)


def answered_by(answer: Computed) -> str:
    return f"controller:{answer.kind}"


def compute(message: str, kinds: Sequence[str], *, now: dt.datetime, zone: str,
            earlier: Callable[[], Sequence[tuple[int, str]]]) -> Computed | None:
    """The controller's answer to the message, or None when the model answers it. `now` is the turn's clock
    in `zone`; `earlier()` gives the conversation's earlier user messages as (turn number, text)."""
    text = " ".join(message.split())
    if not text or len(text) > 300:
        return None
    for kind, answer in (("arithmetic", lambda: arithmetic(text)), ("dates", lambda: dates(text, now, zone)),
                         ("recall", lambda: recall(text, earlier))):
        if kind in kinds:
            found = answer()
            if found is not None:
                return Computed(kind, found)
    return None


def _fold(text: str) -> str:
    return plain(text.casefold()).replace("’", "'")


# --- arithmetic ---------------------------------------------------------------------------------

_LEAD = re.compile(r"^[¿¡\s]*(?:what(?:'s| is)?|whats|how much is|calculate|compute|cuanto (?:es|son|da)|cuanto|calcula)?\s*")
_TAIL = re.compile(r"\s*(?:=|\?|equals|igual a|igual)*\s*$")
_TOKEN = re.compile(
    r"\s*(?:(?P<number>\d+(?:[.,]\d+)*)"
    r"|(?P<pct_of>(?:%|percent|por ?ciento)\s+(?:of|de(?:l)?)(?:\s+(?:the|el|la))?(?!\w))"
    r"|(?P<pow>\^|\*\*|to the power of(?!\w)|elevado a(?: la)?(?!\w))"
    r"|(?P<div>/|÷|divided by(?!\w)|dividido (?:entre|por)(?!\w)|entre(?!\w))"
    r"|(?P<mul>\*|×|x(?!\w)|times(?!\w)|multiplied by(?!\w)|multiplicado por(?!\w)|por(?!\w))"
    r"|(?P<add>\+|plus(?!\w)|mas(?!\w))"
    r"|(?P<sub>-|−|minus(?!\w)|menos(?!\w))"
    r"|(?P<open>\()|(?P<close>\)))"
)
_MAX_POWER = 64
_MAX_DIGITS = 60


class _Refuse(Exception):
    pass


def _number(token: str) -> Decimal:
    if re.match(r"0\d", token):
        raise _Refuse  # "01": part of a date or a code, not a number to compute with
    readings = {v for v in (_value(token, ",", "."), _value(token, ".", ",")) if v is not None}
    if len(readings) != 1:
        raise _Refuse  # no reading, or two ("1,500")
    return next(iter(readings))


def _show(value: Decimal) -> str:
    if value == 0:
        value = Decimal(0)
    if value == value.to_integral_value():
        return format(value.quantize(Decimal(1)), "f")
    return format(value.normalize(), "f")


def _result(value: Decimal) -> str:
    """The result, exact when it has at most 12 decimal places, else rounded to 10 and marked."""
    if not value.is_finite() or len(value.as_tuple().digits) + abs(value.adjusted()) > _MAX_DIGITS * 2:
        raise _Refuse
    exponent = value.normalize().as_tuple().exponent
    if isinstance(exponent, int) and exponent < -12:
        return "≈ " + _show(value.quantize(Decimal(1).scaleb(-10)))
    return "= " + _show(value)


def arithmetic(text: str) -> str | None:
    """"15 + 27 = 42" for a message that is only an expression on its own numbers, else None."""
    body = _TAIL.sub("", _LEAD.sub("", _fold(text)))
    tokens: list[tuple[str, str]] = []
    at = 0
    while at < len(body):
        match = _TOKEN.match(body, at)
        if match is None or match.end() == at:
            return None  # a word that is not part of an expression
        tokens.append((match.lastgroup, match.group(match.lastgroup)))
        at = match.end()
    if sum(1 for kind, _ in tokens if kind == "number") < 2 or all(kind in ("number",) for kind, _ in tokens):
        return None
    position = 0

    def peek() -> str | None:
        return tokens[position][0] if position < len(tokens) else None

    def take() -> tuple[str, str]:
        nonlocal position
        position += 1
        return tokens[position - 1]

    had_inexact = False
    calc_context = None

    def check_exact(allow_inexact: bool = False) -> None:
        nonlocal had_inexact
        assert calc_context is not None
        if calc_context.flags[Inexact] or calc_context.flags[Rounded]:
            if not allow_inexact:
                raise _Refuse
            had_inexact = True
            calc_context.flags[Inexact] = False
            calc_context.flags[Rounded] = False

    def expression() -> tuple[Decimal, str]:
        value, shown = term()
        while peek() in ("add", "sub"):
            kind, _ = take()
            right, right_shown = term()
            value = value + right if kind == "add" else value - right
            check_exact()
            shown = f"{shown} {'+' if kind == 'add' else '-'} {right_shown}"
        return value, shown

    def term() -> tuple[Decimal, str]:
        value, shown = power()
        steps = 0
        while peek() in ("mul", "div", "pct_of"):
            kind, _ = take()
            # "200 / 50% of 10" reads two ways, and so does "50% of 10 * 2": a percentage stands alone in its
            # term or the message goes to the model (D32).
            if kind == "pct_of" and (steps or position + 1 < len(tokens) and tokens[position + 1][0] in ("mul", "div", "pct_of", "pow")):
                raise _Refuse
            steps += 1
            right, right_shown = power()
            if kind == "pct_of" and peek() in ("mul", "div", "pct_of", "pow"):
                raise _Refuse
            if kind == "pct_of":
                value, shown = value / 100 * right, f"{shown}% of {right_shown}"
                check_exact()
            elif kind == "mul":
                value, shown = value * right, f"{shown} × {right_shown}"
                check_exact()
            else:
                value, shown = value / right, f"{shown} ÷ {right_shown}"
                check_exact(allow_inexact=True)
        return value, shown

    def power() -> tuple[Decimal, str]:
        negated = peek() == "sub"
        value, shown = unary()
        if peek() == "pow":
            if negated:  # "-3^2" is 9 to some readers and -9 to others; with brackets it is neither's guess
                raise _Refuse
            take()
            right, right_shown = unary()
            if right != right.to_integral_value() or abs(right) > _MAX_POWER or abs(value) > 10 ** 6:
                raise _Refuse
            value, shown = value ** int(right), f"{shown}^{right_shown}"
            check_exact()
        return value, shown

    def unary() -> tuple[Decimal, str]:
        if peek() == "sub":
            take()
            value, shown = unary()
            return -value, f"-{shown}"
        if peek() == "open":
            take()
            value, shown = expression()
            if peek() != "close":
                raise _Refuse
            take()
            return value, f"({shown})"
        if peek() != "number":
            raise _Refuse
        value = _number(take()[1])
        return value, _show(value)

    try:
        with localcontext() as context:
            context.prec = 50
            context.flags[Inexact] = False
            context.flags[Rounded] = False
            calc_context = context
            value, shown = expression()
            if position != len(tokens):
                return None
            rendered = _result(value)
            if had_inexact and rendered.startswith("= "):
                return None
            return f"{shown} {rendered}"
    except (_Refuse, DivisionByZero, InvalidOperation, ZeroDivisionError, OverflowError):
        return None


# --- dates --------------------------------------------------------------------------------------

_MONTHS = {name: number for number, names in _MONTH_NAMES.items() for name in names}
_WEEKDAYS = {"en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
             "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")}
_MONTH = "|".join(_MONTHS)
_ORDINAL = r"(?:st|nd|rd|th)?"
_DATE = (
    rf"(?:(?P<iso>\d{{4}}-\d{{1,2}}-\d{{1,2}})"
    rf"|(?P<m1>{_MONTH}) (?P<d1>\d{{1,2}}){_ORDINAL}(?:,? (?P<y1>\d{{4}}))?"
    rf"|(?:the )?(?P<d2>\d{{1,2}}){_ORDINAL} (?:of |de )?(?P<m2>{_MONTH})(?:,? (?:of |del? )?(?P<y2>\d{{4}}))?"
    rf"|(?P<christmas>christmas(?: day)?|navidad)"
    rf"|(?P<newyear>new year(?:'s)?(?: day)?|ano nuevo)"
    rf"|(?P<today>today|hoy)|(?P<tomorrow>tomorrow|manana)|(?P<yesterday>yesterday|ayer))"
)
_UNTIL = (
    (re.compile(rf"^how many days (?:are |is )?(?:there |left )*(?:until|till|to|before) {_DATE}\??$"), "en"),
    (re.compile(rf"^¿?cuantos dias (?:faltan|quedan|hay) (?:para|hasta) (?:el |la )?{_DATE}\??$"), "es"),
)
_SINCE = (
    (re.compile(rf"^how many days (?:have passed |has it been |ago was )?since {_DATE}\??$"), "en"),
    (re.compile(rf"^¿?cuantos dias (?:han pasado |pasaron )?desde (?:el |la )?{_DATE}\??$"), "es"),
)
_WEEKDAY = (
    (re.compile(rf"^(?:what|which) day of the week (?:(?P<future>will be|will)|(?P<past>was)|is|does) {_DATE}(?: be| fall on)?\??$"), "en"),
    (re.compile(rf"^¿?que dia de la semana (?:(?P<past>fue|cayo)|(?P<future>sera)|es|cae) (?:el |la )?{_DATE}\??$"), "es"),
)
_OFFSET = (
    (re.compile(r"^(?:what|which) (?:is the |(?P<will>will be the |will the )|(?P<was>was the ))?date "
                r"(?:(?P<will_it>will it be )|be |is it |(?P<was_it>was it ))?(?P<ahead>in |after )?"
                r"(?P<n>\d{1,5}) (?P<unit>days?|weeks?)(?P<ago> ago| from now| from today)?\??$"), "en"),
    (re.compile(r"^¿?que fecha (?P<tense>sera|es|fue) (?P<ago>hace )?(?P<ahead>en |dentro de )?(?P<n>\d{1,5}) "
                r"(?P<unit>dias?|semanas?)\??$"), "es"),
)
_TODAY = (
    (re.compile(r"^(?:what(?:'s| is)? (?:today's date|the date(?: today)?|the day today)|what day is (?:it|today)"
                r"(?: today)?|what is today)\??$"), "en"),
    (re.compile(r"^¿?(?:que (?:fecha|dia) es hoy|a que (?:fecha|dia) estamos(?: hoy)?|cual es la fecha(?: de hoy)?)\??$"),
     "es"),
)


def _named(day: dt.date, language: str) -> str:
    return f"{_WEEKDAYS[language][day.weekday()]} {day.isoformat()}"


def _date(match: re.Match[str], today: dt.date, *, direction: int) -> dt.date | None:
    """The date a form names. Without a year: the next occurrence (direction 1), the last (-1), or this
    year's (0)."""
    found = match.groupdict()
    try:
        if found.get("iso"):
            return dt.date.fromisoformat("-".join(part.zfill(2) for part in found["iso"].split("-")))
        if found.get("today"):
            return today
        if found.get("tomorrow"):
            return today + dt.timedelta(days=1)
        if found.get("yesterday"):
            return today - dt.timedelta(days=1)
        if found.get("christmas"):
            month, day, year = 12, 25, None
        elif found.get("newyear"):
            month, day, year = 1, 1, None
        elif found.get("m1"):
            month, day, year = _MONTHS[found["m1"]], int(found["d1"]), found.get("y1")
        else:
            month, day, year = _MONTHS[found["m2"]], int(found["d2"]), found.get("y2")
        if year is not None:
            return dt.date(int(year), month, day)
        this_year = dt.date(today.year, month, day)
        if direction > 0 and this_year < today:
            return dt.date(today.year + 1, month, day)
        if direction < 0 and this_year > today:
            return dt.date(today.year - 1, month, day)
        return this_year
    except ValueError:  # 30 February; 29 February of a year without one
        return None


def dates(text: str, now: dt.datetime, zone: str) -> str | None:
    folded = _fold(text)
    today = now.date()
    for pattern, language in _TODAY:
        if pattern.match(folded):
            return (f"Today is {_named(today, 'en')} ({zone})." if language == "en"
                    else f"Hoy es {_named(today, 'es')} ({zone}).")
    for pattern, language in _UNTIL:
        match = pattern.match(folded)
        target = match and _date(match, today, direction=1)
        if target:
            days = (target - today).days
            if days < 0:
                return (f"{_named(target, 'en')} is in the past: it was {-days} day{'s' if days != -1 else ''} ago "
                        f"(today is {_named(today, 'en')})." if language == "en" else
                        f"El {_named(target, 'es')} ya pasó: fue hace {-days} día{'s' if days != -1 else ''} "
                        f"(hoy es {_named(today, 'es')}).")
            return (f"{days} day{'s' if days != 1 else ''}, from {_named(today, 'en')} to {_named(target, 'en')}."
                    if language == "en" else
                    f"{days} día{'s' if days != 1 else ''}, del {_named(today, 'es')} al {_named(target, 'es')}.")
    for pattern, language in _SINCE:
        match = pattern.match(folded)
        target = match and _date(match, today, direction=-1)
        if target:
            days = (today - target).days
            if days < 0:
                return None  # "since" a date still to come
            return (f"{days} day{'s' if days != 1 else ''}, from {_named(target, 'en')} to {_named(today, 'en')}."
                    if language == "en" else
                    f"{days} día{'s' if days != 1 else ''}, del {_named(target, 'es')} al {_named(today, 'es')}.")
    for pattern, language in _WEEKDAY:
        match = pattern.match(folded)
        target = match and _date(match, today, direction=0)
        if target:
            groups = match.groupdict()
            if (groups.get("past") and target > today) or (groups.get("future") and target < today):
                return None
            past = target < today
            return (f"{target.isoformat()} {'was' if past else 'is'} a {_WEEKDAYS['en'][target.weekday()]}."
                    if language == "en" else
                    f"El {target.isoformat()} {'fue' if past else 'es'} {_WEEKDAYS['es'][target.weekday()]}.")
    for pattern, language in _OFFSET:
        match = pattern.match(folded)
        if match:
            days = int(match["n"]) * (7 if match["unit"].startswith(("week", "semana")) else 1)
            back = (match["ago"] or "").strip() in ("ago", "hace")
            groups = match.groupdict()
            forward = bool(groups.get("ahead")) or (match["ago"] or "").strip() in ("from now", "from today")
            past = bool(groups.get("was") or groups.get("was_it")) or groups.get("tense") == "fue"
            future = bool(groups.get("will") or groups.get("will_it")) or groups.get("tense") == "sera"
            # "what date is 5 days?" has no direction, "in 5 days ago" says both directions, "what was the date in 5 days"
            # a past that lies ahead, and "what date will it be 5 days ago" a future that lies back (T46, T62): model answers.
            if not (back or forward) or (back and forward) or (past and not back) or (future and back):
                return None
            try:
                target = today + dt.timedelta(days=-days if back else days)
            except OverflowError:
                return None
            return (f"{_named(target, 'en')} ({days} day{'s' if days != 1 else ''} "
                    f"{'before' if back else 'after'} {_named(today, 'en')})." if language == "en" else
                    f"El {_named(target, 'es')} ({days} día{'s' if days != 1 else ''} "
                    f"{'antes' if back else 'después'} del {_named(today, 'es')}).")
    return None


# --- recall -------------------------------------------------------------------------------------

_RECALL = (
    (re.compile(r"^what (?:did|have) i (?:say|said|write|written|ask|asked|tell you|told you|mention|mentioned) "
                r"(?:earlier |before )?about (?P<topic>.+?)\??$"), "en"),
    (re.compile(r"^¿?que (?:dije|escribi|pregunte|mencione|te dije|te pregunte) (?:antes )?"
                r"(?:sobre|acerca de|de) (?P<topic>.+?)\??$"), "es"),
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_QUOTE_CHARS = 300
_QUOTES = 3


def _quote(message: str, words: frozenset[str]) -> str:
    """The message, or when it is long, its sentences that hold a searched word, verbatim."""
    whole = " ".join(message.split())
    if len(whole) <= _QUOTE_CHARS:
        return whole
    kept = [s.strip() for s in _SENTENCE.split(message)
            if words & {plain(w) for w in content_words(s)}]
    text = " […] ".join(" ".join(s.split()) for s in kept)
    return text if len(text) <= _QUOTE_CHARS else text[: _QUOTE_CHARS - 1].rstrip() + "…"


def _as_written(text: str, folded: str, start: int, end: int) -> str:
    """The stretch of `text` that `folded[start:end]` was folded from (T46). Folding can change length: a
    combining accent folds to nothing and "ß" to "ss", so positions in the folded text are mapped back."""
    pieces = [_fold(c) for c in text]
    # UNVERIFIED: that folding character by character always gives the whole text's folding. Seen equal for
    # Greek capitals with a final sigma, "ﬁ", "½", "ß", "İ" and stacked combining marks; not proven in general.
    if "".join(pieces) != folded:
        return " ".join(folded[start:end].split())
    origin = [i for i, piece in enumerate(pieces) for _ in piece]
    first, last = origin[start], origin[end - 1] + 1
    while last < len(text) and not pieces[last]:  # a mark that folds away belongs to the letter before it
        last += 1
    return " ".join(text[first:last].split())


def recall(text: str, earlier: Callable[[], Sequence[tuple[int, str]]]) -> str | None:
    folded = _fold(text)
    for pattern, language in _RECALL:
        match = pattern.match(folded)
        if match is None:
            continue
        words = frozenset(plain(w) for w in content_words(match["topic"]))
        if not words:
            return None
        topic = _as_written(text, folded, match.start("topic"), match.end("topic"))
        scored = []
        for turn, message in earlier():
            held = words & {plain(w) for w in content_words(message)}
            if held:
                scored.append((len(held), turn, message))
        if not scored:
            return (f"No earlier message of yours in this conversation contains the words of “{topic}”. "
                    "The search is by words, not by meaning." if language == "en" else
                    f"Ningún mensaje tuyo anterior en esta conversación contiene las palabras de «{topic}». "
                    "La búsqueda es por palabras, no por significado.")
        best = sorted(scored, key=lambda s: (-s[0], -s[1]))[:_QUOTES]
        lines = []
        for _, turn, message in sorted(best, key=lambda s: s[1]):
            head = f"In turn {turn} you wrote:" if language == "en" else f"En el turno {turn} escribiste:"
            lines.append(f"{head}\n> {_quote(message, words)}")
        return "\n\n".join(lines)
    return None
