from uuid import UUID

from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    question: str = Field(
        min_length=1,
        max_length=5000,
    )

    limit: int = Field(
        default=5,
        ge=1,
        le=20,
    )

    remember: bool = False

    conversation_id: UUID | None = None


class CitationResponse(BaseModel):
    number: int

    document_id: UUID
    document_title: str

    document_version_id: UUID
    version_number: int

    page_number: int | None

    chunk_id: UUID
    excerpt: str


class QueryResponse(BaseModel):
    answer: str
    citations: list[CitationResponse]

    conversation_id: UUID | None = None

    context_used: bool = False

    cache_status: str = "bypass"

    request_latency_ms: float | None = None
    total_rag_latency_ms: float | None = None

    dense_latency_ms: float | None = None
    sparse_latency_ms: float | None = None
    fusion_latency_ms: float | None = None
    rerank_latency_ms: float | None = None
    parent_expansion_latency_ms: float | None = None

    final_result_count: int | None = None

    generation_provider: str | None = None
    generation_model: str | None = None
    generation_latency_ms: float | None = None

    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None

    # Execution metadata.
    degraded: bool = False
    degradation_reason: str | None = None

    selected_path: str | None = None
    executed_path: str | None = None

    # Adaptive routing telemetry.
    routing_source: str = "deterministic"

    routing_choice: str | None = None
    routing_confidence: float | None = None
    routing_fallback_reason: str | None = None

    routing_model: str | None = None

    routing_input_tokens: int | None = None
    routing_output_tokens: int | None = None

    routing_latency_ms: float | None = None
    routing_api_calls: int = 0

    # Evidence verification and trust.
    trust_state: str | None = None

    requires_review: bool = False

    verification_reason: str | None = None
    verification_confidence: float | None = None

    verification_api_calls: int = 0
    verification_latency_ms: float = 0.0

    # Corrective retrieval telemetry.
    correction_attempts: int = 0

    correction_recovered: bool = False
    correction_reason: str | None = None


class LoginRequest(BaseModel):
    tenant: str = Field(
        min_length=1,
        max_length=100,
    )

    email: str = Field(
        min_length=3,
        max_length=320,
    )

    password: str = Field(
        min_length=8,
        max_length=128,
    )


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
