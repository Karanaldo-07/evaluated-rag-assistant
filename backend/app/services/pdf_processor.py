import re
from typing import Any

import pymupdf as fitz

MAX_PAGES = 120
MAX_CHUNKS = 400


class PdfLimitError(ValueError):
    pass


def clean_text(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    return re.sub(r"[ \t]{2,}", " ", text).replace("\x00", "").strip()


def split_text_with_overlap(text: str, chunk_size: int = 800, chunk_overlap: int = 150) -> list[str]:
    if chunk_size <= 0 or not 0 <= chunk_overlap < chunk_size:
        raise ValueError("Chunk overlap must be smaller than the positive chunk size.")
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            last_space = text.rfind(" ", start, end)
            if last_space > start + max(chunk_size // 2, chunk_overlap):
                end = last_space
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end == len(text):
            break
        start = end - chunk_overlap
    return chunks


def extract_and_chunk_pdf(file_bytes: bytes, chunk_size: int = 800, chunk_overlap: int = 150) -> dict[str, Any]:
    chunks = []
    with fitz.open(stream=file_bytes, filetype="pdf") as document:
        if not document.is_pdf:
            raise PdfLimitError("Choose a valid PDF file.")
        if document.needs_pass:
            raise PdfLimitError("Remove the PDF password before uploading.")
        page_count = len(document)
        if page_count > MAX_PAGES:
            raise PdfLimitError(f"PDFs must be {MAX_PAGES} pages or fewer.")
        for page_number, page in enumerate(document, start=1):
            for content in split_text_with_overlap(clean_text(page.get_text("text")), chunk_size, chunk_overlap):
                if len(chunks) == MAX_CHUNKS:
                    raise PdfLimitError("This PDF has too much text to index. Split it and try again.")
                chunks.append({"page_number": page_number, "chunk_index": len(chunks), "content": content})
    return {"page_count": page_count, "chunks": chunks}
