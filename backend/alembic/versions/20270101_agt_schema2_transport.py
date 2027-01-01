"""AGT schema 2 transport: key origin and resumable submission state

Revision ID: 20270101_agt_schema2_transport
Revises: 20261205_agt_einvoicing
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20270101_agt_schema2_transport"
down_revision: Union[str, None] = "20261205_agt_einvoicing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("clinic_fiscal_settings") as batch_op:
        batch_op.add_column(sa.Column("key_source", sa.String(length=10), nullable=True))
    op.execute("UPDATE clinic_fiscal_settings SET key_source = 'generated' WHERE private_key_enc IS NOT NULL")

    with op.batch_alter_table("agt_submissions") as batch_op:
        batch_op.add_column(sa.Column("next_operation", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("send_attempts", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("document_count", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("follows_duplicate", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(sa.Column("error_kind", sa.String(length=10), nullable=True))
    op.execute(
        "UPDATE agt_submissions SET next_operation = 'obterEstado', send_attempts = 1, "
        "next_poll_at = COALESCE(next_poll_at, created_at) "
        "WHERE request_id IS NOT NULL AND completed_at IS NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("agt_submissions") as batch_op:
        for column in ("error_kind", "follows_duplicate", "document_count", "send_attempts", "next_operation"):
            batch_op.drop_column(column)
    with op.batch_alter_table("clinic_fiscal_settings") as batch_op:
        batch_op.drop_column("key_source")
