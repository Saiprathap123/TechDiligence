"""Excel renderer."""

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from vendor_intelligence.exports.content import Document, Table

SHEET_NAME_FORBIDDEN = str.maketrans("", "", "[]:*?/\\")


def put(cell: Any, value: Any) -> None:
    """Write text as text. A value starting with = + - or @ would otherwise be a formula, and
    this text comes from fetched pages and model output."""
    cell.value = str(value)
    cell.data_type = "s"
    cell.alignment = Alignment(wrap_text=True, vertical="top")


def write_table(sheet: Any, start_row: int, table: Table) -> int:
    for column, name in enumerate(table.columns, start=1):
        head = sheet.cell(row=start_row, column=column)
        put(head, name)
        head.font = Font(bold=True)
    for offset, row in enumerate(table.rows, start=1):
        for column, text in enumerate(row, start=1):
            put(sheet.cell(row=start_row + offset, column=column), text)
    return start_row + len(table.rows) + 2


def widen(sheet: Any) -> None:
    for column in sheet.columns:
        longest = max((len(str(cell.value or "")) for cell in column), default=10)
        sheet.column_dimensions[get_column_letter(column[0].column)].width = min(
            max(longest + 2, 12), 70
        )


def render_xlsx(document: Document) -> bytes:
    book = Workbook()
    summary = book.active
    assert summary is not None
    summary.title = "Summary"
    row = 1
    put(summary.cell(row=row, column=1), document.title)
    summary.cell(row=row, column=1).font = Font(bold=True, size=14)
    for line in document.status:
        row += 1
        put(summary.cell(row=row, column=1), line)
    for section in document.sections:
        if section.tables:
            continue
        row += 2
        put(summary.cell(row=row, column=1), section.title)
        summary.cell(row=row, column=1).font = Font(bold=True)
        for text in [*section.paragraphs, *section.bullets]:
            row += 1
            put(summary.cell(row=row, column=1), text)
    summary.column_dimensions["A"].width = 110

    for section in document.sections:
        for table in section.tables:
            title = section.title.translate(SHEET_NAME_FORBIDDEN)[:28] or "Table"
            sheet = book.create_sheet(title if title not in book.sheetnames else f"{title[:25]} 2")
            next_row = 1
            for text in section.paragraphs:
                put(sheet.cell(row=next_row, column=1), text)
                next_row += 1
            write_table(sheet, next_row, table)
            widen(sheet)

    sources = book.create_sheet("Sources")
    write_table(
        sources,
        1,
        Table(
            ["No.", "Candidate", "Type", "Read on", "Page", "Link to excerpt", "Exact excerpt"],
            [
                [
                    str(item.number),
                    item.vendor,
                    item.kind,
                    item.retrieved,
                    item.url,
                    item.link,
                    item.excerpt,
                ]
                for item in document.sources
            ],
        ),
    )
    widen(sources)
    out = BytesIO()
    book.save(out)
    return out.getvalue()
