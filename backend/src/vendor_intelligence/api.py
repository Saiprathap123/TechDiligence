from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from vendor_intelligence.chat_api import router as chat_router
from vendor_intelligence.contracts import IntakeRequest, IntakeSummary
from vendor_intelligence.database import PersistenceUnavailable
from vendor_intelligence.drafts import ResourceNotFound
from vendor_intelligence.projects_api import router
from vendor_intelligence.workflow import validate_intake

app = FastAPI(
    title="AI Technical Vendor Intelligence",
    version="0.1.0",
    description=(
        "Streamed requirements clarification with optional authentication and automatic "
        "owner-scoped conversation history. Vendor research is not enabled. "
        "Persistent routes require configured PostgreSQL and signed user authentication."
    ),
)
app.include_router(router)
app.include_router(chat_router)


async def persistence_error(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Persistence is unavailable"})


app.add_exception_handler(PersistenceUnavailable, persistence_error)
app.add_exception_handler(SQLAlchemyError, persistence_error)


@app.exception_handler(ResourceNotFound)
async def not_found(request: Request, error: ResourceNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Resource not found"})


@app.get("/healthz")
def health() -> dict[str, str]:
    """Process liveness only; does not establish dependency readiness."""
    return {"status": "ok", "service": "vendor-intelligence-api"}


@app.post("/api/v1/intake/validate", response_model=IntakeSummary)
def preview_intake(intake: IntakeRequest) -> IntakeSummary:
    return validate_intake(intake)
