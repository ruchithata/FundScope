"""Persist sentence-aware chunks and inherited metadata."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_add_document_chunks"
down_revision: str | Sequence[str] | None = "0003_add_financial_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "document_chunks",
        sa.Column("chunk_id", sa.String(length=64), nullable=False),
        sa.Column("document_id", sa.String(length=64), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("state_id", sa.Integer(), nullable=False),
        sa.Column("fiscal_year", sa.String(length=20), nullable=False),
        sa.Column("budget_head_id", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["financial_documents.document_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["state_id"], ["states.id"]),
        sa.ForeignKeyConstraint(["budget_head_id"], ["budget_heads.id"]),
        sa.PrimaryKeyConstraint("chunk_id"),
    )
    op.create_index(
        "ix_document_chunks_document_index",
        "document_chunks",
        ["document_id", "chunk_index"],
        unique=True,
    )
    op.create_index(
        "ix_document_chunks_state_year",
        "document_chunks",
        ["state_id", "fiscal_year"],
    )
    op.create_index(
        "ix_document_chunks_budget_head_year",
        "document_chunks",
        ["budget_head_id", "fiscal_year"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_chunks_budget_head_year",
        table_name="document_chunks",
    )
    op.drop_index(
        "ix_document_chunks_state_year",
        table_name="document_chunks",
    )
    op.drop_index(
        "ix_document_chunks_document_index",
        table_name="document_chunks",
    )
    op.drop_table("document_chunks")
