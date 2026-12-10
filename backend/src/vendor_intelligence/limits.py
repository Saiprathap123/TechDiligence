"""Termination and safety guards."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    """Termination and safety guards only; nothing here restricts what agents may research."""

    agent_max_steps: int = 80  # per researcher: the loop must be able to stop
    max_synthesis_attempts: int = 2  # drafts of the recommendation, the second fixes a rejection
    max_answer_attempts: int = 2  # drafts of one answer about a report; the 2nd fixes a rejection
    max_gap_rounds: int = 2  # follow-up rounds after the first verification: must be able to stop
    timeout_seconds: int = int(os.environ.get("RESEARCH_TIMEOUT_SECONDS", "3600"))  # hang guard
    page_timeout_seconds: int = 8  # per page request
    researcher_idle_timeout_seconds: int = 300  # no activity at all in a researcher
    # Asking the person mid-run. These keep a run that asks from asking forever.
    ask_enabled: bool = os.environ.get("HUMAN_QUESTIONS", "on").strip().lower() != "off"
    max_questions_per_run: int = 8
    max_questions_per_candidate: int = 2
    max_ask_rounds: int = 3  # pauses after verification, each followed by a focused re-research
    # Before a follow-up round, ask once the run has spent this much (dollars at list price).
    # A negative value never asks.
    follow_up_approval_usd: float = float(os.environ.get("FOLLOW_UP_APPROVAL_USD", "0.10"))


LIMITS = Limits()
