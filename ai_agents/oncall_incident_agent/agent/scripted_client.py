"""Scripted chat client: deterministic tests and `cli.py run --dry-tools` (no LLM needed).

Each entry in `script` is either a list of (tool_name, args) calls, or a str
(final text). Every outgoing request is recorded in `self.requests` so tests can
assert what the model would have seen.
"""

from __future__ import annotations

import itertools
from typing import Any

from agent_framework import (
    BaseChatClient,
    ChatMiddlewareLayer,
    ChatResponse,
    Content,
    FunctionInvocationLayer,
    Message,
)
from agent_framework.observability import ChatTelemetryLayer

_ids = itertools.count(1)


class ScriptedClient(
    FunctionInvocationLayer,
    ChatMiddlewareLayer,
    ChatTelemetryLayer,
    BaseChatClient,
):
    OTEL_PROVIDER_NAME = "scripted"

    def __init__(self, script: list[Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.script = list(script)
        self.requests: list[list[Message]] = []
        self.request_options: list[dict] = []

    def _inner_get_response(self, *, messages, stream, options, **kwargs):  # type: ignore[override]
        if stream:
            raise NotImplementedError("spike uses non-streaming runs")

        async def _go() -> ChatResponse:
            self.requests.append(list(messages))
            self.request_options.append(dict(options))
            step = self.script.pop(0) if self.script else "DONE (script exhausted)"
            if isinstance(step, str):
                return ChatResponse(messages=[Message(role="assistant", contents=[step])])
            contents = [
                Content.from_function_call(call_id=f"call_{next(_ids)}", name=name, arguments=args)
                for name, args in step
            ]
            return ChatResponse(messages=[Message(role="assistant", contents=contents)])

        return _go()


def dump_request(msgs: list[Message]) -> str:
    out = []
    for m in msgs:
        for c in m.contents:
            if c.type == "text":
                out.append(f"[{m.role}] {c.text[:200]!r}")
            elif c.type == "function_call":
                out.append(f"[{m.role}] CALL {c.name}({c.arguments})")
            elif c.type == "function_result":
                out.append(f"[{m.role}] RESULT {str(c.result)[:160]!r}")
            else:
                out.append(f"[{m.role}] {c.type}")
    return "\n".join(out)
