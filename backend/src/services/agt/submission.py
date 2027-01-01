import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import Session, aliased

from src.core.config import settings
from src.core.timezones import utc_now
from src.models.fiscal import AgtErrorKind, AgtOperation, AgtSubmission
from src.models.invoice import AgtDocumentStatus, AgtStatus, Invoice, InvoiceDocumentType
from src.services.agt.client import (
    DUPLICATE_ERROR,
    PERMANENT_ERRORS,
    UNKNOWN_DOCUMENT_ERROR,
    AgtClient,
    AgtError,
    AgtRejectedError,
    AgtTransientError,
    describe_errors,
    error_from_response,
    get_agt_client,
    normalize_errors,
)
from src.services.agt.constants import (
    AGT_RESULT_CANCELLED,
    AGT_RESULT_DONE_ALL_VALID,
    AGT_RESULT_DONE_MIXED,
    AGT_RESULT_DONE_NONE_VALID,
    AGT_RESULT_IN_PROGRESS,
    AGT_RESULT_TOO_EARLY,
    MAX_DOCUMENTS_PER_REQUEST,
)
from src.services.agt.issuance import FiscalConfigError, FiscalContext, load_fiscal_context
from src.services.agt.keys import FiscalKeyError, software_private_key
from src.services.agt.payload import (
    build_consultar_factura,
    build_document,
    build_obter_estado,
    build_registar_factura,
)

logger = logging.getLogger("patas.agt")

Clock = Callable[[], datetime]

MAX_POLL_BACKOFF_SECONDS = 900
RETRY_DELAYS_SECONDS = (60, 300, 1800, 3600, 21600)
MAX_REFRESH_STEPS = 4
WAITING_FOR_AGT = (AgtStatus.PENDING, AgtStatus.SUBMITTED)
# Only these codes describe the document itself; any other refusal keeps it queued instead of invalid.
DOCUMENT_ERRORS = frozenset({
    "E10", "E11", "E12", "E13", "E14", "E15", "E16", "E17", "E21", "E22", "E23", "E24", "E25",
    "E29", "E34", "E36", "E37", "E38", "E46", DUPLICATE_ERROR,
})


def _message(text: str, code: str = "") -> dict:
    return {"idError": code, "descriptionError": text}


GENERIC_REJECTION = _message("Documento rejeitado pela AGT")
CANCELLATION_UNCONFIRMED = _message(
    "A AGT já tem este documento e não confirmou a anulação; verifique o estado no portal da AGT"
)
PROCESSING_CANCELLED = _message("A AGT cancelou o processamento do pedido; o documento será reenviado")
NOT_IN_RESULT = _message("A AGT não incluiu o documento no resultado; verificação pendente")
UNCONFIRMED = _message("A AGT não confirmou o estado do documento; verificação pendente")
VALID_WITH_PENALTY = _message("Documento validado pela AGT com penalização")


def poll_backoff(attempts: int) -> timedelta:
    base = max(1, settings.AGT_POLL_INTERVAL_SECONDS)
    return timedelta(seconds=min(base * 2 ** min(max(attempts - 1, 0), 16), MAX_POLL_BACKOFF_SECONDS))


def retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=RETRY_DELAYS_SECONDS[min(max(attempts, 1), len(RETRY_DELAYS_SECONDS)) - 1])


def _error_entries(exc: AgtError) -> list[dict]:
    return exc.errors or [_message(exc.message)]


def _errors_by_document(errors: list[dict], invoices: list[Invoice]) -> tuple[dict[str, list[dict]], list[dict]]:
    numbers = {invoice.document_number for invoice in invoices}
    by_document: dict[str, list[dict]] = defaultdict(list)
    general = []
    for error in errors:
        number = error.get("documentNo")
        if not number and len(numbers) == 1 and error.get("idError") in DOCUMENT_ERRORS:
            [number] = numbers
        if number in numbers:
            by_document[number].append(error)
        else:
            general.append(error)
    return by_document, general


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _linked(db: Session, submission: AgtSubmission, status: AgtStatus) -> list[Invoice]:
    """Locked, so a cancellation made while the AGT was answering is never overwritten."""
    return (
        db.query(Invoice)
        .filter(Invoice.agt_submission_id == submission.id, Invoice.agt_status == status)
        .order_by(Invoice.id)
        .populate_existing()
        .with_for_update()
        .all()
    )


def _open_submission(
    db: Session,
    clinic_id: int,
    invoices: list[Invoice],
    operation: AgtOperation,
    *,
    when: datetime | None,
    send_attempts: int = 0,
    request_id: str | None = None,
    follows_duplicate: bool = False,
    error_kind: AgtErrorKind | None = None,
    errors: list[dict] | None = None,
) -> AgtSubmission:
    """Queue the next AGT call for these documents. `when=None` keeps it stopped until someone intervenes."""
    submission = AgtSubmission(
        clinic_id=clinic_id,
        submission_uuid=str(uuid4()),
        request_id=request_id,
        next_operation=operation,
        next_poll_at=when,
        attempts=0,
        send_attempts=send_attempts,
        follows_duplicate=follows_duplicate,
        error_kind=error_kind,
        last_error=describe_errors(errors) if errors else None,
    )
    db.add(submission)
    db.flush()
    status = AgtStatus.PENDING if operation == AgtOperation.REGISTER else AgtStatus.SUBMITTED
    for invoice in invoices:
        invoice.agt_submission_id = submission.id
        invoice.agt_status = status
        invoice.agt_errors = errors
    return submission


def _complete(submission: AgtSubmission, now: datetime) -> None:
    submission.completed_at = now
    submission.next_operation = None
    submission.next_poll_at = None


def _defer(
    submission: AgtSubmission, invoices: list[Invoice], exc: AgtError, when: datetime | None, kind: AgtErrorKind
) -> None:
    submission.last_error = exc.message
    submission.error_kind = kind
    submission.next_poll_at = when
    for invoice in invoices:
        invoice.agt_errors = _error_entries(exc)


def _mark_valid(invoice: Invoice, now: datetime, notice: dict | None = None) -> None:
    invoice.agt_status = AgtStatus.VALID
    invoice.agt_validated_at = now
    invoice.agt_errors = [notice] if notice else None


def _settle_refused(
    db: Session,
    submission: AgtSubmission,
    refused: list[tuple[Invoice, list[dict]]],
    now: datetime,
    success_request_id: str = "",
) -> None:
    """A refused document is invalid, except E09: the AGT already holds it, so its real state is looked up."""
    duplicates = []
    for invoice, errors in refused:
        if DUPLICATE_ERROR not in {error.get("idError") for error in errors}:
            invoice.agt_status = AgtStatus.INVALID
            invoice.agt_errors = errors
        elif invoice.document_status == AgtDocumentStatus.CANCELLED:
            _open_submission(
                db, submission.clinic_id, [invoice], AgtOperation.REGISTER, when=None,
                send_attempts=submission.send_attempts, error_kind=AgtErrorKind.BLOCKED,
                errors=[*errors, CANCELLATION_UNCONFIRMED],
            )
        else:
            duplicates.append((invoice, errors))
    if not duplicates:
        return
    errors = duplicates[0][1]
    if success_request_id and success_request_id != submission.request_id and not submission.follows_duplicate:
        _open_submission(
            db, submission.clinic_id, [invoice for invoice, _ in duplicates], AgtOperation.STATUS, when=now,
            send_attempts=submission.send_attempts, request_id=success_request_id, follows_duplicate=True,
            errors=errors,
        )
        return
    for invoice, errors in duplicates:
        _open_submission(
            db, submission.clinic_id, [invoice], AgtOperation.QUERY, when=now,
            send_attempts=submission.send_attempts, errors=errors,
        )


def _retry_alone(
    db: Session, submission: AgtSubmission, invoices: list[Invoice], errors: list[dict], now: datetime
) -> None:
    for invoice in invoices:
        _open_submission(
            db, submission.clinic_id, [invoice], AgtOperation.REGISTER,
            when=now + retry_delay(submission.send_attempts), send_attempts=submission.send_attempts,
            error_kind=AgtErrorKind.REJECTED, errors=errors,
        )


def _build_documents(invoices: list[Invoice]) -> tuple[list[Invoice], list[dict], list[tuple[Invoice, str]]]:
    sendable, documents, broken = [], [], []
    for invoice in invoices:
        try:
            documents.append(build_document(invoice))
        except Exception as exc:  # noqa: BLE001 - one document that cannot be built must not stop the batch
            logger.error("AGT document of invoice %s could not be built: %s", invoice.id, type(exc).__name__)
            detail = f": {exc}" if isinstance(exc, ValueError) else ""
            broken.append((invoice, f"O documento não pôde ser preparado para a AGT{detail}"))
        else:
            sendable.append(invoice)
    return sendable, documents, broken


def _claim(
    db: Session, submission_id: int, operations: tuple[AgtOperation, ...], now: datetime
) -> AgtSubmission | None:
    """Lease the submission before calling the AGT, so a crash or a second worker never sends it twice at once."""
    submission = (
        db.query(AgtSubmission)
        .filter(
            AgtSubmission.id == submission_id,
            AgtSubmission.completed_at.is_(None),
            AgtSubmission.next_operation.in_(operations),
            AgtSubmission.next_poll_at <= now,
        )
        .populate_existing()
        .with_for_update(skip_locked=True)
        .first()
    )
    if submission is None:
        return None
    submission.attempts = (submission.attempts or 0) + 1
    submission.next_poll_at = now + timedelta(seconds=settings.AGT_TIMEOUT_SECONDS * 4 + 60)
    submission.error_kind = None
    return submission


def _lease(submission: AgtSubmission) -> tuple:
    return submission.next_operation, submission.attempts, submission.send_attempts, submission.completed_at


def _still_ours(db: Session, submission: AgtSubmission, lease: tuple) -> bool:
    db.refresh(submission, with_for_update=True)
    return _lease(submission) == lease


def _register(
    db: Session, submission: AgtSubmission, ctx: FiscalContext, client: AgtClient, clock: Clock, counts: dict
) -> bool:
    """Returns True when the AGT asked to slow down."""
    linked = _linked(db, submission, AgtStatus.PENDING)
    submission.send_attempts += 1
    invoices, documents, broken = _build_documents(linked)
    for invoice, message in broken:
        _retry_alone(db, submission, [invoice], [_message(message)], clock())
        counts["rejected"] += 1
    if not invoices:
        _complete(submission, clock())
        db.commit()
        return False
    # The same UUID is only repeated for the same documents, as in a resend after a timeout.
    if submission.document_count not in (None, len(invoices)):
        submission.submission_uuid = str(uuid4())
    submission.document_count = len(invoices)
    payload = build_registar_factura(ctx.tax_registration_number, documents, submission.submission_uuid)
    credentials = ctx.credentials
    lease = _lease(submission)
    db.commit()

    response: dict = {}
    error: AgtError | None = None
    counts["requests"] += 1
    try:
        response = client.registar_factura(payload, credentials)
        if not _text(response.get("requestID")):
            errors = normalize_errors(response)
            raise error_from_response(errors, 200) if errors else AgtTransientError(
                "A AGT não devolveu requestID", uncertain=True
            )
    except AgtError as exc:
        error = exc

    now = clock()
    if not _still_ours(db, submission, lease):
        db.commit()
        return False
    invoices = _linked(db, submission, AgtStatus.PENDING)
    if isinstance(error, AgtTransientError):
        _defer(submission, invoices, error, now + retry_delay(submission.send_attempts), AgtErrorKind.TEMPORARY)
        outcome = "deferred"
    elif isinstance(error, AgtRejectedError) and error.permanent:
        _defer(submission, invoices, error, None, AgtErrorKind.BLOCKED)
        submission.submission_uuid = str(uuid4())
        outcome = "rejected"
    elif error is not None:
        submission.last_error = error.message
        by_document, general = _errors_by_document(error.errors, invoices)
        refused = [(i, by_document[i.document_number]) for i in invoices if i.document_number in by_document]
        others = [invoice for invoice in invoices if invoice.document_number not in by_document]
        _settle_refused(db, submission, refused, now)
        if refused and others:
            _open_submission(
                db, submission.clinic_id, others, AgtOperation.REGISTER, when=now,
                send_attempts=submission.send_attempts,
            )
        else:
            _retry_alone(db, submission, others, general or _error_entries(error), now)
        _complete(submission, now)
        outcome = "rejected"
    else:
        submission.request_id = _text(response["requestID"])
        submission.next_operation = AgtOperation.STATUS
        submission.next_poll_at = now
        submission.attempts = 0
        submission.last_error = None
        by_document, _ = _errors_by_document(normalize_errors(response), invoices)
        for invoice in invoices:
            invoice.agt_status = AgtStatus.SUBMITTED
            invoice.agt_submitted_at = now
            invoice.agt_errors = None
        refused = [(i, by_document[i.document_number]) for i in invoices if i.document_number in by_document]
        _settle_refused(db, submission, refused, now, _text(response.get("successRequestID")))
        if len(refused) == len(invoices):
            _complete(submission, now)
        outcome = "submitted"
    counts[outcome] += len(invoices)
    if error is not None:
        logger.warning("AGT submission %s %s: %s", submission.id, outcome, error.message)
    db.commit()
    return isinstance(error, AgtTransientError) and error.rate_limited


def _waiting_reference():
    source = aliased(Invoice)
    sibling = aliased(Invoice)
    return or_(
        exists().where(and_(
            source.id == Invoice.reference_invoice_id,
            source.agt_status.in_(WAITING_FOR_AGT),
            source.document_status != AgtDocumentStatus.CANCELLED,
        )),
        exists().where(and_(
            sibling.reference_invoice_id == Invoice.reference_invoice_id,
            sibling.id < Invoice.id,
            sibling.document_type == InvoiceDocumentType.CREDIT_NOTE,
            sibling.agt_status.in_(WAITING_FOR_AGT),
            sibling.document_status != AgtDocumentStatus.CANCELLED,
        )),
    )


def _queue_new_documents(db: Session, clinic_id: int | None, invoice_ids: list[int] | None, now: datetime) -> None:
    """Batch documents never sent. Credit notes and receipts wait until the AGT has decided their source."""
    query = db.query(Invoice).filter(
        Invoice.agt_status == AgtStatus.PENDING,
        Invoice.agt_submission_id.is_(None),
        Invoice.document_number.is_not(None),
        ~_waiting_reference(),
    )
    if clinic_id is not None:
        query = query.filter(Invoice.clinic_id == clinic_id)
    if invoice_ids is not None:
        query = query.filter(Invoice.id.in_(invoice_ids))
    grouped: dict[int, list[Invoice]] = defaultdict(list)
    for invoice in query.order_by(Invoice.clinic_id, Invoice.id).with_for_update(skip_locked=True).all():
        grouped[invoice.clinic_id].append(invoice)
    for group_clinic_id, invoices in grouped.items():
        for start in range(0, len(invoices), MAX_DOCUMENTS_PER_REQUEST):
            _open_submission(
                db, group_clinic_id, invoices[start:start + MAX_DOCUMENTS_PER_REQUEST], AgtOperation.REGISTER, when=now
            )
    db.commit()


def _due(
    db: Session,
    operations: tuple[AgtOperation, ...],
    now: datetime,
    clinic_id: int | None,
    submission_ids: list[int] | None,
) -> list[tuple[int, int]]:
    query = db.query(AgtSubmission.id, AgtSubmission.clinic_id).filter(
        AgtSubmission.completed_at.is_(None),
        AgtSubmission.next_operation.in_(operations),
        AgtSubmission.next_poll_at <= now,
    )
    if clinic_id is not None:
        query = query.filter(AgtSubmission.clinic_id == clinic_id)
    if submission_ids is not None:
        query = query.filter(AgtSubmission.id.in_(submission_ids))
    return [(row.id, row.clinic_id) for row in query.order_by(AgtSubmission.id).all()]


def _context(db: Session, clinic_id: int) -> FiscalContext | None:
    try:
        ctx = load_fiscal_context(db, clinic_id, require_enabled=False)
        ctx.credentials  # noqa: B018 - decrypts the stored password, which may fail
        software_private_key()
    except (FiscalConfigError, FiscalKeyError) as exc:
        logger.warning("Skipping AGT calls for clinic %s: %s", clinic_id, exc)
        return None
    except (OSError, ValueError) as exc:
        logger.error("The software signing key could not be loaded: %s", type(exc).__name__)
        return None
    return ctx


def _clock(now: datetime | None) -> Clock:
    return (lambda: now) if now is not None else utc_now


def submit_pending(
    db: Session,
    *,
    clinic_id: int | None = None,
    invoice_ids: list[int] | None = None,
    client: AgtClient | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    client = client or get_agt_client()
    clock = _clock(now)
    _queue_new_documents(db, clinic_id, invoice_ids, clock())
    submission_ids = None
    if invoice_ids is not None:
        rows = db.query(Invoice.agt_submission_id).filter(
            Invoice.id.in_(invoice_ids), Invoice.agt_submission_id.is_not(None)
        )
        submission_ids = [row.agt_submission_id for row in rows]

    counts = {"submitted": 0, "rejected": 0, "deferred": 0, "skipped": 0, "requests": 0}
    throttled = set()
    operations = (AgtOperation.REGISTER,)
    for submission_id, group_clinic_id in _due(db, operations, clock(), clinic_id, submission_ids):
        if group_clinic_id in throttled:
            continue
        ctx = _context(db, group_clinic_id)
        if ctx is None:
            counts["skipped"] += db.query(Invoice).filter(Invoice.agt_submission_id == submission_id).count()
            continue
        submission = _claim(db, submission_id, operations, clock())
        if submission is not None and _register(db, submission, ctx, client, clock, counts):
            throttled.add(group_clinic_id)
    return counts


def _apply_status(db: Session, submission: AgtSubmission, response: dict, now: datetime) -> None:
    statuses = {
        str(entry.get("documentNo")): entry
        for entry in response.get("documentStatusList") or []
        if isinstance(entry, dict)
    }
    invoices = _linked(db, submission, AgtStatus.SUBMITTED)
    by_document, general = _errors_by_document(normalize_errors(response), invoices)
    blocked = bool({error["idError"] for error in general} & PERMANENT_ERRORS)
    refused = []
    for invoice in invoices:
        entry = statuses.get(invoice.document_number) or {}
        status = entry.get("documentStatus")
        named = by_document.get(invoice.document_number)
        if status == "V":
            _mark_valid(invoice, now)
        elif status == "I":
            refused.append((invoice, normalize_errors(entry) or named or general or [GENERIC_REJECTION]))
        elif named:
            refused.append((invoice, named))
        elif blocked or invoice.document_status == AgtDocumentStatus.CANCELLED:
            _open_submission(
                db, submission.clinic_id, [invoice], AgtOperation.REGISTER,
                when=None if blocked else now + retry_delay(submission.send_attempts),
                send_attempts=submission.send_attempts,
                error_kind=AgtErrorKind.BLOCKED if blocked else AgtErrorKind.REJECTED,
                errors=general or [NOT_IN_RESULT],
            )
        else:
            _open_submission(
                db, submission.clinic_id, [invoice], AgtOperation.QUERY, when=now,
                send_attempts=submission.send_attempts, errors=general or [NOT_IN_RESULT],
            )
    _settle_refused(db, submission, refused, now, _text(response.get("successRequestID")))


def _handle_status(db: Session, submission: AgtSubmission, response: dict, now: datetime) -> str:
    code = _text(response.get("resultCode"))
    answered = _text(response.get("requestID"))
    errors = normalize_errors(response)
    if answered and answered != submission.request_id:
        raise AgtTransientError("A AGT respondeu sobre outro pedido")
    if not code:
        raise error_from_response(errors, 200) if errors else AgtTransientError("A AGT não devolveu resultCode")
    submission.result_code = code[:4]
    if code in {AGT_RESULT_TOO_EARLY, AGT_RESULT_IN_PROGRESS}:
        submission.next_poll_at = now + poll_backoff(submission.attempts)
        submission.last_error = None
        return "waiting"
    if code == AGT_RESULT_CANCELLED:
        _open_submission(
            db, submission.clinic_id, _linked(db, submission, AgtStatus.SUBMITTED), AgtOperation.REGISTER,
            when=now + retry_delay(submission.send_attempts), send_attempts=submission.send_attempts,
            error_kind=AgtErrorKind.TEMPORARY, errors=errors or [PROCESSING_CANCELLED],
        )
    elif code in {AGT_RESULT_DONE_ALL_VALID, AGT_RESULT_DONE_MIXED, AGT_RESULT_DONE_NONE_VALID}:
        _apply_status(db, submission, response, now)
    else:
        raise AgtTransientError(f"A AGT devolveu um resultado desconhecido ({code[:4]})", errors)
    submission.last_error = None
    _complete(submission, now)
    return "completed"


def _queried_state(response: dict, document_no: str) -> tuple[str, list[dict]]:
    """The published table (`validationStatus`) and example (`documentStatusList`) disagree; both are read."""
    result = response.get("statusFEResult")
    result = result if isinstance(result, dict) else response
    if result.get("documentNo") == document_no and result.get("documents"):
        status = result.get("validationStatus")
        if status in {"V", "P"}:
            return status, []
    for entry in response.get("documentStatusList") or []:
        if isinstance(entry, dict) and entry.get("documentNo") == document_no:
            errors = normalize_errors(entry)
            if entry.get("documentStatus") == "V":
                return "V", []
            if entry.get("documentStatus") == "I" and DUPLICATE_ERROR not in {e["idError"] for e in errors}:
                return "I", errors or [GENERIC_REJECTION]
    return "", []


def _handle_query(db: Session, submission: AgtSubmission, response: dict, now: datetime) -> str:
    errors = normalize_errors(response)
    if errors:
        raise error_from_response(errors, 200)
    for invoice in _linked(db, submission, AgtStatus.SUBMITTED):
        status, document_errors = _queried_state(response, invoice.document_number)
        if status == "V":
            _mark_valid(invoice, now)
        elif status == "P":
            _mark_valid(invoice, now, VALID_WITH_PENALTY)
        elif status == "I":
            invoice.agt_status = AgtStatus.INVALID
            invoice.agt_errors = document_errors
        else:
            raise AgtTransientError(UNCONFIRMED["descriptionError"])
    submission.last_error = None
    _complete(submission, now)
    return "completed"


def _poll(db: Session, submission: AgtSubmission, ctx: FiscalContext, client: AgtClient, clock: Clock) -> tuple[str, bool]:
    invoices = _linked(db, submission, AgtStatus.SUBMITTED)
    if not invoices:
        _complete(submission, clock())
        db.commit()
        return "completed", False
    querying = submission.next_operation == AgtOperation.QUERY
    nif = ctx.tax_registration_number
    if querying:
        payload = build_consultar_factura(nif, invoices[0].document_number, ctx.issuer_key)
    else:
        payload = build_obter_estado(nif, submission.request_id, ctx.issuer_key)
    credentials = ctx.credentials
    lease = _lease(submission)
    db.commit()

    error: AgtError | None = None
    response: dict = {}
    try:
        response = (client.consultar_factura if querying else client.obter_estado)(payload, credentials)
    except AgtError as exc:
        error = exc
    now = clock()
    if not _still_ours(db, submission, lease):
        db.commit()
        return "waiting", False
    outcome = "deferred"
    if error is None:
        try:
            outcome = (_handle_query if querying else _handle_status)(db, submission, response, now)
        except AgtError as exc:
            error = exc
    if error is not None:
        invoices = _linked(db, submission, AgtStatus.SUBMITTED)
        logger.warning("AGT check of submission %s failed: %s", submission.id, error.message)
        if querying and UNKNOWN_DOCUMENT_ERROR in error.codes and not error.codes & PERMANENT_ERRORS:
            submission.last_error = error.message
            _retry_alone(db, submission, invoices, _error_entries(error), now)
            _complete(submission, now)
        elif isinstance(error, AgtRejectedError) and error.permanent:
            _defer(submission, invoices, error, None, AgtErrorKind.BLOCKED)
        else:
            delay = retry_delay(submission.attempts) if querying else poll_backoff(submission.attempts)
            rejected = isinstance(error, AgtRejectedError)
            _defer(
                submission, invoices, error, now + delay,
                AgtErrorKind.REJECTED if rejected else AgtErrorKind.TEMPORARY,
            )
    db.commit()
    return outcome, isinstance(error, AgtTransientError) and error.rate_limited


def poll_submissions(
    db: Session,
    *,
    clinic_id: int | None = None,
    submission_ids: list[int] | None = None,
    client: AgtClient | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    client = client or get_agt_client()
    clock = _clock(now)
    counts = {"completed": 0, "waiting": 0, "deferred": 0, "skipped": 0}
    throttled = set()
    # Status first: it may queue lookups that the second pass answers in the same cycle.
    for operation in (AgtOperation.STATUS, AgtOperation.QUERY):
        for submission_id, group_clinic_id in _due(db, (operation,), clock(), clinic_id, submission_ids):
            if group_clinic_id in throttled:
                continue
            ctx = _context(db, group_clinic_id)
            if ctx is None:
                counts["skipped"] += 1
                continue
            submission = _claim(db, submission_id, (operation,), clock())
            if submission is None:
                continue
            outcome, slow_down = _poll(db, submission, ctx, client, clock)
            counts[outcome] += 1
            if slow_down:
                throttled.add(group_clinic_id)
    return counts


def release_stopped(
    db: Session, *, clinic_id: int | None = None, submission_ids: list[int] | None = None, now: datetime | None = None
) -> None:
    """Let refused or blocked calls run again now, after someone fixed the cause. Temporary waits are kept."""
    query = db.query(AgtSubmission).filter(
        AgtSubmission.completed_at.is_(None),
        AgtSubmission.error_kind.in_((AgtErrorKind.REJECTED, AgtErrorKind.BLOCKED)),
    )
    if clinic_id is not None:
        query = query.filter(AgtSubmission.clinic_id == clinic_id)
    if submission_ids is not None:
        query = query.filter(AgtSubmission.id.in_(submission_ids))
    query.update({AgtSubmission.next_poll_at: now or utc_now()}, synchronize_session="fetch")


def refresh_invoice(db: Session, invoice: Invoice, *, client: AgtClient | None = None, now: datetime | None = None) -> None:
    client = client or get_agt_client()
    if invoice.agt_submission_id and invoice.agt_status in WAITING_FOR_AGT:
        release_stopped(db, submission_ids=[invoice.agt_submission_id], now=now)
        db.commit()
    for _ in range(MAX_REFRESH_STEPS):
        before = (invoice.agt_status, invoice.agt_submission_id)
        if invoice.agt_status == AgtStatus.PENDING:
            submit_pending(db, invoice_ids=[invoice.id], client=client, now=now)
        elif invoice.agt_status == AgtStatus.SUBMITTED and invoice.agt_submission_id:
            poll_submissions(db, submission_ids=[invoice.agt_submission_id], client=client, now=now)
        db.refresh(invoice)
        if (invoice.agt_status, invoice.agt_submission_id) == before:
            break


def run_cycle(db: Session, *, client: AgtClient | None = None, now: datetime | None = None) -> dict[str, dict]:
    client = client or get_agt_client()
    return {
        "submit": submit_pending(db, client=client, now=now),
        "poll": poll_submissions(db, client=client, now=now),
    }
