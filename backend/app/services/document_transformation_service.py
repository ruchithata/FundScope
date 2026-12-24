import hashlib
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BudgetHead, FinancialDocument, SpendingRecord, State


def _amount_text(value: Decimal | None) -> str:
    return format(value.normalize(), "f") if value is not None else ""


def _financial_phrase(
    field_name: str,
    label: str,
    value: Decimal | None,
) -> str:
    if value is None:
        return f"{label} {field_name} was not reported"
    return f"{label} {field_name} of {_amount_text(value)}"


def build_document_text(
    state_name: str,
    fiscal_year: str,
    budget_head: str,
    account: Decimal | None,
    revised: Decimal | None,
    budget: Decimal | None,
) -> str:
    account_phrase = _financial_phrase("account expenditure", "an", account)
    revised_phrase = _financial_phrase("revised allocation", "a", revised)
    budget_phrase = _financial_phrase("budget allocation", "a", budget)
    return (
        f"For {state_name} in the fiscal year {fiscal_year}, the "
        f"{budget_head} budget head recorded {account_phrase}, "
        f"{revised_phrase}, and {budget_phrase}."
    )


def _document_id(record_id: int) -> str:
    stable_value = f"fundscope:financial-record:{record_id}"
    return hashlib.sha256(stable_value.encode("utf-8")).hexdigest()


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
    }


def generate_documents(session: Session) -> dict[str, int]:
    joined_records = session.execute(
        select(SpendingRecord, State, BudgetHead)
        .join(State, State.id == SpendingRecord.state_id)
        .join(BudgetHead, BudgetHead.id == SpendingRecord.budget_head_id)
        .order_by(SpendingRecord.id)
    ).all()
    existing_documents = {
        document.source_record_id: document
        for document in session.scalars(select(FinancialDocument)).all()
    }
    result = {
        "records_processed": len(joined_records),
        "documents_created": 0,
        "documents_updated": 0,
        "documents_unchanged": 0,
    }

    for record, state, budget_head in joined_records:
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
        document = existing_documents.get(record.id)
        if document is None:
            document = FinancialDocument(
                document_id=_document_id(record.id),
                source_record_id=record.id,
                generated_at=datetime.now(),
                **values,
            )
            session.add(document)
            existing_documents[record.id] = document
            result["documents_created"] += 1
            continue

        if any(getattr(document, key) != value for key, value in values.items()):
            for key, value in values.items():
                setattr(document, key, value)
            document.generated_at = datetime.now()
            result["documents_updated"] += 1
        else:
            result["documents_unchanged"] += 1

    session.flush()
    return result
