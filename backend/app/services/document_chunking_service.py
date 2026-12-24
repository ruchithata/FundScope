import hashlib
import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, FinancialDocument

DEFAULT_CHUNK_SIZE = 500
DEFAULT_OVERLAP = 50
DEFAULT_BATCH_SIZE = 1000
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")


def _next_chunk_end(text: str, start: int, max_end: int) -> int:
    sentence_ends = [
        match.start()
        for match in _SENTENCE_BOUNDARY.finditer(text, start, max_end)
        if match.start() > start
    ]
    if sentence_ends:
        return sentence_ends[-1]

    whitespace_end = text.rfind(" ", start + 1, max_end + 1)
    if whitespace_end > start:
        return whitespace_end
    return max_end


def _next_chunk_start(text: str, end: int, overlap: int) -> int:
    target = max(0, end - overlap)
    if target == 0:
        return 0
    next_word = text.find(" ", target, end)
    if next_word >= 0:
        return next_word + 1
    previous_word = text.rfind(" ", 0, target)
    if previous_word >= 0:
        return previous_word + 1
    return target


def split_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[tuple[str, int, int]]:
    if chunk_size < 1:
        raise ValueError("chunk_size must be greater than zero.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be non-negative and smaller than chunk_size.")
    if not text.strip():
        return []

    chunks: list[tuple[str, int, int]] = []
    start = 0
    while start < len(text):
        while start < len(text) and text[start].isspace():
            start += 1
        if start >= len(text):
            break
        max_end = min(start + chunk_size, len(text))
        end = (
            len(text) if max_end == len(text) else _next_chunk_end(text, start, max_end)
        )
        raw_chunk = text[start:end]
        leading_trim = len(raw_chunk) - len(raw_chunk.lstrip())
        content = raw_chunk.strip()
        actual_start = start + leading_trim
        actual_end = actual_start + len(content)
        if content:
            chunks.append((content, actual_start, actual_end))
        if end >= len(text):
            break
        next_start = _next_chunk_start(text, end, overlap)
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def _chunk_id(document_id: str, chunk_index: int) -> str:
    value = f"fundscope:document-chunk:{document_id}:{chunk_index}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _chunk_metadata(
    document: FinancialDocument,
    chunk_index: int,
    chunk_count: int,
    start_char: int,
    end_char: int,
    chunk_size: int,
    overlap: int,
) -> dict[str, str | int | None]:
    return {
        **document.document_metadata,
        "parent_document_id": document.document_id,
        "chunk_index": chunk_index,
        "chunk_count": chunk_count,
        "start_char": start_char,
        "end_char": end_char,
        "chunk_size": chunk_size,
        "overlap": overlap,
    }


def generate_chunks(
    session: Session,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    if batch_size < 1:
        raise ValueError("batch_size must be greater than zero.")
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("Require chunk_size > overlap >= 0.")

    result = {
        "documents_processed": 0,
        "chunks_created": 0,
        "chunks_updated": 0,
        "chunks_unchanged": 0,
        "chunks_deleted": 0,
    }
    last_document_id = ""
    while True:
        documents = session.scalars(
            select(FinancialDocument)
            .where(FinancialDocument.document_id > last_document_id)
            .order_by(FinancialDocument.document_id)
            .limit(batch_size)
        ).all()
        if not documents:
            break
        result["documents_processed"] += len(documents)
        document_ids = [document.document_id for document in documents]
        existing_by_document: dict[str, list[DocumentChunk]] = {}
        for chunk in session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id.in_(document_ids))
            .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
        ).all():
            existing_by_document.setdefault(chunk.document_id, []).append(chunk)

        for document in documents:
            generated = split_text(document.content, chunk_size, overlap)
            existing = existing_by_document.get(document.document_id, [])
            result["chunks_deleted"] += max(0, len(existing) - len(generated))
            for chunk_index, (content, start_char, end_char) in enumerate(generated):
                values = {
                    "chunk_index": chunk_index,
                    "state_id": document.state_id,
                    "fiscal_year": document.fiscal_year,
                    "budget_head_id": document.budget_head_id,
                    "content": content,
                    "document_metadata": _chunk_metadata(
                        document,
                        chunk_index,
                        len(generated),
                        start_char,
                        end_char,
                        chunk_size,
                        overlap,
                    ),
                    "start_char": start_char,
                    "end_char": end_char,
                }
                if chunk_index < len(existing):
                    chunk = existing[chunk_index]
                    if any(
                        getattr(chunk, field) != value
                        for field, value in values.items()
                    ):
                        for field, value in values.items():
                            setattr(chunk, field, value)
                        chunk.generated_at = datetime.now()
                        result["chunks_updated"] += 1
                    else:
                        result["chunks_unchanged"] += 1
                else:
                    session.add(
                        DocumentChunk(
                            chunk_id=_chunk_id(document.document_id, chunk_index),
                            document_id=document.document_id,
                            generated_at=datetime.now(),
                            **values,
                        )
                    )
                    result["chunks_created"] += 1
            for stale_chunk in existing[len(generated) :]:
                session.delete(stale_chunk)
        last_document_id = documents[-1].document_id
        session.flush()
    return result
