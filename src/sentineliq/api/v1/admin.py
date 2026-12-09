import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentineliq.audit import record_audit
from sentineliq.auth.dependencies import (
    AuthenticatedUser,
    get_current_user,
)
from sentineliq.auth.permissions import require_permission
from sentineliq.config import get_settings
from sentineliq.db.session import get_db
from sentineliq.models import AuditEvent, Document, DocumentVersion
from sentineliq.querying.cache import answer_cache
from sentineliq.retrieval.access import resolve_access_scope

router = APIRouter(prefix="/api/v1", tags=["governance"])

admin_permission = require_permission("knowledge:admin")


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    classification: str
    source_type: str
    access_policy: str | None
    updated_at: datetime


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    version_number: int
    status: str
    effective_from: datetime | None
    effective_until: datetime | None


class AuditSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    action: str
    resource_id: str | None
    outcome: str
    correlation_id: str
    created_at: datetime
    details: dict[str, object]


class AccessPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: list[str] = Field(default_factory=list, max_length=30)
    permissions: list[str] = Field(default_factory=list, max_length=50)
    attributes: dict[str, str] = Field(default_factory=dict, max_length=20)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal[
        "reviewed",
        "escalated",
        "rejected",
    ]


def authorized_document_ids(
    session: Session,
    user: AuthenticatedUser,
) -> frozenset[UUID]:
    scope = resolve_access_scope(session, user.authorization_context())

    return scope.allowed_document_ids or frozenset()


def get_document(
    session: Session,
    user: AuthenticatedUser,
    document_id: UUID,
) -> Document:

    allowed = authorized_document_ids(session, user)

    document = session.scalar(
        select(Document).where(
            Document.tenant_id == user.tenant_id,
            Document.id == document_id,
            Document.id.in_(allowed),
        )
    )

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document unavailable",
        )

    return document


@router.get("/me")
def me(
    user: AuthenticatedUser = Depends(get_current_user),
) -> dict[str, object]:

    return {
        "user_id": user.user_id,
        "tenant_id": user.tenant_id,
        "roles": sorted(user.roles),
        "permissions": sorted(user.permissions),
    }


@router.get(
    "/admin/documents",
    response_model=list[DocumentSummary],
)
def documents(
    user: AuthenticatedUser = Depends(admin_permission),
    session: Session = Depends(get_db),
) -> list[DocumentSummary]:

    allowed = authorized_document_ids(session, user)

    rows = session.scalars(
        select(Document)
        .where(
            Document.tenant_id == user.tenant_id,
            Document.id.in_(allowed),
        )
        .order_by(Document.title, Document.id)
        .limit(200)
    ).all()

    return [DocumentSummary.model_validate(row) for row in rows]


@router.get(
    "/admin/documents/{document_id}/versions",
    response_model=list[VersionSummary],
)
def versions(
    document_id: UUID,
    user: AuthenticatedUser = Depends(admin_permission),
    session: Session = Depends(get_db),
) -> list[VersionSummary]:

    get_document(session, user, document_id)

    rows = session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_number.desc())
        .limit(200)
    ).all()

    return [VersionSummary.model_validate(row) for row in rows]


@router.post("/admin/versions/{version_id}/revoke")
def revoke_version(
    version_id: UUID,
    user: AuthenticatedUser = Depends(admin_permission),
    session: Session = Depends(get_db),
) -> dict[str, object]:

    allowed = authorized_document_ids(session, user)

    version = session.scalar(
        select(DocumentVersion)
        .join(Document)
        .where(
            DocumentVersion.id == version_id,
            Document.tenant_id == user.tenant_id,
            Document.id.in_(allowed),
        )
        .with_for_update()
    )

    if version is None:
        raise HTTPException(
            status_code=404,
            detail="Version unavailable",
        )

    previous_status = version.status
    version.status = "revoked"

    record_audit(
        session=session,
        authorization=user.authorization_context(),
        action="knowledge.revoke",
        outcome="revoked",
        resource_id=str(version_id),
        details={
            "previous_status": previous_status,
            "document_id": str(version.document_id),
        },
    )

    session.commit()
    answer_cache.clear()

    return {
        "version_id": version_id,
        "status": "revoked",
    }


@router.put("/admin/documents/{document_id}/policy")
def update_policy(
    document_id: UUID,
    request: AccessPolicyRequest,
    user: AuthenticatedUser = Depends(admin_permission),
    session: Session = Depends(get_db),
) -> dict[str, object]:

    document = get_document(session, user, document_id)

    policy = request.model_dump()

    encoded = json.dumps(policy, sort_keys=True)

    if len(encoded) > 10000:
        raise HTTPException(
            status_code=422,
            detail="Access policy exceeds size limit",
        )

    document.access_policy = encoded

    record_audit(
        session=session,
        authorization=user.authorization_context(),
        action="knowledge.policy_update",
        outcome="updated",
        resource_id=str(document_id),
        details={
            "role_count": len(request.roles),
            "permission_count": len(request.permissions),
            "attribute_count": len(request.attributes),
        },
    )

    session.commit()
    answer_cache.clear()

    return {
        "document_id": document_id,
        "status": "updated",
    }


@router.get(
    "/admin/audit-events",
    response_model=list[AuditSummary],
)
def audit_events(
    user: AuthenticatedUser = Depends(admin_permission),
    session: Session = Depends(get_db),
) -> list[AuditSummary]:

    rows = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == user.tenant_id)
        .order_by(
            AuditEvent.created_at.desc(),
            AuditEvent.id,
        )
        .limit(200)
    ).all()

    return [AuditSummary.model_validate(row) for row in rows]


@router.get("/admin/providers")
def providers(
    user: AuthenticatedUser = Depends(admin_permission),
) -> dict[str, object]:

    settings = get_settings()

    return {
        "generation_model": settings.generation_model,
        "embedding_model": settings.embedding_model,
        "decision_model": settings.jev_model,
        "decision_enabled": settings.jev_enabled,
        "cache_enabled": settings.cache_enabled,
        "allow_internal_external_processing": (settings.allow_internal_external_processing),
    }


@router.post("/admin/investigations/{investigation_id}/review")
def review_investigation(
    investigation_id: UUID,
    request: ReviewRequest,
    user: AuthenticatedUser = Depends(admin_permission),
    session: Session = Depends(get_db),
) -> dict[str, object]:

    event = session.scalar(
        select(AuditEvent)
        .where(
            AuditEvent.tenant_id == user.tenant_id,
            AuditEvent.action == "investigation.execute",
            AuditEvent.resource_id == str(investigation_id),
        )
        .limit(1)
    )

    if event is None:
        raise HTTPException(
            status_code=404,
            detail="Investigation unavailable",
        )

    review = record_audit(
        session=session,
        authorization=user.authorization_context(),
        action="investigation.review",
        outcome=request.decision,
        resource_id=str(investigation_id),
        details={"simulated_ticket": True},
    )

    session.commit()

    return {
        "investigation_id": investigation_id,
        "review_status": request.decision,
        "ticket_id": str(review.id),
        "ticket_type": "simulated",
    }
