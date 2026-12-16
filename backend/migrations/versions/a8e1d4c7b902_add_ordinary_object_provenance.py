"""add ordinary object ETag and adapter provenance

Revision ID: a8e1d4c7b902
Revises: 6f4a2c9d81e7
Create Date: 2026-08-02 01:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8e1d4c7b902"
down_revision: str | Sequence[str] | None = "6f4a2c9d81e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("operational_audio_object_manifests", schema=None) as batch_op:
        batch_op.add_column(sa.Column("etag", sa.String(length=160), nullable=True))
        batch_op.add_column(sa.Column("storage_provenance", sa.JSON(), nullable=True))

    manifest = sa.table(
        "operational_audio_object_manifests",
        sa.column("etag", sa.String(length=160)),
        sa.column("storage_provenance", sa.JSON()),
    )
    op.execute(
        manifest.update().values(
            etag="legacy-unrecorded",
            storage_provenance={
                "adapter": "legacy-local-development",
                "verification": "LEGACY_NOT_RECORDED",
            },
        )
    )

    with op.batch_alter_table("operational_audio_object_manifests", schema=None) as batch_op:
        batch_op.alter_column("etag", existing_type=sa.String(length=160), nullable=False)
        batch_op.alter_column("storage_provenance", existing_type=sa.JSON(), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("operational_audio_object_manifests", schema=None) as batch_op:
        batch_op.drop_column("storage_provenance")
        batch_op.drop_column("etag")
