from decimal import Decimal

import pytest

ITEM = {"description": "Consulta", "kind": "SERVICE", "unit": "UN", "quantity": 1, "unit_price": 100}


@pytest.fixture
def fiscal_series(fiscal_series, db_session, clinic):
    from conftest import make_series

    if "RG" not in fiscal_series:
        fiscal_series["RG"] = make_series(db_session, clinic.id, "RG")
    return fiscal_series


def _create(client, headers, owner, **extra):
    payload = {"owner_id": owner.id, "items": [ITEM], **extra}
    response = client.post("/api/v1/invoices/", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _issue(client, headers, invoice_id):
    response = client.post(f"/api/v1/invoices/{invoice_id}/issue", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_list_invoices_empty(client, vet_headers):
    response = client.get("/api/v1/invoices/", headers=vet_headers)
    assert response.status_code == 200
    assert response.json() == []


def test_create_itemized_invoice_computes_iva_locally(client, vet_headers, owner, appointment):
    response = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": owner.id,
        "appointment_id": appointment.id,
        "items": [
            {"description": "Consulta", "quantity": 1, "unit_price": 10000},
            {"description": "Vacina", "quantity": 2, "unit_price": "2500.10", "tax_code": "RED"},
            {"description": "Medicamento", "quantity": 1, "unit_price": 1000, "tax_code": "ISE", "tax_exemption_code": "M10"},
        ],
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "draft"
    assert data["agt_status"] == "draft"
    assert data["document_number"] is None
    assert Decimal(data["subtotal"]) == Decimal("16000.20")
    assert Decimal(data["tax_total"]) == Decimal("1650.01")
    assert Decimal(data["amount"]) == Decimal("17650.21")
    lines = data["items"]
    assert [line["line_number"] for line in lines] == [1, 2, 3]
    assert lines[0]["tax_code"] == "NOR" and Decimal(lines[0]["tax_rate"]) == 14
    assert Decimal(lines[1]["tax_amount"]) == Decimal("250.01")
    assert lines[2]["tax_exemption_code"] == "M10"
    assert lines[2]["tax_exemption_mention"].startswith("Isento nos termos da alínea a)")
    assert lines[0]["tax_exemption_mention"] is None


def test_simplified_regime_forces_exemption(client, vet_headers, owner, fiscal_settings, db_session):
    from src.models.fiscal import VatRegime

    fiscal_settings.vat_regime = VatRegime.SIMPLIFIED
    db_session.commit()
    data = _create(client, vet_headers, owner)
    line = data["items"][0]
    assert line["tax_code"] == "ISE"
    assert line["tax_exemption_code"] == "M00"
    assert line["tax_exemption_mention"] == "IVA - Regime Simplificado"
    assert Decimal(data["tax_total"]) == 0


def test_create_invoice_rejects_invalid_tax_configuration(client, vet_headers, owner):
    response = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": owner.id,
        "items": [{"description": "Consulta", "quantity": 1, "unit_price": 100, "tax_code": "ISE"}],
    })
    assert response.status_code == 422
    response = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": owner.id,
        "items": [{"description": "Consulta", "quantity": 1, "unit_price": 100, "tax_exemption_code": "M99"}],
    })
    assert response.status_code == 422


def test_owner_without_nif_is_anonymous_customer(client, vet_headers, owner, db_session):
    owner.nif = None
    db_session.commit()
    data = _create(client, vet_headers, owner)
    assert data["customer_nif"] is None


def test_get_invoice(client, vet_headers, invoice):
    response = client.get(f"/api/v1/invoices/{invoice.id}", headers=vet_headers)
    assert response.status_code == 200
    assert Decimal(response.json()["amount"]) == Decimal("114.00")


def test_get_invoice_not_found(client, vet_headers):
    assert client.get("/api/v1/invoices/99999", headers=vet_headers).status_code == 404


def test_update_draft_items_recomputes(client, vet_headers, invoice):
    response = client.patch(f"/api/v1/invoices/{invoice.id}", headers=vet_headers, json={
        "items": [{"description": "Consulta", "quantity": 3, "unit_price": "33.33"}],
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert Decimal(data["subtotal"]) == Decimal("99.99")
    assert Decimal(data["tax_total"]) == Decimal("14.00")
    assert len(data["items"]) == 1


def test_invoice_cannot_be_marked_paid_or_sent_locally(client, vet_headers, invoice):
    for status in ("paid", "sent"):
        response = client.patch(f"/api/v1/invoices/{invoice.id}", headers=vet_headers, json={"status": status})
        assert response.status_code == 422


def test_discard_draft_requires_reason(client, vet_headers, invoice):
    missing = client.patch(f"/api/v1/invoices/{invoice.id}", headers=vet_headers, json={"status": "cancelled"})
    assert missing.status_code == 422
    discarded = client.patch(
        f"/api/v1/invoices/{invoice.id}", headers=vet_headers,
        json={"status": "cancelled", "reason": "Criada por engano"},
    )
    assert discarded.status_code == 200
    assert discarded.json()["status"] == "cancelled"
    assert client.post(f"/api/v1/invoices/{invoice.id}/issue", headers=vet_headers).status_code == 409


def test_fr_requires_payment_method(client, vet_headers, owner):
    response = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": owner.id, "document_type": "FR", "items": [ITEM],
    })
    assert response.status_code == 422


def test_invoice_rejects_mismatched_appointment_owner(client, vet_headers, appointment, clinic, db_session):
    from src.models.owner import Owner

    other_owner = Owner(clinic_id=clinic.id, name="Other Owner")
    db_session.add(other_owner)
    db_session.commit()
    response = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": other_owner.id, "appointment_id": appointment.id, "items": [ITEM],
    })
    assert response.status_code == 422


def test_delete_invoice_is_not_allowed(client, vet_headers, invoice):
    assert client.delete(f"/api/v1/invoices/{invoice.id}", headers=vet_headers).status_code == 405
    assert client.get(f"/api/v1/invoices/{invoice.id}", headers=vet_headers).status_code == 200


def test_receptionist_can_create_and_read_invoices(client, receptionist_headers, owner):
    created = _create(client, receptionist_headers, owner)
    listed = client.get("/api/v1/invoices/", headers=receptionist_headers)
    assert created["id"] in [item["id"] for item in listed.json()]


def test_invoices_scoped_by_clinic(client, vet_headers, invoice, db_session):
    from src.models.clinic import Clinic
    from src.models.invoice import Invoice

    other_clinic = Clinic(name="Other Clinic")
    db_session.add(other_clinic)
    db_session.commit()
    other_invoice = Invoice(clinic_id=other_clinic.id, owner_id=invoice.owner_id, amount=500)
    db_session.add(other_invoice)
    db_session.commit()

    ids = [i["id"] for i in client.get("/api/v1/invoices/", headers=vet_headers).json()]
    assert invoice.id in ids
    assert other_invoice.id not in ids
    for path in ("", "/agt-status"):
        assert client.get(f"/api/v1/invoices/{other_invoice.id}{path}", headers=vet_headers).status_code == 404
    for action in ("issue", "agt-refresh", "correct"):
        assert client.post(f"/api/v1/invoices/{other_invoice.id}/{action}", headers=vet_headers).status_code == 404
    assert client.post(
        f"/api/v1/invoices/{other_invoice.id}/cancel", headers=vet_headers,
        json={"reason_code": "I", "reason": "Cliente errado"},
    ).status_code == 404


def test_appointment_accepts_only_one_active_invoice(client, vet_headers, invoice, owner):
    payload = {"owner_id": owner.id, "appointment_id": invoice.appointment_id, "items": [ITEM]}
    assert client.post("/api/v1/invoices/", headers=vet_headers, json=payload).status_code == 409
    discarded = client.patch(
        f"/api/v1/invoices/{invoice.id}", headers=vet_headers,
        json={"status": "cancelled", "reason": "Emitida por engano"},
    )
    assert discarded.status_code == 200
    assert client.post("/api/v1/invoices/", headers=vet_headers, json=payload).status_code == 200


def test_cancelled_appointment_cannot_be_invoiced(client, vet_headers, appointment, owner, db_session):
    from src.models.appointment import AppointmentStatus

    appointment.status = AppointmentStatus.CANCELLED
    db_session.commit()
    response = client.post("/api/v1/invoices/", headers=vet_headers, json={
        "owner_id": owner.id, "appointment_id": appointment.id, "items": [ITEM],
    })
    assert response.status_code == 409


def test_list_invoices_filters(client, vet_headers, invoice, pet, owner, fiscal_series):
    by_pet = client.get("/api/v1/invoices/", headers=vet_headers, params={"pet_id": pet.id})
    assert [item["id"] for item in by_pet.json()] == [invoice.id]
    assert by_pet.headers["X-Total-Count"] == "1"
    assert client.get("/api/v1/invoices/", headers=vet_headers, params={"pet_id": pet.id + 999}).json() == []
    by_owner_name = client.get("/api/v1/invoices/", headers=vet_headers, params={"q": "Test Owner"})
    assert [item["id"] for item in by_owner_name.json()] == [invoice.id]

    fr = _create(client, vet_headers, owner, document_type="FR", payment_method="cash")
    _issue(client, vet_headers, fr["id"])
    by_type = client.get("/api/v1/invoices/", headers=vet_headers, params={"document_type": "FR"}).json()
    assert [item["id"] for item in by_type] == [fr["id"]]
    pending = client.get("/api/v1/invoices/", headers=vet_headers, params={"agt_status": "pending"}).json()
    assert [item["id"] for item in pending] == [fr["id"]]
    by_number = client.get("/api/v1/invoices/", headers=vet_headers, params={"q": "FR "}).json()
    assert [item["id"] for item in by_number] == [fr["id"]]


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("no_settings", "não está configurada"),
        ("disabled", "desactivada"),
        ("no_key", "chave"),
        ("no_nif", "NIF"),
        ("no_series", "série"),
        ("wrong_year", "série"),
    ],
)
def test_issue_requires_fiscal_configuration(
    client, vet_headers, invoice, clinic, db_session, issuer_keypair, setup, expected
):
    from conftest import make_fiscal_settings, make_series

    from src.core.timezones import local_today

    if setup != "no_settings":
        overrides = {}
        if setup == "disabled":
            overrides["enabled"] = False
        if setup == "no_key":
            overrides["private_key_enc"] = None
        make_fiscal_settings(db_session, clinic.id, issuer_keypair, **overrides)
    if setup == "no_nif":
        clinic.nif = None
        db_session.commit()
    if setup not in {"no_series", "wrong_year"}:
        make_series(db_session, clinic.id, "FT")
    if setup == "wrong_year":
        make_series(db_session, clinic.id, "FT", year=local_today().year - 1)
    response = client.post(f"/api/v1/invoices/{invoice.id}/issue", headers=vet_headers)
    assert response.status_code == 409, response.text
    assert expected in response.json()["detail"]
    stored = client.get(f"/api/v1/invoices/{invoice.id}", headers=vet_headers).json()
    assert stored["status"] == "draft"
    assert stored["document_number"] is None


def test_issue_ft_allocates_number_and_signs(client, vet_headers, invoice, fiscal_series, fiscal_settings, db_session):
    from src.models.audit_log import AuditLog
    from src.models.invoice import Invoice
    from src.services.agt.payload import document_signature_fields
    from src.services.agt.signing import signing_payload, verify_jws

    data = _issue(client, vet_headers, invoice.id)
    series = fiscal_series["FT"]
    assert data["status"] == "sent"
    assert data["agt_status"] == "pending"
    assert data["document_number"] == f"FT {series.series_code}/1"
    assert data["sequence_number"] == 1
    assert data["eac_code"] == "75000"
    assert data["system_entry_date"] and data["issued_at"]
    assert "document_signature" not in data

    stored = db_session.get(Invoice, invoice.id)
    db_session.refresh(stored)
    payload = verify_jws(stored.document_signature, fiscal_settings.public_key_pem)
    assert payload == __import__("json").loads(signing_payload(document_signature_fields(stored)))
    assert list(payload) == [
        "documentNo", "taxRegistrationNumber", "documentType", "documentDate",
        "customerTaxID", "customerCountry", "companyName", "documentTotals",
    ]
    assert payload["documentTotals"] == {"taxPayable": 14, "netTotal": 100, "grossTotal": 114}

    second = _issue(client, vet_headers, _create(client, vet_headers, stored.owner)["id"])
    assert second["document_number"] == f"FT {series.series_code}/2"
    assert client.post(f"/api/v1/invoices/{invoice.id}/issue", headers=vet_headers).status_code == 409
    assert client.patch(f"/api/v1/invoices/{invoice.id}", headers=vet_headers, json={"description": "x"}).status_code == 409
    audit = db_session.query(AuditLog).filter(AuditLog.action == "ISSUE", AuditLog.resource_id == invoice.id).one()
    assert "signature" not in audit.details.lower()


def test_issue_fr_is_paid(client, vet_headers, owner, fiscal_series):
    fr = _create(client, vet_headers, owner, document_type="FR", payment_method="tpa")
    data = _issue(client, vet_headers, fr["id"])
    assert data["status"] == "paid"
    assert data["paid_at"] is not None
    assert data["document_number"].startswith("FR ")


def test_receipt_pays_ft(client, vet_headers, invoice, fiscal_series):
    _issue(client, vet_headers, invoice.id)
    response = client.post(f"/api/v1/invoices/{invoice.id}/receipt", headers=vet_headers, json={"payment_method": "cash"})
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert receipt["document_type"] == "RG"
    assert receipt["document_number"].startswith("RG ")
    assert receipt["status"] == "paid"
    assert receipt["reference_invoice_id"] == invoice.id
    assert receipt["items"] == []
    assert Decimal(receipt["amount"]) == Decimal("114.00")
    source = client.get(f"/api/v1/invoices/{invoice.id}", headers=vet_headers).json()
    assert source["status"] == "paid"
    assert source["paid_at"] is not None
    again = client.post(f"/api/v1/invoices/{invoice.id}/receipt", headers=vet_headers, json={"payment_method": "cash"})
    assert again.status_code == 409


def test_receipt_requires_issued_unpaid_ft(client, vet_headers, invoice, owner, fiscal_series):
    assert client.post(
        f"/api/v1/invoices/{invoice.id}/receipt", headers=vet_headers, json={"payment_method": "cash"}
    ).status_code == 409
    fr = _issue(client, vet_headers, _create(client, vet_headers, owner, document_type="FR", payment_method="cash")["id"])
    assert client.post(
        f"/api/v1/invoices/{fr['id']}/receipt", headers=vet_headers, json={"payment_method": "cash"}
    ).status_code == 409


def test_credit_note_partial_with_remaining_quantity(client, vet_headers, owner, fiscal_series):
    ft = _create(client, vet_headers, owner, items=[
        {"description": "Vacina", "quantity": 3, "unit_price": 1000},
        {"description": "Consulta", "quantity": 1, "unit_price": 5000},
    ])
    ft = _issue(client, vet_headers, ft["id"])
    vaccine_line = ft["items"][0]["id"]

    first = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "Devolução de vacina", "lines": [{"source_line_id": vaccine_line, "quantity": 2}],
    })
    assert first.status_code == 200, first.text
    note = first.json()
    assert note["document_type"] == "NC"
    assert note["status"] == "sent"
    assert note["agt_status"] == "pending"
    assert note["document_number"].startswith(f"NC {fiscal_series['NC'].series_code}/")
    assert note["reference_invoice_id"] == ft["id"]
    assert note["items"][0]["reference_line_id"] == vaccine_line
    assert Decimal(note["subtotal"]) == Decimal("2000.00")
    assert Decimal(note["tax_total"]) == Decimal("280.00")

    too_much = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": vaccine_line, "quantity": 2}],
    })
    assert too_much.status_code == 422
    assert "excede" in too_much.json()["detail"]
    rest = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": vaccine_line, "quantity": 1}],
    })
    assert rest.status_code == 200
    foreign_line = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": 999999, "quantity": 1}],
    })
    assert foreign_line.status_code == 422

    receipt = client.post(f"/api/v1/invoices/{ft['id']}/receipt", headers=vet_headers, json={"payment_method": "cash"})
    assert receipt.status_code == 200
    assert Decimal(receipt.json()["amount"]) == Decimal("5700.00")


def test_credit_note_requires_issued_source(client, vet_headers, invoice, fiscal_series):
    response = client.post(f"/api/v1/invoices/{invoice.id}/credit-note", headers=vet_headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": invoice.lines[0].id, "quantity": 1}],
    })
    assert response.status_code == 409


def test_cancel_rules(client, vet_headers, invoice, fiscal_series):
    draft_cancel = client.post(
        f"/api/v1/invoices/{invoice.id}/cancel", headers=vet_headers, json={"reason_code": "I", "reason": "Erro"}
    )
    assert draft_cancel.status_code == 409
    ft = _issue(client, vet_headers, invoice.id)
    receipt = client.post(f"/api/v1/invoices/{ft['id']}/receipt", headers=vet_headers, json={"payment_method": "cash"}).json()

    blocked = client.post(
        f"/api/v1/invoices/{ft['id']}/cancel", headers=vet_headers, json={"reason_code": "I", "reason": "Cliente errado"}
    )
    assert blocked.status_code == 409
    assert "recibos" in blocked.json()["detail"]

    cancelled_receipt = client.post(
        f"/api/v1/invoices/{receipt['id']}/cancel", headers=vet_headers, json={"reason_code": "N", "reason": "Recibo indevido"}
    )
    assert cancelled_receipt.status_code == 200
    assert cancelled_receipt.json()["document_status"] == "A"
    assert client.get(f"/api/v1/invoices/{ft['id']}", headers=vet_headers).json()["status"] == "sent"

    cancelled = client.post(
        f"/api/v1/invoices/{ft['id']}/cancel", headers=vet_headers, json={"reason_code": "I", "reason": "Cliente errado"}
    )
    assert cancelled.status_code == 200, cancelled.text
    data = cancelled.json()
    assert data["status"] == "cancelled"
    assert data["document_status"] == "A"
    assert data["cancel_reason"] == "I"
    assert data["agt_status"] == "pending"
    assert data["document_number"] == ft["document_number"]
    again = client.post(
        f"/api/v1/invoices/{ft['id']}/cancel", headers=vet_headers, json={"reason_code": "I", "reason": "Cliente errado"}
    )
    assert again.status_code == 409


def test_cancel_blocked_by_credit_note(client, vet_headers, invoice, fiscal_series):
    ft = _issue(client, vet_headers, invoice.id)
    note = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": ft["items"][0]["id"], "quantity": 1}],
    })
    assert note.status_code == 200
    blocked = client.post(
        f"/api/v1/invoices/{ft['id']}/cancel", headers=vet_headers, json={"reason_code": "N", "reason": "Não enviada"}
    )
    assert blocked.status_code == 409


def test_correction_flow(client, vet_headers, invoice, fiscal_series, mock_agt):
    ft = _issue(client, vet_headers, invoice.id)
    assert client.post(f"/api/v1/invoices/{ft['id']}/correct", headers=vet_headers).status_code == 409

    mock_agt.invalid_documents[ft["document_number"]] = [{"idError": "E11", "descriptionError": "NIF desconhecido"}]
    refreshed = client.post(f"/api/v1/invoices/{ft['id']}/agt-refresh", headers=vet_headers)
    assert refreshed.status_code == 200, refreshed.text
    status = refreshed.json()
    assert status["agt_status"] == "invalid"
    assert status["agt_errors"][0]["idError"] == "E11"
    assert status["request_id"].startswith("MOCK-")
    assert status["result_code"] == "2"

    cancel = client.post(
        f"/api/v1/invoices/{ft['id']}/cancel", headers=vet_headers, json={"reason_code": "I", "reason": "Erro"}
    )
    assert cancel.status_code == 409

    corrected = client.post(f"/api/v1/invoices/{ft['id']}/correct", headers=vet_headers)
    assert corrected.status_code == 200, corrected.text
    draft = corrected.json()
    assert draft["status"] == "draft"
    assert draft["document_status"] == "C"
    assert draft["rejected_document_no"] == ft["document_number"]
    assert draft["appointment_id"] == ft["appointment_id"]
    assert len(draft["items"]) == len(ft["items"])
    assert client.post(f"/api/v1/invoices/{ft['id']}/correct", headers=vet_headers).status_code == 409

    issued = _issue(client, vet_headers, draft["id"])
    assert issued["document_status"] == "C"
    assert issued["document_number"] != ft["document_number"]
    mock_agt.invalid_documents.clear()
    final = client.post(f"/api/v1/invoices/{draft['id']}/agt-refresh", headers=vet_headers).json()
    assert final["agt_status"] == "valid"
    submitted = mock_agt.calls[-2][1]["documents"][0]
    assert submitted["documentStatus"] == "C"
    assert submitted["rejectedDocumentNo"] == ft["document_number"]


def test_agt_refresh_submits_and_validates(client, vet_headers, invoice, fiscal_series, mock_agt):
    pending = client.post(f"/api/v1/invoices/{invoice.id}/agt-refresh", headers=vet_headers)
    assert pending.status_code == 409
    _issue(client, vet_headers, invoice.id)
    status = client.get(f"/api/v1/invoices/{invoice.id}/agt-status", headers=vet_headers).json()
    assert status["agt_status"] == "pending"
    assert status["request_id"] is None
    refreshed = client.post(f"/api/v1/invoices/{invoice.id}/agt-refresh", headers=vet_headers).json()
    assert refreshed["agt_status"] == "valid"
    assert refreshed["agt_validated_at"] is not None
    assert [call[0] for call in mock_agt.calls] == ["registarFactura", "obterEstado"]


def test_archived_owner_blocks_issue(client, vet_headers, owner, fiscal_series, db_session):
    from src.core.timezones import utc_now

    draft = _create(client, vet_headers, owner)
    owner.archived_at = utc_now()
    db_session.commit()
    assert client.post(f"/api/v1/invoices/{draft['id']}/issue", headers=vet_headers).status_code == 409


def test_invalid_document_does_not_consume_series_number(client, vet_headers, owner, fiscal_series, db_session):
    free = _create(client, vet_headers, owner, items=[{"description": "Oferta", "quantity": 1, "unit_price": 0}])
    refused = client.post(f"/api/v1/invoices/{free['id']}/issue", headers=vet_headers)
    assert refused.status_code == 422
    assert "E17" in refused.json()["detail"]
    db_session.refresh(fiscal_series["FT"])
    assert fiscal_series["FT"].next_number == 1
    issued = _issue(client, vet_headers, _create(client, vet_headers, owner)["id"])
    assert issued["sequence_number"] == 1


def _credit(client, headers, source, quantity):
    response = client.post(f"/api/v1/invoices/{source['id']}/credit-note", headers=headers, json={
        "reason": "Devolução", "lines": [{"source_line_id": source["items"][0]["id"], "quantity": quantity}],
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_partial_credit_notes_add_up_to_the_invoice(client, vet_headers, owner, fiscal_series):
    ft = _issue(client, vet_headers, _create(client, vet_headers, owner, items=[
        {"description": "Vacina", "quantity": 3, "unit_price": 100, "settlement_amount": "1.00"},
    ])["id"])
    assert Decimal(ft["subtotal"]) == Decimal("299.00")
    notes = [_credit(client, vet_headers, ft, 1) for _ in range(3)]
    assert [Decimal(note["subtotal"]) for note in notes] == [Decimal("99.67"), Decimal("99.67"), Decimal("99.66")]
    for field in ("subtotal", "tax_total", "amount"):
        assert sum(Decimal(note[field]) for note in notes) == Decimal(ft[field])
    receipt = client.post(f"/api/v1/invoices/{ft['id']}/receipt", headers=vet_headers, json={"payment_method": "cash"})
    assert receipt.status_code == 409
    assert "totalmente creditada" in receipt.json()["detail"]


def test_credit_note_reason_fits_agt_limit(client, vet_headers, invoice, fiscal_series):
    ft = _issue(client, vet_headers, invoice.id)
    response = client.post(f"/api/v1/invoices/{ft['id']}/credit-note", headers=vet_headers, json={
        "reason": "x" * 61, "lines": [{"source_line_id": ft["items"][0]["id"], "quantity": 1}],
    })
    assert response.status_code == 422


def test_rejected_credit_note_correction_keeps_amounts_and_blocks_receipt(
    client, vet_headers, owner, fiscal_series, mock_agt
):
    ft = _issue(client, vet_headers, _create(client, vet_headers, owner, items=[
        {"description": "Vacina", "quantity": 3, "unit_price": 100, "settlement_amount": "1.00"},
    ])["id"])
    first = _credit(client, vet_headers, ft, 1)
    second = _credit(client, vet_headers, ft, 1)
    mock_agt.invalid_documents[first["document_number"]] = [{"idError": "E14", "descriptionError": "x"}]
    for document in (ft, first):
        client.post(f"/api/v1/invoices/{document['id']}/agt-refresh", headers=vet_headers)
    receipt_url = f"/api/v1/invoices/{ft['id']}/receipt"
    assert client.post(receipt_url, headers=vet_headers, json={"payment_method": "cash"}).status_code == 409
    draft = client.post(f"/api/v1/invoices/{first['id']}/correct", headers=vet_headers).json()
    assert client.post(receipt_url, headers=vet_headers, json={"payment_method": "cash"}).status_code == 409
    edited = client.patch(f"/api/v1/invoices/{draft['id']}", headers=vet_headers, json={"items": [ITEM]})
    assert edited.status_code == 409
    issued = _issue(client, vet_headers, draft["id"])
    assert issued["document_status"] == "C"
    assert issued["amount"] == first["amount"]
    receipt = client.post(receipt_url, headers=vet_headers, json={"payment_method": "cash"}).json()
    assert Decimal(receipt["amount"]) == Decimal(ft["amount"]) - Decimal(issued["amount"]) - Decimal(second["amount"])


def _legacy_receipt(db_session, source_id, **overrides):
    from src.core.timezones import utc_now
    from src.models.invoice import AgtStatus, Invoice, InvoiceDocumentType, InvoiceStatus

    source = db_session.get(Invoice, source_id)
    values = {
        "clinic_id": source.clinic_id, "owner_id": source.owner_id, "reference_invoice_id": source.id,
        "document_type": InvoiceDocumentType.RECEIPT_LEGACY, "document_number": "RC RC26/1",
        "amount": source.amount, "subtotal": source.subtotal, "tax_total": source.tax_total,
        "status": InvoiceStatus.PAID, "agt_status": AgtStatus.INVALID, "issued_at": utc_now(),
        "payment_method": "cash", **overrides,
    }
    receipt = Invoice(**values)
    db_session.add(receipt)
    source.status = InvoiceStatus.PAID
    db_session.commit()
    return receipt


def test_legacy_rc_is_readable_and_replaced_by_rg(client, vet_headers, invoice, fiscal_series, db_session):
    ft = _issue(client, vet_headers, invoice.id)
    legacy = _legacy_receipt(db_session, ft["id"])
    read = client.get(f"/api/v1/invoices/{legacy.id}", headers=vet_headers)
    assert read.status_code == 200
    assert read.json()["document_type"] == "RC"
    blocked = client.post(
        f"/api/v1/invoices/{ft['id']}/cancel", headers=vet_headers, json={"reason_code": "I", "reason": "Errado"}
    )
    assert blocked.status_code == 409

    draft = client.post(f"/api/v1/invoices/{legacy.id}/correct", headers=vet_headers).json()
    assert (draft["document_type"], draft["document_status"]) == ("RG", "N")
    assert client.post(f"/api/v1/invoices/{legacy.id}/correct", headers=vet_headers).status_code == 409
    issued = _issue(client, vet_headers, draft["id"])
    assert issued["document_number"].startswith("RG ")
    assert client.get(f"/api/v1/invoices/{ft['id']}", headers=vet_headers).json()["status"] == "paid"


def test_legacy_rc_cannot_be_created_or_issued(client, vet_headers, invoice, owner, fiscal_series, db_session):
    from src.models.invoice import AgtStatus, InvoiceStatus

    for document_type in ("RC", "RG"):
        created = client.post("/api/v1/invoices/", headers=vet_headers, json={
            "owner_id": owner.id, "document_type": document_type, "items": [ITEM], "payment_method": "cash",
        })
        assert created.status_code == 422
    ft = _issue(client, vet_headers, invoice.id)
    draft = _legacy_receipt(
        db_session, ft["id"], document_number=None, status=InvoiceStatus.DRAFT, agt_status=AgtStatus.DRAFT
    )
    response = client.post(f"/api/v1/invoices/{draft.id}/issue", headers=vet_headers)
    assert response.status_code == 409
    assert "RG" in response.json()["detail"]
