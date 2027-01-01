import json

import pytest


def test_settings_defaults_without_configuration(client, vet_headers):
    response = client.get("/api/v1/fiscal/settings", headers=vet_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["enabled"] is False
    assert data["has_private_key"] is False
    assert data["key_source"] is None
    assert data["has_agt_password"] is False
    assert data["vat_regime"] == "GERAL"
    assert data["eac_code"] == "75000"
    assert data["agt_mode"] == "mock"


def test_update_settings_encrypts_password_and_never_returns_secrets(client, admin_headers, db_session, clinic):
    from src.models.audit_log import AuditLog
    from src.models.fiscal import ClinicFiscalSettings
    from src.services.agt.keys import decrypt_secret

    response = client.put("/api/v1/fiscal/settings", headers=admin_headers, json={
        "enabled": True,
        "agt_username": "clinica-agt",
        "agt_password": "segredo-muito-forte",
        "vat_regime": "SIMPLIFICADO",
        "eac_code": "75000",
        "establishment_number": "2",
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["has_agt_password"] is True
    assert data["vat_regime"] == "SIMPLIFICADO"
    assert data["establishment_number"] == "2"
    body = json.dumps(data)
    assert "segredo-muito-forte" not in body
    assert "agt_password_enc" not in body and "private_key_enc" not in body

    stored = db_session.query(ClinicFiscalSettings).filter_by(clinic_id=clinic.id).one()
    assert stored.agt_password_enc != "segredo-muito-forte"
    assert decrypt_secret(stored.agt_password_enc) == "segredo-muito-forte"
    audits = db_session.query(AuditLog).filter(AuditLog.resource == "fiscal_settings").all()
    assert audits and all("segredo" not in (entry.details or "") for entry in audits)

    keep = client.put("/api/v1/fiscal/settings", headers=admin_headers, json={"enabled": False})
    assert keep.json()["has_agt_password"] is True
    assert keep.json()["enabled"] is False
    invalid = client.put("/api/v1/fiscal/settings", headers=admin_headers, json={"eac_code": "abc"})
    assert invalid.status_code == 422


def test_generate_key_and_rotation(client, admin_headers, db_session, clinic):
    from src.models.audit_log import AuditLog
    from src.models.fiscal import ClinicFiscalSettings
    from src.services.agt.keys import load_issuer_key, public_key_pem

    first = client.post("/api/v1/fiscal/keys/generate", headers=admin_headers)
    assert first.status_code == 200, first.text
    pem = first.json()["public_key_pem"]
    assert pem.startswith("-----BEGIN PUBLIC KEY-----")
    assert "PRIVATE" not in json.dumps(first.json())

    stored = db_session.query(ClinicFiscalSettings).filter_by(clinic_id=clinic.id).one()
    assert "PRIVATE KEY" not in stored.private_key_enc
    assert public_key_pem(load_issuer_key(stored.private_key_enc)) == pem

    assert client.post("/api/v1/fiscal/keys/generate", headers=admin_headers).status_code == 409
    rotated = client.post("/api/v1/fiscal/keys/generate?rotate=true", headers=admin_headers)
    assert rotated.status_code == 200
    assert rotated.json()["public_key_pem"] != pem

    settings_body = client.get("/api/v1/fiscal/settings", headers=admin_headers).json()
    assert settings_body["has_private_key"] is True
    assert settings_body["key_source"] == "generated"
    assert "PRIVATE" not in json.dumps(settings_body)
    for entry in db_session.query(AuditLog).filter(AuditLog.resource == "fiscal_settings").all():
        assert "PRIVATE" not in (entry.details or "")


def _pem(key, password=None):
    from cryptography.hazmat.primitives import serialization

    cipher = serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, cipher
    ).decode()


def test_import_taxpayer_key(client, admin_headers, db_session, clinic, caplog):
    from cryptography.hazmat.primitives.asymmetric import rsa

    from src.models.audit_log import AuditLog
    from src.models.fiscal import ClinicFiscalSettings
    from src.services.agt.keys import load_issuer_key, public_key_pem

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = _pem(key)
    secret = pem.splitlines()[1]
    response = client.post("/api/v1/fiscal/keys/import", headers=admin_headers, json={"private_key_pem": pem})
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"public_key_pem", "key_generated_at"}
    assert response.json()["public_key_pem"] == public_key_pem(key)

    stored = db_session.query(ClinicFiscalSettings).filter_by(clinic_id=clinic.id).one()
    assert public_key_pem(load_issuer_key(stored.private_key_enc)) == public_key_pem(key)
    assert secret not in stored.private_key_enc
    settings_body = client.get("/api/v1/fiscal/settings", headers=admin_headers).json()
    assert settings_body["key_source"] == "imported"
    [entry] = db_session.query(AuditLog).filter(AuditLog.action == "IMPORT_KEY").all()
    for text in (entry.details, json.dumps(settings_body), caplog.text):
        assert secret not in text and "PRIVATE" not in text


@pytest.mark.parametrize("kind", ["small", "elliptic", "encrypted", "garbage", "public", "huge", "accents"])
def test_import_refuses_unusable_keys_without_echoing_them(client, admin_headers, db_session, kind):
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    from src.models.fiscal import ClinicFiscalSettings
    from src.services.agt.keys import public_key_pem

    def rsa_key(size=2048):
        return rsa.generate_private_key(public_exponent=65537, key_size=size)

    pem = {
        "small": lambda: _pem(rsa_key(1024)),
        "elliptic": lambda: _pem(ec.generate_private_key(ec.SECP256R1())),
        "encrypted": lambda: _pem(rsa_key(), b"segredo"),
        "garbage": lambda: "-----BEGIN PRIVATE KEY-----\nSEGREDO\n-----END PRIVATE KEY-----",
        "public": lambda: public_key_pem(rsa_key()),
        "huge": lambda: "SEGREDO" * 5000,
        "accents": lambda: "SEGREDO ção",
    }[kind]()
    response = client.post("/api/v1/fiscal/keys/import", headers=admin_headers, json={"private_key_pem": pem})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert pem[:60] not in response.text and "SEGREDO" not in response.text
    stored = db_session.query(ClinicFiscalSettings).first()
    assert stored is None or stored.private_key_enc is None


@pytest.mark.parametrize("body", [{"private_key": "SEGREDO"}, {"private_key_pem": ["SEGREDO"]}, "SEGREDO"])
def test_malformed_import_does_not_echo_the_body(client, admin_headers, body):
    response = client.post("/api/v1/fiscal/keys/import", headers=admin_headers, json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][0] == "body"
    assert "SEGREDO" not in response.text


def test_keys_are_only_generated_in_mock_mode(client, admin_headers, monkeypatch):
    from src.core.config import settings

    monkeypatch.setattr(settings, "AGT_MODE", "agt")
    for suffix in ("", "?rotate=true"):
        response = client.post(f"/api/v1/fiscal/keys/generate{suffix}", headers=admin_headers)
        assert response.status_code == 409
        assert "Portal do Contribuinte" in response.json()["detail"]
    assert client.get("/api/v1/fiscal/settings", headers=admin_headers).json()["has_private_key"] is False


def test_real_mode_only_signs_with_a_key_issued_by_the_agt(db_session, clinic, fiscal_settings, monkeypatch):
    from src.core.config import settings
    from src.models.fiscal import KeySource
    from src.services.agt import issuance
    from src.services.agt.issuance import FiscalConfigError, load_fiscal_context

    monkeypatch.setattr(issuance, "load_issuer_key", lambda encrypted: object())
    fiscal_settings.key_source = KeySource.GENERATED
    db_session.commit()
    assert load_fiscal_context(db_session, clinic.id)
    monkeypatch.setattr(settings, "AGT_MODE", "agt")
    with pytest.raises(FiscalConfigError, match="emitida pela AGT"):
        load_fiscal_context(db_session, clinic.id)
    fiscal_settings.key_source = KeySource.IMPORTED
    db_session.commit()
    assert load_fiscal_context(db_session, clinic.id)


@pytest.mark.parametrize(("mode", "url", "expected"), [
    ("mock", "https://agt.test/fe/v1", "mock"),
    ("agt", "https://sifphml.minfin.gov.ao/sigt/fe/v1", "homologation"),
    ("agt", "https://agt.test/fe/v1", "production"),
])
def test_settings_expose_the_agt_environment(client, admin_headers, monkeypatch, mode, url, expected):
    from src.core.config import settings

    monkeypatch.setattr(settings, "AGT_MODE", mode)
    monkeypatch.setattr(settings, "AGT_BASE_URL", url)
    response = client.get("/api/v1/fiscal/settings", headers=admin_headers)
    assert response.json()["agt_environment"] == expected


def test_establishment_accepts_head_office(client, admin_headers):
    response = client.put("/api/v1/fiscal/settings", headers=admin_headers, json={"establishment_number": " sede "})
    assert response.json()["establishment_number"] == "SEDE"
    blank = client.put("/api/v1/fiscal/settings", headers=admin_headers, json={"establishment_number": "  "})
    assert blank.status_code == 422


def test_request_and_sync_series(client, admin_headers, fiscal_settings, mock_agt):
    from src.core.timezones import local_today
    from src.services.agt.signing import verify_jws

    year = local_today().year
    response = client.post("/api/v1/fiscal/series/request", headers=admin_headers, json={
        "document_type": "FT", "series_year": year,
    })
    assert response.status_code == 200, response.text
    series = response.json()
    assert series["document_type"] == "FT"
    assert series["series_year"] == year
    assert series["first_number"] == 1
    assert series["last_number"] == 1000
    assert series["next_number"] == 1
    assert series["status"] == "A"

    operation, payload = mock_agt.calls[-1]
    assert operation == "solicitarSerie"
    assert payload["seriesContingencyIndicator"] == "N"
    assert payload["establishmentNumber"] == "1"
    signed = verify_jws(payload["jwsSignature"], fiscal_settings.public_key_pem)
    assert list(signed) == [
        "taxRegistrationNumber", "establishmentNumber", "seriesYear", "documentType",
    ]

    listed = client.get("/api/v1/fiscal/series", headers=admin_headers).json()
    assert [item["series_code"] for item in listed] == [series["series_code"]]
    synced = client.post("/api/v1/fiscal/series/sync", headers=admin_headers)
    assert synced.status_code == 200, synced.text
    assert [item["series_code"] for item in synced.json()] == [series["series_code"]]


def test_request_series_rejects_invalid_year(client, admin_headers, fiscal_settings, mock_agt):
    from src.core.timezones import local_today

    response = client.post("/api/v1/fiscal/series/request", headers=admin_headers, json={
        "document_type": "FT", "series_year": local_today().year - 1,
    })
    assert response.status_code == 422
    assert mock_agt.calls == []


def test_series_request_maps_agt_failures(client, admin_headers, fiscal_settings, mock_agt):
    from src.core.timezones import local_today
    from src.services.agt.client import AgtRejectedError, AgtTransientError

    body = {"document_type": "FT", "series_year": local_today().year}
    mock_agt.fail_next = [AgtTransientError("A AGT não respondeu")]
    assert client.post("/api/v1/fiscal/series/request", headers=admin_headers, json=body).status_code == 503
    mock_agt.fail_next = [AgtRejectedError("A AGT recusou o pedido: E33", [{"idError": "E33"}])]
    rejected = client.post("/api/v1/fiscal/series/request", headers=admin_headers, json=body)
    assert rejected.status_code == 422
    assert "E33" in rejected.json()["detail"]


def test_series_request_requires_key(client, admin_headers):
    response = client.post("/api/v1/fiscal/series/request", headers=admin_headers, json={
        "document_type": "FT", "series_year": 2030,
    })
    assert response.status_code == 409


def test_vat_exemptions_list(client, receptionist_headers):
    response = client.get("/api/v1/fiscal/vat-exemptions", headers=receptionist_headers)
    assert response.status_code == 200
    codes = {item["code"]: item["mention"] for item in response.json()}
    assert codes["M00"] == "IVA - Regime Simplificado"
    assert "M04" in codes


def test_fiscal_management_is_admin_only(client, vet_headers, receptionist_headers):
    for headers in (vet_headers, receptionist_headers):
        assert client.get("/api/v1/fiscal/settings", headers=headers).status_code == 200
        assert client.put("/api/v1/fiscal/settings", headers=headers, json={"enabled": True}).status_code == 403
        assert client.post("/api/v1/fiscal/keys/generate", headers=headers).status_code == 403
        assert client.post(
            "/api/v1/fiscal/keys/import", headers=headers, json={"private_key_pem": "x"}
        ).status_code == 403
        assert client.get("/api/v1/fiscal/series", headers=headers).status_code == 403
        assert client.post("/api/v1/fiscal/series/sync", headers=headers).status_code == 403
        assert client.post(
            "/api/v1/fiscal/series/request", headers=headers, json={"document_type": "FT", "series_year": 2030}
        ).status_code == 403


def test_fiscal_data_is_tenant_scoped(client, admin_headers, db_session, issuer_keypair):
    from conftest import make_fiscal_settings, make_series

    from src.models.clinic import Clinic

    other = Clinic(name="Outra clínica", nif="5000111222")
    db_session.add(other)
    db_session.commit()
    make_fiscal_settings(db_session, other.id, issuer_keypair, vat_regime="EXCLUSAO", agt_username="outra")
    make_series(db_session, other.id, "FT")

    settings_body = client.get("/api/v1/fiscal/settings", headers=admin_headers).json()
    assert settings_body["enabled"] is False
    assert settings_body["agt_username"] is None
    assert client.get("/api/v1/fiscal/series", headers=admin_headers).json() == []
