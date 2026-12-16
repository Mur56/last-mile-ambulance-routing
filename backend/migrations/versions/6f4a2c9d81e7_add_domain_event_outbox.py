"""add transactional domain event outbox

Revision ID: 6f4a2c9d81e7
Revises: c2b8a1f9d4e7
Create Date: 2026-08-02 00:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6f4a2c9d81e7"
down_revision: str | Sequence[str] | None = "c2b8a1f9d4e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("destination", sa.String(length=32), nullable=False),
        sa.Column("envelope", sa.JSON(), nullable=False),
        sa.Column("envelope_sha256", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stream_id", sa.String(length=64), nullable=True),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "destination = 'VALKEY_EVENTS'",
            name="ck_outbox_destination",
        ),
        sa.CheckConstraint(
            "state IN ('PENDING', 'PUBLISHED')",
            name="ck_outbox_delivery_state",
        ),
        sa.ForeignKeyConstraint(["event_id"], ["domain_events.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", name="uq_outbox_event"),
    )
    with op.batch_alter_table("outbox_events", schema=None) as batch_op:
        batch_op.create_index(
            "ix_outbox_pending_due",
            ["state", "next_attempt_at", "created_at"],
            unique=False,
        )
        batch_op.create_index(batch_op.f("ix_outbox_events_state"), ["state"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("outbox_events", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_outbox_events_state"))
        batch_op.drop_index("ix_outbox_pending_due")
    op.drop_table("outbox_events")
