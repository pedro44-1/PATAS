"""replace Vendas billing with direct AGT electronic invoicing

Revision ID: 20261205_agt_einvoicing
Revises: 20261025_clinic_logo
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261205_agt_einvoicing"
down_revision: Union[str, None] = "20261025_clinic_logo"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


VENDAS_INVOICE_COLUMNS = (
    "document_url",
    "billing_external_id",
    "idempotency_key",
    "quote_id",
    "quote_expires_at",
    "quote_vat_configuration_version",
    "quote_calculation_digest",
    "quote_payable",
    "quote_snapshot",
    "provider_status",
    "provider_mode",
    "sync_attempts",
    "last_sync_error",
    "last_sync_at",
    "issuer_store_external_id",
    "external_reference",
    "sync_status",
)


def upgrade() -> None:
    op.create_table(
        "clinic_fiscal_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), sa.ForeignKey("clinics.id"), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("agt_username", sa.String(length=150), nullable=True),
        sa.Column("agt_password_enc", sa.Text(), nullable=True),
        sa.Column("private_key_enc", sa.Text(), nullable=True),
        sa.Column("public_key_pem", sa.Text(), nullable=True),
        sa.Column("key_generated_at", sa.DateTime(), nullable=True),
        sa.Column("vat_regime", sa.String(length=12), nullable=False, server_default="GERAL"),
        sa.Column("eac_code", sa.String(length=10), nullable=False, server_default="75000"),
        sa.Column("establishment_number", sa.String(length=20), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "fiscal_series",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), sa.ForeignKey("clinics.id"), nullable=False),
        sa.Column("document_type", sa.String(length=2), nullable=False),
        sa.Column("series_code", sa.String(length=64), nullable=False),
        sa.Column("series_year", sa.Integer(), nullable=False),
        sa.Column("contingency", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("establishment_number", sa.String(length=20), nullable=True),
        sa.Column("first_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_number", sa.Integer(), nullable=True),
        sa.Column("next_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=1), nullable=False, server_default="A"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("clinic_id", "series_code", name="uq_fiscal_series_clinic_code"),
    )
    op.create_index("ix_fiscal_series_clinic_id", "fiscal_series", ["clinic_id"])
    op.create_table(
        "agt_submissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), sa.ForeignKey("clinics.id"), nullable=False),
        sa.Column("submission_uuid", sa.String(length=36), nullable=False, unique=True),
        sa.Column("request_id", sa.String(length=100), nullable=True),
        sa.Column("result_code", sa.String(length=4), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_poll_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_agt_submissions_clinic_id", "agt_submissions", ["clinic_id"])

    op.drop_index("uq_invoices_external_reference", table_name="invoices")
    with op.batch_alter_table("invoices") as batch_op:
        batch_op.drop_constraint("uq_invoices_billing_external_id", type_="unique")
        batch_op.drop_constraint("uq_invoices_idempotency_key", type_="unique")
        batch_op.drop_constraint("uq_invoices_quote_id", type_="unique")
        for column in VENDAS_INVOICE_COLUMNS:
            batch_op.drop_column(column)
        batch_op.alter_column(
            "document_number", existing_type=sa.String(length=50), type_=sa.String(length=80)
        )
        batch_op.add_column(sa.Column("series_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("sequence_number", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("document_status", sa.String(length=1), nullable=False, server_default="N"))
        batch_op.add_column(sa.Column("cancel_reason", sa.String(length=1), nullable=True))
        batch_op.add_column(sa.Column("rejected_document_no", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("reference_invoice_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("system_entry_date", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("document_signature", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("eac_code", sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column("agt_status", sa.String(length=9), nullable=False, server_default="draft"))
        batch_op.add_column(sa.Column("agt_submission_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("agt_errors", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("agt_submitted_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("agt_validated_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("customer_country", sa.String(length=2), nullable=False, server_default="AO"))
        batch_op.create_foreign_key("fk_invoices_series_id", "fiscal_series", ["series_id"], ["id"])
        batch_op.create_foreign_key("fk_invoices_reference_invoice_id", "invoices", ["reference_invoice_id"], ["id"])
        batch_op.create_foreign_key("fk_invoices_agt_submission_id", "agt_submissions", ["agt_submission_id"], ["id"])
        batch_op.create_index("ix_invoices_series_id", ["series_id"])
        batch_op.create_index("ix_invoices_reference_invoice_id", ["reference_invoice_id"])
        batch_op.create_index("ix_invoices_agt_submission_id", ["agt_submission_id"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP TYPE IF EXISTS invoicesyncstatus")

    with op.batch_alter_table("invoice_lines") as batch_op:
        batch_op.drop_column("vat_profile_code")
        batch_op.add_column(sa.Column("line_number", sa.Integer(), nullable=False, server_default="1"))
        batch_op.add_column(sa.Column("unit_price_base", sa.Numeric(14, 2), nullable=True))
        batch_op.add_column(sa.Column("settlement_amount", sa.Numeric(14, 2), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("tax_type", sa.String(length=3), nullable=False, server_default="IVA"))
        batch_op.add_column(sa.Column("tax_code", sa.String(length=10), nullable=False, server_default="NOR"))
        batch_op.add_column(sa.Column("tax_exemption_code", sa.String(length=5), nullable=True))
        batch_op.add_column(sa.Column("reference_line_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_invoice_lines_reference_line_id", "invoice_lines", ["reference_line_id"], ["id"]
        )
    op.execute("UPDATE invoice_lines SET unit_price_base = unit_price WHERE unit_price_base IS NULL")
    with op.batch_alter_table("invoice_lines") as batch_op:
        batch_op.alter_column("unit_price_base", existing_type=sa.Numeric(14, 2), nullable=False)

    with op.batch_alter_table("clinics") as batch_op:
        batch_op.drop_column("billing_store_external_id")


def downgrade() -> None:
    with op.batch_alter_table("clinics") as batch_op:
        batch_op.add_column(sa.Column("billing_store_external_id", sa.String(length=100), nullable=True))

    with op.batch_alter_table("invoice_lines") as batch_op:
        batch_op.drop_constraint("fk_invoice_lines_reference_line_id", type_="foreignkey")
        for column in (
            "reference_line_id",
            "tax_exemption_code",
            "tax_code",
            "tax_type",
            "settlement_amount",
            "unit_price_base",
            "line_number",
        ):
            batch_op.drop_column(column)
        batch_op.add_column(sa.Column("vat_profile_code", sa.String(length=80), nullable=True))

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "DO $$ BEGIN CREATE TYPE invoicesyncstatus AS ENUM ('PENDING', 'SYNCED', 'FAILED'); "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
        )
        sync_type = postgresql.ENUM("PENDING", "SYNCED", "FAILED", name="invoicesyncstatus", create_type=False)
    else:
        sync_type = sa.Enum("PENDING", "SYNCED", "FAILED", name="invoicesyncstatus")

    with op.batch_alter_table("invoices") as batch_op:
        batch_op.drop_index("ix_invoices_agt_submission_id")
        batch_op.drop_index("ix_invoices_reference_invoice_id")
        batch_op.drop_index("ix_invoices_series_id")
        batch_op.drop_constraint("fk_invoices_agt_submission_id", type_="foreignkey")
        batch_op.drop_constraint("fk_invoices_reference_invoice_id", type_="foreignkey")
        batch_op.drop_constraint("fk_invoices_series_id", type_="foreignkey")
        for column in (
            "customer_country",
            "agt_validated_at",
            "agt_submitted_at",
            "agt_errors",
            "agt_submission_id",
            "agt_status",
            "eac_code",
            "document_signature",
            "system_entry_date",
            "reference_invoice_id",
            "rejected_document_no",
            "cancel_reason",
            "document_status",
            "sequence_number",
            "series_id",
        ):
            batch_op.drop_column(column)
        batch_op.alter_column(
            "document_number", existing_type=sa.String(length=80), type_=sa.String(length=50)
        )
        batch_op.add_column(sa.Column("document_url", sa.String(length=1000), nullable=True))
        batch_op.add_column(sa.Column("billing_external_id", sa.String(length=150), nullable=True))
        batch_op.add_column(sa.Column("idempotency_key", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("quote_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("quote_expires_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("quote_vat_configuration_version", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("quote_calculation_digest", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("quote_payable", sa.Numeric(14, 2), nullable=True))
        batch_op.add_column(sa.Column("quote_snapshot", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("provider_status", sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column("provider_mode", sa.String(length=30), nullable=True))
        batch_op.add_column(sa.Column("sync_attempts", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("last_sync_error", sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column("last_sync_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("issuer_store_external_id", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("external_reference", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("sync_status", sync_type, nullable=False, server_default="PENDING"))
        batch_op.create_unique_constraint("uq_invoices_billing_external_id", ["billing_external_id"])
        batch_op.create_unique_constraint("uq_invoices_idempotency_key", ["idempotency_key"])
        batch_op.create_unique_constraint("uq_invoices_quote_id", ["quote_id"])
    op.create_index("uq_invoices_external_reference", "invoices", ["external_reference"], unique=True)

    op.drop_index("ix_agt_submissions_clinic_id", table_name="agt_submissions")
    op.drop_table("agt_submissions")
    op.drop_index("ix_fiscal_series_clinic_id", table_name="fiscal_series")
    op.drop_table("fiscal_series")
    op.drop_table("clinic_fiscal_settings")
