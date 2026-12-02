"""Web modes and deterministic routing (T7, DECISIONS D10).

Off searches and fetches nothing. On searches the message as written. Auto
applies these rules in order, in English and Spanish:

1. rewriting, translating, or summarizing supplied text, creative writing,
   arithmetic on supplied numbers, and questions about the conversation itself
   are not searched, unless the message explicitly asks for a search;
2. a message whose only subject is a pronoun is not searched: resolving it
   needs the planner, which is deferred. A pronoun is not "only" when an
   earlier clause of the same message names a subject with a determiner
   ("What is the current record, and who holds it?");
3. an explicit search request is searched;
4. factual cues are searched: named entities, numbers, prices, dates,
   versions, who/when/where/how-many/how-much questions, and recency words;
5. anything else is not searched.

URLs in the message are fetched in Auto and On whatever the rules decide. The
query is the current message without its URLs: memory and history never
enter it. The word lists are design choices, not measurements; routing misses
are measured on the D12 set.

T23 (plan 2026-11-08 step 3.1), under `[web] query_form = "stripped"`: the
query leaves out what opens a message without naming anything. In order,
repeated until nothing more applies:
- a leading clause made only of greeting and aside words ("now a different
  question,", "ok, thanks!");
- a leading first-person statement with no anchor (`coverage.key_terms`:
  no name, number or quoted phrase), when what follows has one;
- a leading request phrase ("can you tell me", "dime").
What is left always keeps a content word, or nothing is removed. The message
the model is sent is unchanged; only the query is.

T30 (the plan's other 3.1 item), under `[web] pronoun_subject`: rule 2's
message is searched when the caller passes a `subject` — the controller's:
the longest name in the previous turn's recorded key terms, when that turn
was searched. The query is the message with its first pronoun replaced by
that name ("When was it released?" → "When was Zelda Echoes released?"), and
the reason says so. The name was already in a query to the same provider, so
nothing it had not been sent goes out. The message the model is sent is
unchanged. Without a subject, rule 2 stands.

T33 (DECISIONS D35), under `[web] library_cue = "procedural"`: `how_to` names the how-to cue of a message
("how do I", "fix", "cómo puedo") that rules 1 and 2 do not exclude. The controller reads the local library
for it. `route` does not use it: no query and no fetch is made for a how-to request.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from chat_harness.domain import HarnessError
from chat_harness.memory import content_words, plain


class WebMode(StrEnum):
    OFF = "off"
    AUTO = "auto"
    ON = "on"


DEFAULT_MODE = WebMode.AUTO  # new conversations (Angel, T7); conversations stored before v6 are off


class InvalidWebMode(HarnessError):
    pass


def web_mode(value: str) -> WebMode:
    try:
        return WebMode(value)
    except ValueError:
        raise InvalidWebMode(f"web mode {value!r} is not one of: off, auto, on") from None


@dataclass(frozen=True)
class Route:
    mode: WebMode
    search: bool  # whether a query goes to the search provider
    reason: str
    query: str | None = None
    urls: tuple[str, ...] = ()  # supplied URLs to fetch
    fresh: bool = False  # a recency word: search results are not reused from the cache
    subject: str | None = None  # T30: the name the query carries in a pronoun's place; None: none was put in

    @property
    def runs(self) -> bool:
        """Whether this turn does any web work (a search or a fetch)."""
        return self.search or bool(self.urls)


def skipped(mode: WebMode, reason: str) -> Route:
    return Route(mode, False, reason)


_URL = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
_URL_TRAILING = ".,;:!?)]}"
_BRACKETS = {")": "(", "]": "["}  # stripped only while unbalanced: wiki/Python_(programming_language) keeps its ")"


def _words(*phrases: str) -> re.Pattern[str]:
    """Whole words or phrases, matched on accent-free casefolded text."""
    return re.compile(r"(?<!\w)(?:" + "|".join(phrases) + r")(?!\w)")


_EXPLICIT = _words(
    r"search(?: for| the web| online)?", r"look (?:it |this |that )?up", r"google", r"find (?:it |this )?online",
    r"check online", r"on the (?:web|internet)", r"web search",
    r"busca(?:r|me|lo|la)?", r"busque", r"investiga(?:r)?", r"en internet", r"en la web", r"en linea",
)
_REWRITE = _words(
    r"rewrite", r"rephrase", r"reword", r"paraphrase", r"proofread", r"translate", r"summari[sz]e", r"shorten",
    r"fix (?:the |my |this )?(?:grammar|spelling|typos)", r"correct (?:the |my |this )?(?:grammar|spelling)",
    r"make (?:this|it) (?:shorter|longer|more formal|more casual|clearer)",
    r"reescribe", r"reescribir", r"reformula", r"parafrasea", r"traduce", r"traducir", r"resume", r"resumir",
    r"corrige", r"corregir", r"acorta",
)
_SUPPLIED = _words(
    r"this", r"the following", r"below", r"above", r"esto", r"este texto", r"lo siguiente", r"abajo", r"arriba",
)
_CREATIVE = _words(
    r"(?:write|compose|make up) (?:me )?(?:a |an |some )?(?:short |funny |sad )?"
    r"(?:poem|story|song|haiku|limerick|joke|sonnet|rap|toast|speech|script|lyrics)s?",
    r"tell me a (?:joke|story)",
    r"(?:escribe|escribeme|compon|inventa)(?:me)? (?:un |una )?(?:poema|cuento|historia|cancion|chiste|soneto)s?",
    r"cuentame un (?:chiste|cuento)",
)
_CONVERSATION = _words(
    r"what did (?:i|you) (?:say|write|mean|ask)", r"you (?:said|wrote|mentioned|suggested)",
    r"your (?:last|previous|earlier) (?:answer|reply|message|response)", r"(?:this|our) (?:chat|conversation)",
    r"i (?:said|asked|told you|mentioned) (?:earlier|before)",
    r"que (?:dije|dijiste|escribi|escribiste)", r"dijiste", r"mencionaste", r"tu (?:ultima|anterior) respuesta",
    r"(?:esta|nuestra) conversacion",
)
_ARITHMETIC_WORDS = frozenset(
    "what whats is are calculate compute plus minus times divided by of percent equals "
    "cuanto es son calcula mas menos por entre de porciento igual".split()
)
_OPERATOR = re.compile(r"[+\-*/×÷^%=x]")
_PRONOUN = _words(
    r"it", r"its", r"that", r"this", r"they", r"them", r"their", r"he", r"him", r"his", r"she", r"her", r"those",
    r"these", r"ella", r"ellos", r"ellas", r"eso", r"esto", r"aquello",  # not "él": without accents it is "el"
)
# T33 (D35): what makes a message a how-to request, for the library only. Design choices, like the lists
# above; whole words, so "fixing" and "my tap is leaking" are not cues.
_HOW_TO = _words(
    r"how do (?:i|you)", r"how can i", r"how should i", r"how to", r"steps to",
    r"fix", r"repair", r"troubleshoot", r"diagnose", r"install", r"replace", r"set up", r"configure",
    r"assemble", r"calibrate", r"maintain",
    r"como (?:hago|puedo|se|debo|arreglo|reparo|soluciono|diagnostico|instalo|reemplazo|configuro|monto|"
    r"calibro|mantengo)",
    r"pasos para", r"arreglar", r"reparar", r"solucionar", r"diagnosticar", r"instalar", r"reemplazar",
    r"configurar", r"montar", r"calibrar", r"mantener",
)
_QUESTION = _words(
    r"who", r"whom", r"whose", r"when", r"where", r"how many", r"how much", r"what year", r"which year",
    r"what time", r"quien", r"quienes", r"cuando", r"donde", r"cuantos", r"cuantas", r"cuanto", r"cuanta",
    r"que ano", r"a que hora",
)
_FACT_WORD = _words(
    r"price", r"prices", r"cost", r"costs", r"version", r"versions", r"release", r"released", r"launch",
    r"launched", r"date", r"deadline", r"schedule", r"population", r"weather", r"forecast", r"score",
    r"stock", r"exchange rate", r"salary", r"ceo", r"president",
    r"precio", r"precios", r"cuesta", r"cuestan", r"version", r"lanzamiento", r"fecha", r"horario",
    r"poblacion", r"clima", r"pronostico", r"marcador", r"tasa", r"salario", r"presidente",
)
_RECENT = _words(
    r"latest", r"current", r"currently", r"today", r"tonight", r"now", r"this (?:week|month|year)", r"yesterday",
    r"tomorrow", r"recent", r"recently", r"news", r"breaking", r"upcoming", r"newest", r"still", r"anymore",
    r"as of", r"ultimo", r"ultima", r"ultimos", r"ultimas", r"actual", r"actualmente", r"hoy", r"ahora",
    r"esta semana", r"este mes", r"este ano", r"ayer", r"manana", r"reciente", r"recientemente", r"noticias",
    r"proximo", r"proxima", r"todavia", r"aun",
)
_DETERMINERS = r"the|a|an|el|la|los|las|un|una|unos|unas|del|al"
_NOUN_PHRASE = re.compile(rf"(?<!\w)(?:{_DETERMINERS})\s+(?=([^\W\d_][\w'’-]*))")
_CLAUSE_BREAK = re.compile(r"[,;:!?]|\.(?=\s)|(?<!\w)(?:and|or|but|y|o|pero)(?!\w)")
_TOKEN = re.compile(r"[^\W_][\w.'’-]*")
_SENTENCE = re.compile(r"(?<=[.!?:])\s+|\n+")
_QUOTED = re.compile(r"[\"“«]([^\"”»]{3,})[\"”»]")


# T23: words a leading clause may consist of and still say nothing to search. Design choices, not measurements.
_ASIDE_WORDS = frozenset(
    "now ok okay so well hi hello hey thanks thank you please also and but then next another different new "
    "quick one more a an the question questions topic subject by way anyway alright right good morning "
    "afternoon evening changing change switching unrelated separate i have got for me my to of here is heres "
    "ahora bueno bien hola gracias por favor tambien y pero entonces otra otro pregunta preguntas tema "
    "cambiando cierto oye mira una un la el siguiente nueva rapida mas buenos dias buenas tardes noches tengo "
    "te hago de".split()
)
_ASIDE_MAX_WORDS = 8
_ASIDE_END = re.compile(r"[,;:!]|\.(?=\s)|\s[-–—]\s")
_STATEMENT_END = re.compile(r"[.!](?=\s)")
_FIRST_PERSON = frozenset("i i'm im i've ive i'd we we're my yo estoy llevo mi".split())
_REQUEST = re.compile(
    r"[¿¡]?\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:tell|give|show|find|get)\s+me"
    r"|(?:tell|give|show)\s+me|i\s+(?:want|need|would\s+like|'d\s+like)\s+to\s+know|do\s+you\s+know"
    r"|i\s+was\s+wondering"
    r"|(?:por\s+favor\s+)?(?:(?:me\s+)?(?:puedes|podr[ií]as)\s+(?:decirme|darme|buscarme|mostrarme|decir)"
    r"|dime|quiero\s+saber|sabes))(?!\w)[\s,:]*",
    re.IGNORECASE,
)


def _has_anchor(text: str) -> bool:
    from chat_harness.search.coverage import key_terms  # coverage imports this module

    return any(kind != "word" for _, kind in key_terms(text))


def strip_opening(query: str) -> str:
    """The query without an opening that names nothing (T23, plan step 3.1). See the module's text."""
    rest = query
    while True:
        shorter = None
        aside = _ASIDE_END.search(rest)
        if aside:
            lead = rest[: aside.start()]
            words = re.findall(r"[^\W\d_]+", _fold(lead))
            if (words and len(words) <= _ASIDE_MAX_WORDS and all(w in _ASIDE_WORDS for w in words)
                    and not re.search(r"\d", lead) and not _has_anchor(lead)):
                shorter = rest[aside.end():]
        if shorter is None:
            statement = _STATEMENT_END.search(rest)
            first = rest.split(None, 1)[0].casefold().replace("’", "'") if rest.split() else ""
            if statement and first in _FIRST_PERSON and not _has_anchor(rest[: statement.end()]) \
                    and _has_anchor(rest[statement.end():]):
                shorter = rest[statement.end():]
        if shorter is None:
            request = _REQUEST.match(rest)
            if request:
                shorter = rest[request.end():]
        shorter = None if shorter is None else shorter.strip()
        if not shorter or not content_words(shorter):
            return rest
        rest = shorter


def _fold(text: str) -> str:
    return plain(text.casefold())


def supplied_urls(text: str) -> tuple[str, ...]:
    urls: dict[str, None] = {}
    for match in _URL.finditer(text):
        urls[_trim_url(match.group(0))] = None
    return tuple(urls)


def _trim_url(url: str) -> str:
    """Drop punctuation that followed the URL in prose; a closing bracket is kept while it has its opener (T14)."""
    while url and url[-1] in _URL_TRAILING:
        last = url[-1]
        if last in _BRACKETS and url.count(last) <= url.count(_BRACKETS[last]):
            break
        url = url[:-1]
    return url


def query_of(text: str, limit: int, *, strip: bool = False) -> str:
    """The message without its URLs, whitespace collapsed, cut at a word boundary within `limit` characters.
    With `strip` (T23), also without an opening that names nothing."""
    query = " ".join(_URL.sub(" ", text).split())
    if strip:
        query = strip_opening(query)
    if len(query) <= limit:
        return query
    cut = query[: limit + 1].rsplit(" ", 1)[0]
    return cut if cut else query[:limit]


_POSSESSIVE_PRONOUNS = frozenset({"its", "their", "his"})
_QUERY_WORD = re.compile(r"[^\W\d_]+")


def with_subject(query: str, subject: str) -> str | None:
    """The query with its first pronoun replaced by `subject` (T30); None when it has no pronoun."""
    for match in _QUERY_WORD.finditer(query):
        word = _fold(match.group(0))
        if _PRONOUN.fullmatch(word):
            name = f"{subject}'s" if word in _POSSESSIVE_PRONOUNS else subject
            return query[: match.start()] + name + query[match.end():]
    return None


def asks_for_search(text: str) -> bool:
    """Whether the message explicitly asks for a web search (rule 3's cue)."""
    return bool(_EXPLICIT.search(_fold(_URL.sub(" ", text))))


def _entity(text: str) -> str | None:
    """A word that looks like a name: capitalized after a sentence's first word, an acronym, or mixed case."""
    for sentence in _SENTENCE.split(text):
        for i, match in enumerate(_TOKEN.finditer(sentence)):
            word = match.group(0).rstrip(".'’-")
            mixed = any(c.isupper() for c in word[1:]) and any(c.islower() for c in word)
            acronym = len(word) > 1 and word.isupper() and word.isalpha()
            if word and (mixed or acronym or (i > 0 and word[0].isupper() and word != "I")):
                return word
    return None


def _subject_before(folded: str, pronoun: re.Match[str]) -> bool:
    """Whether a clause before the first pronoun's clause names a subject it can refer to: a noun phrase
    with a determiner. "What is the price of it?" names none: its noun phrase shares the pronoun's clause."""
    before = folded[: pronoun.start()]
    breaks = [m.start() for m in _CLAUSE_BREAK.finditer(before)]
    if not breaks:
        return False
    determiner = re.compile(rf"(?:{_DETERMINERS})")
    return any(not _PRONOUN.fullmatch(m.group(1)) and not determiner.fullmatch(m.group(1))
               for m in _NOUN_PHRASE.finditer(before[: breaks[-1]]))


def _arithmetic(folded: str) -> bool:
    numbers = re.findall(r"\d+(?:[.,]\d+)?", folded)
    words = re.findall(r"[^\W\d_]+", folded)
    has_mul_x = bool(re.search(r"\d\s*x\s*\d", folded))
    return len(numbers) >= 2 and (
        has_mul_x
        or bool(_OPERATOR.search(re.sub(r"[a-z]+", " ", folded)))
        or bool(set(words) & {
            "plus", "minus", "times", "divided", "percent", "mas", "menos", "por", "entre", "porciento",
        })
    ) and all(w in _ARITHMETIC_WORDS or w == "x" for w in words)


def _supplies_text(text: str, folded: str, urls: tuple[str, ...]) -> bool:
    if urls or "\n" in text.strip() or _QUOTED.search(text) or _SUPPLIED.search(folded):
        return True
    _, colon, after = text.partition(":")
    return bool(colon) and len(after.split()) >= 5


def _not_looked_up(text: str, folded: str, urls: tuple[str, ...]) -> str | None:
    """Rule 1: why a message without an explicit search request is about its own text, or None."""
    if _REWRITE.search(folded) and _supplies_text(text, folded, urls):
        return "rewriting, translating, or summarizing supplied text is not searched"
    if _CREATIVE.search(folded):
        return "creative writing is not searched"
    if _arithmetic(folded):
        return "arithmetic on supplied numbers is not searched"
    if _CONVERSATION.search(folded):
        return "a question about this conversation is not searched"
    return None


def _lone_pronoun(text: str, folded: str) -> re.Match[str] | None:
    """Rule 2: the pronoun that is the message's only subject, or None."""
    anchored = _entity(_URL.sub(" ", text)) or re.search(r"\d", folded) or _QUOTED.search(text)
    pronoun = _PRONOUN.search(folded)
    return pronoun if pronoun and not anchored and not _subject_before(folded, pronoun) else None


def how_to(text: str) -> str | None:
    """T33 (D35): the how-to cue of a message, as written, or None. For the library only: no query is made
    from it. Rules 1 and 2 are applied first, as `route` applies them: a message about its own text, or one
    whose only subject is a pronoun, is not a how-to request."""
    folded = _fold(_URL.sub(" ", text))
    if not _EXPLICIT.search(folded) and _not_looked_up(text, folded, supplied_urls(text)):
        return None
    if _lone_pronoun(text, folded):
        return None
    cue = _HOW_TO.search(folded)
    return cue.group(0) if cue else None


_DIM_TOKEN = re.compile(r"\b[234]d\b")


def _number_cue(folded: str) -> str | None:
    m = re.search(r"\d+", _DIM_TOKEN.sub(" ", folded))
    return m.group(0) if m else None


def route(text: str, mode: WebMode, *, max_query_chars: int, query_form: str = "message",
          subject: str | None = None) -> Route:
    """`subject` (T30): a name from the previous searched turn, for a message whose only subject is a pronoun."""
    urls = supplied_urls(text)
    if mode is WebMode.OFF:
        return skipped(mode, "off for this conversation")
    query = query_of(text, max_query_chars, strip=query_form == "stripped")
    stripped = query != query_of(text, max_query_chars)
    folded = _fold(_URL.sub(" ", text))
    fresh = bool(_RECENT.search(folded))
    fetch_note = "; the supplied URL is fetched" if len(urls) == 1 else "; the supplied URLs are fetched" if urls else ""

    def no_search(reason: str) -> Route:
        return Route(mode, False, reason + fetch_note, None, urls, fresh)

    def search(reason: str) -> Route:
        if not query.strip():
            return no_search("the message has no words to search besides its URLs")
        note = "; the query leaves out the message's opening words" if stripped else ""
        return Route(mode, True, reason + note, query, urls, fresh)

    if mode is WebMode.ON:
        return search("Web is On: the message is searched as written")

    explicit = _EXPLICIT.search(folded)
    if not explicit:
        about_itself = _not_looked_up(text, folded, urls)
        if about_itself:
            return no_search(about_itself)
    entity = _entity(_URL.sub(" ", text))
    pronoun = _lone_pronoun(text, folded)
    if pronoun:
        named = None if subject is None else with_subject(query, subject)
        if named is not None:
            cut = query_of(named, max_query_chars)
            if subject in cut:  # the name survived the query's length bound
                return Route(mode, True, f"its subject is a pronoun ({pronoun.group(0)!r}); the query names "
                                         f"{subject!r}, from the previous message", cut, urls, fresh, subject)
        return no_search(
            f"its subject is only a pronoun ({pronoun.group(0)!r}); Auto does not guess what it refers to "
            "(no planner yet). Name the subject, or set Web to On to search the message as written"
        )
    if explicit:
        return search(f"an explicit search request ({explicit.group(0)!r})")
    for cue, found in (
        ("a named entity", entity),
        ("a number", _number_cue(folded)),
        ("a question word", (m := _QUESTION.search(folded)) and m.group(0)),
        ("a price, date, or version word", (m := _FACT_WORD.search(folded)) and m.group(0)),
        ("a recency word", (m := _RECENT.search(folded)) and m.group(0)),
    ):
        if found:
            return search(f"factual cue: {cue} ({found!r})")
    return no_search("no factual cue (D10 rules)")
