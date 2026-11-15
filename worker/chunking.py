"""Paragraph-aware text chunking with configurable size and overlap (in characters)."""


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 100) -> list[str]:
    """Split `text` into chunks of at most ~chunk_size characters.

    Paragraphs are packed together; paragraphs longer than chunk_size are hard-split.
    Each chunk after the first starts with the last `overlap` characters of the previous
    one, so a chunk may be up to chunk_size + overlap characters long.
    Returns [] for empty / whitespace-only input.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size")

    units: list[str] = []
    for para in (p.strip() for p in text.replace("\r\n", "\n").split("\n\n")):
        if not para:
            continue
        while len(para) > chunk_size:
            cut = para.rfind(" ", 0, chunk_size)
            cut = cut if cut > chunk_size // 2 else chunk_size
            units.append(para[:cut].strip())
            para = para[cut:].strip()
        if para:
            units.append(para)

    chunks: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n\n{unit}" if current else unit
        if current and len(candidate) > chunk_size:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            current = f"{tail}\n\n{unit}".strip() if tail else unit
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks
