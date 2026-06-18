from pathlib import Path

from pypdf import PdfReader

from app.config import settings


def read_pdfs() -> list[tuple[Path, str]]:
    pdf_dir = Path(settings.pdf_dir)
    pdf_dir.mkdir(parents=True, exist_ok=True)
    docs: list[tuple[Path, str]] = []

    for path in sorted(pdf_dir.glob("*.pdf")):
        reader = PdfReader(str(path))
        pages = []
        for page in reader.pages:
            pages.append(page.extract_text() or "")
        text = "\n".join(pages).strip()
        if text:
            docs.append((path, text))

    return docs


def chunk_text(text: str) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + settings.chunk_size
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(end - settings.chunk_overlap, start + 1)
    return chunks
