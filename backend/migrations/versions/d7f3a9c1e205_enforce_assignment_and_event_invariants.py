"""enforce assignment/event invariants and fail-closed simulation state

Revision ID: d7f3a9c1e205
Revises: a8e1d4c7b902
Create Date: 2026-08-02 02:10:00.000000
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "d7f3a9c1e205"
down_revision: str | Sequence[str] | None = "a8e1d4c7b902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TERMINAL_PREDICATE = "state NOT IN ('RELEASED', 'CANCELLED', 'HANDOFF_COMPLETE')"
_SQLITE_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def _drop_legacy_assignment_unique(bind: sa.Connection) -> None:
    constraints = sa.inspect(bind).get_unique_constraints("assignments")
    legacy = next(
        (
            item
            for item in constraints
            if tuple(item.get("column_names") or ()) == ("incident_id",)
        ),
        None,
    )
    if legacy is None:
        raise RuntimeError("legacy assignments.incident_id uniqueness was not found")
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(
            "assignments", naming_convention=_SQLITE_NAMING_CONVENTION
        ) as batch_op:
            batch_op.drop_constraint("uq_assignments_incident_id", type_="unique")
        return
    name = legacy.get("name")
    if not isinstance(name, str) or not name:
        raise RuntimeError("legacy assignments.incident_id uniqueness has no usable name")
    op.drop_constraint(name, "assignments", type_="unique")


def _assert_no_active_assignment_duplicates(bind: sa.Connection) -> None:
    for column in ("incident_id", "ambulance_id"):
        duplicate = bind.execute(
            sa.text(
                f"SELECT {column} FROM assignments "  # noqa: S608 - fixed internal identifier
                f"WHERE {_TERMINAL_PREDICATE} "
                f"GROUP BY {column} HAVING COUNT(*) > 1 LIMIT 1"
            )
        ).first()
        if duplicate is not None:
            raise RuntimeError(
                f"cannot enforce active-assignment uniqueness: duplicate {column} exists"
            )


def _reconcile_event_aggregates(bind: sa.Connection) -> None:
    events = sa.table(
        "domain_events",
        sa.column("id", sa.String(length=36)),
        sa.column("incident_id", sa.String(length=36)),
        sa.column("incident_sequence", sa.Integer()),
        sa.column("event_type", sa.String(length=80)),
        sa.column("aggregate_type", sa.String(length=40)),
        sa.column("aggregate_id", sa.String(length=36)),
        sa.column("aggregate_sequence", sa.Integer()),
        sa.column("payload", sa.JSON()),
    )

    # Historical incident events used an optimistic row version, which can be
    # reused by non-incident mutations.  The incident stream sequence is the
    # durable, gap-free aggregate sequence for this aggregate identity.
    bind.execute(
        events.update()
        .where(
            events.c.aggregate_type == "incident",
            events.c.aggregate_id == events.c.incident_id,
        )
        .values(aggregate_sequence=events.c.incident_sequence)
    )

    # Early audio finalization emitted the transcript event under the audio
    # session identity at the same version as audio_finalized.  Rebind it to
    # the transcript that the payload already identifies.
    rows = bind.execute(
        sa.select(events.c.id, events.c.payload).where(
            events.c.event_type == "transcript_finalized",
            events.c.aggregate_type == "audio_session",
        )
    ).all()
    for event_id, payload in rows:
        transcript_id = payload.get("transcript_id") if isinstance(payload, dict) else None
        if not isinstance(transcript_id, str) or not transcript_id:
            raise RuntimeError(
                f"transcript_finalized event {event_id} lacks a valid transcript_id"
            )
        bind.execute(
            events.update()
            .where(events.c.id == event_id)
            .values(
                aggregate_type="operational_transcript",
                aggregate_id=transcript_id,
                aggregate_sequence=1,
            )
        )

    duplicate = bind.execute(
        sa.text(
            "SELECT aggregate_type, aggregate_id, aggregate_sequence "
            "FROM domain_events GROUP BY aggregate_type, aggregate_id, aggregate_sequence "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "cannot enforce aggregate event uniqueness: unreconciled duplicate remains "
            f"for {tuple(duplicate)}"
        )


def _disable_unconfigured_simulation(bind: sa.Connection) -> None:
    state = sa.table(
        "system_state",
        sa.column("key", sa.String(length=64)),
        sa.column("value", sa.JSON()),
        sa.column("version", sa.Integer()),
    )
    row = bind.execute(
        sa.select(state.c.value, state.c.version).where(state.c.key == "simulation")
    ).first()
    if row is None:
        return
    current = dict(row.value) if isinstance(row.value, dict) else {}
    reconciled: dict[str, Any] = current | {
        "running": False,
        "priority_enabled": False,
        "controller_configured": False,
        "traffic_health": "CONTROLLER_NOT_CONFIGURED",
        "disabled_reason": "SIMULATION_CONTROLLER_NOT_CONFIGURED",
    }
    bind.execute(
        state.update()
        .where(state.c.key == "simulation")
        .values(value=reconciled, version=int(row.version) + 1)
    )


def upgrade() -> None:
    bind = op.get_bind()
    _assert_no_active_assignment_duplicates(bind)
    _drop_legacy_assignment_unique(bind)
    op.create_index("ix_assignments_incident_id", "assignments", ["incident_id"], unique=False)
    op.create_index(
        "uq_assignments_active_incident",
        "assignments",
        ["incident_id"],
        unique=True,
        postgresql_where=sa.text(_TERMINAL_PREDICATE),
        sqlite_where=sa.text(_TERMINAL_PREDICATE),
    )
    op.create_index(
        "uq_assignments_active_ambulance",
        "assignments",
        ["ambulance_id"],
        unique=True,
        postgresql_where=sa.text(_TERMINAL_PREDICATE),
        sqlite_where=sa.text(_TERMINAL_PREDICATE),
    )

    _reconcile_event_aggregates(bind)
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("domain_events") as batch_op:
            batch_op.create_unique_constraint(
                "uq_event_aggregate_sequence",
                ["aggregate_type", "aggregate_id", "aggregate_sequence"],
            )
    else:
        op.create_unique_constraint(
            "uq_event_aggregate_sequence",
            "domain_events",
            ["aggregate_type", "aggregate_id", "aggregate_sequence"],
        )

    _disable_unconfigured_simulation(bind)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("domain_events") as batch_op:
            batch_op.drop_constraint("uq_event_aggregate_sequence", type_="unique")
    else:
        op.drop_constraint("uq_event_aggregate_sequence", "domain_events", type_="unique")

    op.drop_index("uq_assignments_active_ambulance", table_name="assignments")
    op.drop_index("uq_assignments_active_incident", table_name="assignments")
    op.drop_index("ix_assignments_incident_id", table_name="assignments")
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("assignments") as batch_op:
            batch_op.create_unique_constraint(
                "uq_assignments_incident_id", ["incident_id"]
            )
    else:
        op.create_unique_constraint(
            "assignments_incident_id_key", "assignments", ["incident_id"]
        )

    # The safety reconciliation is intentionally not reversed: a schema
    # downgrade must never restart a controller or re-enable priority.
