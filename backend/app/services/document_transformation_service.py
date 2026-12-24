from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BudgetHead, FinancialDocument, SpendingRecord, State

DEFAULT_BATCH_SIZE = 2000
REPORTING_UNIT = "₹ crore"
REPORTING_UNIT_SOURCE_URL = (
    "https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=23711"
)


def _amount_text(value: Decimal | None) -> str:
    return format(value.normalize(), "f") if value is not None else ""


def _financial_phrase(
    field_name: str,
    label: str,
    value: Decimal | None,
) -> str:
    if value is None:
        return f"{label} {field_name} that was not reported"
    return f"{label} {field_name} of {_amount_text(value)}"


def build_document_text(
    state_name: str,
    fiscal_year: str,
    budget_head: str,
    account: Decimal | None,
    revised: Decimal | None,
    budget: Decimal | None,
) -> str:
    account_phrase = _financial_phrase("Account value", "an", account)
    revised_phrase = _financial_phrase("Revised estimate", "a", revised)
    budget_phrase = _financial_phrase("Budget estimate", "a", budget)
    return (
        f"For {state_name} in the fiscal year {fiscal_year}, the "
        f"{budget_head} budget head has {account_phrase}, "
        f"{revised_phrase}, and {budget_phrase}. "
        f"Amounts are reported in {REPORTING_UNIT}."
    )


def _document_id(record: SpendingRecord) -> str:
    if not record.record_key:
        raise ValueError(
            f"Spending record {record.id} is missing its stable record key."
        )
    return record.record_key


def _metadata(
    record: SpendingRecord,
    state: State,
    budget_head: BudgetHead,
) -> dict[str, str | int | None]:
    return {
        "spending_record_id": record.id,
        "state_id": state.id,
        "budget_head_id": budget_head.id,
        "source_id": record.source_id,
        "state": state.name,
        "fiscal_year": record.fiscal_year,
        "appendix": budget_head.appendix,
        "budget_head": budget_head.name,
        "account": _amount_text(record.account) if record.account is not None else None,
        "revised": _amount_text(record.revised) if record.revised is not None else None,
        "budget": _amount_text(record.budget) if record.budget is not None else None,
        "reporting_unit": REPORTING_UNIT,
        "reporting_unit_source_url": REPORTING_UNIT_SOURCE_URL,
    }


def _record_document(
    session: Session,
    record: SpendingRecord,
    state: State,
    budget_head: BudgetHead,
    existing_document: FinancialDocument | None,
    result: dict[str, int],
) -> None:
    document_id = _document_id(record)
    values = {
        "source_id": record.source_id,
        "state_id": state.id,
        "budget_head_id": budget_head.id,
        "state_name": state.name,
        "fiscal_year": record.fiscal_year,
        "appendix": budget_head.appendix,
        "budget_head": budget_head.name,
        "account": record.account,
        "revised": record.revised,
        "budget": record.budget,
        "content": build_document_text(
            state.name,
            record.fiscal_year,
            budget_head.name,
            record.account,
            record.revised,
            record.budget,
        ),
        "document_metadata": _metadata(record, state, budget_head),
    }

    document = existing_document
    if document is None:
        document = FinancialDocument(
            document_id=document_id,
            source_record_id=record.id,
            generated_at=datetime.now(),
            **values,
        )
        session.add(document)
        result["documents_created"] += 1
    elif document.document_id != document_id or any(
        getattr(document, key) != value for key, value in values.items()
    ):
        document.document_id = document_id
        for key, value in values.items():
            setattr(document, key, value)
        document.generated_at = datetime.now()
        result["documents_updated"] += 1
    else:
        result["documents_unchanged"] += 1


def generate_documents(
    session: Session,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    if batch_size < 1:
        raise ValueError("batch_size must be greater than zero.")

    record_query = (
        select(SpendingRecord, State, BudgetHead)
        .join(State, State.id == SpendingRecord.state_id)
        .join(BudgetHead, BudgetHead.id == SpendingRecord.budget_head_id)
    )
    result = {
        "records_processed": 0,
        "documents_created": 0,
        "documents_updated": 0,
        "documents_unchanged": 0,
    }

    last_record_id = 0
    while True:
        batch = session.execute(
            record_query.where(SpendingRecord.id > last_record_id)
            .order_by(SpendingRecord.id)
            .limit(batch_size)
        ).all()
        if not batch:
            break

        result["records_processed"] += len(batch)
        source_record_ids = [record.id for record, _, _ in batch]
        existing_documents = {
            document.source_record_id: document
            for document in session.scalars(
                select(FinancialDocument).where(
                    FinancialDocument.source_record_id.in_(source_record_ids)
                )
            ).all()
        }
        for record, state, budget_head in batch:
            _record_document(
                session,
                record,
                state,
                budget_head,
                existing_documents.get(record.id),
                result,
            )
        last_record_id = batch[-1][0].id
        session.flush()

    return result
