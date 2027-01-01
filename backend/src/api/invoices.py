from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session, selectinload

from src.core.database import get_db
from src.core.deps import CurrentUser, require_permission
from src.core.pagination import Limit, Skip
from src.models.appointment import Appointment, AppointmentStatus
from src.models.clinic import Clinic
from src.models.invoice import AgtStatus, Invoice, InvoiceDocumentType, InvoiceStatus
from src.models.owner import Owner
from src.schemas.invoice import (
    AgtStatusResponse,
    CreditNoteCreate,
    InvoiceCancelRequest,
    InvoiceCreate,
    InvoiceResponse,
    InvoiceUpdate,
    ReceiptCreate,
)
from src.services.agt.issuance import (
    IssuanceError,
    cancel_document,
    create_correction,
    create_credit_note,
    create_receipt,
    issue_draft,
    replace_lines,
    vat_regime,
)
from src.services.agt.series import SeriesError
from src.services.agt.submission import refresh_invoice
from src.services.agt.tax import TaxConfigurationError, exemption_mention
from src.services.appointment_lifecycle import ensure_active_subject
from src.services.audit import audit

router = APIRouter()

EDITABLE_LINE_TYPES = {InvoiceDocumentType.INVOICE, InvoiceDocumentType.INVOICE_RECEIPT}


def _client_ip(request: Request | None) -> str | None:
    return request.client.host if request and request.client else None


def to_response(invoice: Invoice) -> InvoiceResponse:
    response = InvoiceResponse.model_validate(invoice)
    for item in response.items:
        item.tax_exemption_mention = exemption_mention(item.tax_exemption_code)
    return response


def _find_invoice(db: Session, invoice_id: int, clinic_id: int, *, for_update: bool = False) -> Invoice:
    query = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.clinic_id == clinic_id)
    if for_update:
        query = query.with_for_update()
    invoice = query.first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Fatura não encontrada")
    return invoice


def _domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, IssuanceError | SeriesError):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    return HTTPException(status_code=422, detail=str(exc))


def _document_audit(invoice: Invoice) -> dict:
    return {
        "document_type": invoice.document_type.value,
        "document_number": invoice.document_number,
        "status": invoice.status.value,
        "agt_status": invoice.agt_status.value,
        "amount": invoice.amount,
    }


@router.get("/", response_model=list[InvoiceResponse])
def list_invoices(
    response: Response,
    skip: Skip = 0,
    limit: Limit = 100,
    owner_id: int | None = None,
    appointment_id: int | None = None,
    pet_id: int | None = None,
    status: InvoiceStatus | None = None,
    document_type: InvoiceDocumentType | None = None,
    agt_status: AgtStatus | None = None,
    q: str | None = None,
    current_user: CurrentUser = Depends(require_permission("invoice:read")),
    db: Session = Depends(get_db),
):
    query = db.query(Invoice).options(selectinload(Invoice.lines)).filter(
        Invoice.clinic_id == current_user.clinic_id
    )
    if owner_id:
        query = query.filter(Invoice.owner_id == owner_id)
    if appointment_id:
        query = query.filter(Invoice.appointment_id == appointment_id)
    if pet_id:
        query = query.filter(Invoice.appointment.has(Appointment.pet_id == pet_id))
    if status:
        query = query.filter(Invoice.status == status)
    if document_type:
        query = query.filter(Invoice.document_type == document_type)
    if agt_status:
        query = query.filter(Invoice.agt_status == agt_status)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            Invoice.document_number.ilike(like)
            | Invoice.customer_name.ilike(like)
            | Invoice.owner.has(Owner.name.ilike(like))
        )
    total = query.count()
    invoices = query.order_by(Invoice.created_at.desc(), Invoice.id.desc()).offset(skip).limit(limit).all()
    response.headers["X-Total-Count"] = str(total)
    return [to_response(invoice) for invoice in invoices]


@router.post("/", response_model=InvoiceResponse)
def create_invoice(
    data: InvoiceCreate,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    owner = db.query(Owner).filter(
        Owner.id == data.owner_id,
        Owner.clinic_id == current_user.clinic_id,
        Owner.archived_at.is_(None),
    ).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Dono não encontrado")

    if data.appointment_id:
        appointment = db.query(Appointment).filter(
            Appointment.id == data.appointment_id,
            Appointment.clinic_id == current_user.clinic_id,
        ).first()
        if not appointment:
            raise HTTPException(status_code=404, detail="Consulta não encontrada")
        if appointment.owner_id != data.owner_id:
            raise HTTPException(status_code=422, detail="A consulta não pertence ao dono indicado")
        if appointment.status in {AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW}:
            raise HTTPException(status_code=409, detail="Consultas canceladas ou faltas não podem ser faturadas")
        ensure_active_subject(appointment)
        existing = db.query(Invoice.id).filter(
            Invoice.clinic_id == current_user.clinic_id,
            Invoice.appointment_id == appointment.id,
            Invoice.status != InvoiceStatus.CANCELLED,
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail="Esta consulta já tem uma fatura ativa")

    clinic = db.query(Clinic).filter(Clinic.id == current_user.clinic_id).first()
    invoice = Invoice(
        clinic_id=current_user.clinic_id,
        owner_id=data.owner_id,
        appointment_id=data.appointment_id,
        amount=0,
        subtotal=0,
        tax_total=0,
        description=data.description,
        document_type=data.document_type,
        payment_method=data.payment_method,
        due_at=data.due_at,
        issuer_name=clinic.name,
        issuer_nif=clinic.nif,
        issuer_address=clinic.address,
        issuer_phone=clinic.phone,
        customer_name=owner.name,
        customer_nif=owner.nif or None,
        customer_address=owner.address,
        customer_phone=owner.phone,
        customer_email=owner.email,
    )
    try:
        replace_lines(invoice, current_user.clinic_id, vat_regime(db, current_user.clinic_id), data.items)
    except TaxConfigurationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="CREATE",
        resource="invoice",
        resource_id=invoice.id,
        details={
            "document_type": invoice.document_type.value,
            "amount": invoice.amount,
            "owner_id": invoice.owner_id,
            "lines": len(invoice.lines),
        },
        ip_address=_client_ip(request),
    )
    return to_response(invoice)


@router.get("/{invoice_id}", response_model=InvoiceResponse)
def get_invoice(
    invoice_id: int,
    current_user: CurrentUser = Depends(require_permission("invoice:read")),
    db: Session = Depends(get_db),
):
    return to_response(_find_invoice(db, invoice_id, current_user.clinic_id))


@router.patch("/{invoice_id}", response_model=InvoiceResponse)
def update_invoice(
    invoice_id: int,
    data: InvoiceUpdate,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    invoice = _find_invoice(db, invoice_id, current_user.clinic_id, for_update=True)
    updates = data.model_dump(exclude_unset=True)
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(
            status_code=409,
            detail="Documentos emitidos não podem ser alterados; anule-os ou emita uma nota de crédito",
        )
    items = updates.pop("items", None)
    if items is not None and invoice.document_type not in EDITABLE_LINE_TYPES:
        raise HTTPException(
            status_code=409,
            detail="As linhas de notas de crédito e recibos vêm do documento de origem e não podem ser alteradas",
        )
    if items is not None:
        try:
            replace_lines(invoice, current_user.clinic_id, vat_regime(db, current_user.clinic_id), data.items)
        except TaxConfigurationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    for key, value in updates.items():
        setattr(invoice, key, value)
    db.commit()
    db.refresh(invoice)
    changed = sorted(updates) + (["items"] if items is not None else [])
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="DISCARD" if invoice.status == InvoiceStatus.CANCELLED else "UPDATE",
        resource="invoice",
        resource_id=invoice.id,
        details={"fields": changed, "status": invoice.status.value},
        ip_address=_client_ip(request),
    )
    return to_response(invoice)


@router.post("/{invoice_id}/issue", response_model=InvoiceResponse)
def issue_invoice(
    invoice_id: int,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    invoice = _find_invoice(db, invoice_id, current_user.clinic_id, for_update=True)
    try:
        issue_draft(db, invoice)
    except (IssuanceError, SeriesError, TaxConfigurationError) as exc:
        raise _domain_error(exc) from exc
    db.commit()
    db.refresh(invoice)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="ISSUE",
        resource="invoice",
        resource_id=invoice.id,
        details=_document_audit(invoice),
        ip_address=_client_ip(request),
    )
    return to_response(invoice)


@router.post("/{invoice_id}/cancel", response_model=InvoiceResponse)
def cancel_invoice(
    invoice_id: int,
    data: InvoiceCancelRequest,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    invoice = _find_invoice(db, invoice_id, current_user.clinic_id, for_update=True)
    try:
        cancel_document(db, invoice, data.reason_code, data.reason)
    except IssuanceError as exc:
        raise _domain_error(exc) from exc
    db.commit()
    db.refresh(invoice)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="CANCEL",
        resource="invoice",
        resource_id=invoice.id,
        details={**_document_audit(invoice), "reason_code": data.reason_code.value},
        ip_address=_client_ip(request),
    )
    return to_response(invoice)


@router.post("/{invoice_id}/credit-note", response_model=InvoiceResponse)
def issue_credit_note(
    invoice_id: int,
    data: CreditNoteCreate,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    source = _find_invoice(db, invoice_id, current_user.clinic_id, for_update=True)
    try:
        credit_note = create_credit_note(db, source, data.reason, data.lines)
    except (IssuanceError, SeriesError, TaxConfigurationError) as exc:
        raise _domain_error(exc) from exc
    db.commit()
    db.refresh(credit_note)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="CREDIT_NOTE",
        resource="invoice",
        resource_id=credit_note.id,
        details={**_document_audit(credit_note), "source_invoice_id": source.id},
        ip_address=_client_ip(request),
    )
    return to_response(credit_note)


@router.post("/{invoice_id}/receipt", response_model=InvoiceResponse)
def issue_receipt(
    invoice_id: int,
    data: ReceiptCreate,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    source = _find_invoice(db, invoice_id, current_user.clinic_id, for_update=True)
    try:
        receipt = create_receipt(db, source, data.payment_method)
    except (IssuanceError, SeriesError) as exc:
        raise _domain_error(exc) from exc
    db.commit()
    db.refresh(receipt)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="RECEIPT",
        resource="invoice",
        resource_id=receipt.id,
        details={**_document_audit(receipt), "source_invoice_id": source.id},
        ip_address=_client_ip(request),
    )
    return to_response(receipt)


@router.post("/{invoice_id}/correct", response_model=InvoiceResponse)
def correct_invoice(
    invoice_id: int,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    invoice = _find_invoice(db, invoice_id, current_user.clinic_id, for_update=True)
    try:
        correction = create_correction(db, invoice)
    except IssuanceError as exc:
        raise _domain_error(exc) from exc
    db.commit()
    db.refresh(correction)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="CORRECT",
        resource="invoice",
        resource_id=correction.id,
        details={"rejected_invoice_id": invoice.id, "rejected_document_no": invoice.document_number},
        ip_address=_client_ip(request),
    )
    return to_response(correction)


def _agt_status(invoice: Invoice) -> AgtStatusResponse:
    submission = invoice.agt_submission
    return AgtStatusResponse(
        invoice_id=invoice.id,
        document_number=invoice.document_number,
        agt_status=invoice.agt_status,
        agt_errors=invoice.agt_errors,
        agt_submitted_at=invoice.agt_submitted_at,
        agt_validated_at=invoice.agt_validated_at,
        request_id=submission.request_id if submission else None,
        result_code=submission.result_code if submission else None,
    )


@router.get("/{invoice_id}/agt-status", response_model=AgtStatusResponse)
def get_agt_status(
    invoice_id: int,
    current_user: CurrentUser = Depends(require_permission("invoice:read")),
    db: Session = Depends(get_db),
):
    return _agt_status(_find_invoice(db, invoice_id, current_user.clinic_id))


@router.post("/{invoice_id}/agt-refresh", response_model=AgtStatusResponse)
def refresh_agt_status(
    invoice_id: int,
    current_user: CurrentUser = Depends(require_permission("invoice:write")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    invoice = _find_invoice(db, invoice_id, current_user.clinic_id)
    if not invoice.document_number:
        raise HTTPException(status_code=409, detail="O documento ainda não foi emitido")
    previous = invoice.agt_status
    refresh_invoice(db, invoice)
    if invoice.agt_status != previous:
        audit(
            db,
            clinic_id=current_user.clinic_id,
            user_id=current_user.id,
            action="AGT_REFRESH",
            resource="invoice",
            resource_id=invoice.id,
            details={"from": previous.value, "to": invoice.agt_status.value},
            ip_address=_client_ip(request),
        )
    return _agt_status(invoice)


@router.delete("/{invoice_id}")
def delete_invoice(invoice_id: int, current_user: CurrentUser = Depends(require_permission("invoice:write"))):
    raise HTTPException(status_code=405, detail="Faturas não podem ser eliminadas; anule o documento com um motivo")
