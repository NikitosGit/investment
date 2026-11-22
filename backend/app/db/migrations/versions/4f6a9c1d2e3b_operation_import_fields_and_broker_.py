"""operation import fields and broker aliases

Revision ID: 4f6a9c1d2e3b
Revises: 690d3381668c
Create Date: 2026-11-17 23:45:46.447856
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4f6a9c1d2e3b"
down_revision: str | None = "690d3381668c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("operation", schema=None) as batch_op:
        batch_op.add_column(sa.Column("external_id", sa.String(length=128), nullable=True))
        batch_op.add_column(
            sa.Column(
                "source",
                sa.Enum("MANUAL", "BROKER", name="operationsource", native_enum=False, length=10),
                nullable=False,
                server_default="MANUAL",
            )
        )
        batch_op.create_unique_constraint("uq_operation_external_id", ["external_id"])

    op.create_table(
        "broker_asset_alias",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("broker", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["asset.id"],
            name=op.f("fk_broker_asset_alias_asset_id_asset"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_broker_asset_alias")),
        sa.UniqueConstraint("broker", "code", name="uq_broker_asset_alias_broker_code"),
    )
    op.create_index(
        "ix_broker_asset_alias_asset_id", "broker_asset_alias", ["asset_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_broker_asset_alias_asset_id", table_name="broker_asset_alias")
    op.drop_table("broker_asset_alias")

    with op.batch_alter_table("operation", schema=None) as batch_op:
        batch_op.drop_constraint("uq_operation_external_id", type_="unique")
        batch_op.drop_column("source")
        batch_op.drop_column("external_id")
