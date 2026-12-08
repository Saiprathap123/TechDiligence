"""Groq adapter."""

from __future__ import annotations

import json
from typing import Any, TypeVar, cast

from groq import AsyncGroq
from pydantic import BaseModel

from vendor_intelligence.agents.chat import SYSTEM_PROMPT
from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.intake import (
    DecisionEnvelope,
    IntakeState,
    UnderstandingDecision,
)
from vendor_intelligence.providers.admission import model_admission, observe_quota_headers

T = TypeVar("T", bound=BaseModel)


class IncompleteStructuredResponse(ValueError):
    pass


class GroqProvider:
    provider_name = "groq"

    def __init__(self, key: str, model: str) -> None:
        self.key, self.model = key, model

    async def agent_step(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        """One tool-calling turn. Groq cannot combine tools with strict JSON schemas, so
        agents deliver structured results through tool arguments, validated by code."""
        async with (
            model_admission(),
            AsyncGroq(api_key=self.key, max_retries=0, timeout=90) as client,
        ):
            response = await client.chat.completions.with_raw_response.create(
                model=self.model,
                stream=False,
                temperature=0.1,
                reasoning_format="hidden",
                reasoning_effort="medium",
                tools=cast(Any, tools),
                tool_choice="auto",
                messages=cast(Any, [{"role": "system", "content": system}, *messages]),
            )
            observe_quota_headers(response.headers)
            result = await response.parse()
        if not result.choices:
            raise IncompleteStructuredResponse("Empty model response")
        choice = result.choices[0]
        if choice.finish_reason == "length":
            raise IncompleteStructuredResponse("Model response was cut off")
        message: dict[str, Any] = {"role": "assistant", "content": choice.message.content or ""}
        if choice.message.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.function.name, "arguments": call.function.arguments},
                }
                for call in choice.message.tool_calls
            ]
        usage = (
            {
                "input_tokens": result.usage.prompt_tokens,
                "output_tokens": result.usage.completion_tokens,
            }
            if result.usage
            else {}
        )
        return message, usage

    async def generate(
        self,
        task: str,
        data: dict[str, Any],
        schema: type[T],
    ) -> tuple[T, dict[str, int]]:
        from vendor_intelligence.agents.prompts import PROMPTS
        async with (
            model_admission(),
            AsyncGroq(api_key=self.key, max_retries=0, timeout=90) as client,
        ):
            response = await client.chat.completions.with_raw_response.create(
                model=self.model,
                stream=False,
                temperature=0.1,
                reasoning_format="hidden",
                reasoning_effort="medium",
                messages=[
                    {"role": "system", "content": PROMPTS[task]},
                    {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": f"assessment_{task}",
                        "strict": True,
                        "schema": schema.model_json_schema(),
                    },
                },
            )
            observe_quota_headers(response.headers)
            result = await response.parse()
        if not result.choices or result.choices[0].finish_reason != "stop":
            raise IncompleteStructuredResponse("Incomplete research response")
        value = schema.model_validate_json(result.choices[0].message.content or "")
        usage = (
            {
                "input_tokens": result.usage.prompt_tokens,
                "output_tokens": result.usage.completion_tokens,
            }
            if result.usage
            else {}
        )
        return value, usage

    async def understand(
        self,
        messages: list[ChatMessage],
        state: IntakeState | None,
    ) -> tuple[UnderstandingDecision, dict[str, int]]:
        data = {
            "current_brief": state.model_dump(mode="json") if state else None,
            "messages": [
                {"source_index": index, "role": item.role, "content": item.content}
                for index, item in enumerate(messages)
            ],
        }
        # Strict structured outputs are non-streaming. Only validated answers are
        # sent to the UI; stage events reflect the actual provider/validation work.
        async with (
            model_admission(),
            AsyncGroq(api_key=self.key, max_retries=0, timeout=90) as client,
        ):
            response = await client.chat.completions.with_raw_response.create(
                model=self.model,
                stream=False,
                temperature=0.1,
                reasoning_format="hidden",
                reasoning_effort="medium",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "assessment_understanding",
                        "strict": True,
                        "schema": DecisionEnvelope.model_json_schema(),
                    },
                },
            )
            observe_quota_headers(response.headers)
            result = await response.parse()
        if not result.choices or result.choices[0].finish_reason != "stop":
            raise ValueError("Incomplete structured understanding")
        decision = DecisionEnvelope.model_validate_json(
            result.choices[0].message.content or ""
        ).decision
        usage = (
            {
                "input_tokens": result.usage.prompt_tokens,
                "output_tokens": result.usage.completion_tokens,
            }
            if result.usage
            else {}
        )
        return decision, usage
