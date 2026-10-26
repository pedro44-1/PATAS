import base64

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()


def test_admin_saves_and_clears_clinic_logo(client, admin_headers, vet_headers):
    saved = client.patch("/api/v1/clinics/me", json={"logo_data_uri": PNG}, headers=admin_headers)
    assert saved.status_code == 200
    assert saved.json()["logo_data_uri"] == PNG

    read = client.get("/api/v1/clinics/me", headers=vet_headers)
    assert read.json()["logo_data_uri"] == PNG

    cleared = client.patch("/api/v1/clinics/me", json={"logo_data_uri": None}, headers=admin_headers)
    assert cleared.status_code == 200
    assert cleared.json()["logo_data_uri"] is None


def test_clinic_logo_rejects_invalid_payloads(client, admin_headers):
    for value in (
        "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        "data:text/html;base64,PGgxPjwvaDE+",
        "https://example.com/logo.png",
        "data:image/png;base64,not base64!!",
        "data:image/png;base64," + "A" * 400_001,
    ):
        response = client.patch("/api/v1/clinics/me", json={"logo_data_uri": value}, headers=admin_headers)
        assert response.status_code == 422, value


def test_clinic_logo_requires_user_write_permission(client, vet_headers, receptionist_headers):
    for headers in (vet_headers, receptionist_headers):
        response = client.patch("/api/v1/clinics/me", json={"logo_data_uri": PNG}, headers=headers)
        assert response.status_code == 403
