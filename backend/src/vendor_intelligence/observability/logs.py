"""One JSON line per event, with the run and conversation ids, and never any message content."""

import logging
import os


def configure_logging() -> None:
    """Make the package's INFO lines visible. Under uvicorn nothing else configures them, so run
    lifecycle events (run started, run completed with tokens, cost and latency) were being dropped.
    LOG_LEVEL changes the level; each line is already JSON."""
    package = logging.getLogger("vendor_intelligence")
    package.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    if not package.handlers and not logging.getLogger().handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        package.addHandler(handler)
