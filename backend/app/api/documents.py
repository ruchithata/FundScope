from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.dependencies import get_db
from app.models import FinancialDocument
from app.schemas import (
    DocumentGenerationResponse,
    FinancialDocumentListResponse,
    FinancialDocumentResponse,
)
from app.services.document_transformation_service import generate_documents

router = APIRouter(
    prefix=f"{get_settings().api_prefix}/documents",
    tags=["documents"],
)


@router.post("/generate", response_model=DocumentGenerationResponse)
def generate_financial_documents(db: Session = Depends(get_db)):  # noqa: B008
    try:
        result = generate_documents(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.get("", response_model=FinancialDocumentListResponse)
def list_financial_documents(
    state_id: int | None = Query(default=None, ge=1),
    fiscal_year: str | None = Query(default=None, min_length=9, max_length=20),
    budget_head_id: int | None = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),  # noqa: B008
) -> FinancialDocumentListResponse:
    conditions = []
    if state_id is not None:
        conditions.append(FinancialDocument.state_id == state_id)
    if fiscal_year is not None:
        conditions.append(FinancialDocument.fiscal_year == fiscal_year)
    if budget_head_id is not None:
        conditions.append(FinancialDocument.budget_head_id == budget_head_id)

    total = (
        db.scalar(select(func.count(FinancialDocument.document_id)).where(*conditions))
        or 0
    )
    items = db.scalars(
        select(FinancialDocument)
        .where(*conditions)
        .order_by(FinancialDocument.source_record_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return FinancialDocumentListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size) if total else 0,
    )


@router.get("/{document_id}", response_model=FinancialDocumentResponse)
def get_financial_document(
    document_id: str,
    db: Session = Depends(get_db),  # noqa: B008
) -> FinancialDocumentResponse:
    document = db.get(FinancialDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return FinancialDocumentResponse.model_validate(document)
