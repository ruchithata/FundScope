"""Create persisted financial text documents."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_add_financial_documents"
down_revision: str | Sequence[str] | None = "0002_add_ingestion_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "financial_documents",
        sa.Column("document_id", sa.String(length=64), nullable=False),
        sa.Column("source_record_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("state_id", sa.Integer(), nullable=False),
        sa.Column("budget_head_id", sa.Integer(), nullable=False),
        sa.Column("state_name", sa.String(length=100), nullable=False),
        sa.Column("fiscal_year", sa.String(length=20), nullable=False),
        sa.Column("appendix", sa.String(length=50), nullable=False),
        sa.Column("budget_head", sa.String(length=500), nullable=False),
        sa.Column("account", sa.Numeric(), nullable=True),
        sa.Column("revised", sa.Numeric(), nullable=True),
        sa.Column("budget", sa.Numeric(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["spending_records.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.id"]),
        sa.ForeignKeyConstraint(["state_id"], ["states.id"]),
        sa.ForeignKeyConstraint(["budget_head_id"], ["budget_heads.id"]),
        sa.PrimaryKeyConstraint("document_id"),
        sa.UniqueConstraint("source_record_id"),
    )
    op.create_index(
        "ix_financial_documents_state_year",
        "financial_documents",
        ["state_id", "fiscal_year"],
    )
    op.create_index(
        "ix_financial_documents_budget_head_year",
        "financial_documents",
        ["budget_head_id", "fiscal_year"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_financial_documents_budget_head_year",
        table_name="financial_documents",
    )
    op.drop_index(
        "ix_financial_documents_state_year",
        table_name="financial_documents",
    )
    op.drop_table("financial_documents")
