"""Download a report as Word, Excel or PDF.

Stateless: the report is posted back, validated against the same contract, and rendered.
Nothing is stored, so it works the same for guests and signed-in users.
"""

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import Response

from vendor_intelligence.domain.contracts import Report
from vendor_intelligence.exports.content import Document, build_document
from vendor_intelligence.exports.docx import render_docx
from vendor_intelligence.exports.pdf import render_pdf
from vendor_intelligence.exports.xlsx import render_xlsx

router = APIRouter(prefix="/api/v1/reports", tags=["report export"])

FORMATS: dict[str, tuple[Callable[[Document], bytes], str]] = {
    "pdf": (render_pdf, "application/pdf"),
    "docx": (
        render_docx,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    "xlsx": (
        render_xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
}


@router.post("/export/{fmt}")
def export_report(fmt: Literal["pdf", "docx", "xlsx"], report: Report) -> Response:
    render, media_type = FORMATS[fmt]
    return Response(
        content=render(build_document(report)),
        media_type=media_type,
        headers={
            # A fixed name: nothing from the report ever reaches a response header.
            "Content-Disposition": f'attachment; filename="technology-decision-report.{fmt}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
