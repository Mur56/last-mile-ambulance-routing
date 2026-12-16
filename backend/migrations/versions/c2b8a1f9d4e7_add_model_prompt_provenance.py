"""add model prompt provenance

Revision ID: c2b8a1f9d4e7
Revises: 97862b7cc926
Create Date: 2026-08-01 18:34:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c2b8a1f9d4e7"
down_revision: str | Sequence[str] | None = "97862b7cc926"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_PROMPT_VERSION = "legacy-inline-v0"
_LEGACY_PROMPT_HASH = "0" * 64


def upgrade() -> None:
    with op.batch_alter_table("model_invocations", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "prompt_version",
                sa.String(length=32),
                nullable=False,
                server_default=_LEGACY_PROMPT_VERSION,
            )
        )
        batch_op.add_column(
            sa.Column(
                "prompt_hash",
                sa.String(length=64),
                nullable=False,
                server_default=_LEGACY_PROMPT_HASH,
            )
        )
    with op.batch_alter_table("model_invocations", schema=None) as batch_op:
        batch_op.alter_column("prompt_version", server_default=None)
        batch_op.alter_column("prompt_hash", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("model_invocations", schema=None) as batch_op:
        batch_op.drop_column("prompt_hash")
        batch_op.drop_column("prompt_version")
