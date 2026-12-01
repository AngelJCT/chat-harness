"""Explicit load-time controls; an absent choice preserves runtime configuration."""

from __future__ import annotations

import functools
import re
import subprocess
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from chat_harness.gguf_compatibility import _command, signature

Mode = Literal["default", "off", "on", "budget", "minimal", "low", "medium", "high", "xhigh", "max"]
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")


class ThinkingChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    mode: Mode = "default"
    tokens: int | None = Field(default=None, gt=0, le=2**31 - 1, strict=True)

    @model_validator(mode="after")
    def _budget(self):
        if (self.mode == "budget") != (self.tokens is not None):
            raise ValueError("Only Custom budget requires a positive thinking token limit.")
        return self


def modes(runtime: str, executable: str) -> tuple[str, ...]:
    if runtime == "mlx":
        return ("default", "off", "on")  # existing template-argument path, shared by count and generation
    try:
        return _modes(runtime, signature(executable))
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return ("default",)


@functools.lru_cache(maxsize=64)
def _modes(runtime: str, identity: tuple) -> tuple[str, ...]:
    try:
        help_text = _command([identity[0], "--help"] if runtime == "llama-server" else [identity[0], "serve", "--help"])
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return ("default",)
    if runtime == "lamq":
        match = re.search(r"--reasoning-effort\s+\{([^}]+)\}", help_text)
        choices = set(match[1].split(",")) if match else set()
        return ("default", *(("off",) if "none" in choices else ()), *(m for m in EFFORTS if m in choices))
    if "--reasoning [on|off|auto]" not in help_text or "--reasoning-budget N" not in help_text:
        return ("default",)
    effort = re.search(r"--reasoning-effort[^\n]*(?:\n[^\n]*){0,3}", help_text)
    levels = tuple(m for m in EFFORTS if effort and re.search(rf"\b{m}\b", effort[0]))
    return ("default", "off", "on", "budget", *levels)


def launch_args(runtime: str, args: list[str], choice: ThinkingChoice) -> list[str]:
    if choice.mode == "default" or runtime == "mlx":
        return args.copy()
    valued = {"--reasoning-effort"} if runtime == "lamq" else {
        "--reasoning", "-rea", "--reasoning-budget", "--reasoning-effort"}
    switches = {"--no-thinking"} if runtime == "lamq" else set()
    result, i = [], 0
    while i < len(args):
        key, equal, _ = args[i].partition("=")
        if key in valued:
            i += 1 if equal else 2
        elif key in switches:
            i += 1
        else:
            result.append(args[i])
            i += 1
    if runtime == "lamq":
        return [*result, "--reasoning-effort", "none" if choice.mode == "off" else choice.mode]
    result += ["--reasoning", "off" if choice.mode == "off" else "on",
               "--reasoning-budget", str(0 if choice.mode == "off" else choice.tokens if choice.mode == "budget" else -1)]
    # Explicit levels are native template hints, never guessed token-budget mappings.
    if choice.mode in EFFORTS:
        result += ["--reasoning-effort", choice.mode]
    return result


def template_args(args: dict, choice: ThinkingChoice) -> dict:
    return args.copy() if choice.mode == "default" else {**args, "enable_thinking": choice.mode == "on"}
