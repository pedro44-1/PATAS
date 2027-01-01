# SQLAlchemy models

## Purpose

Own the relational domain models and relationships used by the backend.

## Ownership

Models define persistence shape and relationship invariants. Alembic owns the durable database transition history; schemas own API validation.

## Local Contracts

- Tenant-owned records carry and enforce `clinic_id` as required by the current design.
- Preserve the current relationships: treatments link through `appointment_id`; invoices use `owner_id` and optional `appointment_id`.
- Invoices map AGT totals as `amount`=grossTotal, `subtotal`=netTotal, `tax_total`=taxPayable; `document_number` is `"<TYPE> <SERIES>/<seq>"` and stays null until issue. Lines and issuer/customer snapshots preserve exactly what was signed and submitted; `InvoiceLine.unit_price` is the price before discount and `unit_price_base` the price after it (the reverse of the AGT field names). NC lines keep `reference_line_id` and the invoice keeps `reference_invoice_id`.
- Enums: `InvoiceStatus` (draft/sent/paid/cancelled), `InvoiceDocumentType` (FT/FR/NC/RG, plus `RECEIPT_LEGACY` RC for reading old receipts only; use `RECEIPT_TYPES` to match both), `AgtDocumentStatus` (N/A/C), `AgtCancelReason` (I/N), `AgtStatus` (draft/pending/submitted/valid/invalid). `agt_errors` is a JSON list of `{idError, descriptionError, documentNo?}`.
- `fiscal.py` owns `ClinicFiscalSettings` (one per clinic; encrypted AGT password and private key, public key PEM, `key_source` generated/imported, VAT regime, EAC code, establishment number), `FiscalSeries` (AGT-authorised range and `next_number`, status A/U/F) and `AgtSubmission` (resumable call state: `next_operation`, `next_poll_at`, `send_attempts`, `error_kind`; `Invoice.agt_submission_id`).
- Keep service types, waiting-room entries, exam catalogues, and clinical observations tenant-scoped through `clinic_id`.
- `Clinic.logo_data_uri` stores the optional clinic logo as an image data URI used only for printed documents.
- Use archive flags for service and exam configuration so historical appointments and observations remain readable.
- Owners and pets use `archived_at` and `archived_by_user_id`; archive never cascades to physical deletion.
- Appointment intervals for active statuses are protected by the PostgreSQL GiST exclusion constraint in addition to the API pre-check.
- Monetary columns use `Numeric(14, 2)`, including `invoices.amount`; timestamp defaults use `utc_now`.
- Users carry `is_active` and `token_version`; deactivation is logical and never deletes the account.
- An appointment has at most one non-cancelled invoice (`uq_invoices_active_appointment`, partial unique index) and at most one treatment (unique `treatments.appointment_id`).
- `Appointment.subject_archived`, `pet_name`, `owner_name`, `vet_name` and `Pet.owner_name` are read-only properties for responses.
- Use the canonical role and status values from the current models/schemas.
- Model changes must be accompanied by a reviewed migration and relevant tests.

## Work Guidance

Inspect existing relationships, indexes, cascade behavior, and migration history before changing a model. Avoid destructive schema changes without an explicit migration strategy.

## Verification

Run the backend test suite and `python scripts/test_migrations.py` when the schema changes.

## Child DOX Index

No child DOX documents.
