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
from app.services.document_transformation_service import (
    REPORTING_UNIT,
    REPORTING_UNIT_SOURCE_URL,
    _document_id,
    generate_documents,
)
from app.services.ingestion_service import make_record_key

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
    state_name: str = "Karnataka",
    fiscal_year: str = "2023-2024",
    budget_head_name: str = "Education",
    appendix: str = "Appendix-2",
    account: Decimal | None = Decimal(1200),
    revised: Decimal | None = Decimal(1350),
    budget: Decimal | None = Decimal(1500),
) -> SpendingRecord:
    source = session.scalar(select(DataSource))
    if source is None:
        source = DataSource(
            name="RBI e-STATES Database",
            publisher="Reserve Bank of India",
            source_url="https://rbi.org.in/",
            dataset_name="RBI e-STATES Database",
            retrieved_at=datetime(2026, 1, 1),
        )
        session.add(source)
        session.flush()
    state = session.scalar(select(State).where(State.name == state_name))
    if state is None:
        state = State(name=state_name)
        session.add(state)
        session.flush()
    head = session.scalar(
        select(BudgetHead).where(
            BudgetHead.name == budget_head_name,
            BudgetHead.appendix == appendix,
        )
    )
    if head is None:
        head = BudgetHead(name=budget_head_name, appendix=appendix)
        session.add(head)
        session.flush()
    record = SpendingRecord(
        state_id=state.id,
        budget_head_id=head.id,
        source_id=source.id,
        fiscal_year=fiscal_year,
        account=account,
        revised=revised,
        budget=budget,
    )
    record.record_key = make_record_key(
        appendix,
        state_name,
        budget_head_name,
        fiscal_year,
        account,
        revised,
        budget,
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
        "has an Account value of 1200, a Revised estimate of 1350, and a "
        "Budget estimate of 1500. Amounts are reported in ₹ crore."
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
        "reporting_unit": REPORTING_UNIT,
        "reporting_unit_source_url": REPORTING_UNIT_SOURCE_URL,
    }


def test_missing_financial_values_are_explicit_and_preserved(db_session):
    add_record(db_session, account=None, revised=Decimal(0), budget=None)

    generate_documents(db_session)
    document = db_session.scalar(select(FinancialDocument))

    assert "an Account value that was not reported" in document.content
    assert "a Revised estimate of 0" in document.content
    assert "a Budget estimate that was not reported" in document.content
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


def test_generation_processes_multiple_batches_without_duplicates(db_session):
    for index in range(7):
        add_record(
            db_session,
            fiscal_year=f"202{index}-202{index + 1}",
        )

    first = generate_documents(db_session, batch_size=3)
    db_session.commit()
    second = generate_documents(db_session, batch_size=3)

    assert first["records_processed"] == 7
    assert first["documents_created"] == 7
    assert second["documents_created"] == 0
    assert second["documents_unchanged"] == 7
    assert len(db_session.scalars(select(FinancialDocument)).all()) == 7


def test_document_id_uses_stable_record_key_not_database_id():
    first = SpendingRecord(id=11, record_key="a" * 64)
    rebuilt = SpendingRecord(id=98765, record_key="a" * 64)

    assert _document_id(first) == _document_id(rebuilt) == "a" * 64


def test_generation_updates_document_id_when_record_key_changes(db_session):
    record = add_record(db_session)
    generate_documents(db_session)
    db_session.commit()
    document = db_session.scalar(select(FinancialDocument))
    original_id = document.document_id

    record.account = Decimal(1250)
    record.record_key = make_record_key(
        "Appendix-2",
        "Karnataka",
        "Education",
        "2023-2024",
        Decimal(1250),
        Decimal(1350),
        Decimal(1500),
    )
    db_session.flush()
    result = generate_documents(db_session)

    assert result["documents_updated"] == 1
    assert document.document_id == record.record_key
    assert document.document_id != original_id
    assert "Account value of 1250" in document.content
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


def test_document_filters_and_pagination(client, db_session):
    first = add_record(db_session)
    second = add_record(
        db_session,
        state_name="Kerala",
        fiscal_year="2022-2023",
        budget_head_name="Health",
        appendix="Appendix-3",
    )
    third = add_record(
        db_session,
        state_name="Karnataka",
        fiscal_year="2022-2023",
        budget_head_name="Education",
    )
    generate_documents(db_session)
    db_session.commit()

    response = client.get("/api/documents", params={"state_id": first.state_id})
    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert {item["source_record_id"] for item in response.json()["items"]} == {
        first.id,
        third.id,
    }

    response = client.get("/api/documents", params={"fiscal_year": "2022-2023"})
    assert response.status_code == 200
    assert {item["source_record_id"] for item in response.json()["items"]} == {
        second.id,
        third.id,
    }

    response = client.get(
        "/api/documents", params={"budget_head_id": first.budget_head_id}
    )
    assert response.status_code == 200
    assert {item["source_record_id"] for item in response.json()["items"]} == {
        first.id,
        third.id,
    }

    response = client.get(
        "/api/documents",
        params={"fiscal_year": "2022-2023", "budget_head_id": second.budget_head_id},
    )
    assert response.status_code == 200
    assert [item["source_record_id"] for item in response.json()["items"]] == [
        second.id
    ]

    response = client.get("/api/documents", params={"page_size": 1, "page": 2})
    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert response.json()["total_pages"] == 3
    assert len(response.json()["items"]) == 1

    response = client.get("/api/documents", params={"page_size": 1, "page": 99})
    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert response.json()["items"] == []


@pytest.mark.parametrize("failure_stage", ["generation", "commit"])
def test_generation_endpoint_rolls_back_on_failure(monkeypatch, failure_stage):
    from app.api import documents as documents_api

    class FailingSession:
        rollback_called = False

        def commit(self):
            if failure_stage == "commit":
                raise RuntimeError("commit failed")

        def rollback(self):
            self.rollback_called = True

    session = FailingSession()
    if failure_stage == "generation":

        def fail_generation(_session):
            raise RuntimeError("generation failed")

        monkeypatch.setattr(documents_api, "generate_documents", fail_generation)
    else:
        monkeypatch.setattr(
            documents_api,
            "generate_documents",
            lambda _session: {
                "records_processed": 0,
                "documents_created": 0,
                "documents_updated": 0,
                "documents_unchanged": 0,
            },
        )

    with pytest.raises(RuntimeError):
        documents_api.generate_financial_documents(session)
    assert session.rollback_called
