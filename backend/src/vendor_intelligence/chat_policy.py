from vendor_intelligence.chat_contracts import ChatMessage

MAX_TURNS = 20
MAX_CLARIFYING_TURNS = 5


def recap_due(messages: list[ChatMessage]) -> bool:
    return sum(item.role == "assistant" for item in messages) >= MAX_CLARIFYING_TURNS


def routing_for(messages: list[ChatMessage], route: dict[str, str | int]) -> dict[str, str | int]:
    if not recap_due(messages):
        return route
    return {
        **route,
        "task_type": "requirements_recap",
        "selected_provider": "internal",
        "selected_model": "none",
        "reason": "Bounded interview complete; verbatim recap",
        "expected_capability": "verbatim recap",
        "budget_class": "no_model_call",
        "max_output_tokens": 0,
        "prompt_version": "verbatim-recap-v1",
    }
