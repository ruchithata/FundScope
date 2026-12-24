from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.dependencies import get_db
from app.main import app
from app.models import BudgetHead, DataSource, FinancialDocument, SpendingRecord, State
from app.services.document_transformation_service import generate_documents

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def add_record(
    session: Session,
    *,
    account: Decimal | None = Decimal(1200),
    revised: Decimal | None = Decimal(1350),
    budget: Decimal | None = Decimal(1500),
) -> SpendingRecord:
    source = DataSource(
        name="RBI e-STATES Database",
        publisher="Reserve Bank of India",
        source_url="https://rbi.org.in/",
        dataset_name="RBI e-STATES Database",
        retrieved_at=datetime(2026, 1, 1),
    )
    state = State(name="Karnataka")
    head = BudgetHead(name="Education", appendix="Appendix-2")
    session.add_all([source, state, head])
    session.flush()
    record = SpendingRecord(
        state_id=state.id,
        budget_head_id=head.id,
        source_id=source.id,
        fiscal_year="2023-2024",
        account=account,
        revised=revised,
        budget=budget,
    )
    session.add(record)
    session.flush()
    return record


def test_generation_creates_text_document_with_values_and_metadata(db_session):
    record = add_record(db_session)

    result = generate_documents(db_session)
    document = db_session.scalar(select(FinancialDocument))

    assert result == {
        "records_processed": 1,
        "documents_created": 1,
        "documents_updated": 0,
        "documents_unchanged": 0,
    }
    assert document.content == (
        "For Karnataka in the fiscal year 2023-2024, the Education budget head "
        "recorded an account expenditure of 1200, a revised allocation of 1350, "
        "and a budget allocation of 1500."
    )
    assert document.document_id
    assert document.source_record_id == record.id
    assert document.account == Decimal(1200)
    assert document.document_metadata == {
        "spending_record_id": record.id,
        "state_id": record.state_id,
        "budget_head_id": record.budget_head_id,
        "source_id": record.source_id,
        "state": "Karnataka",
        "fiscal_year": "2023-2024",
        "appendix": "Appendix-2",
        "budget_head": "Education",
        "account": "1200",
        "revised": "1350",
        "budget": "1500",
    }


def test_missing_financial_values_are_explicit_and_preserved(db_session):
    add_record(db_session, account=None, revised=Decimal(0), budget=None)

    generate_documents(db_session)
    document = db_session.scalar(select(FinancialDocument))

    assert "account expenditure was not reported" in document.content
    assert "a revised allocation of 0" in document.content
    assert "budget allocation was not reported" in document.content
    assert document.account is None
    assert document.revised == Decimal(0)
    assert document.document_metadata["account"] is None


def test_empty_database_generates_no_documents(db_session):
    result = generate_documents(db_session)

    assert result == {
        "records_processed": 0,
        "documents_created": 0,
        "documents_updated": 0,
        "documents_unchanged": 0,
    }


def test_repeated_generation_does_not_duplicate_documents(db_session):
    add_record(db_session)

    first = generate_documents(db_session)
    db_session.commit()
    second = generate_documents(db_session)

    assert first["documents_created"] == 1
    assert second["documents_created"] == 0
    assert second["documents_unchanged"] == 1
    assert len(db_session.scalars(select(FinancialDocument)).all()) == 1


def test_generation_updates_document_without_changing_its_id(db_session):
    record = add_record(db_session)
    generate_documents(db_session)
    db_session.commit()
    document = db_session.scalar(select(FinancialDocument))
    original_id = document.document_id

    record.account = Decimal(1250)
    db_session.flush()
    result = generate_documents(db_session)

    assert result["documents_updated"] == 1
    assert document.document_id == original_id
    assert "account expenditure of 1250" in document.content
    assert document.document_metadata["account"] == "1250"


def test_generate_list_and_detail_document_endpoints(client, db_session):
    add_record(db_session)

    generated = client.post("/api/documents/generate")
    assert generated.status_code == 200
    assert generated.json()["documents_created"] == 1

    listed = client.get("/api/documents")
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["metadata"]["state"] == "Karnataka"
    assert Decimal(item["account"]) == Decimal(1200)

    detail = client.get(f"/api/documents/{item['document_id']}")
    assert detail.status_code == 200
    assert detail.json()["content"] == item["content"]

    missing = client.get("/api/documents/not-a-document")
    assert missing.status_code == 404
