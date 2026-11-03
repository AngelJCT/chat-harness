"""E5 only: an opt-in local rendering policy, never a default provider capability.

This experiment supports the ChatML open/closed thinking prefix observed on
the local b11669 runtime. Other layouts fail the preflight rather than silently
using a guessed control. A renderer check is not model-quality qualification.
"""

from __future__ import annotations

from dataclasses import asdict
import json

from chat_harness.domain import ConfigError, Exactness, Message, Role, TokenCount
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.policy import destination_of
from chat_harness.providers.llama_server import LlamaServerAdapter, LlamaServerError


def policy() -> dict:
    # Return fresh containers so callers cannot mutate the experiment's policy.
    return {"name": "e5_no_thinking_v1", "chat_template_kwargs": {"enable_thinking": False},
            "input_counting": "estimate"}


def payload_hash(body) -> str:
    return digest(json.dumps(body, ensure_ascii=False, sort_keys=True))


class CompletionAdapter(LlamaServerAdapter):
    def __init__(self, binding, **kwargs):
        if not binding.detects or binding.llama_server is None or not destination_of(binding).local:
            raise ConfigError("E5 requires a detecting local llama-server binding")
        super().__init__(binding, **kwargs)
        self.preflight: dict | None = None
        self._validated_identity = None
        self._counted: set[str] = set()
        self.request_audits: dict[str, dict] = {}

    def _exactness(self) -> Exactness:
        return Exactness.ESTIMATE

    def resolve_counting_basis(self, *, verified_now=False):
        # Default-mode records do not qualify a different template policy.
        self._verified = False
        self.counting_basis = "E5 rendering policy is not count-qualified"

    async def verify_counting(self):
        raise ConfigError("E5 cannot write default-mode counting qualification records")

    def _template_body(self, messages):
        return {**super()._template_body(messages), "chat_template_kwargs": policy()["chat_template_kwargs"]}

    async def _native_count(self, messages):
        count = await super()._native_count(messages)
        self._counted.add(payload_hash(self._template_body(messages)))
        return count

    async def count_input(self, messages):
        if not self._native_counting:
            return TokenCount.unavailable("E5 requires native counting with its rendering policy")
        return await super().count_input(messages)

    async def prepare(self):
        self.preflight, self._validated_identity = None, None
        self._counted.clear()
        notes = await super().prepare()
        await self._check_control()
        return notes

    async def refresh(self):
        # Recheck before/after each stage, even if the model identity is unchanged.
        self.preflight, self._validated_identity = None, None
        self._counted.clear()
        notice = await super().refresh()
        await self._check_control()
        return notice

    async def _check_control(self):
        if self.identity is None or not self._native_counting:
            raise LlamaServerError("E5 needs an identified runtime and native counting")
        probe = (Message(Role.USER, "Synthetic completion-control check."),)
        default = await self._native_json("POST", "/apply-template", super()._template_body(probe))
        controlled = await self._native_json("POST", "/apply-template", self._template_body(probe))
        before, after = default.get("prompt"), controlled.get("prompt")
        if (not isinstance(before, str) or not before.endswith("<|im_start|>assistant\n<think>\n")
                or after != before + "\n</think>\n\n"):
            raise LlamaServerError("E5 template control unsupported or ignored; no generation permitted")
        self._validated_identity = self.identity
        self.preflight = {"inference_policy": policy(), "model_identity": asdict(self.identity),
            "default_prompt_sha256": digest(before), "controlled_prompt_sha256": digest(after),
            "check": "unchanged prefix; open thinking section becomes closed", "passed": True}

    def _body(self, request):
        if (self.preflight is None or request.model_identity is None or self._validated_identity is None
                or not request.model_identity.serves(self._validated_identity)
                or self.identity is None or not self.identity.serves(self._validated_identity)):
            raise LlamaServerError("E5 requires a passing template preflight for this request's runtime")
        template_hash = payload_hash(self._template_body(request.messages))
        if template_hash not in self._counted:
            raise LlamaServerError("E5 generation prompt was not counted with this rendering policy")
        body = {**super()._body(request), "chat_template_kwargs": policy()["chat_template_kwargs"]}
        self.request_audits[request.attempt_id] = {"inference_policy": policy(),
            "counting_payload_sha256": template_hash, "generation_payload_sha256": payload_hash(body),
            "template_preflight": self.preflight}
        return body
