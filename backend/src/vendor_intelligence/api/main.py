from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from vendor_intelligence.api.chat import router as chat_router
from vendor_intelligence.api.export import router as export_router
from vendor_intelligence.observability.logs import configure_logging
from vendor_intelligence.storage.chat_store import ConversationNotFound
from vendor_intelligence.storage.database import PersistenceUnavailable

configure_logging()

app = FastAPI(
    title="AI Technical Vendor Intelligence",
    version="0.1.0",
    description=(
        "Streamed requirements clarification with optional authentication and automatic "
        "owner-scoped conversation history. Vendor research is not enabled. "
        "Persistent routes require configured PostgreSQL and signed user authentication."
    ),
)
app.include_router(chat_router)
app.include_router(export_router)


async def persistence_error(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Persistence is unavailable"})


app.add_exception_handler(PersistenceUnavailable, persistence_error)
app.add_exception_handler(SQLAlchemyError, persistence_error)


@app.exception_handler(ConversationNotFound)
async def not_found(request: Request, error: ConversationNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Resource not found"})


@app.get("/healthz")
def health() -> dict[str, str]:
    """Process liveness only; does not establish dependency readiness."""
    return {"status": "ok", "service": "vendor-intelligence-api"}
