from fastapi import FastAPI

from vendor_intelligence.contracts import IntakeRequest, IntakeSummary
from vendor_intelligence.workflow import validate_intake

app = FastAPI(
    title="AI Technical Vendor Intelligence",
    version="0.1.0",
    description=(
        "Local intake validation. Research, persistence, and authentication are not enabled."
    ),
)


@app.get("/healthz")
def health() -> dict[str, str]:
    """Process liveness only; does not establish dependency readiness."""
    return {"status": "ok", "service": "vendor-intelligence-api"}


@app.post("/api/v1/intake/validate", response_model=IntakeSummary)
def preview_intake(intake: IntakeRequest) -> IntakeSummary:
    return validate_intake(intake)
