"""Event loop for running the API on Windows.

psycopg's async mode, which the graph checkpointer uses, cannot run on Windows' default
Proactor loop. On Windows start the API with
`uvicorn vendor_intelligence.api.main:app --loop vendor_intelligence.api.loop:new_loop`.
Linux, macOS and the Docker image need nothing.
"""

import asyncio


def new_loop() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop()
