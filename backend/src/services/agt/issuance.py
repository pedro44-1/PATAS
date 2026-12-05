from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.core.timezones import local_datetime, utc_now
from src.models.clinic import Clinic
from src.models.fiscal import ClinicFiscalSettings, VatRegime
from src.models.invoice import (
    AgtCancelReason,
    AgtDocumentStatus,
    AgtStatus,
    Invoice,
    InvoiceDocumentType,
    InvoiceLine,
    InvoiceStatus,
    PaymentMethod,
)
from src.models.owner import Owner
from src.services.agt.client import AgtCredentials
from src.services.agt.keys import FiscalKeyError, decrypt_secret, load_issuer_key
from src.services.agt.payload import sign_document
from src.services.agt.series import allocate_number
from src.services.agt.tax import LineAmounts, compute_line, compute_totals, money, resolve_line_tax

CORRECTION_SUPERSEDED_REASON = "Rejeitado pela AGT; substituído por documento de correcção"


class IssuanceError(Exception):
    def __init__(self, detail: str, status_code: int = 409):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class FiscalConfigError(IssuanceError):
    pass


@dataclass
class FiscalContext:
    clinic: Clinic
    fiscal: ClinicFiscalSettings
    issuer_key: RSAPrivateKey

    @property
    def tax_registration_number(self) -> str:
        return self.clinic.nif

    @property
    def credentials(self) -> AgtCredentials:
        return agt_credentials(self.fiscal)


def get_fiscal_settings(db: Session, clinic_id: int) -> ClinicFiscalSettings | None:
    return db.query(ClinicFiscalSettings).filter(ClinicFiscalSettings.clinic_id == clinic_id).first()


def agt_credentials(fiscal: ClinicFiscalSettings) -> AgtCredentials:
    password = decrypt_secret(fiscal.agt_password_enc) if fiscal.agt_password_enc else None
    return AgtCredentials(fiscal.agt_username, password)


def vat_regime(db: Session, clinic_id: int) -> str:
    fiscal = get_fiscal_settings(db, clinic_id)
    return (fiscal.vat_regime if fiscal else VatRegime.GENERAL).value


def load_fiscal_context(db: Session, clinic_id: int, *, require_enabled: bool = True) -> FiscalContext:
    clinic = db.query(Clinic).filter(Clinic.id == clinic_id).first()
    fiscal = get_fiscal_settings(db, clinic_id)
    if fiscal is None:
        raise FiscalConfigError(
            "A facturação electrónica não está configurada. Configure os dados fiscais da clínica."
        )
    if require_enabled and not fiscal.enabled:
        raise FiscalConfigError("A facturação electrónica AGT está desactivada para esta clínica.")
    if not fiscal.private_key_enc:
        raise FiscalConfigError("Gere a chave de assinatura fiscal da clínica antes de emitir documentos.")
    if clinic is None or not clinic.nif:
        raise FiscalConfigError("Configure o NIF da clínica antes de emitir documentos fiscais.")
    try:
        issuer_key = load_issuer_key(fiscal.private_key_enc)
    except FiscalKeyError as exc:
        raise FiscalConfigError(str(exc)) from exc
    return FiscalContext(clinic=clinic, fiscal=fiscal, issuer_key=issuer_key)


def _line_amounts(line: InvoiceLine) -> LineAmounts:
    return LineAmounts(line.unit_price_base, line.subtotal, line.tax_amount, line.total)


def recalculate(invoice: Invoice) -> None:
    totals = compute_totals([_line_amounts(line) for line in invoice.lines])
    invoice.subtotal = totals.net_total
    invoice.tax_total = totals.tax_payable
    invoice.amount = totals.gross_total


def _apply_tax(line: InvoiceLine, regime: str) -> None:
    tax = resolve_line_tax(regime, line.tax_code, line.tax_exemption_code)
    amounts = compute_line(line.quantity, line.unit_price, tax.tax_rate, line.settlement_amount or Decimal(0))
    line.tax_type = tax.tax_type
    line.tax_code = tax.tax_code
    line.tax_rate = tax.tax_rate
    line.tax_exemption_code = tax.tax_exemption_code
    line.unit_price_base = amounts.unit_price_base
    line.subtotal = amounts.subtotal
    line.tax_amount = amounts.tax_amount
    line.total = amounts.total


def replace_lines(invoice: Invoice, clinic_id: int, regime: str, items) -> None:
    new_lines = []
    for number, item in enumerate(items, start=1):
        line = InvoiceLine(
            clinic_id=clinic_id,
            line_number=number,
            description=item.description,
            code=item.code,
            kind=item.kind,
            unit=item.unit,
            quantity=item.quantity,
            unit_price=money(item.unit_price),
            settlement_amount=money(item.settlement_amount),
            tax_code=item.tax_code,
            tax_exemption_code=item.tax_exemption_code,
        )
        _apply_tax(line, regime)
        new_lines.append(line)
    invoice.lines[:] = new_lines
    recalculate(invoice)


def _allocate(db: Session, invoice: Invoice, now: datetime):
    return allocate_number(db, invoice.clinic_id, invoice.document_type.value, local_datetime(now).year)


def _issue(db: Session, invoice: Invoice, ctx: FiscalContext, now: datetime, allocation=None) -> None:
    series, number = allocation or _allocate(db, invoice, now)
    invoice.series_id = series.id
    invoice.series = series.series_code
    invoice.sequence_number = number
    invoice.document_number = f"{invoice.document_type.value} {series.series_code}/{number}"
    invoice.system_entry_date = now
    invoice.issued_at = now
    invoice.eac_code = ctx.fiscal.eac_code
    invoice.issuer_name = ctx.clinic.name
    invoice.issuer_nif = ctx.clinic.nif
    invoice.issuer_address = ctx.clinic.address
    invoice.issuer_phone = ctx.clinic.phone
    invoice.customer_country = invoice.customer_country or "AO"
    invoice.document_signature = sign_document(invoice, ctx.issuer_key)
    invoice.agt_status = AgtStatus.PENDING
    invoice.agt_errors = None
    invoice.agt_submission_id = None
    invoice.agt_submitted_at = None
    invoice.agt_validated_at = None


def _copy_customer(target: Invoice, source: Invoice) -> None:
    target.customer_name = source.customer_name
    target.customer_nif = source.customer_nif
    target.customer_country = source.customer_country or "AO"
    target.customer_address = source.customer_address
    target.customer_phone = source.customer_phone
    target.customer_email = source.customer_email


def _is_issued(invoice: Invoice) -> bool:
    return bool(invoice.document_number) and invoice.status != InvoiceStatus.DRAFT


def _active_dependents(db: Session, source: Invoice, document_type: InvoiceDocumentType) -> list[Invoice]:
    return (
        db.query(Invoice)
        .filter(
            Invoice.clinic_id == source.clinic_id,
            Invoice.reference_invoice_id == source.id,
            Invoice.document_type == document_type,
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .order_by(Invoice.id)
        .all()
    )


def _mark_receipt_source_unpaid(db: Session, receipt: Invoice) -> None:
    source = receipt.reference_invoice
    if source is not None and source.status == InvoiceStatus.PAID and source.document_type == InvoiceDocumentType.INVOICE:
        source.status = InvoiceStatus.SENT
        source.paid_at = None


def issue_draft(db: Session, invoice: Invoice, *, now: datetime | None = None) -> Invoice:
    if invoice.status != InvoiceStatus.DRAFT or invoice.document_number:
        raise IssuanceError("Apenas rascunhos podem ser emitidos")
    if not invoice.lines and invoice.document_type != InvoiceDocumentType.RECEIPT:
        raise IssuanceError("O documento não tem linhas", 422)
    if invoice.document_type == InvoiceDocumentType.INVOICE_RECEIPT and not invoice.payment_method:
        raise IssuanceError("O método de pagamento é obrigatório para factura-recibo", 422)
    ctx = load_fiscal_context(db, invoice.clinic_id)
    now = now or utc_now()
    if invoice.document_type in {InvoiceDocumentType.INVOICE, InvoiceDocumentType.INVOICE_RECEIPT}:
        owner = db.query(Owner).filter(Owner.id == invoice.owner_id, Owner.clinic_id == invoice.clinic_id).first()
        if owner is None or owner.archived_at is not None:
            raise IssuanceError("O dono está arquivado e não pode ser faturado")
        if invoice.appointment is not None:
            from src.services.appointment_lifecycle import ensure_active_subject

            ensure_active_subject(invoice.appointment)
        regime = ctx.fiscal.vat_regime.value
        retaxed = []
        for line in invoice.lines:
            tax = resolve_line_tax(regime, line.tax_code, line.tax_exemption_code)
            retaxed.append((line, tax, compute_line(line.quantity, line.unit_price, tax.tax_rate, line.settlement_amount or 0)))
        receipt_source = None
    else:
        retaxed = []
        receipt_source = invoice.reference_invoice if invoice.document_type == InvoiceDocumentType.RECEIPT else None
        if receipt_source is not None and receipt_source.status != InvoiceStatus.SENT:
            raise IssuanceError("O documento de origem já não está pendente de pagamento")
        owner = None

    allocation = _allocate(db, invoice, now)
    for line, tax, amounts in retaxed:
        line.tax_type = tax.tax_type
        line.tax_code = tax.tax_code
        line.tax_rate = tax.tax_rate
        line.tax_exemption_code = tax.tax_exemption_code
        line.unit_price_base = amounts.unit_price_base
        line.subtotal = amounts.subtotal
        line.tax_amount = amounts.tax_amount
        line.total = amounts.total
    if retaxed:
        recalculate(invoice)
    if owner is not None:
        invoice.customer_name = owner.name
        invoice.customer_nif = owner.nif or None
        invoice.customer_address = owner.address
        invoice.customer_phone = owner.phone
        invoice.customer_email = owner.email
    _issue(db, invoice, ctx, now, allocation)
    if invoice.document_type in {InvoiceDocumentType.INVOICE_RECEIPT, InvoiceDocumentType.RECEIPT}:
        invoice.status = InvoiceStatus.PAID
        invoice.paid_at = now
    else:
        invoice.status = InvoiceStatus.SENT
    if receipt_source is not None:
        receipt_source.status = InvoiceStatus.PAID
        receipt_source.paid_at = now
    return invoice


def credited_quantity(db: Session, line: InvoiceLine) -> Decimal:
    total = (
        db.query(func.coalesce(func.sum(InvoiceLine.quantity), 0))
        .join(Invoice, InvoiceLine.invoice_id == Invoice.id)
        .filter(
            InvoiceLine.reference_line_id == line.id,
            Invoice.document_type == InvoiceDocumentType.CREDIT_NOTE,
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .scalar()
    )
    return Decimal(str(total or 0))


def _ensure_valid_source(source: Invoice, allowed: set[InvoiceDocumentType], label: str) -> None:
    if source.document_type not in allowed or not _is_issued(source):
        raise IssuanceError(f"{label} só pode ser emitido sobre um documento emitido do tipo adequado")
    if source.status == InvoiceStatus.CANCELLED:
        raise IssuanceError("O documento de origem está anulado")
    if source.agt_status == AgtStatus.INVALID:
        raise IssuanceError("O documento de origem foi rejeitado pela AGT; emita primeiro a correcção")


def create_credit_note(db: Session, source: Invoice, reason: str, lines, *, now: datetime | None = None) -> Invoice:
    _ensure_valid_source(
        source, {InvoiceDocumentType.INVOICE, InvoiceDocumentType.INVOICE_RECEIPT}, "A nota de crédito"
    )
    ctx = load_fiscal_context(db, source.clinic_id)
    now = now or utc_now()
    source_lines = {line.id: line for line in source.lines}
    requested: dict[int, Decimal] = {}
    for item in lines:
        if item.source_line_id not in source_lines:
            raise IssuanceError("A linha indicada não pertence ao documento de origem", 422)
        if item.source_line_id in requested:
            raise IssuanceError("Cada linha de origem só pode aparecer uma vez", 422)
        requested[item.source_line_id] = Decimal(item.quantity)

    credit_note = Invoice(
        clinic_id=source.clinic_id,
        owner_id=source.owner_id,
        appointment_id=None,
        document_type=InvoiceDocumentType.CREDIT_NOTE,
        document_status=AgtDocumentStatus.NORMAL,
        reference_invoice_id=source.id,
        reason=reason,
        description=f"Nota de crédito de {source.document_number}",
        currency=source.currency,
        amount=0,
        subtotal=0,
        tax_total=0,
        status=InvoiceStatus.DRAFT,
    )
    _copy_customer(credit_note, source)
    for number, (line_id, quantity) in enumerate(requested.items(), start=1):
        line = source_lines[line_id]
        remaining = Decimal(line.quantity) - credited_quantity(db, line)
        if quantity > remaining:
            raise IssuanceError(
                f"A quantidade a creditar na linha {line.line_number} excede a quantidade disponível ({remaining.normalize():f})",
                422,
            )
        settlement = money(Decimal(line.settlement_amount or 0) * quantity / Decimal(line.quantity))
        amounts = compute_line(quantity, line.unit_price, line.tax_rate, settlement)
        credit_note.lines.append(InvoiceLine(
            clinic_id=source.clinic_id,
            line_number=number,
            description=line.description,
            code=line.code,
            kind=line.kind,
            unit=line.unit,
            quantity=quantity,
            unit_price=line.unit_price,
            unit_price_base=amounts.unit_price_base,
            settlement_amount=settlement,
            tax_type=line.tax_type,
            tax_code=line.tax_code,
            tax_rate=line.tax_rate,
            tax_exemption_code=line.tax_exemption_code,
            subtotal=amounts.subtotal,
            tax_amount=amounts.tax_amount,
            total=amounts.total,
            reference_line_id=line.id,
        ))
    recalculate(credit_note)
    credit_note.reference_invoice = source
    allocation = _allocate(db, credit_note, now)
    db.add(credit_note)
    db.flush()
    _issue(db, credit_note, ctx, now, allocation)
    credit_note.status = InvoiceStatus.SENT
    return credit_note


def create_receipt(db: Session, source: Invoice, payment_method: PaymentMethod, *, now: datetime | None = None) -> Invoice:
    _ensure_valid_source(source, {InvoiceDocumentType.INVOICE}, "O recibo")
    if source.status != InvoiceStatus.SENT:
        raise IssuanceError("A factura já está paga")
    if _active_dependents(db, source, InvoiceDocumentType.RECEIPT):
        raise IssuanceError("A factura já tem um recibo emitido")
    ctx = load_fiscal_context(db, source.clinic_id)
    now = now or utc_now()
    credit_notes = [note for note in _active_dependents(db, source, InvoiceDocumentType.CREDIT_NOTE) if note.document_number]
    net = Decimal(source.subtotal) - sum((Decimal(note.subtotal) for note in credit_notes), Decimal(0))
    tax = Decimal(source.tax_total) - sum((Decimal(note.tax_total) for note in credit_notes), Decimal(0))
    gross = Decimal(source.amount) - sum((Decimal(note.amount) for note in credit_notes), Decimal(0))
    if gross <= 0:
        raise IssuanceError("A factura já foi totalmente creditada; não há valor a receber")
    receipt = Invoice(
        clinic_id=source.clinic_id,
        owner_id=source.owner_id,
        appointment_id=None,
        document_type=InvoiceDocumentType.RECEIPT,
        document_status=AgtDocumentStatus.NORMAL,
        reference_invoice_id=source.id,
        description=f"Recibo de {source.document_number}",
        currency=source.currency,
        amount=money(gross),
        subtotal=money(net),
        tax_total=money(tax),
        payment_method=payment_method,
        status=InvoiceStatus.DRAFT,
    )
    _copy_customer(receipt, source)
    receipt.reference_invoice = source
    allocation = _allocate(db, receipt, now)
    db.add(receipt)
    db.flush()
    _issue(db, receipt, ctx, now, allocation)
    receipt.status = InvoiceStatus.PAID
    receipt.paid_at = now
    source.status = InvoiceStatus.PAID
    source.paid_at = now
    source.payment_method = source.payment_method or payment_method
    return receipt


def cancel_document(db: Session, invoice: Invoice, reason_code: AgtCancelReason, reason: str) -> Invoice:
    if not _is_issued(invoice):
        raise IssuanceError("Rascunhos não são anulados; descarte o rascunho")
    if invoice.status == InvoiceStatus.CANCELLED:
        raise IssuanceError("O documento já está anulado")
    if invoice.agt_status == AgtStatus.INVALID:
        raise IssuanceError("Documentos rejeitados pela AGT não são anulados; emita uma correcção")
    if invoice.document_type in {InvoiceDocumentType.INVOICE, InvoiceDocumentType.INVOICE_RECEIPT} and (
        _active_dependents(db, invoice, InvoiceDocumentType.RECEIPT)
        or _active_dependents(db, invoice, InvoiceDocumentType.CREDIT_NOTE)
    ):
        raise IssuanceError("Anule primeiro os recibos e notas de crédito associados a este documento")
    if (
        invoice.document_type == InvoiceDocumentType.CREDIT_NOTE
        and invoice.reference_invoice is not None
        and _active_dependents(db, invoice.reference_invoice, InvoiceDocumentType.RECEIPT)
    ):
        raise IssuanceError("Anule primeiro o recibo do documento de origem")
    if invoice.document_type == InvoiceDocumentType.RECEIPT:
        _mark_receipt_source_unpaid(db, invoice)
    invoice.status = InvoiceStatus.CANCELLED
    invoice.document_status = AgtDocumentStatus.CANCELLED
    invoice.cancel_reason = reason_code
    invoice.reason = reason
    invoice.agt_status = AgtStatus.PENDING
    invoice.agt_errors = None
    invoice.agt_submission_id = None
    invoice.agt_validated_at = None
    return invoice


def create_correction(db: Session, invoice: Invoice) -> Invoice:
    if not _is_issued(invoice) or invoice.agt_status != AgtStatus.INVALID:
        raise IssuanceError("Só documentos emitidos e rejeitados pela AGT podem ser corrigidos")
    existing = db.query(Invoice.id).filter(
        Invoice.clinic_id == invoice.clinic_id,
        Invoice.rejected_document_no == invoice.document_number,
        Invoice.status != InvoiceStatus.CANCELLED,
    ).first()
    if existing:
        raise IssuanceError("Já existe uma correcção para este documento")
    original_reason = invoice.reason
    if invoice.status != InvoiceStatus.CANCELLED:
        if invoice.document_type == InvoiceDocumentType.RECEIPT:
            _mark_receipt_source_unpaid(db, invoice)
        invoice.status = InvoiceStatus.CANCELLED
        invoice.reason = CORRECTION_SUPERSEDED_REASON
        db.flush()
    correction = Invoice(
        clinic_id=invoice.clinic_id,
        owner_id=invoice.owner_id,
        appointment_id=invoice.appointment_id,
        document_type=invoice.document_type,
        document_status=AgtDocumentStatus.CORRECTION,
        rejected_document_no=invoice.document_number,
        reference_invoice_id=invoice.reference_invoice_id,
        description=invoice.description,
        currency=invoice.currency,
        amount=invoice.amount,
        subtotal=invoice.subtotal,
        tax_total=invoice.tax_total,
        payment_method=invoice.payment_method,
        due_at=invoice.due_at,
        reason=original_reason if invoice.document_type == InvoiceDocumentType.CREDIT_NOTE else None,
        status=InvoiceStatus.DRAFT,
        agt_status=AgtStatus.DRAFT,
    )
    _copy_customer(correction, invoice)
    for line in invoice.lines:
        correction.lines.append(InvoiceLine(
            clinic_id=line.clinic_id,
            line_number=line.line_number,
            description=line.description,
            code=line.code,
            kind=line.kind,
            unit=line.unit,
            quantity=line.quantity,
            unit_price=line.unit_price,
            unit_price_base=line.unit_price_base,
            settlement_amount=line.settlement_amount,
            tax_type=line.tax_type,
            tax_code=line.tax_code,
            tax_rate=line.tax_rate,
            tax_exemption_code=line.tax_exemption_code,
            subtotal=line.subtotal,
            tax_amount=line.tax_amount,
            total=line.total,
            reference_line_id=line.reference_line_id,
        ))
    db.add(correction)
    db.flush()
    return correction
