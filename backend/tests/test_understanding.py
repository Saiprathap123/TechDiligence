from uuid import uuid4

import pytest

from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.intake import (
    Brief,
    IntakeState,
    UnderstandingDecision,
    apply_decision,
    read_guest_state,
    render_brief,
    sign_guest_state,
    verify_brief,
)


def context():
    return [
        ChatMessage(role="user", content="Choose observability for a new analytics app"),
        ChatMessage(role="assistant", content="What is the monthly budget?"),
        ChatMessage(role="user", content="$100 to $500; self-hosting is a preference"),
    ]


def brief():
    return Brief.model_validate(
        {
            "items": [
                {
                    "topic": "Budget",
                    "understanding": "Monthly observability budget: $100–$500.",
                    "kind": "constraint",
                    "source_index": 2,
                    "source_quote": "$100 to $500",
                },
                {
                    "topic": "Deployment",
                    "understanding": "Self-hosting is preferred, rather than mandatory.",
                    "kind": "preference",
                    "source_index": 2,
                    "source_quote": "self-hosting is a preference",
                },
            ]
        }
    )


def test_summary_groups_understanding_with_explicit_constraint_strength():
    verify_brief(brief(), context())
    text = render_brief(brief())
    assert "Here's what I understand" in text
    assert "Budget" in text and "Monthly observability budget" in text
    assert "Preference" in text
    assert "1." not in text
    assert "Confirm" in text


def test_agent_explanation_is_preserved_with_its_reviewable_brief():
    decision = UnderstandingDecision(
        intent="respond",
        brief=brief(),
        reply="You are choosing observability for a new application.",
    )
    text, _ = apply_decision(decision, None, context())
    assert text.startswith("You are choosing observability")
    assert "Monthly observability budget" in text


def test_unknown_or_assistant_sources_cannot_support_extracted_facts():
    unsupported = brief().model_copy(deep=True)
    unsupported.items[0].source_quote = "SOC 2 certified"
    with pytest.raises(ValueError):
        verify_brief(unsupported, context())
    unsupported.items[0].source_index = 1
    unsupported.items[0].source_quote = "monthly budget"
    with pytest.raises(ValueError):
        verify_brief(unsupported, context())


def test_quote_normalization_keeps_only_an_exact_source_substring():
    value = brief().model_copy(deep=True)
    value.items[1].source_quote += "."
    verify_brief(value, context())
    assert value.items[1].source_quote == "self-hosting is a preference"


def test_confirmation_updates_the_reviewed_version_without_modifying_requirements():
    state = IntakeState(brief_id=uuid4(), phase="awaiting_confirmation", brief=brief())
    decision = UnderstandingDecision(intent="confirm", brief=None, reply="")
    text, result = apply_decision(decision, state, context())
    assert result.phase == "research_ready"
    assert result.brief_id == state.brief_id
    assert result.brief == state.brief
    assert "Starting bounded" in text
    with pytest.raises(ValueError):
        apply_decision(decision, None, context())


def test_changed_understanding_invalidates_prior_confirmation():
    state = IntakeState(brief_id=uuid4(), phase="execution_blocked", brief=brief())
    decision = UnderstandingDecision(intent="respond", brief=brief(), reply="")
    _, result = apply_decision(decision, state, context())
    assert result.phase == "awaiting_confirmation"
    assert result.brief_id != state.brief_id


def test_topic_headings_are_not_limited_to_a_taxonomy():
    custom = brief().model_copy(deep=True)
    custom.items[0].topic = "Air-gapped deployment and audit export"
    verify_brief(custom, context())
    assert "Air-gapped deployment" in render_brief(custom)


def test_guest_state_is_bound_to_the_history_and_cannot_be_forged():
    state = IntakeState(brief_id=uuid4(), phase="awaiting_confirmation", brief=brief())
    messages = context()
    token = sign_guest_state(state, messages)
    assert read_guest_state(token, messages) == state
    with pytest.raises(ValueError):
        read_guest_state(token + "tampered", messages)
    changed = [*messages[:-1], ChatMessage(role="user", content="Different scope")]
    with pytest.raises(ValueError):
        read_guest_state(token, changed)


def test_quote_survives_line_wrapping_and_stores_the_original_text():
    wrapped = "Must have end-to-end traces of every model call and\ntool call."
    source = [ChatMessage(role="user", content=wrapped)]
    value = Brief.model_validate(
        {
            "items": [
                {
                    "topic": "Tracing",
                    "understanding": "End-to-end traces of model and tool calls are required.",
                    "kind": "constraint",
                    "source_index": 0,
                    "source_quote": "end-to-end traces of every model call and tool call",
                }
            ]
        }
    )
    verify_brief(value, source)
    # The persisted excerpt is the user's actual text, not the model's re-wrapped copy.
    assert value.items[0].source_quote == "end-to-end traces of every model call and\ntool call"


def test_whitespace_tolerance_never_accepts_different_words():
    source = [ChatMessage(role="user", content="Traces of every model call and\ntool call")]
    value = brief().model_copy(deep=True)
    value.items = value.items[:1]
    value.items[0].source_index = 0
    value.items[0].source_quote = "traces of every model call and payment call"
    with pytest.raises(ValueError):
        verify_brief(value, source)
