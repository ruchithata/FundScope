from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DataQualityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    source_id: int
    total_records: int
    missing_account: int
    missing_revised: int
    missing_budget: int
    duplicate_records: int
    quality_score: Decimal


class DataSourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    publisher: str
    source_url: str
    dataset_name: str
    retrieved_at: datetime
    methodology: str | None = None


class StateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class FiscalYearResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    fiscal_year: str


class BudgetHeadResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    appendix: str


class SpendingRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    state_id: int
    budget_head_id: int
    source_id: int
    fiscal_year: str
    account: Decimal | None
    revised: Decimal | None
    budget: Decimal | None


class SpendingListResponse(BaseModel):
    items: list[SpendingRecordResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class SpendingSummaryResponse(BaseModel):
    total_records: int
    total_account: Decimal
    total_revised: Decimal
    total_budget: Decimal


class SpendingTrendItem(BaseModel):
    fiscal_year: str
    total_account: Decimal
    total_revised: Decimal
    total_budget: Decimal


class SpendingTrendResponse(BaseModel):
    items: list[SpendingTrendItem]


class SpendingAnomalyItem(BaseModel):
    state_name: str
    budget_head: str
    appendix: str
    fiscal_year: str
    metric: Literal["account", "revised", "budget"]
    value: float
    q1: float
    q3: float
    iqr: float
    lower_bound: float
    upper_bound: float
    sample_size: int
    direction: Literal["high", "low"]
    source_row_count: int = 1


class SpendingAnomalyResponse(BaseModel):
    items: list[SpendingAnomalyItem]
    checked_records: int
    groups_checked: int
    minimum_group_size: int
    method: str
    groups_skipped_small: int = 0
    skipped_missing_values: int = 0
    states_compared: int = 0


class BudgetBreakdownItem(BaseModel):
    budget_head_id: int
    budget_head: str
    appendix: str
    record_count: int
    total_account: Decimal
    total_revised: Decimal
    total_budget: Decimal
    utilization_percent: float | None


class BudgetBreakdownResponse(BaseModel):
    fiscal_year: str
    items: list[BudgetBreakdownItem]


class ErrorResponse(BaseModel):
    detail: str


class IngestionRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    dataset_name: str
    source_file: str
    started_at: datetime
    completed_at: datetime | None
    records_processed: int
    records_succeeded: int
    records_rejected: int
    duplicate_records: int
    status: Literal["running", "completed", "failed"]
    error_message: str | None = None


class IngestionRunRequest(BaseModel):
    source_file: str | None = None
    dataset_name: str = "RBI e-STATES Database"


class DocumentGenerationResponse(BaseModel):
    records_processed: int
    documents_created: int
    documents_updated: int
    documents_unchanged: int


class FinancialDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    document_id: str
    source_record_id: int
    source_id: int
    state_id: int
    budget_head_id: int
    state_name: str
    fiscal_year: str
    appendix: str
    budget_head: str
    account: Decimal | None
    revised: Decimal | None
    budget: Decimal | None
    content: str
    metadata: dict[str, str | int | None] = Field(validation_alias="document_metadata")
    generated_at: datetime


class FinancialDocumentListResponse(BaseModel):
    items: list[FinancialDocumentResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class ChunkGenerationRequest(BaseModel):
    chunk_size: int = Field(default=500, ge=50, le=5000)
    overlap: int = Field(default=50, ge=0, le=4999)


class ChunkGenerationResponse(BaseModel):
    documents_processed: int
    chunks_created: int
    chunks_updated: int
    chunks_unchanged: int
    chunks_deleted: int


class DocumentChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    chunk_id: str
    document_id: str
    chunk_index: int
    state_id: int
    fiscal_year: str
    budget_head_id: int
    content: str
    metadata: dict[str, str | int | None] = Field(validation_alias="document_metadata")
    start_char: int
    end_char: int
    generated_at: datetime


class DocumentChunkListResponse(BaseModel):
    items: list[DocumentChunkResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class HealthResponse(BaseModel):
    status: str
