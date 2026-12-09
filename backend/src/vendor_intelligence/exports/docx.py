"""Word renderer."""

from io import BytesIO

from docx import Document as WordDocument
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from vendor_intelligence.exports.content import Document


def safe_url(url: str) -> str | None:
    """Only https links become clickable; anything else stays plain text."""
    return url if url.startswith("https://") and not any(ord(ch) < 33 for ch in url) else None


def add_hyperlink(paragraph: Paragraph, url: str, text: str) -> None:
    relation = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), relation)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    style = OxmlElement("w:rStyle")
    style.set(qn("w:val"), "Hyperlink")
    props.append(style)
    run.append(props)
    label = OxmlElement("w:t")
    label.text = text
    run.append(label)
    link.append(run)
    paragraph._p.append(link)


def render_docx(document: Document) -> bytes:
    word = WordDocument()
    word.add_heading(document.title, level=0)
    for line in document.status:
        word.add_paragraph(line)
    for section in document.sections:
        word.add_heading(section.title, level=1)
        for text in section.paragraphs:
            word.add_paragraph(text)
        for text in section.bullets:
            word.add_paragraph(text, style="List Bullet")
        for table in section.tables:
            if table.caption:
                word.add_paragraph().add_run(table.caption).italic = True
            grid = word.add_table(rows=1, cols=len(table.columns))
            grid.style = "Table Grid"
            for index, name in enumerate(table.columns):
                cell = grid.rows[0].cells[index]
                cell.text = ""
                cell.paragraphs[0].add_run(name).bold = True
            for row in table.rows:
                cells = grid.add_row().cells
                for index, text in enumerate(row):
                    cells[index].text = text
    word.add_heading("Sources", level=1)
    word.add_paragraph("Each excerpt is quoted exactly as retrieved.")
    for item in document.sources:
        head = word.add_paragraph()
        head.add_run(f"[{item.number}] {item.vendor}, {item.kind}, read {item.retrieved}: ")
        link = safe_url(item.link)
        if link:
            add_hyperlink(head, link, item.url)
        else:
            head.add_run(item.url)
        word.add_paragraph(f"\u201c{item.excerpt}\u201d", style="Quote")
    out = BytesIO()
    word.save(out)
    return out.getvalue()
