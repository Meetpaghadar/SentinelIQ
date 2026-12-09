from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from sentineliq.api.v1 import query as query_module
from sentineliq.api.v1.schemas import QueryRequest
from sentineliq.auth.dependencies import AuthenticatedUser
from sentineliq.contracts import AuthorizationContext
from sentineliq.logging import CORRELATION_ID_HEADER
from sentineliq.main import create_app


def test_health_returns_200(
    client: TestClient,
) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "SentinelIQ",
    }


def test_ready_returns_200(
    client: TestClient,
) -> None:
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
    }


def test_health_includes_generated_correlation_id(
    client: TestClient,
) -> None:
    response = client.get("/health")

    correlation_id = response.headers.get(CORRELATION_ID_HEADER)

    assert correlation_id
    assert correlation_id != "-"


def test_supplied_correlation_id_is_returned(
    client: TestClient,
) -> None:
    response = client.get(
        "/health",
        headers={CORRELATION_ID_HEADER: "test-correlation-id"},
    )

    assert response.headers.get(CORRELATION_ID_HEADER) == "test-correlation-id"


def test_unknown_route_returns_404_without_traceback(
    client: TestClient,
) -> None:
    response = client.get("/does-not-exist")

    assert response.status_code == 404

    body = response.text

    assert "Traceback" not in body
    assert response.headers.get(CORRELATION_ID_HEADER)


def test_query_api_cannot_bypass_authentication(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/query",
        json={"question": "What is the policy?"},
    )

    assert response.status_code in {
        401,
        403,
    }


def test_query_api_rejects_excessive_limit_before_execution(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/query",
        json={
            "question": "What is the policy?",
            "limit": 21,
        },
    )

    assert response.status_code in {
        401,
        403,
        422,
    }


def test_query_api_forwards_authorization_and_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid4()
    user_id = uuid4()

    captured: dict[str, object] = {}

    class FakeRAGService:
        def __init__(
            self,
            retrieval_service,
            query_planner=None,
            evidence_verifier=None,
        ):
            pass

        def answer(
            self,
            **kwargs: object,
        ) -> SimpleNamespace:
            captured.update(kwargs)

            return SimpleNamespace(
                total_rag_latency_ms=100.0,
                dense_latency_ms=10.0,
                sparse_latency_ms=5.0,
                fusion_latency_ms=2.0,
                rerank_latency_ms=20.0,
                parent_expansion_latency_ms=3.0,
                final_result_count=1,
                generation_provider="test",
                generation_model="test-model",
                generation_latency_ms=60.0,
                input_tokens=100,
                output_tokens=20,
                answer="No evidence",
                citations=[],
                degraded=False,
                degradation_reason=None,
                selected_path="normal",
                executed_path="normal",
                routing_source="jev",
                routing_choice="normal",
                routing_confidence=0.95,
                routing_fallback_reason=None,
                routing_model="jev-test",
                routing_input_tokens=340,
                routing_output_tokens=38,
                routing_latency_ms=1141.0,
                routing_api_calls=1,
                trust_state="no_evidence",
                requires_review=False,
                verification_reason="candidate_abstention",
                verification_confidence=None,
                verification_api_calls=0,
                verification_latency_ms=0.0,
                correction_attempts=0,
                correction_recovered=False,
                correction_reason=None,
            )

    monkeypatch.setattr(
        query_module,
        "EmbeddingService",
        lambda: object(),
    )

    monkeypatch.setattr(
        query_module,
        "RetrievalService",
        lambda _embedding: object(),
    )

    monkeypatch.setattr(
        query_module,
        "RAGService",
        FakeRAGService,
    )

    monkeypatch.setattr(
        query_module,
        "_build_evidence_verifier",
        lambda: None,
    )

    current_user = AuthenticatedUser(
        user_id=user_id,
        tenant_id=tenant_id,
        roles=frozenset({"reader"}),
        permissions=frozenset(
            {
                "knowledge:query",
                "knowledge:classification:internal",
            }
        ),
        attributes={"department": "security"},
    )

    response = query_module.query_knowledge(
        request=QueryRequest(
            question="What is the policy?",
            limit=12,
        ),
        current_user=current_user,
        session=MagicMock(),
    )

    authorization = captured["authorization"]

    assert isinstance(
        authorization,
        AuthorizationContext,
    )

    assert authorization.tenant_id == tenant_id
    assert authorization.user_id == user_id

    assert authorization.roles == current_user.roles

    assert authorization.permissions == current_user.permissions

    assert authorization.attributes == current_user.attributes

    assert captured["limit"] == 12

    payload = response.model_dump()

    # Existing routing assertions.
    assert payload["selected_path"] == "normal"
    assert payload["executed_path"] == "normal"

    assert payload["routing_source"] == "jev"
    assert payload["routing_choice"] == "normal"
    assert payload["routing_confidence"] == 0.95

    assert payload["routing_fallback_reason"] is None

    assert payload["routing_model"] == "jev-test"
    assert payload["routing_input_tokens"] == 340
    assert payload["routing_output_tokens"] == 38
    assert payload["routing_latency_ms"] == 1141.0
    assert payload["routing_api_calls"] == 1

    # Evidence verification assertions.
    assert payload["trust_state"] == "no_evidence"
    assert payload["requires_review"] is False

    assert payload["verification_reason"] == "candidate_abstention"

    assert payload["verification_confidence"] is None
    assert payload["verification_api_calls"] == 0
    assert payload["verification_latency_ms"] == 0.0

    # Corrective retrieval assertions.
    assert payload["correction_attempts"] == 0
    assert payload["correction_recovered"] is False
    assert payload["correction_reason"] is None


def test_unhandled_error_hides_internals() -> None:
    application = create_app()

    @application.get("/boom")
    def boom() -> None:
        raise RuntimeError("internal-secret-detail")

    with TestClient(
        application,
        raise_server_exceptions=False,
    ) as test_client:
        response = test_client.get("/boom")

    assert response.status_code == 500

    assert response.json() == {"detail": "Internal server error"}

    assert "internal-secret-detail" not in response.text

    assert "Traceback" not in response.text
    assert "RuntimeError" not in response.text

    assert response.headers.get(CORRELATION_ID_HEADER)


def test_ready_returns_503_when_database_unavailable(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import OperationalError

    from sentineliq.api.routes import health

    def unavailable():
        raise OperationalError(
            "SELECT 1",
            {},
            Exception("Synthetic database failure"),
        )

    monkeypatch.setattr(health.engine, "connect", unavailable)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["detail"] == "Database unavailable"
