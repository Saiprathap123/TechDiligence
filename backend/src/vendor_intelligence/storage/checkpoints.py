"""Where LangGraph saves graph state.

A signed-in conversation is one thread: its `thread_id` is the conversation id, so every step of
every turn, including research in progress, is saved under it and a crashed run can be resumed.
Guests are not stored, so their graph runs without a checkpointer.

The conversation tables stay the source of truth for what the user sees (messages, requirements,
report) and for ownership, request ids and the audit trail. The checkpointer holds execution
state. A thread id is only ever taken from a conversation the caller has been shown to own.
"""

import asyncio
import dataclasses
import importlib
import inspect
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.conninfo import make_conninfo
from pydantic import BaseModel
from sqlalchemy import Engine

# Everything that can sit in saved state is defined in these modules.
STATE_MODULES = (
    "vendor_intelligence.domain.contracts",
    "vendor_intelligence.domain.intake",
    "vendor_intelligence.domain.session",
    "vendor_intelligence.domain.pricing",
    "vendor_intelligence.domain.chat_contracts",
    "vendor_intelligence.domain.questions",
    "vendor_intelligence.graph.state",
)


def allowed_state_types() -> list[tuple[str, str]]:
    """Our own state classes, named explicitly. A checkpoint is read back from the database, so
    the reader must refuse any class that is not on this list."""
    found: list[tuple[str, str]] = []
    for name in STATE_MODULES:
        module = importlib.import_module(name)
        for attribute, value in vars(module).items():
            if (
                inspect.isclass(value)
                and value.__module__ == name
                and (issubclass(value, BaseModel) or dataclasses.is_dataclass(value))
            ):
                found.append((name, attribute))
    return found


def checkpoint_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=allowed_state_types())


def library_table_filter(object_: Any, name: str | None, type_: str, *args: Any) -> bool:
    """For Alembic's `include_object`: the checkpointer's tables belong to the library, which
    creates and versions them, so schema comparison and autogenerate must leave them alone."""
    return not (type_ == "table" and (name or "").startswith("checkpoint"))


def thread_config(conversation_id: Any) -> dict[str, Any]:
    """The config that selects a conversation's thread."""
    return {"configurable": {"thread_id": str(conversation_id)}}


def checkpoint_conninfo(engine: Engine) -> str:
    """A libpq connection string for the database the conversation tables live in, carrying the
    same session options (timeouts, search path) as the engine's own connections."""
    url = engine.url
    with engine.connect() as connection:
        driver = connection.connection.driver_connection
        options = getattr(getattr(driver, "info", None), "options", "") or ""
    return make_conninfo(
        host=url.host,
        port=url.port,
        dbname=url.database,
        user=url.username,
        password=url.password,
        options=options or None,
        connect_timeout=5,
        **{key: str(value) for key, value in url.query.items()},
    )


@asynccontextmanager
async def open_checkpointer(engine: Engine) -> AsyncIterator[AsyncPostgresSaver]:
    """A checkpointer on its own connection, for one turn. The tables are created by the
    migration, not here."""
    if sys.platform == "win32" and isinstance(
        asyncio.get_running_loop(), asyncio.ProactorEventLoop
    ):
        raise RuntimeError(
            "Saving graph state needs the selector event loop on Windows. Start the API with "
            "--loop vendor_intelligence.api.loop:new_loop (see vendor_intelligence/api/loop.py)."
        )
    conninfo = await asyncio.to_thread(checkpoint_conninfo, engine)
    async with AsyncPostgresSaver.from_conn_string(conninfo, serde=checkpoint_serde()) as saver:
        yield saver
