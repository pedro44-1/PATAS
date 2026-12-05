# Frontend features

## Purpose

Own domain feature entry points under `frontend/src/features`.

## Ownership

Feature folders provide domain-oriented barrels and future self-contained modules for auth, dashboard, owners, pets, appointments, treatments, and invoices. Routed screens currently live under `pages` and remain their owning implementation until moved.

## Local Contracts

- Keep each feature boundary focused on one clinic domain.
- Re-export public feature pieces through its `index.ts` when a feature contains multiple modules.
- Do not duplicate API clients, permission rules, or locale resources inside feature folders.
- Clinical history preserves archived, voided, cancelled, and terminal records; reception rendering is strictly read-only.

- `prescription` owns medical prescription printing: `usePrescriptionData` loads appointment, pet, owner, clinic and the clinical record (dropping `voided`/`cancelled` medication lines), `PrescriptionA4` renders the colour and black-and-white A4 layouts (design in the Figma file "PATAS – Receita A4"), `PrescriptionThermal` renders the 80 mm black-and-white receipt as plain HTML/CSS, and `prescription.css` holds the `rx-*` sheet styles. Page size comes from the `@page` rule emitted by `pages/PrescriptionPrint.tsx`; thermal output never uses colour or fills. Signatures are handwritten lines (no professional-registration field exists).
- `invoices` owns AGT invoice pieces used by `pages/Invoices.tsx`, `pages/Settings.tsx` and `pages/InvoicePrint.tsx`: `InvoiceDialogs` (receipt, credit note, cancellation with AGT reason codes I/N), `FiscalSettingsCard` (admin-only AGT credentials, VAT regime, CAE, keys and series), `useInvoicePrintData` plus `InvoiceA4`/`InvoiceThermal`/`invoice.css` (reuse the `rx-*` print styles; exemption mentions, per-rate VAT summary, "ANULADO" watermark, software validation number footer). The local VAT preview lives in `lib/invoice-tax.ts` and must mirror backend `services/agt/tax.py` (line VAT rounded up to the cent); server totals stay authoritative.

## Work Guidance

When moving page logic into a feature, preserve route behavior, API contracts, translations, and tests. Update this index if a feature becomes a deeper durable boundary.

## Verification

Run `npm run build` from `frontend` after feature changes.

## Child DOX Index

No child DOX documents. Current feature directories are `auth`, `dashboard`, `owners`, `pets`, `appointments`, `treatments`, `invoices`, and `prescription`.
