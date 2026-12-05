from vendor_intelligence.chat_contracts import ChatMessage
from vendor_intelligence.intake import SUMMARY_PROMPT_VERSION, IntakeState

MAX_TURNS = 20


def routing_for(
    messages: list[ChatMessage], route: dict[str, str | int], state: IntakeState | None = None
) -> dict[str, str | int]:
    return {
        **route,
        "task_type": "requirements_understanding",
        "reason": "Configured model interprets the conversation and current review state",
        "expected_capability": "structured understanding and conversational intent",
        "max_output_tokens": 2048,
        "prompt_version": SUMMARY_PROMPT_VERSION,
    }
