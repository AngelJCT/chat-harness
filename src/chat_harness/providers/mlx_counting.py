"""Counting an MLX model folder's input with its own files (T47b; DECISIONS D53).

The prompt is rendered from the folder's chat template and tokenized with its `tokenizer.json`, as
`mlx_lm.server` does it. Read in the installed sources (mlx-lm 0.32.2, transformers 5.24.0, on this Mac under
~/.local/share/uv/tools/mlx-lm/lib/python3.13/site-packages/):

- mlx_lm/server.py, `_tokenize` (about lines 630-680): for a chat request on a tokenizer with a chat template,
  `chat_template_args` are the launch flag `--chat-template-args` updated with the request's
  `chat_template_kwargs`, and the prompt is `tokenizer.apply_chat_template(messages, add_generation_prompt=True,
  tools=tools, tokenize=True, **chat_template_args)`. A message's list content is joined to text first
  (`process_message_content`); the harness sends strings only.
- mlx_lm/tokenizer_utils.py, `TokenizerWrapper.apply_chat_template` (about line 391): when the arguments do not
  set `enable_thinking`, it is set to `has_thinking`, which `_infer_thinking` (about line 265) reads from the
  vocabulary: `<think>`/`</think>`, `<longcat_think>`/`</longcat_think>` or `<|think:start|>`/`<|think:end|>` as
  single tokens, `<|channel>` with `<channel|>`, or the xtml markers. A checkpoint with `chat_template_type`
  (tokenizer_config.json, or the model module's TOKENIZER_DEFAULTS, today only `muse_spark`) is rendered by
  Python code in mlx_lm.chat_templates instead of its template.
- transformers/tokenization_utils_base.py, `apply_chat_template` (about line 3040): the template sees
  `{**special_tokens_map, **kwargs}` (bos, eos, unk, sep, pad, cls and mask tokens, as strings), then
  `render_jinja_template`; tokenizing is `self(rendered, add_special_tokens=False)`.
  `sanitize_control_tokens` is False by default and mlx-lm does not set it.
- transformers/utils/chat_template_utils.py, `_cached_compile_jinja_template` (about lines 568-669) and
  `render_jinja_template` (about line 763): `ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True,
  extensions=[AssistantTracker, loopcontrols])`, a `tojson` filter that is `json.dumps` (ensure_ascii False by
  default), globals `raise_exception`, `strftime_now`, `dict` (a limited `dict` maker) and `namespace` (one that
  refuses underscore-prefixed names); rendered with `messages`, `tools`, `documents` and
  `add_generation_prompt`. `AssistantTracker` adds a `{% generation %}` block that renders its body unchanged
  unless assistant masks are asked for (they are not here); it is reproduced below as such a block.

Outside the project the same rendering matched the server's `usage.prompt_tokens` in 18 of 18 recorded
requests (T47's Step 0 record). Verify counting is what makes a count exact.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Mapping, Sequence

import jinja2
import jinja2.ext
import jinja2.nodes
import jinja2.utils
from jinja2.sandbox import ImmutableSandboxedEnvironment
from tokenizers import Tokenizer

from chat_harness.domain import Message

METHOD = "mlx_folder_tokenizer"
# transformers 5.24.0 PreTrainedTokenizerBase.SPECIAL_TOKENS_ATTRIBUTES
_SPECIAL_TOKENS = ("bos_token", "eos_token", "unk_token", "sep_token", "pad_token", "cls_token", "mask_token")
# mlx-lm 0.32.2 tokenizer_utils._infer_thinking
_THINK_PAIRS = (("<think>", "</think>"), ("<longcat_think>", "</longcat_think>"),
                ("<|think:start|>", "<|think:end|>"))
_XTML = ("<|open|>", "<|close|>", "<|sep|>", "<|end_of_msg|>")
_PYTHON_RENDERED = ("muse_spark",)  # model types whose TOKENIZER_DEFAULTS set chat_template_type (mlx-lm 0.32.2)


class CountingUnavailable(Exception):
    """The folder's own files cannot count (loading, compiling, or rendering failed)."""


class _Generation(jinja2.ext.Extension):
    """transformers' AssistantTracker, without the tracking: `{% generation %}...{% endgeneration %}` renders its
    body unchanged, as it does there when no assistant mask is asked for."""

    tags = {"generation"}

    def parse(self, parser):
        lineno = next(parser.stream).lineno
        body = parser.parse_statements(("name:endgeneration",), drop_needle=True)
        return jinja2.nodes.CallBlock(self.call_method("_body"), [], [], body).set_lineno(lineno)

    def _body(self, caller):
        return caller()


class _TemplateDict:
    def __call__(self, *args, **kwargs):
        return dict(*args, **kwargs)

    def fromkeys(self, *args, **kwargs):
        return dict.fromkeys(*args, **kwargs)


class _TemplateNamespace(jinja2.utils.Namespace):
    def __init__(*args, **kwargs):
        self, args = args[0], args[1:]
        attrs = dict(*args, **kwargs)
        for name in attrs:
            _TemplateNamespace._check_name(name)
        jinja2.utils.Namespace.__init__(self, attrs)

    def __setitem__(self, name, value):
        _TemplateNamespace._check_name(name)
        jinja2.utils.Namespace.__setitem__(self, name, value)

    @staticmethod
    def _check_name(name):
        if isinstance(name, str) and name.startswith("_"):
            raise jinja2.exceptions.SecurityError(f"a chat template cannot store {name!r} on a namespace")


def _raise_exception(message):
    raise jinja2.exceptions.TemplateError(message)


def _tojson(x, ensure_ascii=False, indent=None, separators=None, sort_keys=False):
    return json.dumps(x, ensure_ascii=ensure_ascii, indent=indent, separators=separators, sort_keys=sort_keys)


def _strftime_now(format):
    return datetime.now().strftime(format)


def _environment() -> ImmutableSandboxedEnvironment:
    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True,
                                       extensions=[_Generation, jinja2.ext.loopcontrols])
    env.filters["tojson"] = _tojson
    env.globals["raise_exception"] = _raise_exception
    env.globals["strftime_now"] = _strftime_now
    env.globals["dict"] = _TemplateDict()
    env.globals["namespace"] = _TemplateNamespace
    return env


def _read_json(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    with open(path, "rb") as f:
        parsed = json.loads(f.read().decode("utf-8"))
    return parsed if isinstance(parsed, dict) else {}


def _token_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("content"), str):
        return value["content"]
    return None


class FolderCounter:
    """The folder's tokenizer and compiled template, loaded once. Raises CountingUnavailable when either
    cannot be used."""

    def __init__(self, folder: str, template: bytes, template_args: Mapping[str, Any]) -> None:
        try:
            tokenizer_config = _read_json(os.path.join(folder, "tokenizer_config.json"))
            model_config = _read_json(os.path.join(folder, "config.json"))
        except (OSError, ValueError) as exc:
            raise CountingUnavailable(f"a configuration file cannot be read ({type(exc).__name__}: {exc})") from None
        if "chat_template_type" in tokenizer_config or model_config.get("model_type") in _PYTHON_RENDERED:
            raise CountingUnavailable("mlx_lm.server renders this checkpoint's prompt with its own Python code "
                                      "(chat_template_type), not its template")
        try:
            self._tokenizer = Tokenizer.from_file(os.path.join(folder, "tokenizer.json"))
        except Exception as exc:  # the library raises its own exception types
            raise CountingUnavailable(f"tokenizer.json cannot be loaded ({type(exc).__name__}: {exc})") from None
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()
        try:
            self._template = _environment().from_string(template.decode("utf-8"))
        except (UnicodeDecodeError, jinja2.TemplateError) as exc:
            raise CountingUnavailable(f"the chat template cannot be compiled ({type(exc).__name__}: {exc})") from None
        # UNVERIFIED: transformers also reads special tokens from special_tokens_map.json; tokenizer_config.json
        # is read first here and that file only fills what it lacks.
        try:
            special_map = _read_json(os.path.join(folder, "special_tokens_map.json"))
        except (OSError, ValueError):
            special_map = {}
        self._special = {}
        for name in _SPECIAL_TOKENS:
            text = _token_text(tokenizer_config.get(name))
            if text is None:
                text = _token_text(special_map.get(name))
            if text is not None:
                self._special[name] = text
        self._args = dict(template_args)
        if "enable_thinking" not in self._args:
            # UNVERIFIED: a custom tokenizer class whose own apply_chat_template takes `thinking` instead
            # (mlx-lm's `_infer_thinking_kwarg`) is not detected; templates read `enable_thinking`.
            self._args["enable_thinking"] = self._has_thinking()

    def _has_thinking(self) -> bool:
        vocab = self._tokenizer.get_vocab(with_added_tokens=True)
        if any(start in vocab and end in vocab for start, end in _THINK_PAIRS):
            return True
        return ("<|channel>" in vocab and "<channel|>" in vocab) or all(t in vocab for t in _XTML)

    def render(self, messages: Sequence[Message]) -> str:
        # UNVERIFIED: the server merges `--chat-template-args` from its launch under the request's arguments;
        # the harness knows only its own arguments, so a server started with that flag can count differently.
        return self._template.render(
            messages=[{"role": m.role.value, "content": m.content} for m in messages], tools=None, documents=None,
            add_generation_prompt=True, **{**self._special, **self._args})

    def count(self, messages: Sequence[Message]) -> int:
        """The number of tokens in the rendered prompt. Raises CountingUnavailable when it cannot be rendered."""
        try:
            text = self.render(messages)
        except Exception as exc:  # a template may raise anything, raise_exception included
            raise CountingUnavailable(f"the chat template failed ({type(exc).__name__}: {exc})") from None
        # transformers 5.24.0 tokenizes the rendered chat with add_special_tokens=False.
        # UNVERIFIED: that transformers' fast-tokenizer wrapper adds nothing else on these folders (the 18
        # recorded requests matched).
        try:
            return len(self._tokenizer.encode(text, add_special_tokens=False).ids)
        except Exception as exc:
            raise CountingUnavailable(f"the tokenizer failed ({type(exc).__name__}: {exc})") from None
