"""Claude on Amazon Bedrock through the official Anthropic SDK.

Translates the internal, OpenAI-style message and tool format to Claude's Messages API.
Claude Sonnet 5.5 rules honoured here: no sampling parameters, no forced tool choice
(structured results use output_config.format), thinking is turned off for tool loops with
`between_tools`, and thinking blocks are never replayed because the agent rebuilds its
context every step.
"""

import json
from typing import Any, TypeVar, cast

from anthropic import AsyncAnthropicBedrock
from pydantic import BaseModel

from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.intake import DecisionEnvelope, IntakeState, UnderstandingDecision
from vendor_intelligence.providers.errors import ModelRefusal

T = TypeVar("T", bound=BaseModel)
AGENT_MAX_TOKENS = 8000
STRUCTURED_MAX_TOKENS = 16000
CONTINUE = "Continue: call the next tool, or call finish when done."


def to_claude_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Internal messages -> Claude messages. Tool results go in one user turn, and the
    conversation always starts and ends with a user message."""
    out: list[dict[str, Any]] = []

    def push(role: str, blocks: list[dict[str, Any]]) -> None:
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": blocks})

    for message in messages:
        if message["role"] == "user":
            push("user", [{"type": "text", "text": message["content"]}])
        elif message["role"] == "assistant":
            blocks: list[dict[str, Any]] = []
            if message.get("content"):
                blocks.append({"type": "text", "text": message["content"]})
            for call in message.get("tool_calls") or []:
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": call["id"],
                        "name": call["function"]["name"],
                        "input": json.loads(call["function"]["arguments"] or "{}"),
                    }
                )
            push("assistant", blocks or [{"type": "text", "text": "(no output)"}])
        elif message["role"] == "tool":
            push(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": message["tool_call_id"],
                        "content": message["content"],
                    }
                ],
            )
    if out and out[-1]["role"] == "assistant":
        push("user", [{"type": "text", "text": CONTINUE}])
    return out


def to_claude_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "name": tool["function"]["name"],
            "description": tool["function"].get("description", ""),
            "input_schema": tool["function"]["parameters"],
        }
        for tool in tools
    ]


def from_claude_message(response: Any) -> dict[str, Any]:
    """Claude response -> internal assistant message. Thinking blocks are not kept."""
    if response.stop_reason == "refusal":
        raise ModelRefusal("The model declined this request.")
    if response.stop_reason == "max_tokens":
        raise ValueError("The model response was cut off.")
    text = "".join(block.text for block in response.content if block.type == "text")
    message: dict[str, Any] = {"role": "assistant", "content": text}
    calls = [
        {
            "id": block.id,
            "type": "function",
            "function": {"name": block.name, "arguments": json.dumps(block.input)},
        }
        for block in response.content
        if block.type == "tool_use"
    ]
    if calls:
        message["tool_calls"] = calls
    return message


def usage_of(response: Any) -> dict[str, int]:
    usage = response.usage
    counts = {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    # Cache reads and writes are billed differently, so they are reported separately.
    for key in ("cache_read_input_tokens", "cache_creation_input_tokens"):
        value = getattr(usage, key, None)
        if value:
            counts[key] = value
    return counts


class BedrockProvider:
    provider_name = "bedrock"

    def __init__(self, model: str, region: str, effort: str = "medium") -> None:
        self.model, self.region, self.effort = model, region, effort

    def _client(self) -> AsyncAnthropicBedrock:
        # The SDK retries transient failures (connection errors, 429, 5xx) with backoff, a
        # bounded number of times; anything still failing surfaces as a visible error.
        return AsyncAnthropicBedrock(aws_region=self.region, max_retries=2, timeout=900)

    async def agent_step(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        async with self._client() as client:
            response = await client.messages.create(
                model=self.model,
                max_tokens=AGENT_MAX_TOKENS,
                # The system prompt and tool definitions are identical on every step, so
                # cache them: later steps read them at a fraction of the input price.
                system=cast(
                    Any,
                    [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                ),
                messages=cast(Any, to_claude_messages(messages)),
                tools=cast(Any, to_claude_tools(tools)),
                thinking=cast(Any, {"type": "between_tools"}),
                output_config=cast(Any, {"effort": self.effort}),
            )
        return from_claude_message(response), usage_of(response)

    async def generate(
        self,
        task: str,
        data: dict[str, Any],
        schema: type[T],
    ) -> tuple[T, dict[str, int]]:
        from vendor_intelligence.agents.prompts import PROMPTS

        return await self._structured(PROMPTS[task], json.dumps(data, ensure_ascii=False), schema)

    async def narrate(
        self,
        system: str,
        documents: list[dict[str, Any]],
        instruction: str,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Prose grounded in the supplied documents, with the API's native citations.

        Citations cannot be combined with structured outputs, so this is a plain text call.
        Each document is custom content: block 0 is a finding's claim, later blocks are its
        excerpts, so a citation names an exact block. Returns text blocks with their citations
        as plain data; the caller validates them."""
        content: list[dict[str, Any]] = [
            {
                "type": "document",
                "title": item["title"],
                "source": {
                    "type": "content",
                    "content": [{"type": "text", "text": text} for text in item["blocks"]],
                },
                "citations": {"enabled": True},
            }
            for item in documents
        ]
        content.append({"type": "text", "text": instruction})
        async with self._client() as client:
            response = await client.messages.create(
                model=self.model,
                max_tokens=STRUCTURED_MAX_TOKENS,
                system=system,
                messages=cast(Any, [{"role": "user", "content": content}]),
                output_config=cast(Any, {"effort": self.effort}),
            )
        if response.stop_reason == "refusal":
            raise ModelRefusal("The model declined this request.")
        if response.stop_reason == "max_tokens":
            raise ValueError("The model response was incomplete.")
        blocks = [
            {
                "text": block.text,
                "citations": [
                    {
                        "document_index": citation.document_index,
                        "cited_text": citation.cited_text,
                    }
                    for citation in (getattr(block, "citations", None) or [])
                    if getattr(citation, "type", "") == "content_block_location"
                ],
            }
            for block in cast(Any, response.content)
            if getattr(block, "type", "") == "text"
        ]
        return blocks, usage_of(response)

    async def understand(
        self,
        messages: list[ChatMessage],
        state: IntakeState | None,
    ) -> tuple[UnderstandingDecision, dict[str, int]]:
        from vendor_intelligence.agents.chat import SYSTEM_PROMPT

        data = {
            "current_brief": state.model_dump(mode="json") if state else None,
            "messages": [
                {"source_index": index, "role": item.role, "content": item.content}
                for index, item in enumerate(messages)
            ],
        }
        envelope, usage = await self._structured(
            SYSTEM_PROMPT, json.dumps(data, ensure_ascii=False), DecisionEnvelope
        )
        return envelope.decision, usage

    async def _structured(
        self, system: str, user: str, schema: type[T]
    ) -> tuple[T, dict[str, int]]:
        async with self._client() as client:
            response = await client.messages.parse(
                model=self.model,
                max_tokens=STRUCTURED_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                output_config=cast(Any, {"effort": self.effort}),
            )
        if response.stop_reason == "refusal":
            raise ModelRefusal("The model declined this request.")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ValueError("The model response was incomplete.")
        return response.parsed_output, usage_of(response)
