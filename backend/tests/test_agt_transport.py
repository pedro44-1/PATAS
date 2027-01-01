import base64
import copy
import logging
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from conftest import make_fiscal_settings, make_series

from src.core.timezones import local_today, utc_now
from src.models.fiscal import AgtSubmission, FiscalSeries
from src.models.invoice import AgtCancelReason, AgtDocumentStatus, AgtStatus, Invoice, InvoiceLine
from src.services.agt.client import (
    AgtCredentials,
    AgtRejectedError,
    AgtTransientError,
    HttpAgtClient,
    MockAgtClient,
    normalize_errors,
)
from src.services.agt.issuance import cancel_document, create_credit_note, issue_draft
from src.services.agt.schema2 import validate_document, validate_payload
from src.services.agt.submission import (
    poll_submissions,
    refresh_invoice,
    release_stopped,
    run_cycle,
    submit_pending,
)

CREDENTIALS = AgtCredentials("utilizador", "palavra-passe-secreta")
HOUR = timedelta(hours=1)


def _http(handler):
    return HttpAgtClient("https://agt.test/sigt/fe/v1", 5, transport=httpx.MockTransport(handler))


def _issue(db, clinic, owner, count=1):
    invoices = []
    for _ in range(count):
        invoice = Invoice(clinic_id=clinic.id, owner_id=owner.id, amount=0, subtotal=0, tax_total=0)
        invoice.lines.append(InvoiceLine(
            clinic_id=clinic.id, line_number=1, description="Consulta", quantity=1,
            unit_price=Decimal(100), unit_price_base=Decimal(100), tax_code="NOR",
            tax_rate=Decimal(14), subtotal=Decimal(100), tax_amount=Decimal(14), total=Decimal(114),
        ))
        db.add(invoice)
        db.flush()
        issue_draft(db, invoice, now=utc_now())
        invoices.append(invoice)
    db.commit()
    return invoices


def _sent(client):
    return [
        [document["documentNo"] for document in payload["documents"]]
        for operation, payload in client.calls if operation == "registarFactura"
    ]


def _operations(client):
    return [operation for operation, _ in client.calls]


def _codes(invoice):
    return [error["idError"] for error in invoice.agt_errors or []]


def _rejected(code, **extra):
    return AgtRejectedError("A AGT recusou o pedido", [{"idError": code, "descriptionError": "x", **extra}], 400)


class TestHttp:
    def test_uses_basic_authentication_and_never_logs_credentials(self, caplog):
        seen = {}

        def handler(request):
            seen.update(request.headers)
            return httpx.Response(200, json={"requestID": "R1"})

        with caplog.at_level(logging.DEBUG):
            assert _http(handler).registar_factura({}, CREDENTIALS) == {"requestID": "R1"}
        token = base64.b64encode(b"utilizador:palavra-passe-secreta").decode()
        assert seen["authorization"] == f"Basic {token}"
        assert "username" not in seen and "password" not in seen
        assert token not in caplog.text and "palavra-passe-secreta" not in caplog.text
        assert "palavra-passe-secreta" not in repr(CREDENTIALS)

    @pytest.mark.parametrize("credentials", [AgtCredentials(), AgtCredentials("a:b", "c")])
    def test_unusable_credentials_are_refused_before_calling(self, credentials):
        def handler(request):
            pytest.fail("a AGT não devia ser chamada")

        with pytest.raises(AgtRejectedError):
            _http(handler).obter_estado({}, credentials)

    @pytest.mark.parametrize(("status", "body", "permanent"), [
        (422, {"errorCode": "E94", "errorDescription": "NIF"}, True),
        (422, [{"idError": "E95"}], True),
        (400, {"errorList": [{"idError": "E95"}]}, True),
        (400, {"errorList": {"idError": "E21", "descriptionError": "linha"}}, False),
        (400, {"requestErrorList": [{"idError": "E40"}]}, False),
        (400, {"errorList": [{"idError": "E93"}]}, False),
        (401, None, False),
        (403, None, False),
    ])
    def test_refusals(self, status, body, permanent):
        with pytest.raises(AgtRejectedError) as caught:
            _http(lambda request: httpx.Response(status, json=body)).obter_estado({}, CREDENTIALS)
        assert caught.value.permanent is permanent
        assert caught.value.status_code == status

    @pytest.mark.parametrize(("status", "body", "uncertain", "rate_limited"), [
        (422, {"errorCode": "E96"}, False, False),
        (422, {"errorList": [{"errorCode": "E97"}]}, False, False),
        (422, {}, False, False),
        (429, None, False, True),
        (400, {"idError": "E98"}, False, True),
        (503, None, True, False),
        (408, None, True, False),
        (200, None, True, False),
    ])
    def test_temporary_answers(self, status, body, uncertain, rate_limited):
        with pytest.raises(AgtTransientError) as caught:
            _http(lambda request: httpx.Response(status, json=body)).obter_estado({}, CREDENTIALS)
        assert caught.value.uncertain is uncertain
        assert caught.value.rate_limited is rate_limited

    @pytest.mark.parametrize(("error", "uncertain"), [
        (httpx.ConnectError, False),
        (httpx.ConnectTimeout, False),
        (httpx.ReadTimeout, True),
        (httpx.RemoteProtocolError, True),
    ])
    def test_only_failures_after_sending_are_uncertain(self, error, uncertain):
        def handler(request):
            raise error("falha", request=request)

        with pytest.raises(AgtTransientError) as caught:
            _http(handler).registar_factura({}, CREDENTIALS)
        assert caught.value.uncertain is uncertain

    def test_errors_are_read_from_both_lists_and_both_spellings(self):
        errors = normalize_errors({
            "errorList": [{"idError": "E21", "descriptionError": "linha", "documentNo": "FT A/1"}],
            "requestErrorList": [{"errorCode": "E40", "errorDescription": "assinatura"}],
        })
        assert errors == [
            {"idError": "E21", "descriptionError": "linha", "documentNo": "FT A/1"},
            {"idError": "E40", "descriptionError": "assinatura"},
        ]


class TestUncertainDelivery:
    def test_lost_answer_is_reconciled_without_duplicating(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        number = invoice.document_number
        client, now = MockAgtClient(), utc_now()
        client.lose_responses = 1

        assert submit_pending(db_session, client=client, now=now)["deferred"] == 1
        assert invoice.agt_status == AgtStatus.PENDING
        assert "não respondeu" in invoice.agt_errors[0]["descriptionError"]
        assert submit_pending(db_session, client=client, now=now)["requests"] == 0

        run_cycle(db_session, client=client, now=now + HOUR)
        assert invoice.agt_status == AgtStatus.SUBMITTED
        run_cycle(db_session, client=client, now=now + HOUR)
        assert invoice.agt_status == AgtStatus.VALID
        assert invoice.agt_errors is None
        assert invoice.document_number == number
        assert _sent(client) == [[number], [number]]
        first, second = [payload for operation, payload in client.calls if operation == "registarFactura"]
        assert first["submissionUUID"] == second["submissionUUID"]
        assert invoice.agt_submission.request_id == "MOCK-00000001"
        before = len(client.calls)
        run_cycle(db_session, client=client, now=now + 24 * HOUR)
        assert len(client.calls) == before

    def test_never_received_request_is_sent_again(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        client.fail_next = [AgtTransientError("A AGT não respondeu", uncertain=True)]
        submit_pending(db_session, client=client, now=now)
        run_cycle(db_session, client=client, now=now + HOUR)
        assert invoice.agt_status == AgtStatus.VALID
        assert _operations(client) == ["registarFactura", "registarFactura", "obterEstado"]

    def test_lost_batch_keeps_each_document_once(self, db_session, clinic, owner, fiscal_series):
        invoices = _issue(db_session, clinic, owner, 3)
        client, now = MockAgtClient(), utc_now()
        client.lose_responses = 1
        submit_pending(db_session, client=client, now=now)
        cancel_document(db_session, invoices[2], AgtCancelReason.NOT_SENT, "Engano")
        db_session.commit()
        for hours in range(1, 4):
            run_cycle(db_session, client=client, now=now + hours * HOUR)
        assert [invoice.agt_status for invoice in invoices] == [AgtStatus.VALID] * 3
        assert client.documents[(clinic.nif, invoices[2].document_number)]["documentStatus"] == "A"
        uuids = [payload["submissionUUID"] for operation, payload in client.calls if operation == "registarFactura"]
        assert len(set(uuids)) == len(uuids) == 3

    def test_crash_while_sending_is_recovered_after_the_lease(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        client.fail_next = [RuntimeError("processo interrompido")]
        with pytest.raises(RuntimeError):
            submit_pending(db_session, client=client, now=now)
        db_session.rollback()
        assert submit_pending(db_session, client=client, now=now)["requests"] == 0
        run_cycle(db_session, client=client, now=now + HOUR)
        assert invoice.agt_status == AgtStatus.VALID

    def test_cancellation_during_the_call_is_not_overwritten(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        now = utc_now()

        class CancellingClient(MockAgtClient):
            def registar_factura(self, payload, credentials):
                response = super().registar_factura(payload, credentials)
                if invoice.document_status == AgtDocumentStatus.NORMAL:
                    cancel_document(db_session, invoice, AgtCancelReason.NOT_SENT, "Engano")
                    db_session.commit()
                return response

        client = CancellingClient()
        submit_pending(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.PENDING
        assert invoice.document_status == AgtDocumentStatus.CANCELLED
        run_cycle(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.VALID
        assert client.calls[-2][1]["documents"][0]["documentStatus"] == "A"


class TestDuplicates:
    def _duplicate(self, db_session, clinic, owner):
        [invoice] = _issue(db_session, clinic, owner)
        client = MockAgtClient()
        client.invalid_documents[invoice.document_number] = [{"idError": "E09", "descriptionError": "duplicada"}]
        return invoice, client

    def test_without_success_request_the_document_is_looked_up(self, db_session, clinic, owner, fiscal_series):
        invoice, client = self._duplicate(db_session, clinic, owner)
        run_cycle(db_session, client=client, now=utc_now())
        assert invoice.agt_status == AgtStatus.VALID
        assert _operations(client) == ["registarFactura", "obterEstado", "consultarFactura"]

    def test_unconfirmed_duplicate_is_never_marked_valid(self, db_session, clinic, owner, fiscal_series):
        invoice, client = self._duplicate(db_session, clinic, owner)
        client.consultar_factura = lambda payload, credentials: {"resultCode": 0}
        now = utc_now()
        run_cycle(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.SUBMITTED
        assert "não confirmou" in invoice.agt_errors[0]["descriptionError"]
        assert poll_submissions(db_session, client=client, now=now)["deferred"] == 0
        del client.consultar_factura
        poll_submissions(db_session, client=client, now=now + HOUR)
        assert invoice.agt_status == AgtStatus.VALID

    def test_duplicate_the_agt_does_not_know_is_resent_with_growing_waits(
        self, db_session, clinic, owner, fiscal_series
    ):
        invoice, client = self._duplicate(db_session, clinic, owner)

        def unknown(payload, credentials):
            raise _rejected("E93")

        client.consultar_factura = unknown
        now, waits = utc_now(), []
        for _ in range(3):
            run_cycle(db_session, client=client, now=now)
            assert invoice.agt_status == AgtStatus.PENDING
            assert _codes(invoice) == ["E93"]
            waits.append(invoice.agt_submission.next_poll_at - now)
            now = invoice.agt_submission.next_poll_at
        assert waits == [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30)]

    def test_lookup_reports_penalty(self, db_session, clinic, owner, fiscal_series):
        invoice, client = self._duplicate(db_session, clinic, owner)
        client.consultar_factura = lambda payload, credentials: {"statusFEResult": {
            "documentNo": invoice.document_number, "validationStatus": "P", "documents": [{}],
        }}
        run_cycle(db_session, client=client, now=utc_now())
        assert invoice.agt_status == AgtStatus.VALID
        assert "penalização" in invoice.agt_errors[0]["descriptionError"]

    def test_duplicate_cancellation_waits_for_verification(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        run_cycle(db_session, client=client, now=now)
        cancel_document(db_session, invoice, AgtCancelReason.NOT_SENT, "Engano")
        db_session.commit()
        client.invalid_documents[invoice.document_number] = [{"idError": "E09", "descriptionError": "duplicada"}]
        run_cycle(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.PENDING
        assert "anulação" in invoice.agt_errors[-1]["descriptionError"]
        calls = len(client.calls)
        run_cycle(db_session, client=client, now=now + 48 * HOUR)
        assert len(client.calls) == calls


class TestRefusals:
    def test_one_bad_document_does_not_block_the_batch(self, db_session, clinic, owner, fiscal_series):
        good, bad, other = _issue(db_session, clinic, owner, 3)
        now = utc_now()

        class PickyClient(MockAgtClient):
            def registar_factura(self, payload, credentials):
                if bad.document_number in [document["documentNo"] for document in payload["documents"]]:
                    self.calls.append(("registarFactura", payload))
                    raise _rejected("E01")
                return super().registar_factura(payload, credentials)

        client = PickyClient()
        run_cycle(db_session, client=client, now=now)
        assert {_codes(invoice)[0] for invoice in (good, bad, other)} == {"E01"}
        assert submit_pending(db_session, client=client, now=now)["requests"] == 0

        now += timedelta(minutes=1)
        run_cycle(db_session, client=client, now=now)
        assert (good.agt_status, other.agt_status) == (AgtStatus.VALID, AgtStatus.VALID)
        assert bad.agt_status == AgtStatus.PENDING
        assert _codes(bad) == ["E01"]
        assert bad.agt_submission.next_poll_at == now + timedelta(minutes=5)

    def test_permanently_refused_document_settles_at_the_longest_wait(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        client.fail_next = [_rejected("E07") for _ in range(7)]
        for _ in range(7):
            submit_pending(db_session, client=client, now=now)
            wait = invoice.agt_submission.next_poll_at - now
            now = invoice.agt_submission.next_poll_at
        assert wait == timedelta(hours=6)
        assert _codes(invoice) == ["E07"]

    def test_named_document_is_invalid_and_the_rest_follow(self, db_session, clinic, owner, fiscal_series):
        bad, good = _issue(db_session, clinic, owner, 2)
        client, now = MockAgtClient(), utc_now()
        client.fail_next = [_rejected("E10", documentNo=bad.document_number)]
        run_cycle(db_session, client=client, now=now)
        assert bad.agt_status == AgtStatus.INVALID
        assert good.agt_status == AgtStatus.PENDING and good.agt_errors is None
        run_cycle(db_session, client=client, now=now)
        assert good.agt_status == AgtStatus.VALID

    def test_document_error_without_number_belongs_to_the_only_document(
        self, db_session, clinic, owner, fiscal_series
    ):
        [invoice] = _issue(db_session, clinic, owner)
        client = MockAgtClient()
        client.fail_next = [_rejected("E21")]
        submit_pending(db_session, client=client)
        assert invoice.agt_status == AgtStatus.INVALID

    def test_document_that_cannot_be_built_does_not_stop_the_others(
        self, db_session, clinic, owner, fiscal_series, monkeypatch
    ):
        from src.services.agt import submission

        bad, good = _issue(db_session, clinic, owner, 2)
        build = submission.build_document

        def failing(invoice):
            if invoice.id == bad.id:
                raise ValueError("total incoerente")
            return build(invoice)

        monkeypatch.setattr(submission, "build_document", failing)
        client = MockAgtClient()
        run_cycle(db_session, client=client, now=utc_now())
        assert good.agt_status == AgtStatus.VALID
        assert bad.agt_status == AgtStatus.PENDING
        assert "total incoerente" in bad.agt_errors[0]["descriptionError"]

    def test_wrong_taxpayer_is_not_repeated_until_someone_acts(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        client.fail_next = [_rejected("E94")]
        submit_pending(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.PENDING and _codes(invoice) == ["E94"]
        assert submit_pending(db_session, client=client, now=now + 240 * HOUR)["requests"] == 0
        refresh_invoice(db_session, invoice, client=client, now=now)
        assert invoice.agt_status == AgtStatus.VALID

    def test_wrong_taxpayer_while_polling_stops_polling(self, db_session, clinic, owner, fiscal_series):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        submit_pending(db_session, client=client, now=now)
        client.fail_next = [_rejected("E95")]
        poll_submissions(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.SUBMITTED and _codes(invoice) == ["E95"]
        calls = len(client.calls)
        poll_submissions(db_session, client=client, now=now + 240 * HOUR)
        assert len(client.calls) == calls

    def test_new_credentials_release_refused_documents(
        self, client, admin_headers, db_session, clinic, owner, fiscal_series
    ):
        [invoice] = _issue(db_session, clinic, owner)
        agt = MockAgtClient()
        agt.fail_next = [AgtRejectedError("A AGT recusou as credenciais da clínica", [], 401)]
        submit_pending(db_session, client=agt)
        assert "credenciais" in invoice.agt_errors[0]["descriptionError"]
        assert submit_pending(db_session, client=agt)["requests"] == 0
        saved = client.put("/api/v1/fiscal/settings", headers=admin_headers, json={"agt_password": "nova"})
        assert saved.status_code == 200
        assert submit_pending(db_session, client=agt)["submitted"] == 1

    def test_rate_limit_waits_even_when_refreshed(self, db_session, clinic, owner, fiscal_series):
        invoices = _issue(db_session, clinic, owner, 31)
        client, now = MockAgtClient(), utc_now()
        client.fail_next = [AgtTransientError("Demasiados pedidos", [{"idError": "E98"}], 429)]
        assert submit_pending(db_session, client=client, now=now)["requests"] == 1
        refresh_invoice(db_session, invoices[0], client=client, now=now)
        release_stopped(db_session, clinic_id=clinic.id, now=now)
        assert len(client.calls) == 1
        assert submit_pending(db_session, client=client, now=now + timedelta(minutes=1))["submitted"] == 31

    def test_other_clinics_continue_when_one_is_misconfigured(self, db_session, clinic, owner, fiscal_series):
        from src.models.clinic import Clinic
        from src.models.owner import Owner

        [blocked] = _issue(db_session, clinic, owner)
        other = Clinic(name="Outra", nif="5000111222")
        db_session.add(other)
        db_session.commit()
        from src.services.agt.keys import generate_rsa_keypair

        make_fiscal_settings(db_session, other.id, generate_rsa_keypair())
        make_series(db_session, other.id, "FT")
        other_owner = Owner(clinic_id=other.id, name="Dono", phone="900000000")
        db_session.add(other_owner)
        db_session.commit()
        [sent] = _issue(db_session, other, other_owner)
        clinic.nif = None
        db_session.commit()
        run_cycle(db_session, client=MockAgtClient(), now=utc_now())
        assert sent.agt_status == AgtStatus.VALID
        assert blocked.agt_status == AgtStatus.PENDING


class TestStatus:
    def _submitted(self, db_session, clinic, owner, answer):
        [invoice] = _issue(db_session, clinic, owner)
        client, now = MockAgtClient(), utc_now()
        submit_pending(db_session, client=client, now=now)
        request_id = invoice.agt_submission.request_id
        client.obter_estado = lambda payload, credentials: {"requestID": request_id, **answer}
        return invoice, client, now

    def test_document_missing_from_the_result_is_looked_up_not_assumed(
        self, db_session, clinic, owner, fiscal_series
    ):
        invoice, client, now = self._submitted(db_session, clinic, owner, {"resultCode": 0})
        client.consultar_factura = lambda payload, credentials: {}
        poll_submissions(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.SUBMITTED
        assert invoice.agt_errors

    @pytest.mark.parametrize("answer", [
        {"resultCode": 5}, {}, {"requestID": "OUTRO", "resultCode": 0}, {"errorList": [{"idError": "E96"}]},
    ])
    def test_unusable_answers_decide_nothing(self, db_session, clinic, owner, fiscal_series, answer):
        invoice, client, now = self._submitted(db_session, clinic, owner, answer)
        assert poll_submissions(db_session, client=client, now=now)["deferred"] == 1
        assert invoice.agt_status == AgtStatus.SUBMITTED
        assert invoice.agt_submission.next_poll_at > now
        assert invoice.agt_errors

    def test_request_errors_are_shown_on_invalid_documents(self, db_session, clinic, owner, fiscal_series):
        invoice, client, now = self._submitted(db_session, clinic, owner, {})
        number = invoice.document_number
        request_id = invoice.agt_submission.request_id
        client.obter_estado = lambda payload, credentials: {
            "requestID": request_id, "resultCode": "2",
            "documentStatusList": [{"documentNo": number, "documentStatus": "I"}],
            "requestErrorList": [{"errorCode": "E40", "errorDescription": "assinatura"}],
        }
        poll_submissions(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.INVALID
        assert invoice.agt_errors == [{"idError": "E40", "descriptionError": "assinatura"}]

    def test_cancelled_processing_is_resent_after_a_wait(self, db_session, clinic, owner, fiscal_series):
        invoice, client, now = self._submitted(db_session, clinic, owner, {"resultCode": 9})
        poll_submissions(db_session, client=client, now=now)
        assert invoice.agt_status == AgtStatus.PENDING
        assert submit_pending(db_session, client=client, now=now)["requests"] == 0
        assert submit_pending(db_session, client=client, now=now + timedelta(minutes=1))["submitted"] == 1

    def test_credit_note_waits_for_its_invoice(self, db_session, clinic, owner, fiscal_series):
        from types import SimpleNamespace

        [source] = _issue(db_session, clinic, owner)
        item = SimpleNamespace(source_line_id=source.lines[0].id, quantity=Decimal(1))
        note = create_credit_note(db_session, source, "Devolução", [item])
        db_session.commit()
        client, now = MockAgtClient(), utc_now()
        submit_pending(db_session, client=client, now=now)
        assert _sent(client) == [[source.document_number]]
        poll_submissions(db_session, client=client, now=now)
        run_cycle(db_session, client=client, now=now)
        assert _sent(client)[1:] == [[note.document_number]]
        assert note.agt_status == AgtStatus.VALID


class TestSeries:
    def _request(self, client, headers, document_type="FT"):
        return client.post("/api/v1/fiscal/series/request", headers=headers, json={
            "document_type": document_type, "series_year": local_today().year,
        })

    @pytest.mark.parametrize("result_code", [{"resultCode": 1}, {"resultCode": "0"}, {"resultCode": 7}, {}])
    def test_authorization_does_not_depend_on_result_code(
        self, client, admin_headers, fiscal_settings, mock_agt, result_code
    ):
        mock_agt.solicitar_serie = lambda payload, credentials: {
            **result_code,
            "seriesFEResult": {
                "seriesCode": "FT27S1", "authorizedQuantity": 500, "firstDocumentNo": "1", "lastDocumentNo": "500",
            },
        }
        response = self._request(client, admin_headers)
        assert response.status_code == 200, response.text
        assert (response.json()["series_code"], response.json()["last_number"]) == ("FT27S1", 500)

    @pytest.mark.parametrize("code", ["E48", "E49"])
    def test_establishment_errors_reach_the_user(self, client, admin_headers, fiscal_settings, mock_agt, db_session, code):
        mock_agt.solicitar_serie = lambda payload, credentials: {
            "resultCode": 1, "errorList": [{"idError": code}], "seriesFEResult": {
                "seriesCode": "FT27S1", "authorizedQuantity": "5", "firstDocumentNo": "1", "lastDocumentNo": "5",
            },
        }
        response = self._request(client, admin_headers)
        assert response.status_code == 422
        assert code in response.json()["detail"]
        assert db_session.query(FiscalSeries).count() == 0

    @pytest.mark.parametrize("result", [
        None, {"seriesCode": "FT27S1"},
        {"seriesCode": "FT27S1", "authorizedQuantity": "5", "firstDocumentNo": "9", "lastDocumentNo": "5"},
    ])
    def test_incomplete_authorization_asks_for_a_sync(
        self, client, admin_headers, fiscal_settings, mock_agt, db_session, result
    ):
        mock_agt.solicitar_serie = lambda payload, credentials: {"resultCode": 1, "seriesFEResult": result}
        response = self._request(client, admin_headers)
        assert response.status_code == 503
        assert "sincronize" in response.json()["detail"]
        assert db_session.query(FiscalSeries).count() == 0

    def test_series_of_a_lost_answer_is_recovered_by_sync(self, client, admin_headers, fiscal_settings, mock_agt):
        mock_agt.lose_responses = 1
        assert self._request(client, admin_headers).status_code == 503
        [series] = client.post("/api/v1/fiscal/series/sync", headers=admin_headers).json()
        assert (series["first_number"], series["last_number"], series["next_number"]) == (1, 1000, 1)

    def test_sync_accepts_the_published_misspelling_and_skips_unusable_series(
        self, client, admin_headers, fiscal_settings, mock_agt
    ):
        year = local_today().year
        base = {"seriesYear": year, "documentType": "FT", "seriesStatus": "A", "seriesContingencyIndicator": "N"}
        approved = {"firstDocumentApproved": "1", "lastDocumentApproved": "50"}
        mock_agt.listar_series = lambda payload, credentials: {"seriesResultCount": 3, "seriresInfo": [
            {**base, **approved, "seriesCode": "FT1", "lastDocumentCreated": "FT FT1/7"},
            {**base, "seriesCode": "FT2"},
            {**base, **approved, "seriesCode": "RC1", "documentType": "RC"},
        ]}
        synced = client.post("/api/v1/fiscal/series/sync", headers=admin_headers).json()
        assert [(item["series_code"], item["next_number"], item["last_number"]) for item in synced] == [("FT1", 8, 50)]

    def test_rc_series_are_refused_and_rg_are_requested(
        self, client, admin_headers, clinic, fiscal_settings, mock_agt, db_session
    ):
        from src.services.agt.issuance import load_fiscal_context
        from src.services.agt.series import SeriesTypeError, request_series

        assert self._request(client, admin_headers, "RC").status_code == 422
        ctx = load_fiscal_context(db_session, clinic.id)
        arguments = {
            "clinic_id": clinic.id, "tax_registration_number": clinic.nif, "establishment_number": "SEDE",
            "series_year": local_today().year, "contingency": False, "issuer_key": ctx.issuer_key,
            "client": mock_agt, "credentials": ctx.credentials,
        }
        with pytest.raises(SeriesTypeError, match="RG"):
            request_series(db_session, document_type="RC", **arguments)
        assert mock_agt.calls == []
        assert request_series(db_session, document_type="RG", **arguments).document_type == "RG"
        assert mock_agt.calls[0][1]["establishmentNumber"] == "SEDE"


JWS = "aaa.bbb.ccc"
LINE = {
    "lineNumber": 1, "operationType": "SG", "productCode": "SERVICO", "productDescription": "Consulta", "quantity": 1.5,
    "unitOfMeasure": "UN", "unitPrice": 33.33, "unitPriceBase": 33.33, "creditAmount": 49.99,
    "taxes": [{
        "taxType": "IVA", "taxCountryRegion": "AO", "taxCode": "NOR", "taxPercentage": 14, "taxContribution": 7,
    }],
    "settlementAmount": 0,
}
INVOICE = {
    "documentNo": "FT FT27S1/1", "documentStatus": "N", "jwsDocumentSignature": JWS, "documentDate": "2027-01-01",
    "documentType": "FT", "eacCode": "75000", "systemEntryDate": "2027-01-01T10:00:00Z",
    "customerTaxID": "999999999", "customerCountry": "AO", "companyName": "Consumidor final", "lines": [LINE],
    "documentTotals": {"taxPayable": 7, "netTotal": 49.99, "grossTotal": 56.99},
}
CREDIT_NOTE = {
    **INVOICE, "documentNo": "NC NC27S1/1", "documentType": "NC",
    "lines": [{
        **{key: value for key, value in LINE.items() if key != "creditAmount"},
        "debitAmount": 50, "referenceInfo": {"reference": "FT FT27S1/1"},
    }],
    "documentTotals": {"taxPayable": 7, "netTotal": 50, "grossTotal": 57},
}
RECEIPT = {
    **{key: value for key, value in INVOICE.items() if key != "lines"},
    "documentNo": "RG RG27S1/1", "documentType": "RG",
    "paymentReceipt": {"sourceDocuments": [
        {"lineNo": 1, "sourceDocumentID": {"OriginatingON": "FT FT27S1/1", "documentDate": "2027-01-01"},
         "creditAmount": 49.99},
        {"lineNo": 2, "sourceDocumentID": {"OriginatingON": "NC NC27S1/1", "documentDate": "2027-01-01"},
         "debitAmount": 10},
    ]},
    "documentTotals": {"taxPayable": 5.6, "netTotal": 39.99, "grossTotal": 45.59},
}
REGISTER = {
    "schemaVersion": "2.0", "submissionUUID": "550e8400-e29b-41d4-a716-446655440000",
    "taxRegistrationNumber": "5000000000", "submissionTimeStamp": "2027-01-01T10:00:00Z",
    "softwareInfo": {
        "softwareInfoDetail": {
            "productId": "PATAS", "productVersion": "1.0.0", "softwareValidationNumber": "1", "signatureVersion": 1,
        },
        "jwsSoftwareSignature": JWS,
    },
    "numberOfEntries": 1, "documents": [INVOICE],
}


def _changed(source, path, value):
    target = copy.deepcopy(source)
    node = target
    for key in path[:-1]:
        node = node[key]
    if value is KeyError:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return target


class TestSchema2:
    @pytest.mark.parametrize("document", [INVOICE, CREDIT_NOTE, RECEIPT])
    def test_accepts_valid_documents(self, document):
        assert validate_document(document) == []
        assert validate_payload("registarFactura", {**REGISTER, "documents": [document]}) == []

    @pytest.mark.parametrize(("document", "path", "value", "code"), [
        (INVOICE, ("lines", 0, "creditAmount"), "49.99", "FORMATO"),
        (INVOICE, ("lines", 0, "lineNumber"), "1", "FORMATO"),
        (INVOICE, ("lines", 0, "taxes", 0, "taxContribution"), 6.999, "FORMATO"),
        (INVOICE, ("documentTotals", "grossTotal"), True, "FORMATO"),
        (INVOICE, ("lines", 0, "creditAmount"), 50.02, "E21"),
        (CREDIT_NOTE, ("lines", 0, "debitAmount"), 49.97, "E21"),
        (INVOICE, ("lines", 0, "settlementAmount"), 5, "E21"),
        (INVOICE, ("lines", 0, "operationType"), KeyError, "FORMATO"),
        (INVOICE, ("documentTotals", "taxPayable"), 7.01, "E22"),
        (INVOICE, ("documentTotals", "netTotal"), 50, "E23"),
        (INVOICE, ("documentTotals", "grossTotal"), 57, "E24"),
        (CREDIT_NOTE, ("lines", 0, "referenceInfo"), KeyError, "E13"),
        (RECEIPT, ("paymentReceipt", "sourceDocuments", 0, "sourceDocumentID"),
         {"originatingON": "FT FT27S1/1", "documentDate": "2027-01-01"}, "FORMATO"),
        (RECEIPT, ("documentType",), "RC", "FORMATO"),
        (INVOICE, ("jwsDocumentSignature",), None, "FORMATO"),
    ])
    def test_refuses_invalid_documents(self, document, path, value, code):
        errors = validate_document(_changed(document, path, value))
        assert code in {error["idError"] for error in errors}
        assert {error["documentNo"] for error in errors} == {document["documentNo"]}

    def test_line_value_is_checked_after_the_discount(self):
        line = {**LINE, "quantity": 2, "unitPriceBase": 30, "unitPrice": 27.5, "settlementAmount": 5,
                "creditAmount": 55, "taxes": [{**LINE["taxes"][0], "taxContribution": 7.7}]}
        totals = {"taxPayable": 7.7, "netTotal": 55, "grossTotal": 62.7}
        assert validate_document({**INVOICE, "lines": [line], "documentTotals": totals}) == []

    def test_sides_of_invoices_and_credit_notes(self):
        debit = {**{key: value for key, value in LINE.items() if key != "creditAmount"}, "debitAmount": 50}
        credit = {**CREDIT_NOTE["lines"][0], "creditAmount": 49.99}
        del credit["debitAmount"]
        assert "E17" in {error["idError"] for error in validate_document({**INVOICE, "lines": [debit]})}
        assert "E16" in {error["idError"] for error in validate_document({**CREDIT_NOTE, "lines": [credit]})}

    @pytest.mark.parametrize(("path", "value"), [
        (("schemaVersion",), "1.0"), (("numberOfEntries",), "1"), (("numberOfEntries",), 2), (("documents",), []),
        (("softwareInfo", "softwareInfoDetail", "signatureVersion"), "1"), (("submissionTimeStamp",), "ontem"),
    ])
    def test_refuses_invalid_requests(self, path, value):
        assert validate_payload("registarFactura", _changed(REGISTER, path, value))

    def test_signed_requests(self):
        common = {key: value for key, value in REGISTER.items() if key not in {"documents", "numberOfEntries"}}
        common["jwsSignature"] = JWS
        series = {
            "seriesYear": 2027, "documentType": "RG", "establishmentNumber": "SEDE", "seriesContingencyIndicator": "N",
        }
        assert validate_payload("obterEstado", {**common, "requestID": "202600000000001"}) == []
        assert validate_payload("consultarFactura", {**common, "documentNo": "FT FT27S1/1"}) == []
        assert validate_payload("solicitarSerie", {**common, **series}) == []
        assert validate_payload("listarSeries", {**common, "establishmentNumber": "SEDE"}) == []
        assert validate_payload("solicitarSerie", {**common, **series, "seriesYear": "2027"})
        assert validate_payload("solicitarSerie", {**common, **series, "documentType": "RC"})
        assert validate_payload(
            "consultarFactura", {**common, "documentNo": "FT FT27S1/1", "invoiceNo": "FT FT27S1/1"}
        )

    def test_mock_only_enforces_the_schema_when_strict(self):
        old = {**REGISTER, "schemaVersion": "1.0"}
        assert MockAgtClient(strict=False).registar_factura(old, CREDENTIALS)["requestID"]
        with pytest.raises(AgtRejectedError, match="schemaVersion"):
            MockAgtClient().registar_factura(old, CREDENTIALS)
        assert MockAgtClient().registar_factura(REGISTER, CREDENTIALS)["requestID"]


def test_submission_history_is_closed_when_documents_move_on(db_session, clinic, owner, fiscal_series):
    _issue(db_session, clinic, owner, 2)
    client, now = MockAgtClient(), utc_now()
    client.lose_responses = 1
    for hours in range(3):
        run_cycle(db_session, client=client, now=now + hours * HOUR)
    submissions = db_session.query(AgtSubmission).all()
    assert all(item.completed_at and item.next_operation is None for item in submissions)
