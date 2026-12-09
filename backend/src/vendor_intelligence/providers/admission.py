"""Admission control for the free-tier model quota."""

from __future__ import annotations

import asyncio
import os
import re
import threading
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from groq import APIStatusError
from langgraph.config import get_stream_writer

_quota_lock = threading.Lock()
_next_model_call = 0.0
_model_inflight = False


async def wait_for_model_slot() -> None:
    """Pace before dispatch; quota errors still stop the run without retries."""
    global _next_model_call, _model_inflight
    interval = float(os.environ.get("GROQ_MIN_CALL_INTERVAL_SECONDS", "0"))
    if not 0 <= interval <= 30:
        raise ValueError("Invalid model admission interval")
    announced = False
    while True:
        with _quota_lock:
            now = time.monotonic()
            delay = _next_model_call - now
            if not _model_inflight and delay <= 0:
                _next_model_call = now + interval
                _model_inflight = True
                return
        if not announced:
            try:
                get_stream_writer()(
                    {"type": "stage", "message": "Waiting for free-quota model capacity"}
                )
            except RuntimeError:
                pass
            announced = True
        await asyncio.sleep(max(0.1, min(delay, 30)))


def observe_quota_headers(headers: Mapping[str, str]) -> None:
    """Use only documented capacity headers, never provider bodies or credentials."""
    global _next_model_call
    try:
        limit = float(headers.get("x-ratelimit-limit-tokens", "0"))
        remaining = float(headers.get("x-ratelimit-remaining-tokens", "0"))
        match = re.fullmatch(
            r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?",
            headers.get("x-ratelimit-reset-tokens", ""),
        )
        reset = (
            sum(
                float(part or 0) * multiplier
                for part, multiplier in zip(match.groups(), (3600, 60, 1), strict=True)
            )
            if match
            else 0.0
        )
        retry_after = float(headers.get("retry-after", "0"))
    except (ValueError, TypeError):
        return
    delay = reset if 0 <= remaining < min(limit, 7000) else 0.0
    delay = max(delay, retry_after)
    if 0 < delay <= 120:
        with _quota_lock:
            _next_model_call = max(_next_model_call, time.monotonic() + delay + 0.1)


@asynccontextmanager
async def model_admission() -> AsyncIterator[None]:
    global _model_inflight
    await wait_for_model_slot()
    try:
        yield
    except APIStatusError as error:
        observe_quota_headers(error.response.headers)
        raise
    finally:
        with _quota_lock:
            _model_inflight = False
