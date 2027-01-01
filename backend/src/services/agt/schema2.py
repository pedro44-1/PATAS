"""Structural and arithmetic checks of AGT schema 2.0 requests, used by the strict mock client."""
import re
from collections.abc import Callable
from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal
from typing import Any

SCHEMA_VERSION = "2.0"
FORMAT_ERROR = "FORMATO"
CENT = Decimal("0.01")
MAX_DOCUMENTS = 30
RECEIPT_TYPES = frozenset({"RG", "AR"})
DOCUMENT_TYPES = RECEIPT_TYPES | {
    "FA", "FT", "FR", "FG", "GF", "AC", "TV", "RE", "ND", "NC", "AF", "RP", "RA", "CS", "LD",
}
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", re.IGNORECASE)
_JWS = re.compile(r"[\w-]+\.[\w-]+\.[\w-]+")


class _Checker:
    def __init__(self, document_no: str | None = None):
        self.errors: list[dict] = []
        self.document_no = document_no

    def fail(self, message: str, code: str = FORMAT_ERROR) -> None:
        error = {"idError": code, "descriptionError": message}
        if self.document_no:
            error["documentNo"] = self.document_no
        self.errors.append(error)

    def object(self, value: Any, name: str) -> dict:
        if isinstance(value, dict):
            return value
        self.fail(f"{name} deve ser um objecto")
        return {}

    def items(self, value: Any, name: str) -> list[dict]:
        if not isinstance(value, list) or not value:
            self.fail(f"{name} exige pelo menos um elemento")
            return []
        return [self.object(item, f"{name}[{index}]") for index, item in enumerate(value)]

    def text(self, source: dict, key: str, minimum: int = 1, maximum: int = 200) -> str:
        value = source.get(key)
        if isinstance(value, str) and value.strip() and minimum <= len(value) <= maximum:
            return value
        self.fail(f"{key} deve ser texto com {minimum} a {maximum} caracteres")
        return ""

    def choice(self, source: dict, key: str, allowed: set[str] | frozenset[str]) -> str:
        value = source.get(key)
        if isinstance(value, str) and value in allowed:
            return value
        self.fail(f"{key} deve ser {', '.join(sorted(allowed))}")
        return ""

    def integer(self, source: dict, key: str, expected: int | None = None) -> None:
        value = source.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            self.fail(f"{key} deve ser um número inteiro positivo")
        elif expected is not None and value != expected:
            self.fail(f"{key} deve ser {expected}")

    def number(self, source: dict, key: str, *, money: bool = True, signed: bool = False) -> Decimal | None:
        value = source.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            self.fail(f"{key} deve ser um número JSON")
            return None
        number = Decimal(str(value))
        if not number.is_finite():
            self.fail(f"{key} deve ser um número finito")
            return None
        if number < 0 and not signed:
            self.fail(f"{key} não pode ser negativo")
        if money and number != number.quantize(CENT, ROUND_DOWN):
            self.fail(f"{key} não pode ter mais de 2 casas decimais")
        return number

    def moment(self, source: dict, key: str, parser: Callable[[str], Any]) -> None:
        try:
            parser(source.get(key))
        except (TypeError, ValueError):
            self.fail(f"{key} tem um formato de data inválido")

    def signature(self, source: dict, key: str) -> None:
        value = source.get(key)
        if not isinstance(value, str) or not _JWS.fullmatch(value):
            self.fail(f"{key} deve ser um JWS compacto")


def _check_header(check: _Checker, payload: dict) -> None:
    if payload.get("schemaVersion") != SCHEMA_VERSION:
        check.fail(f"schemaVersion deve ser {SCHEMA_VERSION}")
    if not _UUID.fullmatch(str(payload.get("submissionUUID"))):
        check.fail("submissionUUID deve ser um UUID")
    check.text(payload, "taxRegistrationNumber", 1, 15)
    check.moment(payload, "submissionTimeStamp", datetime.fromisoformat)
    software = check.object(payload.get("softwareInfo"), "softwareInfo")
    detail = check.object(software.get("softwareInfoDetail"), "softwareInfoDetail")
    for key in ("productId", "productVersion", "softwareValidationNumber"):
        check.text(detail, key)
    if "signatureVersion" in detail:
        check.integer(detail, "signatureVersion")
    check.signature(software, "jwsSoftwareSignature")


def _check_tax(check: _Checker, tax: dict) -> Decimal:
    check.text(tax, "taxType", 2, 4)
    check.text(tax, "taxCountryRegion", 2, 6)
    code = check.text(tax, "taxCode", 2, 10)
    if "taxPercentage" in tax:
        check.number(tax, "taxPercentage")
    if code == "ISE" or "taxExemptionCode" in tax:
        check.text(tax, "taxExemptionCode", 3, 3)
    return check.number(tax, "taxContribution") or Decimal(0)


def _check_lines(check: _Checker, document: dict, document_type: str) -> tuple[Decimal, Decimal]:
    debit = credit = tax_total = Decimal(0)
    for index, line in enumerate(check.items(document.get("lines"), "lines"), start=1):
        check.integer(line, "lineNumber", index)
        check.text(line, "operationType", 2, 3)
        check.text(line, "productCode", 1, 60)
        check.text(line, "productDescription", 1, 200)
        check.text(line, "unitOfMeasure", 1, 20)
        quantity = check.number(line, "quantity", money=False)
        check.number(line, "unitPrice")
        base = check.number(line, "unitPriceBase")
        settlement = check.number(line, "settlementAmount") or Decimal(0)
        if ("debitAmount" in line) == ("creditAmount" in line):
            check.fail(f"A linha {index} exige exactamente um de debitAmount e creditAmount")
        else:
            key = "debitAmount" if "debitAmount" in line else "creditAmount"
            amount = check.number(line, key)
            if amount is not None:
                debit += amount if key == "debitAmount" else 0
                credit += amount if key == "creditAmount" else 0
                if quantity is not None and base is not None and abs(quantity * base - settlement - amount) > CENT:
                    check.fail(f"O valor da linha {index} difere de quantidade × preço base − desconto", "E21")
        for tax in check.items(line.get("taxes"), "taxes"):
            tax_total += _check_tax(check, tax)
        if document_type == "NC":
            reference = line.get("referenceInfo")
            if not isinstance(reference, dict) or not reference.get("reference"):
                check.fail(f"A linha {index} da nota de crédito exige referenceInfo.reference", "E13")
    if document_type == "NC" and debit <= credit:
        check.fail("Numa NC a soma a débito tem de ser superior à soma a crédito", "E16")
    if document_type != "NC" and credit <= debit:
        check.fail("A soma a crédito tem de ser superior à soma a débito", "E17")
    return abs(credit - debit), tax_total


def _check_receipt(check: _Checker, document: dict) -> Decimal:
    receipt = check.object(document.get("paymentReceipt"), "paymentReceipt")
    net = Decimal(0)
    for index, source in enumerate(check.items(receipt.get("sourceDocuments"), "sourceDocuments"), start=1):
        check.integer(source, "lineNo", index)
        reference = check.object(source.get("sourceDocumentID"), "sourceDocumentID")
        check.text(reference, "OriginatingON", 1, 60)
        check.moment(reference, "documentDate", date.fromisoformat)
        if ("debitAmount" in source) == ("creditAmount" in source):
            check.fail(f"O documento de origem {index} exige exactamente um de debitAmount e creditAmount")
        elif "creditAmount" in source:
            net += check.number(source, "creditAmount") or 0
        else:
            net -= check.number(source, "debitAmount") or 0
    return net


def validate_document(document: Any) -> list[dict]:
    check = _Checker(document.get("documentNo") if isinstance(document, dict) else None)
    document = check.object(document, "documents[]")
    if not document:
        return check.errors
    check.text(document, "documentNo", 8, 60)
    document_type = check.choice(document, "documentType", DOCUMENT_TYPES)
    status = check.choice(document, "documentStatus", {"N", "C", "A"})
    if status == "A":
        check.choice(document, "documentCancelReason", {"I", "N"})
    if status == "C":
        rejected = check.text(document, "rejectedDocumentNo", 8, 60)
        if rejected and rejected == document.get("documentNo"):
            check.fail("A correcção exige um novo número", "E46")
    elif "rejectedDocumentNo" in document:
        check.fail("rejectedDocumentNo só pode ser usado numa correcção")
    check.signature(document, "jwsDocumentSignature")
    check.moment(document, "documentDate", date.fromisoformat)
    check.moment(document, "systemEntryDate", datetime.fromisoformat)
    check.text(document, "customerTaxID", 1, 50)
    check.text(document, "customerCountry", 2, 2)
    check.text(document, "companyName", 1, 200)
    if "eacCode" in document:
        check.text(document, "eacCode", 5, 5)

    receipt = document_type in RECEIPT_TYPES
    tax_total = None
    if receipt:
        if document.get("lines"):
            check.fail(f"O tipo {document_type} não aceita lines")
        net = _check_receipt(check, document)
    else:
        if "paymentReceipt" in document:
            check.fail(f"O tipo {document_type} não aceita paymentReceipt")
        net, tax_total = _check_lines(check, document, document_type)

    totals = check.object(document.get("documentTotals"), "documentTotals")
    tax_payable, net_total, gross_total = (
        check.number(totals, key, signed=receipt) for key in ("taxPayable", "netTotal", "grossTotal")
    )
    if tax_total is not None and tax_payable is not None and tax_payable != tax_total:
        check.fail("taxPayable difere da soma dos impostos das linhas", "E22")
    if net_total is not None and net_total != net:
        check.fail("netTotal difere da soma das linhas ou dos documentos de origem", "E23")
    if None not in (tax_payable, net_total, gross_total) and gross_total != net_total + tax_payable:
        check.fail("grossTotal difere de netTotal + taxPayable", "E24")
    return check.errors


def validate_payload(operation: str, payload: dict) -> list[dict]:
    check = _Checker()
    _check_header(check, payload)
    if operation == "registarFactura":
        documents = payload.get("documents")
        documents = documents if isinstance(documents, list) else []
        if not 1 <= len(documents) <= MAX_DOCUMENTS:
            check.fail(f"documents aceita entre 1 e {MAX_DOCUMENTS} documentos")
        else:
            check.integer(payload, "numberOfEntries", len(documents))
        return check.errors + [error for document in documents for error in validate_document(document)]

    check.signature(payload, "jwsSignature")
    if operation == "obterEstado":
        check.text(payload, "requestID", 1, 15)
    elif operation == "consultarFactura":
        keys = [key for key in ("invoiceNo", "documentNo") if key in payload]
        if len(keys) == 1:
            check.text(payload, keys[0], 8, 60)
        else:
            check.fail("consultarFactura exige exactamente um de invoiceNo e documentNo")
    elif operation == "solicitarSerie":
        check.integer(payload, "seriesYear")
        check.choice(payload, "documentType", DOCUMENT_TYPES)
        check.text(payload, "establishmentNumber", 1, 200)
        check.choice(payload, "seriesContingencyIndicator", {"N", "C"})
    elif operation == "listarSeries":
        check.text(payload, "establishmentNumber", 1, 200)
        if "seriesYear" in payload:
            check.integer(payload, "seriesYear")
    return check.errors
