"""Pull plain text out of a pdf, docx, txt, or md file. Nothing here is executed."""

from io import BytesIO

from docx import Document
from pypdf import PdfReader

from app.documents.chunking import clean_text


def extract_text(suffix: str, data: bytes) -> str:
    """Return cleaned text. A parser error becomes an empty string, not a crash with file bytes."""
    try:
        if suffix == ".pdf":
            raw = _pdf_text(data)
        elif suffix == ".docx":
            raw = _docx_text(data)
        elif suffix in {".txt", ".md"}:
            raw = data.decode("utf-8")
        else:
            raw = ""
    except Exception:
        return ""
    return clean_text(raw)


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages)


def _docx_text(data: bytes) -> str:
    document = Document(BytesIO(data))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)
