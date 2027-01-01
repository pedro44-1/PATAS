import base64
import json
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest

from src.services.agt.client import (
    AgtCredentials,
    AgtRejectedError,
    AgtTransientError,
    HttpAgtClient,
    MockAgtClient,
)
from src.services.agt.tax import (
    CreditedAmounts,
    TaxConfigurationError,
    compute_credit_line,
    compute_line,
    compute_totals,
    resolve_line_tax,
)


@pytest.fixture
def fiscal_series(fiscal_series, db_session, clinic):
    from conftest import make_series

    if "RG" not in fiscal_series:
        fiscal_series["RG"] = make_series(db_session, clinic.id, "RG")
    return fiscal_series


@pytest.mark.parametrize(
    ("regime", "tax_code", "exemption", "expected"),
    [
        ("GERAL", None, None, ("NOR", Decimal(14), None)),
        ("GERAL", "INT", None, ("INT", Decimal(7), None)),
        ("GERAL", "RED", None, ("RED", Decimal(5), None)),
        ("GERAL", "ISE", "M10", ("ISE", Decimal(0), "M10")),
        ("SIMPLIFICADO", "NOR", None, ("ISE", Decimal(0), "M00")),
        ("EXCLUSAO", None, None, ("ISE", Decimal(0), "M04")),
    ],
)
def test_iva_per_regime(regime, tax_code, exemption, expected):
    tax = resolve_line_tax(regime, tax_code, exemption)
    assert (tax.tax_code, tax.tax_rate, tax.tax_exemption_code) == expected
    assert tax.tax_type == "IVA"


def test_invalid_tax_combinations():
    with pytest.raises(TaxConfigurationError):
        resolve_line_tax("GERAL", "ISE", None)
    with pytest.raises(TaxConfigurationError):
        resolve_line_tax("GERAL", "NOR", "M10")
    with pytest.raises(TaxConfigurationError):
        resolve_line_tax("GERAL", "XYZ", None)


@pytest.mark.parametrize(
    ("quantity", "price", "rate", "expected_tax"),
    [
        (Decimal(1), Decimal("165.31"), Decimal(14), Decimal("23.15")),
        (Decimal(1), Decimal("0.01"), Decimal(14), Decimal("0.01")),
        (Decimal(3), Decimal("33.33"), Decimal(14), Decimal("14.00")),
        (Decimal(1), Decimal(100), Decimal(0), Decimal("0.00")),
    ],
)
def test_tax_contribution_rounds_up_to_cent(quantity, price, rate, expected_tax):
    assert compute_line(quantity, price, rate).tax_amount == expected_tax


def test_totals_are_coherent_with_lines_e21_to_e24():
    lines = [
        compute_line(Decimal("2.5"), Decimal("199.99"), Decimal(14)),
        compute_line(Decimal(3), Decimal("17.33"), Decimal(7), Decimal("1.00")),
        compute_line(Decimal(1), Decimal("1000"), Decimal(0)),
    ]
    assert [line.subtotal for line in lines] == [Decimal("499.97"), Decimal("50.99"), Decimal("1000.00")]
    assert [line.unit_price_base for line in lines] == [Decimal("199.99"), Decimal("17.00"), Decimal("1000.00")]
    for line in lines:
        assert line.total == line.subtotal + line.tax_amount
    totals = compute_totals(lines)
    assert totals.net_total == sum(line.subtotal for line in lines)
    assert totals.tax_payable == sum(line.tax_amount for line in lines)
    assert totals.gross_total == totals.net_total + totals.tax_payable


def test_credit_amount_is_truncated_and_tax_rounded_up():
    line = compute_line(Decimal("0.333"), Decimal("99.99"), Decimal(14))
    assert line.subtotal == Decimal("33.29")
    assert line.tax_amount == Decimal("4.67")
    assert line.unit_price_base == Decimal("99.99")
    discounted = compute_line(Decimal(3), Decimal(100), Decimal(14), Decimal("1.00"))
    assert discounted.subtotal == Decimal("299.00")
    assert discounted.unit_price_base == Decimal("99.67")
    with pytest.raises(TaxConfigurationError, match="desconto"):
        compute_line(Decimal(1), Decimal(10), Decimal(14), Decimal("10.01"))


@pytest.mark.parametrize("rate", [Decimal(0), Decimal(5), Decimal(7), Decimal(14)])
@pytest.mark.parametrize(
    ("quantity", "price", "settlement", "parts"),
    [
        ("3", "100.00", "1.00", ["1", "1", "1"]),
        ("3", "33.33", "0", ["2", "1"]),
        ("1.5", "0.99", "0", ["0.5", "0.5", "0.5"]),
        ("7", "14.29", "3.33", ["1"] * 7),
        ("2.999", "199.99", "17.01", ["0.333", "1.111", "0.555", "1"]),
        ("10", "0.01", "0.05", ["1"] * 10),
        ("0.999", "0.01", "0", ["0.333", "0.333", "0.333"]),
    ],
)
def test_partial_credits_close_exactly_and_respect_e21(quantity, price, settlement, parts, rate):
    quantity, price, settlement = Decimal(quantity), Decimal(price), Decimal(settlement)
    source = compute_line(quantity, price, rate, settlement)
    done = CreditedAmounts()
    for part in map(Decimal, parts):
        note = compute_credit_line(
            quantity=part, source_quantity=quantity, unit_price=price, tax_rate=rate,
            source_settlement=settlement, source_subtotal=source.subtotal, source_tax=source.tax_amount, credited=done,
        )
        assert note.subtotal >= 0 and note.tax_amount >= 0 and note.settlement_amount >= 0
        assert abs(part * price - note.settlement_amount - note.subtotal) <= Decimal("0.01")
        done = CreditedAmounts(
            done.quantity + part, done.subtotal + note.subtotal, done.tax_amount + note.tax_amount
        )
        assert done.subtotal <= source.subtotal and done.tax_amount <= source.tax_amount
    assert (done.quantity, done.subtotal, done.tax_amount) == (quantity, source.subtotal, source.tax_amount)


def test_single_partial_credit_rounds_up():
    source = compute_line(Decimal(3), Decimal(100), Decimal(14), Decimal("1.00"))
    note = compute_credit_line(
        quantity=Decimal(1), source_quantity=Decimal(3), unit_price=Decimal(100), tax_rate=Decimal(14),
        source_settlement=Decimal("1.00"), source_subtotal=source.subtotal, source_tax=source.tax_amount,
        credited=CreditedAmounts(),
    )
    assert note.subtotal == Decimal("99.67")
    assert note.tax_amount == Decimal("13.96")


def _valid_document(document_type="FT"):
    side = "debitAmount" if document_type == "NC" else "creditAmount"
    line = {
        "lineNumber": 1, "operationType": "SG", "productCode": "SERVICO", "productDescription": "Consulta",
        "quantity": 2, "unitOfMeasure": "UN", "unitPriceBase": 50.5, "unitPrice": 50, side: 100,
        "taxes": [{
            "taxType": "IVA", "taxCountryRegion": "AO", "taxCode": "NOR", "taxPercentage": 14, "taxContribution": 14,
        }],
        "settlementAmount": 1,
    }
    if document_type == "NC":
        line["referenceInfo"] = {"reference": "FT FT27/1", "reason": "Devolução"}
    return {
        "documentType": document_type, "companyName": "Cliente", "customerTaxID": "5000000000",
        "customerCountry": "AO", "eacCode": "75000", "lines": [line],
        "documentTotals": {"taxPayable": 14, "netTotal": 100, "grossTotal": 114},
    }


def _swap(line, old, new):
    line[new] = line.pop(old)


@pytest.mark.parametrize(
    ("document_type", "change", "expected"),
    [
        ("NC", lambda d: _swap(d["lines"][0], "debitAmount", "creditAmount"), "E16"),
        ("FT", lambda d: _swap(d["lines"][0], "creditAmount", "debitAmount"), "E17"),
        ("FT", lambda d: d["lines"][0].update(creditAmount=100.02), "E21"),
        ("FT", lambda d: d["documentTotals"].update(taxPayable=13, grossTotal=113), "E22"),
        ("FT", lambda d: d["documentTotals"].update(netTotal=99, grossTotal=113), "E23"),
        ("FT", lambda d: d["documentTotals"].update(grossTotal=115), "E24"),
        ("NC", lambda d: d["lines"][0].pop("referenceInfo"), "documento de referência"),
        ("FT", lambda d: d["lines"][0].update(debitAmount=1), "exactamente um"),
        ("FT", lambda d: d["lines"][0].update(creditAmount=99.999), "2 casas"),
        ("FT", lambda d: d["lines"][0]["taxes"][0].update(taxContribution=14.001), "2 casas"),
        ("FT", lambda d: d["documentTotals"].update(taxPayable=14.001), "2 casas"),
        ("FT", lambda d: d["lines"][0]["taxes"][0].update(taxCode="ISE"), "isenção"),
        ("FT", lambda d: d["lines"][0]["taxes"][0].update(taxCode="ISE", taxExemptionCode="M1"), "isenção"),
        ("FT", lambda d: d["lines"][0].update(productDescription="x" * 201), "descrição"),
        ("FT", lambda d: d.update(eacCode="7500"), "CAE"),
    ],
)
def test_local_validation_refuses_what_agt_would_reject(document_type, change, expected):
    from src.services.agt.payload import AgtValidationError, validate_document

    document = _valid_document(document_type)
    validate_document(document)
    change(document)
    with pytest.raises(AgtValidationError, match=expected):
        validate_document(document)


def test_signature_variants_follow_configuration(monkeypatch, issuer_keypair):
    from src.core.config import settings
    from src.services.agt import payload
    from src.services.agt.keys import load_private_key
    from src.services.agt.signing import read_jws_claims, sign_jws, verify_jws

    key = load_private_key(issuer_keypair[0])

    def header(token):
        part = token.split(".")[0]
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode()

    def series():
        return payload.build_solicitar_serie(
            "5000000000", series_year=2027, document_type="RG", establishment_number="1",
            contingency=False, issuer_key=key,
        )

    request = series()
    assert header(request["jwsSignature"]) == '{"alg":"RS256","typ":"JWT"}'
    assert request["seriesYear"] == 2027
    assert list(verify_jws(request["jwsSignature"], issuer_keypair[1]).items()) == [
        ("taxRegistrationNumber", "5000000000"), ("establishmentNumber", "1"),
        ("seriesYear", 2027), ("documentType", "RG"),
    ]
    software = request["softwareInfo"]
    assert read_jws_claims(software["jwsSoftwareSignature"]) == software["softwareInfoDetail"]

    listed = payload.build_listar_series("5000000000", establishment_number="1", issuer_key=key, series_year=2027)
    assert listed["seriesYear"] == 2027 and listed["establishmentNumber"] == "1"
    assert read_jws_claims(listed["jwsSignature"]) == {"taxRegistrationNumber": "5000000000"}

    query = payload.build_consultar_factura("5000000000", "FT FT27/1", key)
    assert query["invoiceNo"] == "FT FT27/1" and "documentNo" not in query
    assert read_jws_claims(query["jwsSignature"])["documentNo"] == "FT FT27/1"

    monkeypatch.setattr(settings, "AGT_JWS_HEADER_TYP", "JOSE")
    monkeypatch.setattr(settings, "AGT_SIGNATURE_VERSION", 2)
    monkeypatch.setattr(settings, "AGT_SOFTWARE_SIGNATURE_SCOPE", "core")
    monkeypatch.setattr(settings, "AGT_SERIES_SIGNATURE_INCLUDES_CONTINGENCY", True)
    monkeypatch.setattr(settings, "AGT_QUERY_DOCUMENT_PARAMETER", "documentNo")
    assert header(sign_jws([("a", 1)], key)) == '{"typ":"JOSE","alg":"RS256"}'
    software = payload.software_info()
    assert software["softwareInfoDetail"]["signatureVersion"] == 2
    assert list(read_jws_claims(software["jwsSoftwareSignature"])) == [
        "productId", "productVersion", "softwareValidationNumber",
    ]
    assert read_jws_claims(series()["jwsSignature"])["seriesContingencyIndicator"] == "N"
    assert payload.build_consultar_factura("5000000000", "FT FT27/1", key)["documentNo"] == "FT FT27/1"

    monkeypatch.setattr(settings, "AGT_SERIES_OMIT_SIGNATURE_VERSION", True)
    assert "signatureVersion" not in series()["softwareInfo"]["softwareInfoDetail"]
    assert "signatureVersion" in payload.software_info()["softwareInfoDetail"]


def test_issued_document_is_sent_as_it_was_signed(
    client, vet_headers, owner, fiscal_series, db_session, monkeypatch
):
    from src.core.config import settings
    from src.services.agt.payload import build_document
    from src.services.agt.signing import read_jws_claims

    ft = _load(db_session, _issued_invoice(client, vet_headers, owner)["id"])
    claims = read_jws_claims(ft.document_signature)
    assert claims["documentTotals"] == {"taxPayable": 14, "netTotal": 100, "grossTotal": 114}
    monkeypatch.setattr(settings, "AGT_COMPANY_NAME_SOURCE", "issuer")
    document = build_document(ft)
    assert document["companyName"] == claims["companyName"] == owner.name
    assert document["jwsDocumentSignature"] == ft.document_signature
    later = _load(db_session, _issued_invoice(client, vet_headers, owner)["id"])
    assert build_document(later)["companyName"] == "Test Clinic"


def test_signature_roundtrip_and_tamper_detection(issuer_keypair):
    from src.services.agt.keys import load_private_key
    from src.services.agt.signing import SignatureError, sign_jws, signing_payload, verify_jws

    private_pem, public_pem = issuer_keypair
    fields = [("b", "1"), ("a", {"y": "2", "x": "3"})]
    assert signing_payload(fields) == '{"b":"1","a":{"y":"2","x":"3"}}'
    token = sign_jws(fields, load_private_key(private_pem))
    assert verify_jws(token, public_pem) == {"b": "1", "a": {"y": "2", "x": "3"}}
    header, payload, signature = token.split(".")
    with pytest.raises(SignatureError):
        verify_jws(f"{header}.{payload[:-2]}AA.{signature}", public_pem)


def test_secret_encryption_roundtrip():
    from src.services.agt.keys import decrypt_secret, encrypt_secret

    token = encrypt_secret("palavra-passe")
    assert token != "palavra-passe"
    assert decrypt_secret(token) == "palavra-passe"


def test_config_requires_agt_settings_and_treats_empty_as_none():
    from src.core.config import Settings

    with pytest.raises(ValueError, match="AGT_SOFTWARE_VALIDATION_NUMBER"):
        Settings(AGT_MODE="agt")
    with pytest.raises(ValueError):
        Settings(AGT_MODE="other")
    for version in ("1.0", "1.2", ""):
        with pytest.raises(ValueError, match="AGT_SCHEMA_VERSION must be 2.0"):
            Settings(AGT_SCHEMA_VERSION=version)
    with pytest.raises(ValueError):
        Settings(AGT_SIGNATURE_VERSION=0)
    with pytest.raises(ValueError):
        Settings(AGT_JWS_HEADER_TYP="JWS")
    mock = Settings(
        AGT_MODE="mock",
        AGT_SOFTWARE_PRIVATE_KEY_PATH="",
        AGT_SOFTWARE_VALIDATION_NUMBER=" ",
        FISCAL_KEY_ENCRYPTION_KEY="",
    )
    assert mock.AGT_SOFTWARE_PRIVATE_KEY_PATH is None
    assert mock.AGT_SOFTWARE_VALIDATION_NUMBER is None
    assert mock.FISCAL_KEY_ENCRYPTION_KEY is None
    with pytest.raises(ValueError, match="FISCAL_KEY_ENCRYPTION_KEY"):
        Settings(
            AGT_MODE="agt",
            AGT_SOFTWARE_VALIDATION_NUMBER="123/AGT/2025",
            AGT_SOFTWARE_PRIVATE_KEY_PATH="/run/secrets/key.pem",
            FISCAL_KEY_ENCRYPTION_KEY="",
        )


def _issued_invoice(client, headers, owner, **extra):
    payload = {"owner_id": owner.id, "items": [{"description": "Consulta", "quantity": 1, "unit_price": 100}], **extra}
    created = client.post("/api/v1/invoices/", headers=headers, json=payload)
    assert created.status_code == 200, created.text
    issued = client.post(f"/api/v1/invoices/{created.json()['id']}/issue", headers=headers)
    assert issued.status_code == 200, issued.text
    return issued.json()


def _load(db_session, invoice_id):
    from src.models.invoice import Invoice

    db_session.expire_all()
    return db_session.get(Invoice, invoice_id)


def test_payload_shapes_per_document_type(client, vet_headers, owner, fiscal_series, fiscal_settings, db_session):
    from src.services.agt.keys import public_key_pem, software_private_key
    from src.services.agt.payload import build_document, build_registar_factura
    from src.services.agt.signing import verify_jws

    ft = _issued_invoice(client, vet_headers, owner, items=[
        {"description": "Consulta", "quantity": 2, "unit_price": "150.50", "settlement_amount": "1.00"},
        {
            "description": "Medicamento", "kind": "PRODUCT", "quantity": 1, "unit_price": 80,
            "tax_code": "ISE", "tax_exemption_code": "M11",
        },
    ])
    note = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": ft["items"][1]["id"], "quantity": 1}],
    }).json()
    receipt = client.post(f"/api/v1/invoices/{ft['id']}/receipt", headers=vet_headers, json={"payment_method": "cash"}).json()

    ft_doc = build_document(_load(db_session, ft["id"]))
    assert list(ft_doc)[:2] == ["documentNo", "documentStatus"]
    assert ft_doc["documentStatus"] == "N"
    assert ft_doc["documentType"] == "FT"
    assert ft_doc["customerTaxID"] == owner.nif
    assert ft_doc["customerCountry"] == "AO"
    assert ft_doc["eacCode"] == "75000"
    assert len(ft_doc["documentDate"]) == 10
    stored_ft = _load(db_session, ft["id"])
    assert ft_doc["systemEntryDate"] == stored_ft.system_entry_date.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert "paymentReceipt" not in ft_doc
    first, second = ft_doc["lines"]
    assert first == {
        "lineNumber": 1,
        "operationType": "SG",
        "productCode": "SERVICO",
        "productDescription": "Consulta",
        "quantity": 2,
        "unitOfMeasure": "UN",
        "unitPriceBase": 150.5,
        "unitPrice": 150,
        "creditAmount": 300,
        "taxes": [{
            "taxType": "IVA", "taxCountryRegion": "AO", "taxCode": "NOR", "taxPercentage": 14, "taxContribution": 42,
        }],
        "settlementAmount": 1,
    }
    assert second["operationType"] == "TB"
    assert second["taxes"][0]["taxExemptionCode"] == "M11"
    assert ft_doc["documentTotals"] == {"taxPayable": 42, "netTotal": 380, "grossTotal": 422}
    assert '"unitPriceBase": 150.5,' in json.dumps(ft_doc)
    assert '"grossTotal": 422}' in json.dumps(ft_doc)

    nc_doc = build_document(_load(db_session, note["id"]))
    nc_line = nc_doc["lines"][0]
    assert nc_doc["documentType"] == "NC"
    assert nc_line["debitAmount"] == 80
    assert "creditAmount" not in nc_line
    assert nc_line["referenceInfo"] == {"reference": ft["document_number"], "reason": "Devolução"}

    rg_doc = build_document(_load(db_session, receipt["id"]))
    assert rg_doc["documentType"] == "RG"
    assert "lines" not in rg_doc
    today = ft_doc["documentDate"]
    assert rg_doc["paymentReceipt"] == {"sourceDocuments": [
        {
            "lineNo": 1,
            "sourceDocumentID": {"OriginatingON": ft["document_number"], "documentDate": today},
            "creditAmount": 380,
        },
        {
            "lineNo": 2,
            "sourceDocumentID": {"OriginatingON": note["document_number"], "documentDate": today},
            "debitAmount": 80,
        },
    ]}
    assert rg_doc["documentTotals"] == {"taxPayable": 42, "netTotal": 300, "grossTotal": 342}

    cancelled = client.post(
        f"/api/v1/invoices/{receipt['id']}/cancel", headers=vet_headers, json={"reason_code": "N", "reason": "Erro"}
    )
    assert cancelled.status_code == 200
    rg_cancelled = build_document(_load(db_session, receipt["id"]))
    assert rg_cancelled["documentStatus"] == "A"
    assert rg_cancelled["documentCancelReason"] == "N"

    request = build_registar_factura("5000000000", [ft_doc], "00000000-0000-4000-8000-000000000001")
    assert list(request) == [
        "schemaVersion", "submissionUUID", "taxRegistrationNumber", "submissionTimeStamp",
        "softwareInfo", "numberOfEntries", "documents",
    ]
    assert request["schemaVersion"] == "2.0"
    assert request["numberOfEntries"] == 1
    assert request["submissionTimeStamp"].endswith("Z")
    software = request["softwareInfo"]
    assert software["softwareInfoDetail"] == {
        "productId": "PATAS", "productVersion": "1.0.0", "softwareValidationNumber": "MOCK", "signatureVersion": 1,
    }
    assert verify_jws(software["jwsSoftwareSignature"], public_key_pem(software_private_key())) == software["softwareInfoDetail"]


def test_anonymous_customer_payload(client, vet_headers, owner, fiscal_series, db_session):
    from src.services.agt.payload import build_document

    owner.nif = None
    db_session.commit()
    ft = _issued_invoice(client, vet_headers, owner)
    document = build_document(_load(db_session, ft["id"]))
    assert document["customerTaxID"] == "999999999"
    assert document["companyName"] == "Consumidor final"


def test_number_allocation_sequential_exhaustion_and_year(db_session, clinic):
    from conftest import make_series

    from src.core.timezones import local_today
    from src.services.agt.series import SeriesUnavailableError, allocate_number

    year = local_today().year
    with pytest.raises(SeriesUnavailableError, match="nenhuma série"):
        allocate_number(db_session, clinic.id, "FT", year)
    make_series(db_session, clinic.id, "FT", year=year - 1, code="FTOLD")
    with pytest.raises(SeriesUnavailableError, match=str(year)):
        allocate_number(db_session, clinic.id, "FT", year)

    make_series(db_session, clinic.id, "FT", year=year, code="FTA", first=5, last=6)
    make_series(db_session, clinic.id, "FT", year=year, code="FTB", first=1, last=1)
    allocated = [allocate_number(db_session, clinic.id, "FT", year) for _ in range(3)]
    assert [(series.series_code, number) for series, number in allocated] == [("FTA", 5), ("FTA", 6), ("FTB", 1)]
    assert allocated[0][0].status.value == "U"
    with pytest.raises(SeriesUnavailableError, match="esgotou"):
        allocate_number(db_session, clinic.id, "FT", year)


def test_series_year_window():
    from src.services.agt.series import allowed_series_years

    assert allowed_series_years(date(2026, 12, 14)) == {2026}
    assert allowed_series_years(date(2026, 12, 15)) == {2026, 2027}
    assert allowed_series_years(date(2027, 1, 2)) == {2027}


def test_issue_fails_when_series_exhausted(client, vet_headers, owner, clinic, fiscal_settings, db_session):
    from conftest import make_series

    make_series(db_session, clinic.id, "FT", first=1, last=1)
    _issued_invoice(client, vet_headers, owner)
    draft = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": owner.id, "items": [{"description": "Consulta", "quantity": 1, "unit_price": 100}],
    }).json()
    response = client.post(f"/api/v1/invoices/{draft['id']}/issue", headers=vet_headers)
    assert response.status_code == 409
    assert "esgotou" in response.json()["detail"]


def _issue_many(db_session, clinic, owner, count):
    from src.core.timezones import utc_now
    from src.models.invoice import Invoice, InvoiceLine
    from src.services.agt.issuance import issue_draft

    invoices = []
    for _ in range(count):
        invoice = Invoice(
            clinic_id=clinic.id, owner_id=owner.id, amount=0, subtotal=0, tax_total=0,
            customer_name=owner.name, customer_nif=owner.nif,
        )
        invoice.lines.append(InvoiceLine(
            clinic_id=clinic.id, line_number=1, description="Consulta", quantity=1,
            unit_price=Decimal(100), unit_price_base=Decimal(100), tax_code="NOR",
            tax_rate=Decimal(14), subtotal=Decimal(100), tax_amount=Decimal(14), total=Decimal(114),
        ))
        db_session.add(invoice)
        db_session.flush()
        issue_draft(db_session, invoice, now=utc_now())
        invoices.append(invoice)
    db_session.commit()
    return invoices


def test_submission_batches_and_polling(db_session, clinic, owner, fiscal_series):
    from src.core.timezones import utc_now
    from src.models.fiscal import AgtSubmission
    from src.models.invoice import AgtStatus
    from src.services.agt.submission import poll_submissions, submit_pending

    invoices = _issue_many(db_session, clinic, owner, 31)
    client = MockAgtClient()
    now = utc_now()
    counts = submit_pending(db_session, client=client, now=now)
    assert counts["requests"] == 2
    assert counts["submitted"] == 31
    sizes = [len(payload["documents"]) for operation, payload in client.calls if operation == "registarFactura"]
    assert sizes == [30, 1]
    assert all(invoice.agt_status == AgtStatus.SUBMITTED for invoice in invoices)
    assert submit_pending(db_session, client=client, now=now)["requests"] == 0

    client.poll_script = ["8", "7"]
    client.invalid_documents[invoices[0].document_number] = [{"idError": "E21", "descriptionError": "linha"}]
    first = poll_submissions(db_session, client=client, now=now)
    assert first == {"completed": 0, "waiting": 2, "deferred": 0, "skipped": 0}
    submission = db_session.query(AgtSubmission).filter(AgtSubmission.request_id.is_not(None)).order_by(AgtSubmission.id).first()
    assert submission.result_code == "8"
    assert submission.next_poll_at > now
    assert poll_submissions(db_session, client=client, now=now)["waiting"] == 0

    later = now + timedelta(hours=1)
    done = poll_submissions(db_session, client=client, now=later)
    assert done["completed"] == 2
    db_session.expire_all()
    assert invoices[0].agt_status == AgtStatus.INVALID
    assert invoices[0].agt_errors[0]["idError"] == "E21"
    assert all(invoice.agt_status == AgtStatus.VALID for invoice in invoices[1:])
    assert submission.result_code == "1"
    assert submission.completed_at is not None


def test_submission_transient_failure_keeps_pending(db_session, clinic, owner, fiscal_series):
    from src.core.timezones import utc_now
    from src.models.invoice import AgtStatus
    from src.services.agt.submission import poll_submissions, submit_pending

    [invoice] = _issue_many(db_session, clinic, owner, 1)
    client = MockAgtClient()
    client.fail_next = [AgtTransientError("A AGT não respondeu")]
    now = utc_now()
    assert submit_pending(db_session, client=client, now=now)["deferred"] == 1
    db_session.expire_all()
    assert invoice.agt_status == AgtStatus.PENDING
    assert invoice.agt_errors

    assert submit_pending(db_session, client=client, now=now)["requests"] == 0
    now += timedelta(minutes=1)
    assert submit_pending(db_session, client=client, now=now)["submitted"] == 1
    client.fail_next = [AgtTransientError("A AGT está temporariamente indisponível")]
    assert poll_submissions(db_session, client=client, now=now)["deferred"] == 1
    db_session.expire_all()
    assert invoice.agt_status == AgtStatus.SUBMITTED
    assert poll_submissions(db_session, client=client, now=now + timedelta(hours=1))["completed"] == 1
    db_session.expire_all()
    assert invoice.agt_status == AgtStatus.VALID
    assert invoice.agt_errors is None


def test_submission_rejection_marks_document_invalid(db_session, clinic, owner, fiscal_series):
    from src.models.invoice import AgtStatus
    from src.services.agt.submission import submit_pending

    first, second = _issue_many(db_session, clinic, owner, 2)
    client = MockAgtClient()
    client.fail_next = [AgtRejectedError(
        "A AGT recusou o pedido", [{"idError": "E10", "descriptionError": "x", "documentNo": first.document_number}], 400,
    )]
    submit_pending(db_session, client=client)
    db_session.expire_all()
    assert first.agt_status == AgtStatus.INVALID
    assert second.agt_status == AgtStatus.PENDING


def test_duplicate_after_timeout_is_treated_as_registered(db_session, clinic, owner, fiscal_series):
    from src.core.timezones import utc_now
    from src.models.invoice import AgtStatus
    from src.services.agt.submission import poll_submissions, submit_pending

    [invoice] = _issue_many(db_session, clinic, owner, 1)
    client = MockAgtClient()
    now = utc_now()
    submit_pending(db_session, client=client, now=now)
    client.invalid_documents[invoice.document_number] = [{"idError": "E09", "descriptionError": "duplicada"}]
    poll_submissions(db_session, client=client, now=now + timedelta(hours=1))
    db_session.expire_all()
    assert invoice.agt_status == AgtStatus.VALID
    assert invoice.agt_errors is None


def test_obter_estado_request_is_signed(db_session, clinic, owner, fiscal_series, fiscal_settings):
    from src.services.agt.signing import verify_jws
    from src.services.agt.submission import poll_submissions, submit_pending

    _issue_many(db_session, clinic, owner, 1)
    client = MockAgtClient()
    submit_pending(db_session, client=client)
    poll_submissions(db_session, client=client)
    operation, payload = client.calls[-1]
    assert operation == "obterEstado"
    signed = verify_jws(payload["jwsSignature"], fiscal_settings.public_key_pem)
    assert signed == {"taxRegistrationNumber": clinic.nif, "requestID": payload["requestID"]}


def _http_client(handler):
    return HttpAgtClient("https://agt.test/fe/v1", 5, transport=httpx.MockTransport(handler))


def test_http_client_sends_credentials_and_maps_errors():
    seen = {}

    def ok(request):
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers["Authorization"]
        return httpx.Response(200, json={"requestID": "R1", "errorList": []})

    credentials = AgtCredentials("user", "pass")
    assert _http_client(ok).registar_factura({"documents": []}, credentials)["requestID"] == "R1"
    assert seen == {"url": "https://agt.test/fe/v1/registarFactura", "authorization": "Basic dXNlcjpwYXNz"}

    def bad_request(request):
        return httpx.Response(400, json={"errorList": [{"idError": "E21", "descriptionError": "linha", "documentNo": "FT A/1"}]})

    with pytest.raises(AgtRejectedError) as rejected:
        _http_client(bad_request).registar_factura({}, credentials)
    assert rejected.value.errors[0]["documentNo"] == "FT A/1"

    with pytest.raises(AgtRejectedError) as nif:
        _http_client(
            lambda request: httpx.Response(422, json={"errorList": [{"idError": "E94"}]})
        ).obter_estado({}, credentials)
    assert nif.value.errors[0]["idError"] == "E94"

    with pytest.raises(AgtTransientError) as throttled:
        _http_client(lambda request: httpx.Response(429)).obter_estado({}, credentials)
    assert throttled.value.errors[0]["idError"] == "E98"

    with pytest.raises(AgtTransientError):
        _http_client(lambda request: httpx.Response(503, text="down")).listar_series({}, credentials)

    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(AgtTransientError):
        _http_client(timeout).solicitar_serie({}, credentials)

    with pytest.raises(AgtRejectedError):
        _http_client(ok).registar_factura({}, AgtCredentials(None, None))
