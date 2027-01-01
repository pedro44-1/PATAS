from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from sqlalchemy.orm import object_session

from src.core.config import settings
from src.core.timezones import local_datetime, stored_utc
from src.models.invoice import (
    RECEIPT_TYPES,
    AgtDocumentStatus,
    Invoice,
    InvoiceDocumentType,
    InvoiceLine,
    InvoiceStatus,
)
from src.services.agt.constants import ANONYMOUS_CUSTOMER_TAX_ID, OPERATION_TYPES
from src.services.agt.keys import software_private_key
from src.services.agt.signing import read_jws_claims, sign_jws
from src.services.agt.tax import CENT

ANONYMOUS_CUSTOMER_NAME = "Consumidor final"
DEFAULT_PRODUCT_CODES = {"SERVICE": "SERVICO", "PRODUCT": "PRODUTO"}


RECEIPT_TYPE_CODES = {item.value for item in RECEIPT_TYPES}


class AgtValidationError(ValueError):
    pass


def json_number(value: Decimal | float | None) -> int | float:
    number = Decimal(str(value or 0))
    return int(number) if number == number.to_integral_value() else float(number)


def document_date(invoice: Invoice) -> str:
    return local_datetime(invoice.issued_at).date().isoformat()


def system_entry_date(invoice: Invoice) -> str:
    return stored_utc(invoice.system_entry_date or invoice.issued_at).strftime("%Y-%m-%dT%H:%M:%SZ")


def customer_tax_id(invoice: Invoice) -> str:
    return invoice.customer_nif or ANONYMOUS_CUSTOMER_TAX_ID


def company_name(invoice: Invoice) -> str:
    if settings.AGT_COMPANY_NAME_SOURCE == "issuer":
        return invoice.issuer_name or ""
    if not invoice.customer_nif:
        return ANONYMOUS_CUSTOMER_NAME
    return invoice.customer_name or ANONYMOUS_CUSTOMER_NAME


def document_totals(invoice: Invoice) -> dict[str, int | float]:
    return {
        "taxPayable": json_number(invoice.tax_total),
        "netTotal": json_number(invoice.subtotal),
        "grossTotal": json_number(invoice.amount),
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
        "lineNumber": line.line_number,
        "operationType": OPERATION_TYPES[line.kind.value],
        "productCode": line.code or DEFAULT_PRODUCT_CODES[line.kind.value],
        "productDescription": line.description,
        "quantity": json_number(line.quantity),
        "unitOfMeasure": line.unit or "UN",
        # The columns predate schema 2: unit_price is the price before discount, unit_price_base after it.
        "unitPriceBase": json_number(line.unit_price),
        "unitPrice": json_number(line.unit_price_base),
    }
    if invoice.document_type == InvoiceDocumentType.CREDIT_NOTE:
        data["referenceInfo"] = {
            "reference": invoice.reference_invoice.document_number if invoice.reference_invoice else "",
            "reason": invoice.reason or "",
        }
        data["debitAmount"] = json_number(line.subtotal)
    else:
        data["creditAmount"] = json_number(line.subtotal)
    tax: dict[str, Any] = {
        "taxType": line.tax_type or "IVA",
        "taxCountryRegion": "AO",
        "taxCode": line.tax_code,
        "taxPercentage": json_number(line.tax_rate),
        "taxContribution": json_number(line.tax_amount),
    }
    if line.tax_code == "ISE" and line.tax_exemption_code:
        tax["taxExemptionCode"] = line.tax_exemption_code
    data["taxes"] = [tax]
    data["settlementAmount"] = json_number(line.settlement_amount)
    return data


def receipt_credit_notes(receipt: Invoice) -> list[Invoice]:
    source = receipt.reference_invoice
    if source is None:
        return []
    session = object_session(source)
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
        "lineNo": 1,
        "sourceDocumentID": {"OriginatingON": source.document_number, "documentDate": document_date(source)},
        "creditAmount": json_number(source.subtotal),
    }]
    for index, credit_note in enumerate(receipt_credit_notes(receipt), start=2):
        entries.append({
            "lineNo": index,
            "sourceDocumentID": {
                "OriginatingON": credit_note.document_number,
                "documentDate": document_date(credit_note),
            },
            "debitAmount": json_number(credit_note.subtotal),
        })
    return {"sourceDocuments": entries}


def build_document(invoice: Invoice) -> dict:
    signed = (
        read_jws_claims(invoice.document_signature)
        if invoice.document_signature
        else dict(document_signature_fields(invoice))
    )
    document: dict[str, Any] = {
        "documentNo": signed["documentNo"],
        "documentStatus": invoice.document_status.value,
    }
    if invoice.document_status == AgtDocumentStatus.CANCELLED and invoice.cancel_reason:
        document["documentCancelReason"] = invoice.cancel_reason.value
    if invoice.document_status == AgtDocumentStatus.CORRECTION and invoice.rejected_document_no:
        document["rejectedDocumentNo"] = invoice.rejected_document_no
    document.update({
        "jwsDocumentSignature": invoice.document_signature,
        "documentDate": signed["documentDate"],
        "documentType": signed["documentType"],
        "eacCode": invoice.eac_code,
        "systemEntryDate": system_entry_date(invoice),
        "customerTaxID": signed["customerTaxID"],
        "customerCountry": signed["customerCountry"],
        "companyName": signed["companyName"],
    })
    if invoice.document_type in RECEIPT_TYPES:
        document["paymentReceipt"] = _payment_receipt(invoice)
    else:
        document["lines"] = [_line(invoice, line) for line in invoice.lines]
    document["documentTotals"] = signed["documentTotals"]
    return document


def _check_text(value: Any, label: str, minimum: int, maximum: int) -> None:
    if not isinstance(value, str) or not value.strip() or not minimum <= len(value) <= maximum:
        size = str(maximum) if minimum == maximum else f"{minimum} a {maximum}"
        raise AgtValidationError(f"{label} tem de ter {size} caracteres")


def _amount(value: Any, label: str) -> Decimal:
    number = Decimal(str(value))
    if number < 0:
        raise AgtValidationError(f"{label} não pode ser negativo")
    if number != number.quantize(CENT):
        raise AgtValidationError(f"{label} não pode ter mais de 2 casas decimais")
    return number


def _sides(entry: dict, label: str) -> tuple[Decimal, Decimal]:
    if ("debitAmount" in entry) == ("creditAmount" in entry):
        raise AgtValidationError(f"{label} exige exactamente um valor, a débito ou a crédito")
    return (
        _amount(entry.get("debitAmount", 0), f"{label}: valor a débito"),
        _amount(entry.get("creditAmount", 0), f"{label}: valor a crédito"),
    )


def _check_line(line: dict, number: int, is_credit_note: bool) -> tuple[Decimal, Decimal, Decimal]:
    label = f"Linha {number}"
    if line["lineNumber"] != number:
        raise AgtValidationError("A numeração das linhas tem de começar em 1 e ser sequencial")
    _check_text(line["operationType"], f"{label}: tipo de operação", 2, 3)
    _check_text(line["productCode"], f"{label}: código", 1, 60)
    _check_text(line["productDescription"], f"{label}: descrição", 1, 200)
    _check_text(line["unitOfMeasure"], f"{label}: unidade", 1, 20)
    if is_credit_note:
        reference = line.get("referenceInfo") or {}
        _check_text(reference.get("reference"), f"{label}: documento de referência", 1, 60)
        _check_text(reference.get("reason"), f"{label}: motivo", 1, 60)
    debit, credit = _sides(line, label)
    base = _amount(line["unitPriceBase"], f"{label}: preço base")
    _amount(line["unitPrice"], f"{label}: preço unitário")
    settlement = _amount(line["settlementAmount"], f"{label}: desconto")
    expected = Decimal(str(line["quantity"])) * base - settlement
    if abs(expected - (debit + credit)) > CENT:
        raise AgtValidationError(
            f"{label}: o valor {debit + credit} difere de quantidade × preço base − desconto ({expected}) (E21)"
        )
    tax_total = Decimal(0)
    for tax in line["taxes"]:
        tax_total += _amount(tax["taxContribution"], f"{label}: imposto")
        if tax["taxCode"] == "ISE" or "taxExemptionCode" in tax:
            _check_text(tax.get("taxExemptionCode"), f"{label}: código de isenção", 3, 3)
    return debit, credit, tax_total


def validate_document(document: dict) -> None:
    """Refuse locally what AGT would reject, so a bad document never consumes a series number."""
    document_type = document["documentType"]
    is_credit_note = document_type == InvoiceDocumentType.CREDIT_NOTE.value
    _check_text(document["companyName"], "O nome do cliente", 1, 200)
    _check_text(document["customerTaxID"], "O NIF do cliente", 1, 50)
    _check_text(document["customerCountry"], "O país do cliente", 2, 2)
    _check_text(document["eacCode"], "O código CAE", 5, 5)
    totals = {key: _amount(value, key) for key, value in document["documentTotals"].items()}
    if totals["grossTotal"] != totals["netTotal"] + totals["taxPayable"]:
        raise AgtValidationError("O total com imposto difere do total sem imposto mais o imposto (E24)")

    if document_type in RECEIPT_TYPE_CODES:
        sources = document["paymentReceipt"]["sourceDocuments"]
        sides = []
        for number, source in enumerate(sources, start=1):
            _check_text(source["sourceDocumentID"]["OriginatingON"], f"Documento de origem {number}", 1, 60)
            sides.append(_sides(source, f"Documento de origem {number}"))
        net = sum((credit - debit for debit, credit in sides), Decimal(0))
        if totals["netTotal"] != net:
            raise AgtValidationError("O total sem imposto difere da soma dos documentos de origem (E23)")
        return

    if not document["lines"]:
        raise AgtValidationError("O documento não tem linhas")
    lines = [_check_line(line, number, is_credit_note) for number, line in enumerate(document["lines"], start=1)]
    debit, credit, tax = (sum(values, Decimal(0)) for values in zip(*lines, strict=True))
    if is_credit_note and debit <= credit:
        raise AgtValidationError("Numa nota de crédito, a soma a débito tem de ser superior à soma a crédito (E16)")
    if not is_credit_note and credit <= debit:
        raise AgtValidationError("O valor do documento tem de ser superior a zero (E17)")
    if totals["taxPayable"] != tax:
        raise AgtValidationError("O total de imposto difere da soma das linhas (E22)")
    if totals["netTotal"] != debit + credit:
        raise AgtValidationError("O total sem imposto difere da soma das linhas (E23)")


def submission_timestamp(now: datetime | None = None) -> str:
    value = (now or datetime.now(UTC)).astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def software_info(*, for_series: bool = False) -> dict:
    core = [
        ("productId", settings.AGT_SOFTWARE_PRODUCT_ID),
        ("productVersion", settings.AGT_SOFTWARE_PRODUCT_VERSION),
        ("softwareValidationNumber", settings.AGT_SOFTWARE_VALIDATION_NUMBER or "MOCK"),
    ]
    omit_version = for_series and settings.AGT_SERIES_OMIT_SIGNATURE_VERSION
    detail = core if omit_version else [*core, ("signatureVersion", settings.AGT_SIGNATURE_VERSION)]
    signed = core if settings.AGT_SOFTWARE_SIGNATURE_SCOPE == "core" else detail
    return {
        "softwareInfoDetail": dict(detail),
        "jwsSoftwareSignature": sign_jws(signed, software_private_key()),
    }


def request_header(
    tax_registration_number: str, submission_uuid: str | None = None, *, for_series: bool = False
) -> dict:
    return {
        "schemaVersion": settings.AGT_SCHEMA_VERSION,
        "submissionUUID": submission_uuid or str(uuid4()),
        "taxRegistrationNumber": tax_registration_number,
        "submissionTimeStamp": submission_timestamp(),
        "softwareInfo": software_info(for_series=for_series),
    }


def _signed_request(
    tax_registration_number: str,
    fields: dict[str, Any],
    signed: list[tuple[str, Any]],
    issuer_key: RSAPrivateKey,
    *,
    for_series: bool = False,
) -> dict:
    return {
        **request_header(tax_registration_number, for_series=for_series),
        "jwsSignature": sign_jws([("taxRegistrationNumber", tax_registration_number), *signed], issuer_key),
        **fields,
    }


def build_registar_factura(tax_registration_number: str, documents: list[dict], submission_uuid: str) -> dict:
    payload = request_header(tax_registration_number, submission_uuid)
    payload["numberOfEntries"] = len(documents)
    payload["documents"] = documents
    return payload


def build_obter_estado(tax_registration_number: str, request_id: str, issuer_key: RSAPrivateKey) -> dict:
    return _signed_request(
        tax_registration_number, {"requestID": request_id}, [("requestID", request_id)], issuer_key
    )


def build_consultar_factura(tax_registration_number: str, invoice_no: str, issuer_key: RSAPrivateKey) -> dict:
    return _signed_request(
        tax_registration_number,
        {settings.AGT_QUERY_DOCUMENT_PARAMETER: invoice_no},
        [("documentNo", invoice_no)],
        issuer_key,
    )


def build_solicitar_serie(
    tax_registration_number: str,
    *,
    series_year: int,
    document_type: str,
    establishment_number: str,
    contingency: bool,
    issuer_key: RSAPrivateKey,
) -> dict:
    fields = {
        "seriesYear": series_year,
        "documentType": document_type,
        "establishmentNumber": establishment_number,
        "seriesContingencyIndicator": "C" if contingency else "N",
    }
    signed_names = ["establishmentNumber", "seriesYear", "documentType"]
    if settings.AGT_SERIES_SIGNATURE_INCLUDES_CONTINGENCY:
        signed_names.append("seriesContingencyIndicator")
    return _signed_request(
        tax_registration_number,
        fields,
        [(name, fields[name]) for name in signed_names],
        issuer_key,
        for_series=True,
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
    optional = {
        "seriesCode": series_code,
        "seriesYear": series_year,
        "documentType": document_type,
        "establishmentNumber": establishment_number,
        "seriesStatus": series_status,
    }
    fields = {key: value for key, value in optional.items() if value}
    return _signed_request(tax_registration_number, fields, [], issuer_key, for_series=True)
