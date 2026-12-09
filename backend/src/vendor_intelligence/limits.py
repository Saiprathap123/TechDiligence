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


LIMITS = Limits()
