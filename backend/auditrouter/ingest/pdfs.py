from __future__ import annotations

import io


def pdf_text(data: bytes, max_pages: int) -> tuple[str, int, bool]:
    """(text, page_count, truncated). Caps pages per preset.index_filters."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = len(reader.pages)
    truncated = pages > max_pages
    chunks = []
    for page in reader.pages[:max_pages]:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            chunks.append("")
    return "\n".join(chunks), pages, truncated
