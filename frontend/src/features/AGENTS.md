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
- `invoices` owns AGT invoice pieces used by `pages/Invoices.tsx`, `pages/Settings.tsx` and `pages/InvoicePrint.tsx`: `InvoiceDialogs` (receipt, credit note, cancellation with AGT reason codes I/N), `FiscalSettingsCard` (admin-only AGT credentials, VAT regime, CAE, signing key and series) with `FiscalKeyImportDialog` (taxpayer private key pasted or read from a file; held only in component state and cleared on every submit, failure and close; `agt` mode hides key generation), `useInvoicePrintData` (data loading plus `invoicePrintView`, the shared view model for parties, metadata, notes and states) with `InvoiceA4`/`InvoiceThermal`/`invoice.css` (own `inv-a4__*`/`inv-th__*` styles on the shared `rx-screen`/`rx-sheet` shell; design in the Figma file "PATAS – Facturas", inspired by the Vendas print layout: `PawMark` logo unless the clinic has a logo, Emitente | QR | Adquirente, numbered title, underlined metadata, line table, states box, per-rate VAT table, summary and total, "ANULADO" watermark, software validation footer; B/W and thermal are greyscale; receipts, RG and legacy RC, list the settled document). `AgtQrCode` renders the AGT consultation QR (`quiosqueagt.minfin.gov.ao/facturacao-eletronica/consultar-fe?emissor=<NIF>&document=<n.º>`, error correction M, byte mode, four-module quiet zone, spaces as `%20`; version 4 is the floor, but the AGT URL alone exceeds its 62 bytes, so the symbol grows and data is never cut) only for issued documents with an issuer NIF; the URL comes from AGT e-invoicing v2 notes, the AGT centre logo is still pending, and the QR is never a placeholder. Every sheet carries date and time, both addresses, line discount, VAT per rate and the total in words (`lib/amount-in-words.ts`, always Portuguese), and a boxed "Sem validade fiscal" notice unless the document is AGT-valid in production (`agt_environment`) and was not submitted through the mock (`MOCK-` request id). Anonymous customer NIF `999999999` prints as consumer final. The local VAT preview lives in `lib/invoice-tax.ts` and must mirror backend `services/agt/tax.py` (exact integer arithmetic: FT/FR line value truncated to the cent, credit-note line rounded up, line VAT rounded up); server totals stay authoritative.

## Work Guidance

When moving page logic into a feature, preserve route behavior, API contracts, translations, and tests. Update this index if a feature becomes a deeper durable boundary.

## Verification

Run `npm run build` from `frontend` after feature changes.

## Child DOX Index

No child DOX documents. Current feature directories are `auth`, `dashboard`, `owners`, `pets`, `appointments`, `treatments`, `invoices`, and `prescription`.
