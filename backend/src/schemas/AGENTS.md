# Pydantic schemas

## Purpose

Own request, response, filter, and validation schemas exposed by the backend API.

## Ownership

Schemas define the serialized API contract and input validation. They must reflect, but not silently redefine, model and router behavior.

## Local Contracts

- Use Pydantic v2 conventions already used by the project.
- Keep enum/status values aligned with the backend domain: appointment lifecycle values and invoice values must not be invented in isolation.
- Required fields, optional fields, and validation errors must remain compatible with frontend API modules and `docs/api.md`.
- Sensitive fields must not be returned in response schemas.
- Registration does not accept a role; admin-created users accept a temporary password and responses expose `must_change_password` without ever returning a password.
- Owner and pet responses expose archive state; list inclusion is controlled by `include_archived`.
- Waiting-room, service-type, exam-catalogue, and aggregated clinical-record schemas are public contracts and must stay aligned with their frontend clients and API documentation.
- NIF fields use `OptionalNif` (normalized to uppercase without separators; 10 digits for companies or 9 digits + 2 letters + 3 digits for individuals) and phone fields use `OptionalPhone` (9 digits or `+` international; stored with collapsed spaces).
- Update schemas reject explicit `null` on required columns with `reject_null`.
- `ClinicUpdate.logo_data_uri` uses `OptionalLogo`: a PNG/JPEG/WebP base64 data URI of at most 400 000 characters; `null` clears it.
- Optional free-text and email inputs use `OptionalText`/`OptionalEmail` from `common.py`, so blank strings are stored as `null`.
- Appointment responses expose read-only `pet_name`, `owner_name`, `vet_name` and `subject_archived`; pet responses expose `owner_name`.
- Invoice line requests carry quantity, net unit price, optional `settlement_amount`, `tax_code` (NOR/INT/RED/ISE; default from the clinic regime) and `tax_exemption_code` (`Mxx`, required for ISE). Rates, line/total amounts, numbering, AGT status/errors and exemption mentions are server-owned response fields.
- AGT field limits apply at input: line description 200, line code 60 and credit-note reason 60 characters.
- `fiscal.py` schemas never return the AGT password or private key; they expose `has_agt_password`/`has_private_key` the public key and its `key_source` only. `FiscalKeyImport` takes the PEM as a secret.

## Work Guidance

When changing a schema, inspect the consuming router, frontend API type, documentation example, and tests before editing.

## Verification

Run endpoint tests that exercise the changed schema and the full backend suite when the public contract changes.

## Child DOX Index

No child DOX documents.
