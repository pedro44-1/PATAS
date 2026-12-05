from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from sqlalchemy.orm import object_session

from src.core.config import settings
from src.core.timezones import local_datetime
from src.models.invoice import (
    AgtDocumentStatus,
    Invoice,
    InvoiceDocumentType,
    InvoiceLine,
    InvoiceStatus,
)
from src.services.agt.constants import ANONYMOUS_CUSTOMER_TAX_ID
from src.services.agt.keys import software_private_key
from src.services.agt.signing import sign_jws
from src.services.agt.tax import money

ANONYMOUS_CUSTOMER_NAME = "Consumidor final"
DEFAULT_PRODUCT_CODES = {"SERVICE": "SERVICO", "PRODUCT": "PRODUTO"}


def fmt_amount(value: Decimal | float | None) -> str:
    return f"{money(Decimal(str(value or 0))):.2f}"


def fmt_quantity(value: Decimal | float) -> str:
    normalized = Decimal(str(value)).normalize()
    return format(normalized, "f")


def document_date(invoice: Invoice) -> str:
    return local_datetime(invoice.issued_at).date().isoformat()


def system_entry_date(invoice: Invoice) -> str:
    return local_datetime(invoice.system_entry_date or invoice.issued_at).strftime("%Y-%m-%dT%H:%M:%S")


def customer_tax_id(invoice: Invoice) -> str:
    return invoice.customer_nif or ANONYMOUS_CUSTOMER_TAX_ID


def company_name(invoice: Invoice) -> str:
    if not invoice.customer_nif:
        return ANONYMOUS_CUSTOMER_NAME
    return invoice.customer_name or ANONYMOUS_CUSTOMER_NAME


def document_totals(invoice: Invoice) -> dict[str, str]:
    return {
        "taxPayable": fmt_amount(invoice.tax_total),
        "netTotal": fmt_amount(invoice.subtotal),
        "grossTotal": fmt_amount(invoice.amount),
    }


def document_signature_fields(invoice: Invoice) -> list[tuple[str, Any]]:
    return [
        ("documentNo", invoice.document_number),
        ("taxRegistrationNumber", invoice.issuer_nif),
        ("documentType", invoice.document_type.value),
        ("documentDate", document_date(invoice)),
        ("customerTaxID", customer_tax_id(invoice)),
        ("customerCountry", invoice.customer_country or "AO"),
        ("companyName", company_name(invoice)),
        ("documentTotals", document_totals(invoice)),
    ]


def sign_document(invoice: Invoice, issuer_key: RSAPrivateKey) -> str:
    return sign_jws(document_signature_fields(invoice), issuer_key)


def _line(invoice: Invoice, line: InvoiceLine) -> dict:
    data: dict[str, Any] = {
        "lineNumber": str(line.line_number),
        "productCode": line.code or DEFAULT_PRODUCT_CODES.get(line.kind.value, "SERVICO"),
        "productDescription": line.description,
        "quantity": fmt_quantity(line.quantity),
        "unitOfMeasure": line.unit or "UN",
        "unitPrice": fmt_amount(line.unit_price),
        "unitPriceBase": fmt_amount(line.unit_price_base),
    }
    amount = fmt_amount(Decimal(line.quantity) * Decimal(line.unit_price_base))
    if invoice.document_type == InvoiceDocumentType.CREDIT_NOTE:
        reference_line = line.reference_line
        data["referenceInfo"] = {
            "reference": invoice.reference_invoice.document_number if invoice.reference_invoice else "",
            "referenceItemLineNo": str(reference_line.line_number) if reference_line else "",
            "reason": invoice.reason or "",
        }
        data["debitAmount"] = amount
    else:
        data["creditAmount"] = amount
    tax: dict[str, str] = {
        "taxType": line.tax_type or "IVA",
        "taxCountryRegion": "AO",
        "taxCode": line.tax_code,
        "taxPercentage": fmt_amount(line.tax_rate),
        "taxContribution": fmt_amount(line.tax_amount),
    }
    if line.tax_code == "ISE" and line.tax_exemption_code:
        tax["taxExemptionCode"] = line.tax_exemption_code
    data["taxes"] = [tax]
    data["settlementAmount"] = fmt_amount(line.settlement_amount)
    return data


def receipt_credit_notes(receipt: Invoice) -> list[Invoice]:
    source = receipt.reference_invoice
    if source is None:
        return []
    session = object_session(receipt)
    query = session.query(Invoice).filter(
        Invoice.clinic_id == receipt.clinic_id,
        Invoice.reference_invoice_id == source.id,
        Invoice.document_type == InvoiceDocumentType.CREDIT_NOTE,
        Invoice.status != InvoiceStatus.CANCELLED,
        Invoice.document_number.is_not(None),
    )
    if receipt.issued_at is not None:
        query = query.filter(Invoice.issued_at <= receipt.issued_at)
    return query.order_by(Invoice.id).all()


def _payment_receipt(receipt: Invoice) -> dict:
    source = receipt.reference_invoice
    entries = [{
        "lineNo": "1",
        "sourceDocumentID": {"originatingON": source.document_number, "documentDate": document_date(source)},
        "creditAmount": fmt_amount(source.subtotal),
    }]
    for index, credit_note in enumerate(receipt_credit_notes(receipt), start=2):
        entries.append({
            "lineNo": str(index),
            "sourceDocumentID": {
                "originatingON": credit_note.document_number,
                "documentDate": document_date(credit_note),
            },
            "debitAmount": fmt_amount(credit_note.subtotal),
        })
    return {"sourceDocuments": entries}


def build_document(invoice: Invoice) -> dict:
    document: dict[str, Any] = {
        "documentNo": invoice.document_number,
        "documentStatus": invoice.document_status.value,
    }
    if invoice.document_status == AgtDocumentStatus.CANCELLED and invoice.cancel_reason:
        document["documentCancelReason"] = invoice.cancel_reason.value
    if invoice.document_status == AgtDocumentStatus.CORRECTION and invoice.rejected_document_no:
        document["rejectedDocumentNo"] = invoice.rejected_document_no
    document.update({
        "jwsDocumentSignature": invoice.document_signature,
        "documentDate": document_date(invoice),
        "documentType": invoice.document_type.value,
        "eacCode": invoice.eac_code,
        "systemEntryDate": system_entry_date(invoice),
        "customerTaxID": customer_tax_id(invoice),
        "customerCountry": invoice.customer_country or "AO",
        "companyName": company_name(invoice),
    })
    if invoice.document_type == InvoiceDocumentType.RECEIPT:
        document["paymentReceipt"] = _payment_receipt(invoice)
    else:
        document["lines"] = [_line(invoice, line) for line in invoice.lines]
    document["documentTotals"] = document_totals(invoice)
    return document


def submission_timestamp(now: datetime | None = None) -> str:
    value = (now or datetime.now(UTC)).astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def software_info() -> dict:
    detail = [
        ("productId", settings.AGT_SOFTWARE_PRODUCT_ID),
        ("productVersion", settings.AGT_SOFTWARE_PRODUCT_VERSION),
        ("softwareValidationNumber", settings.AGT_SOFTWARE_VALIDATION_NUMBER or "MOCK"),
    ]
    return {
        "softwareInfoDetail": dict(detail),
        "jwsSoftwareSignature": sign_jws(detail, software_private_key()),
    }


def request_header(tax_registration_number: str, submission_uuid: str | None = None) -> dict:
    return {
        "schemaVersion": settings.AGT_SCHEMA_VERSION,
        "submissionUUID": submission_uuid or str(uuid4()),
        "taxRegistrationNumber": tax_registration_number,
        "submissionTimeStamp": submission_timestamp(),
        "softwareInfo": software_info(),
    }


def _signed_request(
    tax_registration_number: str, fields: list[tuple[str, Any]], issuer_key: RSAPrivateKey
) -> dict:
    payload = request_header(tax_registration_number)
    payload.update(dict(fields))
    payload["jwsSignature"] = sign_jws(
        [("taxRegistrationNumber", tax_registration_number), *fields], issuer_key
    )
    return payload


def build_registar_factura(tax_registration_number: str, documents: list[dict], submission_uuid: str) -> dict:
    payload = request_header(tax_registration_number, submission_uuid)
    payload["numberOfEntries"] = str(len(documents))
    payload["documents"] = documents
    return payload


def build_obter_estado(tax_registration_number: str, request_id: str, issuer_key: RSAPrivateKey) -> dict:
    return _signed_request(tax_registration_number, [("requestID", request_id)], issuer_key)


def build_consultar_factura(tax_registration_number: str, invoice_no: str, issuer_key: RSAPrivateKey) -> dict:
    return _signed_request(tax_registration_number, [("invoiceNo", invoice_no)], issuer_key)


def build_solicitar_serie(
    tax_registration_number: str,
    *,
    series_year: int,
    document_type: str,
    establishment_number: str,
    contingency: bool,
    issuer_key: RSAPrivateKey,
) -> dict:
    return _signed_request(
        tax_registration_number,
        [
            ("seriesYear", str(series_year)),
            ("documentType", document_type),
            ("establishmentNumber", establishment_number),
            ("seriesContingencyIndicator", "C" if contingency else "N"),
        ],
        issuer_key,
    )


def build_listar_series(
    tax_registration_number: str,
    *,
    establishment_number: str,
    issuer_key: RSAPrivateKey,
    series_code: str | None = None,
    series_year: int | None = None,
    series_status: str | None = None,
    document_type: str | None = None,
) -> dict:
    optional = [
        ("seriesCode", series_code),
        ("seriesYear", str(series_year) if series_year else None),
        ("seriesStatus", series_status),
        ("documentType", document_type),
    ]
    fields = [(key, value) for key, value in optional if value]
    fields.append(("establishmentNumber", establishment_number))
    return _signed_request(tax_registration_number, fields, issuer_key)
