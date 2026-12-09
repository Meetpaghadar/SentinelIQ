from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from sentineliq.api.v1.admin import (
    AccessPolicyRequest,
    ReviewRequest,
    get_document,
)
from sentineliq.api.v1.schemas import QueryResponse
from sentineliq.audit import record_audit
from sentineliq.auth.dependencies import AuthenticatedUser
from sentineliq.contracts import AuthorizationContext


def test_audit_record_preserves_identity():
    session = Mock()

    authorization = AuthorizationContext(
        tenant_id=uuid4(),
        user_id=uuid4(),
    )

    event = record_audit(
        session=session,
        authorization=authorization,
        action="knowledge.query",
        outcome="supported",
        details={"cache_status": "hit"},
    )

    assert event.tenant_id == authorization.tenant_id
    assert event.user_id == authorization.user_id
    assert event.action == "knowledge.query"

    session.add.assert_called_once_with(event)
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_policy_schema_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        AccessPolicyRequest.model_validate(
            {
                "ignore_permissions": True,
            }
        )


def test_policy_schema_rejects_invalid_roles():
    with pytest.raises(ValidationError):
        AccessPolicyRequest.model_validate(
            {
                "roles": "admin",
            }
        )


def test_policy_schema_accepts_valid_policy():
    policy = AccessPolicyRequest(
        roles=["admin"],
        permissions=["knowledge:query"],
    )

    assert policy.roles == ["admin"]


def test_review_rejects_arbitrary_actions():
    with pytest.raises(ValidationError):
        ReviewRequest.model_validate(
            {
                "decision": "execute_command",
            }
        )


def test_review_supports_escalation():
    assert ReviewRequest(decision="escalated").decision == "escalated"


def test_missing_document_is_not_disclosed():
    session = Mock()
    session.execute.return_value = []
    session.scalar.return_value = None

    user = AuthenticatedUser(
        user_id=uuid4(),
        tenant_id=uuid4(),
        roles=frozenset(),
        permissions=frozenset({"knowledge:admin"}),
        attributes={},
    )

    with pytest.raises(HTTPException) as exc:
        get_document(session, user, uuid4())

    assert exc.value.status_code == 404


def test_unknown_cost_is_not_fabricated():
    response = QueryResponse(
        answer="Synthetic answer",
        citations=[],
    )

    assert response.cost_usd is None
    assert response.input_tokens is None
    assert response.generation_latency_ms is None
