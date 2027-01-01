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
    TaxConfigurationError,
    compute_line,
    compute_totals,
    money,
    resolve_line_tax,
)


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
    quantities = [Decimal("2.5"), Decimal(3), Decimal(1)]
    for quantity, line in zip(quantities, lines, strict=True):
        assert line.subtotal == money(quantity * line.unit_price_base)
        assert line.total == line.subtotal + line.tax_amount
    totals = compute_totals(lines)
    assert totals.net_total == sum(line.subtotal for line in lines)
    assert totals.tax_payable == sum(line.tax_amount for line in lines)
    assert totals.gross_total == totals.net_total + totals.tax_payable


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
    from src.services.agt.keys import software_private_key
    from src.services.agt.keys import public_key_pem
    from src.services.agt.payload import build_document, build_registar_factura
    from src.services.agt.signing import verify_jws

    ft = _issued_invoice(client, vet_headers, owner, items=[
        {"description": "Consulta", "quantity": 2, "unit_price": "150.50", "settlement_amount": "1.00"},
        {"description": "Medicamento", "quantity": 1, "unit_price": 80, "tax_code": "ISE", "tax_exemption_code": "M11"},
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
    assert len(ft_doc["systemEntryDate"]) == 19
    assert "paymentReceipt" not in ft_doc
    first, second = ft_doc["lines"]
    assert first["lineNumber"] == "1"
    assert first["quantity"] == "2"
    assert first["unitPrice"] == "150.50"
    assert first["unitPriceBase"] == "150.00"
    assert first["creditAmount"] == "300.00"
    assert first["settlementAmount"] == "1.00"
    assert "debitAmount" not in first
    assert first["taxes"] == [{
        "taxType": "IVA", "taxCountryRegion": "AO", "taxCode": "NOR",
        "taxPercentage": "14.00", "taxContribution": "42.00",
    }]
    assert second["taxes"][0]["taxExemptionCode"] == "M11"
    assert ft_doc["documentTotals"] == {"taxPayable": "42.00", "netTotal": "380.00", "grossTotal": "422.00"}
    assert all(isinstance(value, str) for value in first.values() if not isinstance(value, list))

    nc_doc = build_document(_load(db_session, note["id"]))
    nc_line = nc_doc["lines"][0]
    assert nc_doc["documentType"] == "NC"
    assert nc_line["debitAmount"] == "80.00"
    assert "creditAmount" not in nc_line
    assert nc_line["referenceInfo"] == {
        "reference": ft["document_number"], "referenceItemLineNo": "2", "reason": "Devolução",
    }

    rc_doc = build_document(_load(db_session, receipt["id"]))
    assert rc_doc["documentType"] == "RC"
    assert "lines" not in rc_doc
    sources = rc_doc["paymentReceipt"]["sourceDocuments"]
    assert sources[0]["sourceDocumentID"]["originatingON"] == ft["document_number"]
    assert sources[0]["creditAmount"] == "380.00"
    assert sources[1]["sourceDocumentID"]["originatingON"] == note["document_number"]
    assert sources[1]["debitAmount"] == "80.00"
    assert rc_doc["documentTotals"] == {"taxPayable": "42.00", "netTotal": "300.00", "grossTotal": "342.00"}

    cancelled = client.post(
        f"/api/v1/invoices/{receipt['id']}/cancel", headers=vet_headers, json={"reason_code": "N", "reason": "Erro"}
    )
    assert cancelled.status_code == 200
    rc_cancelled = build_document(_load(db_session, receipt["id"]))
    assert rc_cancelled["documentStatus"] == "A"
    assert rc_cancelled["documentCancelReason"] == "N"

    request = build_registar_factura("5000000000", [ft_doc], "00000000-0000-4000-8000-000000000001")
    assert list(request) == [
        "schemaVersion", "submissionUUID", "taxRegistrationNumber", "submissionTimeStamp",
        "softwareInfo", "numberOfEntries", "documents",
    ]
    assert request["numberOfEntries"] == "1"
    assert request["submissionTimeStamp"].endswith("Z")
    software = request["softwareInfo"]
    assert software["softwareInfoDetail"]["productId"] == "PATAS"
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
        seen["username"] = request.headers["Username"]
        seen["password"] = request.headers["Password"]
        return httpx.Response(200, json={"requestID": "R1", "errorList": []})

    credentials = AgtCredentials("user", "pass")
    assert _http_client(ok).registar_factura({"documents": []}, credentials)["requestID"] == "R1"
    assert seen == {"url": "https://agt.test/fe/v1/registarFactura", "username": "user", "password": "pass"}

    def bad_request(request):
        return httpx.Response(400, json={"errorList": [{"idError": "E21", "descriptionError": "linha", "documentNo": "FT A/1"}]})

    with pytest.raises(AgtRejectedError) as rejected:
        _http_client(bad_request).registar_factura({}, credentials)
    assert rejected.value.errors[0]["documentNo"] == "FT A/1"

    with pytest.raises(AgtRejectedError) as nif:
        _http_client(lambda request: httpx.Response(422, json={})).obter_estado({}, credentials)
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
