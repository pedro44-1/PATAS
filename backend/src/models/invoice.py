import enum

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship

from src.core.database import Base
from src.core.timezones import utc_now


def _enum(enum_cls):
    return Enum(enum_cls, native_enum=False, values_callable=lambda enum: [item.value for item in enum])


class InvoiceStatus(str, enum.Enum):
    DRAFT = "draft"
    SENT = "sent"
    PAID = "paid"
    CANCELLED = "cancelled"


class PaymentMethod(str, enum.Enum):
    CASH = "cash"
    BANK_TRANSFER = "bank-transfer"
    TPA = "tpa"
    OTHER = "other"


class InvoiceDocumentType(str, enum.Enum):
    INVOICE = "FT"
    INVOICE_RECEIPT = "FR"
    CREDIT_NOTE = "NC"
    RECEIPT = "RG"
    RECEIPT_LEGACY = "RC"


RECEIPT_TYPES = frozenset({InvoiceDocumentType.RECEIPT, InvoiceDocumentType.RECEIPT_LEGACY})


class InvoiceLineKind(str, enum.Enum):
    SERVICE = "SERVICE"
    PRODUCT = "PRODUCT"


class AgtDocumentStatus(str, enum.Enum):
    NORMAL = "N"
    CANCELLED = "A"
    CORRECTION = "C"


class AgtCancelReason(str, enum.Enum):
    WRONG_CUSTOMER = "I"
    NOT_SENT = "N"


class AgtStatus(str, enum.Enum):
    DRAFT = "draft"
    PENDING = "pending"
    SUBMITTED = "submitted"
    VALID = "valid"
    INVALID = "invalid"


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True, index=True)
    clinic_id = Column(Integer, ForeignKey("clinics.id"), nullable=False, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), nullable=False, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.id"), nullable=True, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    subtotal = Column(Numeric(14, 2), nullable=False, default=0)
    tax_total = Column(Numeric(14, 2), nullable=False, default=0)
    status = Column(_enum(InvoiceStatus), default=InvoiceStatus.DRAFT)
    currency = Column(String(3), nullable=False, default="AOA")
    description = Column(String(500), nullable=True)
    document_type = Column(_enum(InvoiceDocumentType), nullable=False, default=InvoiceDocumentType.INVOICE)
    series_id = Column(Integer, ForeignKey("fiscal_series.id"), nullable=True, index=True)
    series = Column(String(64), nullable=True)
    sequence_number = Column(Integer, nullable=True)
    document_number = Column(String(80), nullable=True)
    document_status = Column(_enum(AgtDocumentStatus), nullable=False, default=AgtDocumentStatus.NORMAL)
    cancel_reason = Column(_enum(AgtCancelReason), nullable=True)
    rejected_document_no = Column(String(80), nullable=True)
    reference_invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=True, index=True)
    system_entry_date = Column(DateTime, nullable=True)
    document_signature = Column(Text, nullable=True)
    eac_code = Column(String(10), nullable=True)
    agt_status = Column(_enum(AgtStatus), nullable=False, default=AgtStatus.DRAFT)
    agt_submission_id = Column(Integer, ForeignKey("agt_submissions.id"), nullable=True, index=True)
    agt_errors = Column(JSON, nullable=True)
    agt_submitted_at = Column(DateTime, nullable=True)
    agt_validated_at = Column(DateTime, nullable=True)
    payment_method = Column(_enum(PaymentMethod), nullable=True)
    issued_at = Column(DateTime, nullable=True)
    due_at = Column(DateTime, nullable=True)
    paid_at = Column(DateTime, nullable=True)
    issuer_name = Column(String(255), nullable=True)
    issuer_nif = Column(String(30), nullable=True)
    issuer_address = Column(String(500), nullable=True)
    issuer_phone = Column(String(50), nullable=True)
    customer_name = Column(String(255), nullable=True)
    customer_nif = Column(String(30), nullable=True)
    customer_country = Column(String(2), nullable=False, default="AO")
    customer_address = Column(String(500), nullable=True)
    customer_phone = Column(String(50), nullable=True)
    customer_email = Column(String(255), nullable=True)
    reason = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=utc_now)

    clinic = relationship("Clinic", back_populates="invoices")
    owner = relationship("Owner", back_populates="invoices")
    appointment = relationship("Appointment", back_populates="invoice")
    fiscal_series = relationship("FiscalSeries")
    reference_invoice = relationship("Invoice", remote_side=[id])
    agt_submission = relationship("AgtSubmission", back_populates="invoices")
    lines = relationship(
        "InvoiceLine",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceLine.id",
        foreign_keys="InvoiceLine.invoice_id",
    )

    __table_args__ = (
        UniqueConstraint("clinic_id", "document_number", name="uq_invoices_clinic_document_number"),
        Index(
            "uq_invoices_active_appointment",
            "appointment_id",
            unique=True,
            postgresql_where=text("appointment_id IS NOT NULL AND status <> 'cancelled'"),
            sqlite_where=text("appointment_id IS NOT NULL AND status <> 'cancelled'"),
        ),
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    clinic_id = Column(Integer, ForeignKey("clinics.id"), nullable=False, index=True)
    line_number = Column(Integer, nullable=False, default=1)
    description = Column(Text, nullable=False)
    code = Column(String(64), nullable=True)
    kind = Column(_enum(InvoiceLineKind), nullable=False, default=InvoiceLineKind.SERVICE)
    unit = Column(String(12), nullable=False, default="UN")
    quantity = Column(Numeric(12, 3), nullable=False)
    unit_price = Column(Numeric(14, 2), nullable=False)
    unit_price_base = Column(Numeric(14, 2), nullable=False)
    settlement_amount = Column(Numeric(14, 2), nullable=False, default=0)
    tax_type = Column(String(3), nullable=False, default="IVA")
    tax_code = Column(String(10), nullable=False, default="NOR")
    tax_rate = Column(Numeric(5, 2), nullable=False, default=0)
    tax_exemption_code = Column(String(5), nullable=True)
    subtotal = Column(Numeric(14, 2), nullable=False)
    tax_amount = Column(Numeric(14, 2), nullable=False)
    total = Column(Numeric(14, 2), nullable=False)
    reference_line_id = Column(Integer, ForeignKey("invoice_lines.id"), nullable=True)

    invoice = relationship("Invoice", back_populates="lines", foreign_keys=[invoice_id])
    clinic = relationship("Clinic", back_populates="invoice_lines")
    reference_line = relationship("InvoiceLine", remote_side=[id])
