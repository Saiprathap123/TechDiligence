import asyncio
from types import SimpleNamespace

from vendor_intelligence.providers.bedrock import (
    BedrockProvider,
    to_claude_messages,
    usage_of,
)


def response(**usage):
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="ok")],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, **usage),
    )


def test_cache_reads_and_writes_are_reported_separately_from_plain_input():
    counts = usage_of(response(cache_read_input_tokens=300, cache_creation_input_tokens=0))
    assert counts == {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 300}
    assert usage_of(response()) == {"input_tokens": 10, "output_tokens": 5}


def test_the_stable_system_prompt_is_marked_for_caching_on_every_agent_step():
    seen = {}

    class Client:
        messages = SimpleNamespace()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def create(**kwargs):
        seen.update(kwargs)
        return response()

    client = Client()
    client.messages.create = create

    provider = BedrockProvider("test-model", "us-east-1")
    provider._client = lambda: client  # type: ignore[method-assign]
    message, usage = asyncio.run(
        provider.agent_step("SYSTEM", [{"role": "user", "content": "task"}], [])
    )
    assert seen["system"] == [
        {"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}
    ]
    assert seen["thinking"] == {"type": "between_tools"}
    assert "temperature" not in seen  # Claude Sonnet 5.5 rejects sampling parameters
    assert message["content"] == "ok" and usage["output_tokens"] == 5


def test_tool_results_share_one_user_turn_and_the_conversation_ends_with_the_user():
    messages = [
        {"role": "user", "content": "task"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "a", "type": "function", "function": {"name": "x", "arguments": "{}"}},
                {"id": "b", "type": "function", "function": {"name": "y", "arguments": "{}"}},
            ],
        },
        {"role": "tool", "tool_call_id": "a", "name": "x", "content": "1"},
        {"role": "tool", "tool_call_id": "b", "name": "y", "content": "2"},
    ]
    converted = to_claude_messages(messages)
    assert [item["role"] for item in converted] == ["user", "assistant", "user"]
    assert [block["type"] for block in converted[2]["content"]] == ["tool_result"] * 2
    ended_by_assistant = to_claude_messages(messages[:2] + [{"role": "assistant", "content": "hi"}])
    assert ended_by_assistant[-1]["role"] == "user"


def test_transient_provider_errors_are_retried_by_the_sdk_a_bounded_number_of_times():
    client = BedrockProvider("test-model", "us-east-1")._client()
    assert client.max_retries == 2
