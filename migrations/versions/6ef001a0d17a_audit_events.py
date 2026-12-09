"""Persistent audit events."""

import sqlalchemy as sa
from alembic import op

revision = "6ef001a0d17a"
down_revision = "a4fc786e6d36"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource_id", sa.String(100), nullable=True),
        sa.Column("outcome", sa.String(100), nullable=False),
        sa.Column("correlation_id", sa.String(36), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
    )

    for column in ("tenant_id", "user_id", "action", "created_at"):
        op.create_index(
            f"ix_audit_events_{column}",
            "audit_events",
            [column],
        )


def downgrade() -> None:
    op.drop_table("audit_events")
