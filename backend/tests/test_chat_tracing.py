from contextlib import contextmanager
from uuid import uuid4

import pytest

from vendor_intelligence.observability.tracing import trace_step


def test_guest_research_never_initializes_tracing(monkeypatch):
    def forbidden():
        pytest.fail("Guest export attempted")

    monkeypatch.setattr("vendor_intelligence.observability.tracing.get_client", forbidden)
    with trace_step(None, "research", "synthetic") as usage:
        usage.update(input_tokens=100, output_tokens=20)


def test_tracing_failure_does_not_block_execution_or_leak_content(monkeypatch, caplog):
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.setenv(key, "synthetic")
    closed = []

    class Observation:
        def update(self, **kwargs):
            raise ValueError("sensitive diagnostic")

    class Client:
        @contextmanager
        def start_as_current_observation(self, **kwargs):
            assert "input" not in kwargs and "output" not in kwargs
            try:
                yield Observation()
            finally:
                closed.append(True)

    monkeypatch.setattr("vendor_intelligence.observability.tracing.get_client", lambda: Client())
    with trace_step(uuid4(), "research", "synthetic") as usage:
        usage["input_tokens"] = 1
    assert closed == [True]
    assert "sensitive diagnostic" not in caplog.text
