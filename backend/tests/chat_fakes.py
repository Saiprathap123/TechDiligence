"""Typed synthetic model outputs for tests; never imported by production."""

from vendor_intelligence.intake import Brief, BriefItem, UnderstandingDecision


def response(text="What is your budget?"):
    return UnderstandingDecision(intent="respond", brief=None, reply=text)


def summary(messages):
    first = next(i for i, item in enumerate(messages) if item.role == "user")
    last = len(messages) - 1
    items = [
        BriefItem(
            topic="Decision context",
            understanding=messages[first].content[:300],
            kind="context",
            source_index=first,
            source_quote=messages[first].content[:100],
        )
    ]
    if last != first:
        items.append(
            BriefItem(
                topic="Latest constraint",
                understanding=messages[last].content[:300],
                kind="preference",
                source_index=last,
                source_quote=messages[last].content[:100],
            )
        )
    return UnderstandingDecision(intent="respond", brief=Brief(items=items), reply="")
