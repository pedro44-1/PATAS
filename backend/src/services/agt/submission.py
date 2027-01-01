import logging
from collections import defaultdict
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from src.core.config import settings
from src.core.timezones import utc_now
from src.models.fiscal import AgtSubmission
from src.models.invoice import AgtDocumentStatus, AgtStatus, Invoice
from src.services.agt.client import (
    AgtClient,
    AgtError,
    AgtRejectedError,
    AgtTransientError,
    get_agt_client,
    normalize_errors,
)
from src.services.agt.constants import (
    AGT_RESULT_CANCELLED,
    AGT_RESULT_DONE_ALL_VALID,
    AGT_RESULT_DONE_NONE_VALID,
    AGT_RESULT_FINAL,
    AGT_RESULT_IN_PROGRESS,
    AGT_RESULT_TOO_EARLY,
    MAX_DOCUMENTS_PER_REQUEST,
)
from src.services.agt.issuance import FiscalConfigError, FiscalContext, load_fiscal_context
from src.services.agt.payload import build_document, build_obter_estado, build_registar_factura

logger = logging.getLogger("patas.agt")

MAX_POLL_BACKOFF_SECONDS = 900
GENERIC_REJECTION = {"idError": "", "descriptionError": "Documento rejeitado pela AGT"}


def _already_registered(invoice: Invoice, errors: list[dict] | None) -> bool:
    return (
        bool(errors)
        and invoice.document_status != AgtDocumentStatus.CANCELLED
        and all(str(error.get("idError")) == "E09" for error in errors)
    )


def _mark_invalid(invoice: Invoice, errors: list[dict], now: datetime) -> None:
    if _already_registered(invoice, errors):
        invoice.agt_status = AgtStatus.VALID
        invoice.agt_validated_at = now
        invoice.agt_errors = None
        return
    invoice.agt_status = AgtStatus.INVALID
    invoice.agt_errors = errors


def poll_backoff(attempts: int) -> timedelta:
    base = max(1, settings.AGT_POLL_INTERVAL_SECONDS)
    return timedelta(seconds=min(base * 2 ** max(attempts - 1, 0), MAX_POLL_BACKOFF_SECONDS))


def _error_entries(exc: AgtError) -> list[dict]:
    return exc.errors or [{"idError": "", "descriptionError": exc.message}]


def _errors_by_document(errors: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    by_document: dict[str, list[dict]] = defaultdict(list)
    general = []
    for error in errors:
        if error.get("documentNo"):
            by_document[error["documentNo"]].append(error)
        else:
            general.append(error)
    return by_document, general


def _submit_chunk(
    db: Session, ctx: FiscalContext, invoices: list[Invoice], client: AgtClient, now: datetime
) -> str:
    submission = AgtSubmission(clinic_id=ctx.clinic.id, submission_uuid=str(uuid4()), attempts=1)
    db.add(submission)
    db.flush()
    payload = build_registar_factura(
        ctx.tax_registration_number, [build_document(invoice) for invoice in invoices], submission.submission_uuid
    )
    try:
        response = client.registar_factura(payload, ctx.credentials)
    except AgtTransientError as exc:
        submission.last_error = exc.message
        submission.completed_at = now
        for invoice in invoices:
            invoice.agt_errors = _error_entries(exc)
        db.commit()
        logger.warning("AGT submission %s deferred: %s", submission.id, exc.message)
        return "deferred"
    except AgtRejectedError as exc:
        by_document, general = _errors_by_document(exc.errors)
        submission.last_error = exc.message
        submission.completed_at = now
        for invoice in invoices:
            if invoice.document_number in by_document:
                _mark_invalid(invoice, by_document[invoice.document_number], now)
                invoice.agt_submission_id = submission.id
            else:
                invoice.agt_errors = general or _error_entries(exc)
        db.commit()
        logger.warning("AGT submission %s rejected: %s", submission.id, exc.message)
        return "rejected"

    request_id = response.get("requestID")
    by_document, general = _errors_by_document(normalize_errors(response))
    if request_id:
        submission.request_id = str(request_id)
        submission.next_poll_at = now
    else:
        submission.completed_at = now
        submission.last_error = "A AGT não devolveu requestID"
    for invoice in invoices:
        invoice.agt_submission_id = submission.id
        if invoice.document_number in by_document:
            _mark_invalid(invoice, by_document[invoice.document_number], now)
        elif request_id:
            invoice.agt_status = AgtStatus.SUBMITTED
            invoice.agt_submitted_at = now
            invoice.agt_errors = None
        else:
            invoice.agt_submission_id = None
            invoice.agt_errors = general or [{"idError": "", "descriptionError": submission.last_error}]
    db.commit()
    return "submitted" if request_id else "rejected"


def submit_pending(
    db: Session,
    *,
    clinic_id: int | None = None,
    invoice_ids: list[int] | None = None,
    client: AgtClient | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    client = client or get_agt_client()
    now = now or utc_now()
    query = db.query(Invoice).filter(
        Invoice.agt_status == AgtStatus.PENDING,
        Invoice.document_number.is_not(None),
    )
    if clinic_id is not None:
        query = query.filter(Invoice.clinic_id == clinic_id)
    if invoice_ids is not None:
        query = query.filter(Invoice.id.in_(invoice_ids))
    pending = query.order_by(Invoice.clinic_id, Invoice.id).with_for_update().all()
    grouped: dict[int, list[Invoice]] = defaultdict(list)
    for invoice in pending:
        grouped[invoice.clinic_id].append(invoice)

    counts = {"submitted": 0, "rejected": 0, "deferred": 0, "skipped": 0, "requests": 0}
    for group_clinic_id, invoices in grouped.items():
        try:
            ctx = load_fiscal_context(db, group_clinic_id, require_enabled=False)
        except FiscalConfigError as exc:
            logger.warning("Skipping AGT submission for clinic %s: %s", group_clinic_id, exc.detail)
            counts["skipped"] += len(invoices)
            continue
        for start in range(0, len(invoices), MAX_DOCUMENTS_PER_REQUEST):
            chunk = invoices[start:start + MAX_DOCUMENTS_PER_REQUEST]
            outcome = _submit_chunk(db, ctx, chunk, client, now)
            counts["requests"] += 1
            counts[outcome] += len(chunk)
    return counts


def _apply_final_result(submission: AgtSubmission, response: dict, now: datetime) -> None:
    code = submission.result_code
    statuses = {
        str(entry.get("documentNo")): entry
        for entry in response.get("documentStatusList") or []
        if isinstance(entry, dict)
    }
    request_errors = normalize_errors({"errorList": response.get("requestErrorList")})
    for invoice in submission.invoices:
        if invoice.agt_status != AgtStatus.SUBMITTED:
            continue
        entry = statuses.get(invoice.document_number)
        status = entry.get("documentStatus") if entry else None
        if status is None and code == AGT_RESULT_DONE_ALL_VALID:
            status = "V"
        elif status is None and code == AGT_RESULT_DONE_NONE_VALID:
            status = "I"
        if status == "V":
            invoice.agt_status = AgtStatus.VALID
            invoice.agt_validated_at = now
            invoice.agt_errors = None
        elif status == "I":
            _mark_invalid(invoice, normalize_errors(entry or {}) or request_errors or [GENERIC_REJECTION], now)
        else:
            invoice.agt_status = AgtStatus.PENDING
            invoice.agt_submission_id = None
            invoice.agt_errors = request_errors or None


def _poll_one(db: Session, submission: AgtSubmission, client: AgtClient, now: datetime) -> str:
    try:
        ctx = load_fiscal_context(db, submission.clinic_id, require_enabled=False)
    except FiscalConfigError as exc:
        logger.warning("Skipping AGT poll for submission %s: %s", submission.id, exc.detail)
        return "skipped"
    payload = build_obter_estado(ctx.tax_registration_number, submission.request_id, ctx.issuer_key)
    submission.attempts = (submission.attempts or 0) + 1
    try:
        response = client.obter_estado(payload, ctx.credentials)
    except AgtError as exc:
        submission.last_error = exc.message
        submission.next_poll_at = now + poll_backoff(submission.attempts)
        db.commit()
        return "deferred"
    code = str(response.get("resultCode", ""))
    submission.result_code = code or None
    if code in {AGT_RESULT_TOO_EARLY, AGT_RESULT_IN_PROGRESS} or code not in AGT_RESULT_FINAL:
        submission.next_poll_at = now + poll_backoff(submission.attempts)
        db.commit()
        return "waiting"
    if code == AGT_RESULT_CANCELLED:
        for invoice in submission.invoices:
            if invoice.agt_status == AgtStatus.SUBMITTED:
                invoice.agt_status = AgtStatus.PENDING
                invoice.agt_submission_id = None
    else:
        _apply_final_result(submission, response, now)
    submission.completed_at = now
    submission.next_poll_at = None
    submission.last_error = None
    db.commit()
    return "completed"


def poll_submissions(
    db: Session,
    *,
    clinic_id: int | None = None,
    submission_ids: list[int] | None = None,
    client: AgtClient | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    client = client or get_agt_client()
    now = now or utc_now()
    query = db.query(AgtSubmission).filter(
        AgtSubmission.request_id.is_not(None),
        AgtSubmission.completed_at.is_(None),
        (AgtSubmission.next_poll_at.is_(None)) | (AgtSubmission.next_poll_at <= now),
    )
    if clinic_id is not None:
        query = query.filter(AgtSubmission.clinic_id == clinic_id)
    if submission_ids is not None:
        query = query.filter(AgtSubmission.id.in_(submission_ids))
    counts = {"completed": 0, "waiting": 0, "deferred": 0, "skipped": 0}
    for submission in query.order_by(AgtSubmission.id).with_for_update().all():
        counts[_poll_one(db, submission, client, now)] += 1
    return counts


def refresh_invoice(db: Session, invoice: Invoice, *, client: AgtClient | None = None, now: datetime | None = None) -> None:
    client = client or get_agt_client()
    now = now or utc_now()
    if invoice.agt_status == AgtStatus.PENDING:
        submit_pending(db, invoice_ids=[invoice.id], client=client, now=now)
        db.refresh(invoice)
    if invoice.agt_status == AgtStatus.SUBMITTED and invoice.agt_submission_id:
        poll_submissions(db, submission_ids=[invoice.agt_submission_id], client=client, now=now)
        db.refresh(invoice)


def run_cycle(db: Session, *, client: AgtClient | None = None, now: datetime | None = None) -> dict[str, dict]:
    client = client or get_agt_client()
    return {
        "submit": submit_pending(db, client=client, now=now),
        "poll": poll_submissions(db, client=client, now=now),
    }
