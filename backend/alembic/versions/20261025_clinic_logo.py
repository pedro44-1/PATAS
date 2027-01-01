"""add clinic logo for printed documents

Revision ID: 20261025_clinic_logo
Revises: 20261025_invoice_amount_numeric
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261025_clinic_logo"
down_revision: Union[str, None] = "20261025_invoice_amount_numeric"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("clinics") as batch_op:
        batch_op.add_column(sa.Column("logo_data_uri", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("clinics") as batch_op:
        batch_op.drop_column("logo_data_uri")
