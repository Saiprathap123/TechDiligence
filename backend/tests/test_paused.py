from uuid import uuid4

from vendor_intelligence.agents.researcher import Workspace
from vendor_intelligence.graph import paused
from vendor_intelligence.graph.state import ResearchContext


def context():
    return ResearchContext(model=None)  # type: ignore[arg-type]


def test_a_waiting_run_gets_its_working_notes_back_once():
    key, before = uuid4(), context()
    before.workspaces["v1"] = Workspace()
    before.cost_usd = 0.42
    paused.hold(key, before)
    after = context()
    assert paused.release(key, after) is True
    assert after.workspaces is before.workspaces and after.cost_usd == 0.42
    assert paused.release(key, context()) is False  # given back once, then gone


def test_notes_held_too_long_are_dropped(monkeypatch):
    key, before = uuid4(), context()
    paused.hold(key, before)
    now = paused.time.monotonic()
    monkeypatch.setattr(paused.time, "monotonic", lambda: now + paused.HOLD_SECONDS + 1)
    assert paused.release(key, context()) is False
    other = uuid4()
    paused.hold(other, before)  # holding something new also clears what has expired
    assert list(paused._held) == [other]
