import json
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
from threading import RLock
from time import monotonic
from uuid import UUID

from sqlalchemy import Text, cast, func, literal, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from sentineliq.api.v1.schemas import QueryResponse
from sentineliq.config import get_settings
from sentineliq.contracts import AuthorizationContext
from sentineliq.contracts.query import QueryIntent
from sentineliq.models import (
    Chunk,
    Document,
    DocumentVersion,
    ParentChunk,
    Section,
)
from sentineliq.querying.analyzer import QueryAnalyzer
from sentineliq.querying.security import SecurityGuard
from sentineliq.retrieval.access import (
    build_access_predicates,
    build_version_predicates,
    resolve_access_scope,
)

CACHE_POLICY_VERSION = "exact-public-v3"
MAX_CACHE_ENTRIES = 128
CACHE_TTL_SECONDS = 300
MAX_CACHE_VERSIONS = 2000
MAX_CACHE_DERIVED_ROWS = 20000


def fingerprint(value: object) -> str:
    return sha256(
        json.dumps(
            value,
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class CacheEntry:
    response_json: str
    expires_at: float


class AnswerCache:
    def __init__(
        self,
        max_entries: int = MAX_CACHE_ENTRIES,
        ttl_seconds: float = CACHE_TTL_SECONDS,
    ) -> None:

        if max_entries < 1 or ttl_seconds <= 0:
            raise ValueError("Invalid cache configuration")

        self._max_entries = max_entries
        self._ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, CacheEntry] = OrderedDict()
        self._lock = RLock()

    def get(self, key: str) -> QueryResponse | None:
        with self._lock:
            entry = self._entries.get(key)

            if entry is None:
                return None

            if monotonic() >= entry.expires_at:
                del self._entries[key]
                return None

            self._entries.move_to_end(key)

            return QueryResponse.model_validate_json(entry.response_json).model_copy(
                update={
                    "cache_status": "hit",
                    "request_latency_ms": None,
                    "total_rag_latency_ms": None,
                    "dense_latency_ms": None,
                    "sparse_latency_ms": None,
                    "fusion_latency_ms": None,
                    "rerank_latency_ms": None,
                    "parent_expansion_latency_ms": None,
                    "generation_latency_ms": None,
                    "generation_provider": None,
                    "generation_model": None,
                    "input_tokens": None,
                    "output_tokens": None,
                    "cost_usd": None,
                    "routing_source": "cache",
                    "routing_api_calls": 0,
                    "routing_input_tokens": None,
                    "routing_output_tokens": None,
                    "routing_latency_ms": 0.0,
                    "verification_api_calls": 0,
                    "verification_latency_ms": 0.0,
                    "correction_attempts": 0,
                    "correction_recovered": False,
                    "correction_reason": None,
                }
            )

    def put(self, key: str, response: QueryResponse) -> bool:
        if not response_is_cacheable(response):
            return False

        with self._lock:
            self._entries[key] = CacheEntry(
                response_json=response.model_dump_json(),
                expires_at=monotonic() + self._ttl_seconds,
            )

            self._entries.move_to_end(key)

            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

        return True

    def discard(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


def question_is_cacheable(question: str) -> bool:
    if not question.strip():
        return False

    if SecurityGuard.inspect_text(question).blocked:
        return False

    analysis = QueryAnalyzer().analyze(question)

    return (
        analysis.intent is QueryIntent.FACTUAL
        and not analysis.temporal_intent
        and not analysis.relationship_intent
        and not analysis.structured_data_intent
        and not analysis.security_signals
    )


def response_is_cacheable(response: QueryResponse) -> bool:
    return (
        response.trust_state == "supported"
        and not response.degraded
        and not response.requires_review
        and response.selected_path == "normal"
        and response.executed_path == "normal"
        and response.routing_choice in {None, "normal"}
        and response.verification_reason == "semantic_verification"
        and response.verification_confidence is not None
        and response.verification_confidence >= 0.8
        and response.correction_attempts == 0
        and response.conversation_id is None
        and bool(response.citations)
    )


def derived_fingerprint(
    session: Session,
    version_ids: tuple[UUID, ...],
) -> str | None:

    if not version_ids:
        return None

    digests = []

    for model in (Section, ParentChunk, Chunk):
        table = model.__table__

        # Hash actual row data, including content, metadata
        # and embeddings, rather than trusting stored hashes.
        row_hash = func.encode(
            func.sha256(
                func.convert_to(
                    cast(
                        func.row_to_json(table.table_valued()),
                        Text,
                    ),
                    "UTF8",
                )
            ),
            "hex",
        )

        bounded = (
            select(
                table.c.id,
                row_hash.label("row_hash"),
            )
            .where(table.c.document_version_id.in_(version_ids))
            .order_by(table.c.id)
            .limit(MAX_CACHE_DERIVED_ROWS + 1)
            .subquery()
        )

        aggregate = func.coalesce(
            func.string_agg(
                bounded.c.row_hash,
                aggregate_order_by(
                    literal(""),
                    bounded.c.id,
                ),
            ),
            "",
        )

        statement = select(
            func.count(),
            func.encode(
                func.sha256(func.convert_to(aggregate, "UTF8")),
                "hex",
            ),
        )

        count, digest = session.execute(statement).one()

        if count > MAX_CACHE_DERIVED_ROWS:
            return None

        digests.append((table.name, count, digest))

    return fingerprint(digests)


def build_cache_key(
    *,
    session: Session,
    authorization: AuthorizationContext,
    question: str,
    limit: int,
) -> str | None:

    settings = get_settings()

    if not settings.cache_enabled or not settings.jev_enabled:
        return None

    if not authorization.has_permission("knowledge:query"):
        return None

    if not question_is_cacheable(question):
        return None

    scope = resolve_access_scope(session, authorization)

    if not scope.policies_resolved or not scope.allowed_document_ids:
        return None

    statement = (
        select(
            Document.id,
            Document.title,
            Document.classification,
            Document.access_policy,
            Document.updated_at,
            DocumentVersion.id,
            DocumentVersion.version_number,
            DocumentVersion.content_hash,
            DocumentVersion.status,
            DocumentVersion.effective_from,
            DocumentVersion.effective_until,
            DocumentVersion.parser_version,
            DocumentVersion.embedding_version,
            DocumentVersion.updated_at,
        )
        .join(
            DocumentVersion,
            DocumentVersion.document_id == Document.id,
        )
        .where(
            *build_access_predicates(scope),
            *build_version_predicates(scope),
        )
        .order_by(Document.id, DocumentVersion.id)
        .limit(MAX_CACHE_VERSIONS + 1)
    )

    rows = session.execute(statement).all()

    if not rows or len(rows) > MAX_CACHE_VERSIONS:
        return None

    if any(row[2] != "public" for row in rows):
        return None

    derived = derived_fingerprint(
        session,
        tuple(row[5] for row in rows),
    )

    if derived is None:
        return None

    return fingerprint(
        {
            "policy": CACHE_POLICY_VERSION,
            "tenant": authorization.tenant_id,
            "user": authorization.user_id,
            "roles": sorted(authorization.roles),
            "permissions": sorted(authorization.permissions),
            "attributes": dict(authorization.attributes),
            "question": question,
            "limit": limit,
            "knowledge": [tuple(row) for row in rows],
            "derived": derived,
            "configuration": {
                "generation_model": settings.generation_model,
                "embedding_model": settings.embedding_model,
                "jev_model": settings.jev_model,
                "jev_min_route_confidence": settings.jev_min_route_confidence,
                "retrieval_min_similarity": settings.retrieval_min_similarity,
                "allow_internal": settings.allow_internal_external_processing,
            },
        }
    )


answer_cache = AnswerCache()
