from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.dependencies import get_db
from app.models import DocumentChunk
from app.schemas import DocumentChunkListResponse, DocumentChunkResponse

router = APIRouter(
    prefix=f"{get_settings().api_prefix}/chunks",
    tags=["document chunks"],
)


def get_chunk_page(
    db: Session,
    *,
    document_id: str | None = None,
    state_id: int | None = None,
    fiscal_year: str | None = None,
    budget_head_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> DocumentChunkListResponse:
    conditions = []
    if document_id is not None:
        conditions.append(DocumentChunk.document_id == document_id)
    if state_id is not None:
        conditions.append(DocumentChunk.state_id == state_id)
    if fiscal_year is not None:
        conditions.append(DocumentChunk.fiscal_year == fiscal_year)
    if budget_head_id is not None:
        conditions.append(DocumentChunk.budget_head_id == budget_head_id)

    total = (
        db.scalar(select(func.count(DocumentChunk.chunk_id)).where(*conditions)) or 0
    )
    items = db.scalars(
        select(DocumentChunk)
        .where(*conditions)
        .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DocumentChunkListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size) if total else 0,
    )


@router.get("", response_model=DocumentChunkListResponse)
def list_document_chunks(
    document_id: str | None = None,
    state_id: int | None = Query(default=None, ge=1),
    fiscal_year: str | None = Query(default=None, min_length=9, max_length=20),
    budget_head_id: int | None = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentChunkListResponse:
    return get_chunk_page(
        db,
        document_id=document_id,
        state_id=state_id,
        fiscal_year=fiscal_year,
        budget_head_id=budget_head_id,
        page=page,
        page_size=page_size,
    )


@router.get("/{chunk_id}", response_model=DocumentChunkResponse)
def get_document_chunk(
    chunk_id: str,
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentChunkResponse:
    chunk = db.get(DocumentChunk, chunk_id)
    if chunk is None:
        raise HTTPException(status_code=404, detail="Chunk not found.")
    return DocumentChunkResponse.model_validate(chunk)
