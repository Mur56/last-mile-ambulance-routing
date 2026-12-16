"""record a distinct budget reservation for every provider attempt

Revision ID: e4b2c7d9a610
Revises: e4c1b7a92d30
Create Date: 2026-08-02 03:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4b2c7d9a610"
down_revision: str | Sequence[str] | None = "e4c1b7a92d30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "model_budget_ledger",
        sa.Column("attempt_no", sa.Integer(), nullable=True),
    )

    ledger = sa.table(
        "model_budget_ledger",
        sa.column("id", sa.String(length=36)),
        sa.column("invocation_id", sa.String(length=36)),
        sa.column("attempt_no", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = bind.execute(
        sa.select(ledger.c.id, ledger.c.invocation_id).order_by(
            ledger.c.invocation_id, ledger.c.created_at, ledger.c.id
        )
    ).all()
    counters: dict[str, int] = {}
    for row in rows:
        attempt_no = counters.get(row.invocation_id, 0) + 1
        counters[row.invocation_id] = attempt_no
        bind.execute(ledger.update().where(ledger.c.id == row.id).values(attempt_no=attempt_no))

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("model_budget_ledger") as batch_op:
            batch_op.alter_column(
                "attempt_no",
                existing_type=sa.Integer(),
                nullable=False,
            )
            batch_op.create_unique_constraint(
                "uq_budget_invocation_attempt",
                ["invocation_id", "attempt_no"],
            )
    else:
        op.alter_column(
            "model_budget_ledger",
            "attempt_no",
            existing_type=sa.Integer(),
            nullable=False,
        )
        op.create_unique_constraint(
            "uq_budget_invocation_attempt",
            "model_budget_ledger",
            ["invocation_id", "attempt_no"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("model_budget_ledger") as batch_op:
            batch_op.drop_constraint("uq_budget_invocation_attempt", type_="unique")
            batch_op.drop_column("attempt_no")
    else:
        op.drop_constraint("uq_budget_invocation_attempt", "model_budget_ledger", type_="unique")
        op.drop_column("model_budget_ledger", "attempt_no")
