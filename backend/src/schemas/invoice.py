from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from src.models.invoice import (
    AgtCancelReason,
    AgtDocumentStatus,
    AgtStatus,
    InvoiceDocumentType,
    InvoiceLineKind,
    InvoiceStatus,
    PaymentMethod,
)

TaxCode = Literal["NOR", "INT", "RED", "ISE"]


class InvoiceLineCreate(BaseModel):
    description: str = Field(..., min_length=1, max_length=500)
    code: str | None = Field(None, max_length=64)
    kind: InvoiceLineKind = InvoiceLineKind.SERVICE
    unit: str = Field("UN", min_length=1, max_length=12)
    quantity: Decimal = Field(Decimal(1), gt=0, decimal_places=3)
    unit_price: Decimal = Field(..., ge=0, decimal_places=2)
    settlement_amount: Decimal = Field(Decimal(0), ge=0, decimal_places=2)
    tax_code: TaxCode | None = None
    tax_exemption_code: str | None = Field(None, pattern=r"^M\d{2}$")


class InvoiceLineResponse(BaseModel):
    id: int
    line_number: int
    description: str
    code: str | None
    kind: InvoiceLineKind
    unit: str
    quantity: Decimal
    unit_price: Decimal
    unit_price_base: Decimal
    settlement_amount: Decimal
    tax_type: str
    tax_code: str
    tax_rate: Decimal
    tax_exemption_code: str | None
    tax_exemption_mention: str | None = None
    subtotal: Decimal
    tax_amount: Decimal
    total: Decimal
    reference_line_id: int | None

    class Config:
        from_attributes = True


class InvoiceCreate(BaseModel):
    owner_id: int
    appointment_id: int | None = None
    description: str | None = Field(None, max_length=500)
    items: list[InvoiceLineCreate] = Field(..., min_length=1, max_length=100)
    document_type: Literal[InvoiceDocumentType.INVOICE, InvoiceDocumentType.INVOICE_RECEIPT] = (
        InvoiceDocumentType.INVOICE
    )
    payment_method: PaymentMethod | None = None
    due_at: datetime | None = None

    @model_validator(mode="after")
    def validate_payment(self):
        if self.document_type == InvoiceDocumentType.INVOICE_RECEIPT and not self.payment_method:
            raise ValueError("O método de pagamento é obrigatório para factura-recibo")
        return self


class InvoiceUpdate(BaseModel):
    status: Literal[InvoiceStatus.CANCELLED] | None = None
    description: str | None = Field(None, max_length=500)
    reason: str | None = Field(None, max_length=255)
    payment_method: PaymentMethod | None = None
    due_at: datetime | None = None
    items: list[InvoiceLineCreate] | None = Field(None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_cancelled_reason(self):
        if self.status == InvoiceStatus.CANCELLED and not self.reason:
            raise ValueError("reason é obrigatório ao descartar um rascunho")
        return self


class InvoiceCancelRequest(BaseModel):
    reason_code: AgtCancelReason
    reason: str = Field(..., min_length=3, max_length=255)


class CreditNoteLine(BaseModel):
    source_line_id: int
    quantity: Decimal = Field(..., gt=0, decimal_places=3)


class CreditNoteCreate(BaseModel):
    reason: str = Field(..., min_length=3, max_length=255)
    lines: list[CreditNoteLine] = Field(..., min_length=1, max_length=100)


class ReceiptCreate(BaseModel):
    payment_method: PaymentMethod


class InvoiceResponse(BaseModel):
    id: int
    clinic_id: int
    owner_id: int
    appointment_id: int | None
    amount: Decimal
    subtotal: Decimal
    tax_total: Decimal
    status: InvoiceStatus
    currency: str
    description: str | None
    document_type: InvoiceDocumentType
    series: str | None
    sequence_number: int | None
    document_number: str | None
    document_status: AgtDocumentStatus
    cancel_reason: AgtCancelReason | None
    rejected_document_no: str | None
    reference_invoice_id: int | None
    system_entry_date: datetime | None
    eac_code: str | None
    agt_status: AgtStatus
    agt_errors: list[dict] | None = None
    agt_submitted_at: datetime | None
    agt_validated_at: datetime | None
    payment_method: PaymentMethod | None
    issued_at: datetime | None
    due_at: datetime | None
    paid_at: datetime | None
    issuer_name: str | None
    issuer_nif: str | None
    issuer_address: str | None
    issuer_phone: str | None
    customer_name: str | None
    customer_nif: str | None
    customer_country: str
    customer_address: str | None
    customer_phone: str | None
    customer_email: str | None
    reason: str | None
    created_at: datetime
    items: list[InvoiceLineResponse] = Field(validation_alias="lines")

    class Config:
        from_attributes = True


class AgtStatusResponse(BaseModel):
    invoice_id: int
    document_number: str | None
    agt_status: AgtStatus
    agt_errors: list[dict] | None
    agt_submitted_at: datetime | None
    agt_validated_at: datetime | None
    request_id: str | None
    result_code: str | None
