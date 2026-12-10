import asyncio
import sys

if sys.platform == "win32":
    # psycopg's async mode, used for graph checkpoints, cannot run on the Proactor loop.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


import dataclasses  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_questions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests are about something else, so by default a run never stops to ask the person.
    Tests of the questions themselves ask for the `human_questions` fixture."""
    from vendor_intelligence.api import chat

    monkeypatch.setattr(chat, "LIMITS", dataclasses.replace(chat.LIMITS, ask_enabled=False))


@pytest.fixture
def human_questions(no_questions: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from vendor_intelligence.api import chat

    monkeypatch.setattr(chat, "LIMITS", dataclasses.replace(chat.LIMITS, ask_enabled=True))
