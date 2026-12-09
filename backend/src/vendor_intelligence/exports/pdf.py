"""PDF renderer."""

from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from vendor_intelligence.exports.content import Document
from vendor_intelligence.exports.content import Table as ContentTable
from vendor_intelligence.exports.docx import safe_url


def text(value: str) -> str:
    """Escape for reportlab's mini markup. The built-in fonts cover Western European text only,
    so other characters print as '?'. The Word and Excel files keep full Unicode."""
    return escape(value.encode("cp1252", errors="replace").decode("cp1252"))


def grid(table: ContentTable, body: ParagraphStyle, head: ParagraphStyle, width: float) -> Table:
    rows = [[Paragraph(text(name), head) for name in table.columns]]
    rows += [[Paragraph(text(cell), body) for cell in row] for row in table.rows]
    count = max(len(table.columns), 1)
    output = Table(rows, colWidths=[width / count] * count, repeatRows=1)
    output.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef5")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return output


def render_pdf(document: Document) -> bytes:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("small", parent=body, fontSize=8, leading=10)
    head = ParagraphStyle("head", parent=small, fontName="Helvetica-Bold")
    quote = ParagraphStyle(
        "quote", parent=small, leftIndent=12, textColor=colors.HexColor("#333333")
    )
    out = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(
        out,
        pagesize=page,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=document.title,
    )
    width = page[0] - 30 * mm
    story: list[Any] = [Paragraph(text(document.title), styles["Title"])]
    story += [Paragraph(text(line), body) for line in document.status]
    for section in document.sections:
        story += [Spacer(1, 6), Paragraph(text(section.title), styles["Heading2"])]
        story += [Paragraph(text(item), body) for item in section.paragraphs]
        story += [Paragraph(f"\u2022 {text(item)}", body) for item in section.bullets]
        for table in section.tables:
            if table.caption:
                story.append(Paragraph(f"<i>{text(table.caption)}</i>", small))
            story.append(grid(table, small, head, width))
    story += [Spacer(1, 6), Paragraph("Sources", styles["Heading2"])]
    story.append(Paragraph("Each excerpt is quoted exactly as retrieved.", small))
    for item in document.sources:
        label = text(item.url)
        link = safe_url(item.link)
        shown = (
            f'<link href="{escape(link, {chr(34): "&quot;"})}" color="blue">{label}</link>'
            if link
            else label
        )
        story.append(
            Paragraph(
                f"[{item.number}] {text(item.vendor)}, {text(item.kind)}, "
                f"read {item.retrieved}: {shown}",
                small,
            )
        )
        story.append(Paragraph(f"\u201c{text(item.excerpt)}\u201d", quote))
    doc.build(story)
    return out.getvalue()
