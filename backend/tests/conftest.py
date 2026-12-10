import asyncio
import sys

if sys.platform == "win32":
    # psycopg's async mode, used for graph checkpoints, cannot run on the Proactor loop.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
