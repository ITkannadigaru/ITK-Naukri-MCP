"""Bounded parsing and exports; uploaded files are never executed."""
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from docx import Document
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

MAX_FILE = 5 * 1024 * 1024
MAX_TEXT = 200_000
MAX_UNCOMPRESSED = 30 * 1024 * 1024


def parse_resume(name: str, data: bytes) -> str:
    if not data or len(data) > MAX_FILE:
        raise ValueError("Resume must be nonempty and at most 5 MiB.")
    suffix = PurePath(name).suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted or len(reader.pages) > 50:
            raise ValueError("Encrypted PDFs and PDFs over 50 pages are not supported.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif suffix == ".docx":
        try:
            with ZipFile(BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) > 2000 or sum(item.file_size for item in entries) > MAX_UNCOMPRESSED:
                    raise ValueError("DOCX expands beyond the allowed limit.")
            doc = Document(BytesIO(data))
            text = "\n".join(p.text for p in doc.paragraphs)
            for table in doc.tables:
                text += "\n" + "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows)
        except BadZipFile as exc:
            raise ValueError("Invalid DOCX file.") from exc
    else:
        raise ValueError("Only PDF and DOCX resumes are supported.")
    text = text.strip()
    if not text or len(text) > MAX_TEXT:
        raise ValueError("No readable text found or document text exceeds the limit.")
    return text


def to_docx(text: str) -> bytes:
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def to_pdf(text: str) -> bytes:
    from reportlab.lib.utils import simpleSplit
    out = BytesIO()
    page = canvas.Canvas(out, pagesize=A4)
    width, height = A4
    y = height - 48
    for paragraph in text.splitlines():
        for line in simpleSplit(paragraph or " ", "Helvetica", 10, width - 96):
            if y < 48:
                page.showPage()
                y = height - 48
            page.setFont("Helvetica", 10)
            page.drawString(48, y, line)
            y -= 14
    page.save()
    return out.getvalue()
