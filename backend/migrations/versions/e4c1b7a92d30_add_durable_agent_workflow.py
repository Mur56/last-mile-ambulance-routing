"""add durable safety-gated agent workflow records

Revision ID: e4c1b7a92d30
Revises: d7f3a9c1e205
Create Date: 2026-08-02 03:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4c1b7a92d30"
down_revision: str | Sequence[str] | None = "d7f3a9c1e205"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_decisions") as batch_op:
        batch_op.add_column(
            sa.Column("safety_allowed", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch_op.add_column(
            sa.Column(
                "safety_policy_version",
                sa.String(length=80),
                server_default="legacy-proposal-only-v0",
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column("safety_reason_codes", sa.JSON(), server_default="[]", nullable=False)
        )
        batch_op.add_column(
            sa.Column(
                "safety_evaluated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column("authorized_command_id", sa.String(length=36), nullable=True)
        )
        batch_op.create_unique_constraint(
            "uq_agent_decisions_authorized_command_id", ["authorized_command_id"]
        )

    op.create_table(
        "workflow_checkpoints",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("thread_id", sa.String(length=36), nullable=False),
        sa.Column("incident_id", sa.String(length=36), nullable=False),
        sa.Column("decision_id", sa.String(length=36), nullable=False),
        sa.Column("owner", sa.String(length=24), nullable=False),
        sa.Column("node", sa.String(length=80), nullable=False),
        sa.Column("incident_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("pending_gate_id", sa.String(length=80), nullable=True),
        sa.Column("last_proposal_key", sa.String(length=80), nullable=True),
        sa.Column("last_command_key", sa.String(length=80), nullable=True),
        sa.Column("failure_codes", sa.JSON(), nullable=False),
        sa.Column("state_sha256", sa.String(length=64), nullable=False),
        sa.Column("resumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["decision_id"], ["agent_decisions.id"]),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("decision_id", name="uq_workflow_checkpoint_decision"),
    )
    op.create_index(
        "ix_workflow_checkpoints_thread_id", "workflow_checkpoints", ["thread_id"]
    )
    op.create_index(
        "ix_workflow_checkpoints_incident_id", "workflow_checkpoints", ["incident_id"]
    )
    op.create_index(
        "ix_workflow_checkpoints_decision_id", "workflow_checkpoints", ["decision_id"]
    )
    op.create_index(
        "ix_workflow_checkpoint_incident_status",
        "workflow_checkpoints",
        ["incident_id", "status"],
    )

    op.create_table(
        "workflow_commands",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("incident_id", sa.String(length=36), nullable=False),
        sa.Column("decision_id", sa.String(length=36), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=36), nullable=False),
        sa.Column("owner", sa.String(length=24), nullable=False),
        sa.Column("command_type", sa.String(length=100), nullable=False),
        sa.Column("idempotency_key", sa.String(length=80), nullable=False),
        sa.Column("expected_incident_version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("human_gate_id", sa.String(length=80), nullable=True),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("safety_policy_version", sa.String(length=80), nullable=False),
        sa.Column("safety_evaluation_sha256", sa.String(length=64), nullable=False),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("authorized_by", sa.String(length=100), nullable=False),
        sa.Column("commit_attempt_count", sa.Integer(), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("committed_by", sa.String(length=100), nullable=True),
        sa.Column("commit_reason", sa.String(length=100), nullable=True),
        sa.Column("resulting_incident_version", sa.Integer(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("failure_code", sa.String(length=100), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('AUTHORIZED', 'RECOVERY_REQUIRED', 'COMMITTED', "
            "'SAFETY_BLOCKED', 'STALE', 'CANCELLED')",
            name="ck_workflow_commands_workflow_command_state",
        ),
        sa.ForeignKeyConstraint(["checkpoint_id"], ["workflow_checkpoints.id"]),
        sa.ForeignKeyConstraint(["decision_id"], ["agent_decisions.id"]),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("decision_id", name="uq_workflow_command_decision"),
        sa.UniqueConstraint("idempotency_key", name="uq_workflow_command_idempotency"),
    )
    op.create_index("ix_workflow_commands_incident_id", "workflow_commands", ["incident_id"])
    op.create_index("ix_workflow_commands_decision_id", "workflow_commands", ["decision_id"])
    op.create_index(
        "ix_workflow_commands_checkpoint_id", "workflow_commands", ["checkpoint_id"]
    )
    op.create_index("ix_workflow_commands_command_type", "workflow_commands", ["command_type"])
    op.create_index("ix_workflow_commands_state", "workflow_commands", ["state"])
    op.create_index(
        "ix_workflow_commands_incident_state", "workflow_commands", ["incident_id", "state"]
    )

    op.create_table(
        "workflow_timers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("incident_id", sa.String(length=36), nullable=False),
        sa.Column("decision_id", sa.String(length=36), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=36), nullable=False),
        sa.Column("command_id", sa.String(length=36), nullable=True),
        sa.Column("timer_type", sa.String(length=48), nullable=False),
        sa.Column("dedupe_key", sa.String(length=100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("fired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('PENDING', 'FIRED', 'CANCELLED')",
            name="ck_workflow_timers_workflow_timer_state",
        ),
        sa.ForeignKeyConstraint(["checkpoint_id"], ["workflow_checkpoints.id"]),
        sa.ForeignKeyConstraint(["command_id"], ["workflow_commands.id"]),
        sa.ForeignKeyConstraint(["decision_id"], ["agent_decisions.id"]),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key", name="uq_workflow_timer_dedupe"),
    )
    op.create_index("ix_workflow_timers_incident_id", "workflow_timers", ["incident_id"])
    op.create_index("ix_workflow_timers_decision_id", "workflow_timers", ["decision_id"])
    op.create_index("ix_workflow_timers_checkpoint_id", "workflow_timers", ["checkpoint_id"])
    op.create_index("ix_workflow_timers_command_id", "workflow_timers", ["command_id"])
    op.create_index("ix_workflow_timers_timer_type", "workflow_timers", ["timer_type"])
    op.create_index("ix_workflow_timers_due_at", "workflow_timers", ["due_at"])
    op.create_index("ix_workflow_timers_state", "workflow_timers", ["state"])
    op.create_index(
        "ix_workflow_timers_due", "workflow_timers", ["state", "due_at"]
    )


def downgrade() -> None:
    op.drop_table("workflow_timers")
    op.drop_table("workflow_commands")
    op.drop_table("workflow_checkpoints")
    with op.batch_alter_table("agent_decisions") as batch_op:
        batch_op.drop_constraint(
            "uq_agent_decisions_authorized_command_id", type_="unique"
        )
        batch_op.drop_column("authorized_command_id")
        batch_op.drop_column("safety_evaluated_at")
        batch_op.drop_column("safety_reason_codes")
        batch_op.drop_column("safety_policy_version")
        batch_op.drop_column("safety_allowed")
