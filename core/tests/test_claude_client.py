"""Ticket 55: the Claude client itself. The live adapter against a stand-in network (no key, no
request leaves the process), and the strict-JSON answers later Claude features build on.
"""

import json
from typing import Any

import httpx2
import pytest

from fplbot.explain.api import ClaudeApiError, ClaudeReply, ClaudeRequest
from fplbot.explain.live import SYSTEM_PROMPT, AnthropicClaudeApi
from tests.harness import BotHarness

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "change": {"type": "number"},
                    "confidence": {"type": "string", "enum": ["low", "high"]},
                },
                "required": ["id", "change", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


def message(stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "s"},
            {"type": "text", "text": "Because."},
        ],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 400, "output_tokens": 90, "cache_read_input_tokens": 10},
    }


class Network:
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status, self.body = status, body
        self.sent: list[dict[str, Any]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.sent.append(json.loads(request.content))
        return httpx2.Response(self.status, json=self.body)


async def send(network: Network, request: ClaudeRequest) -> ClaudeReply:
    api = AnthropicClaudeApi("test-anthropic-key", httpx2.MockTransport(network))
    try:
        return await api.send(request)
    finally:
        await api.aclose()


async def test_the_live_adapter_asks_sonnet_with_one_system_prompt_and_no_tools() -> None:
    network = Network(200, message())

    reply = await send(network, ClaudeRequest("Explain this.", 4000))

    assert reply == ClaudeReply("Because.", input_tokens=410, output_tokens=90)
    assert network.sent == [
        {
            "model": "claude-sonnet-5-5",
            "max_tokens": 4000,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": "Explain this."}],
            "output_config": {"effort": "low"},
        }
    ]


async def test_the_live_adapter_asks_for_strict_json_and_marks_a_cut_off_reply() -> None:
    network = Network(200, message(stop_reason="max_tokens"))

    reply = await send(network, ClaudeRequest("Read this.", 100, SCHEMA))

    assert not reply.complete
    assert network.sent[0]["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }


@pytest.mark.parametrize("status", [400, 429, 529])
async def test_the_live_adapter_reports_an_api_error_without_retrying(status: int) -> None:
    error = {"type": "error", "error": {"type": "api_error", "message": "echo: Read this."}}
    network = Network(status, error)

    with pytest.raises(ClaudeApiError) as raised:
        await send(network, ClaudeRequest("Read this.", 100))

    assert raised.value.code == f"http-{status}"
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
    assert len(network.sent) == 1


GOOD = {"items": [{"id": 3, "change": -0.5, "confidence": "low"}]}


async def test_a_structured_answer_is_returned_only_when_it_matches_the_schema(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    item = GOOD["items"][0]
    rejected = [
        "not JSON",
        "null",
        json.dumps([item]),
        json.dumps({}),
        json.dumps({"items": [item], "more": 1}),
        json.dumps({"items": [item | {"id": True}]}),
        json.dumps({"items": [item | {"id": "3"}]}),
        json.dumps({"items": [item | {"confidence": "certain"}]}),
        json.dumps({"items": [{"id": 3, "change": 0}]}),
    ]

    bot.claude.respond(json.dumps(GOOD))
    assert await bot.app.claude.structured("Read this.", SCHEMA) == GOOD
    assert bot.claude.requests[-1].schema == SCHEMA

    for answer in rejected:
        bot.claude.respond(answer)
        assert await bot.app.claude.structured("Read this.", SCHEMA) is None, answer
