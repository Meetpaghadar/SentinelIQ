from uuid import UUID

from sqlalchemy.orm import Session

from sentineliq.contracts import AuthorizationContext
from sentineliq.logging import get_correlation_id
from sentineliq.models import AuditEvent


def record_audit(
    *,
    session: Session,
    authorization: AuthorizationContext,
    action: str,
    outcome: str,
    resource_id: str | None = None,
    details: dict[str, object] | None = None,
) -> AuditEvent:

    correlation_id = get_correlation_id()

    try:
        correlation_id = str(UUID(correlation_id))
    except (ValueError, TypeError, AttributeError):
        correlation_id = "-"

    event = AuditEvent(
        tenant_id=authorization.tenant_id,
        user_id=authorization.user_id,
        action=action,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id,
        details=details or {},
    )

    session.add(event)
    session.flush()

    return event
