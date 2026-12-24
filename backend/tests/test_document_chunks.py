from datetime import datetime
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.dependencies import get_db
from app.main import app
from app.models import (
    BudgetHead,
    DataSource,
    DocumentChunk,
    FinancialDocument,
    SpendingRecord,
    State,
)
from app.services.document_chunking_service import generate_chunks, split_text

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


def add_document(
    session: Session,
    *,
    state_name: str = "Karnataka",
    fiscal_year: str = "2023-2024",
    budget_head: str = "Education",
    appendix: str = "Appendix-2",
    content: str = "Karnataka education spending was recorded. The budget was revised.",
) -> FinancialDocument:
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
    state = State(name=state_name)
    head = BudgetHead(name=budget_head, appendix=appendix)
    session.add_all([state, head])
    session.flush()
    record = SpendingRecord(
        state_id=state.id,
        budget_head_id=head.id,
        source_id=source.id,
        fiscal_year=fiscal_year,
        record_key=f"{state_name}-{fiscal_year}-{budget_head}",
    )
    session.add(record)
    session.flush()
    document = FinancialDocument(
        document_id=record.record_key,
        source_record_id=record.id,
        source_id=source.id,
        state_id=state.id,
        budget_head_id=head.id,
        state_name=state_name,
        fiscal_year=fiscal_year,
        appendix=appendix,
        budget_head=budget_head,
        account=None,
        revised=None,
        budget=None,
        content=content,
        document_metadata={
            "state": state_name,
            "state_id": state.id,
            "fiscal_year": fiscal_year,
            "appendix": appendix,
            "budget_head": budget_head,
            "reporting_unit": "₹ crore",
        },
        generated_at=datetime(2026, 1, 1),
    )
    session.add(document)
    session.flush()
    return document


def test_split_text_keeps_short_input_in_one_chunk():
    assert split_text("A short financial record.") == [
        ("A short financial record.", 0, 25)
    ]


def test_split_text_prefers_sentence_boundaries_and_overlaps():
    sentences = [
        f"Sentence {index} includes financial details and explanatory text."
        for index in range(1, 9)
    ]
    text = " ".join(sentences)

    chunks = [content for content, _, _ in split_text(text, chunk_size=120, overlap=30)]

    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)
    assert all(chunk.endswith(".") for chunk in chunks)
    assert all(left[-30:].strip() in right for left, right in pairwise(chunks))


@pytest.mark.parametrize(
    ("chunk_size", "overlap"),
    [(0, 0), (50, 50), (50, -1)],
)
def test_split_text_rejects_invalid_sizes(chunk_size, overlap):
    with pytest.raises(ValueError):
        split_text("Any text.", chunk_size=chunk_size, overlap=overlap)


def test_split_text_handles_long_sentence_without_losing_text():
    text = " ".join(f"financial-value-{index}" for index in range(40))

    chunks = [content for content, _, _ in split_text(text, chunk_size=80, overlap=15)]

    assert len(chunks) > 1
    assert all(len(chunk) <= 80 for chunk in chunks)
    for token in text.split():
        assert sum(token in chunk for chunk in chunks) >= 1


def test_generate_chunks_persists_parent_metadata_and_is_idempotent(db_session):
    document = add_document(db_session)

    first = generate_chunks(db_session, chunk_size=35, overlap=8)
    db_session.commit()
    chunks = db_session.scalars(
        select(DocumentChunk).where(DocumentChunk.document_id == document.document_id)
    ).all()
    second = generate_chunks(db_session, chunk_size=35, overlap=8)

    assert first["documents_processed"] == 1
    assert first["chunks_created"] == len(chunks) > 1
    assert second["chunks_created"] == 0
    assert second["chunks_unchanged"] == len(chunks)
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)
    for chunk in chunks:
        assert chunk.document_metadata["state"] == "Karnataka"
        assert chunk.document_metadata["fiscal_year"] == "2023-2024"
        assert chunk.document_metadata["appendix"] == "Appendix-2"
        assert chunk.document_metadata["parent_document_id"] == document.document_id


def test_generation_pages_documents_in_batches(db_session):
    add_document(db_session)
    add_document(
        db_session,
        state_name="Kerala",
        fiscal_year="2022-2023",
        budget_head="Health",
        appendix="Appendix-3",
    )

    result = generate_chunks(db_session, batch_size=1)

    assert result["documents_processed"] == 2
    assert result["chunks_created"] >= 2
    assert (
        len(db_session.scalars(select(DocumentChunk)).all()) == result["chunks_created"]
    )


def test_regeneration_removes_obsolete_chunks(db_session):
    document = add_document(db_session)
    generate_chunks(db_session, chunk_size=30, overlap=5)
    original_count = (
        db_session.scalar(
            select(DocumentChunk.chunk_index)
            .where(DocumentChunk.document_id == document.document_id)
            .order_by(DocumentChunk.chunk_index.desc())
            .limit(1)
        )
        + 1
    )
    document.content = "A short replacement sentence."
    db_session.flush()

    result = generate_chunks(db_session, chunk_size=500, overlap=50)
    chunks = db_session.scalars(
        select(DocumentChunk).where(DocumentChunk.document_id == document.document_id)
    ).all()

    assert original_count > 1
    assert result["chunks_deleted"] == original_count - 1
    assert len(chunks) == 1
    assert chunks[0].content == document.content


def test_empty_database_generates_zero_chunks(db_session):
    assert generate_chunks(db_session) == {
        "documents_processed": 0,
        "chunks_created": 0,
        "chunks_updated": 0,
        "chunks_unchanged": 0,
        "chunks_deleted": 0,
    }


def test_chunk_api_generation_filters_pagination_and_detail(client, db_session):
    first = add_document(db_session)
    second = add_document(
        db_session,
        state_name="Kerala",
        fiscal_year="2022-2023",
        budget_head="Health",
        appendix="Appendix-3",
    )
    generated = client.post(
        "/api/documents/chunks/generate",
        json={"chunk_size": 60, "overlap": 10},
    )
    assert generated.status_code == 200

    listed = client.get(
        "/api/chunks",
        params={"state_id": first.state_id, "page_size": 1, "page": 1},
    )
    assert listed.status_code == 200
    page = listed.json()
    assert page["total"] >= 1
    assert len(page["items"]) == 1
    chunk = page["items"][0]
    assert chunk["metadata"]["state"] == "Karnataka"
    assert chunk["metadata"]["parent_document_id"] == first.document_id

    filtered = client.get(
        "/api/chunks",
        params={
            "state_id": first.state_id,
            "fiscal_year": first.fiscal_year,
            "budget_head_id": first.budget_head_id,
        },
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] >= 1

    by_parent = client.get(f"/api/documents/{second.document_id}/chunks")
    assert by_parent.status_code == 200
    assert by_parent.json()["total"] >= 1
    assert all(
        item["document_id"] == second.document_id for item in by_parent.json()["items"]
    )

    detail = client.get(f"/api/chunks/{chunk['chunk_id']}")
    assert detail.status_code == 200
    assert detail.json()["content"] == chunk["content"]
    assert client.get("/api/chunks/missing").status_code == 404

    empty_page = client.get("/api/chunks", params={"page": 999, "page_size": 1})
    assert empty_page.status_code == 200
    assert empty_page.json()["items"] == []
    assert empty_page.json()["total_pages"] > 0

    default_generation = client.post("/api/documents/chunks/generate")
    assert default_generation.status_code == 200
