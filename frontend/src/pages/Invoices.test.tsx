import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { InvoiceResponse } from "@patas/shared-types";

import Invoices from "./Invoices";
import { formatKz } from "@/lib/format";

const invoicesApi = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  issue: vi.fn(),
  cancel: vi.fn(),
  creditNote: vi.fn(),
  receipt: vi.fn(),
  correct: vi.fn(),
  agtRefresh: vi.fn(),
}));
const fiscalApi = vi.hoisted(() => ({ getSettings: vi.fn(), vatExemptions: vi.fn() }));
const ownersApi = vi.hoisted(() => ({ list: vi.fn(), update: vi.fn() }));
const appointmentsApi = vi.hoisted(() => ({ list: vi.fn() }));

vi.mock("@/api/invoices", () => ({ invoicesApi }));
vi.mock("@/api/fiscal", () => ({ fiscalApi }));
vi.mock("@/api/owners", () => ({ ownersApi }));
vi.mock("@/api/appointments", () => ({ appointmentsApi }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

function line(overrides: Partial<InvoiceResponse["items"][number]> = {}): InvoiceResponse["items"][number] {
  return {
    id: 11,
    line_number: 1,
    description: "Consulta geral",
    code: null,
    kind: "SERVICE",
    unit: "UN",
    quantity: "1.000",
    unit_price: "10000.00",
    unit_price_base: "10000.00",
    settlement_amount: "0.00",
    tax_type: "IVA",
    tax_code: "NOR",
    tax_rate: "14.00",
    tax_exemption_code: null,
    tax_exemption_mention: null,
    subtotal: "10000.00",
    tax_amount: "1400.00",
    total: "11400.00",
    reference_line_id: null,
    ...overrides,
  };
}

function invoice(overrides: Partial<InvoiceResponse>): InvoiceResponse {
  return {
    id: 1,
    clinic_id: 1,
    owner_id: 5,
    appointment_id: null,
    amount: "11400.00",
    subtotal: "10000.00",
    tax_total: "1400.00",
    status: "draft",
    currency: "AOA",
    description: null,
    document_type: "FT",
    series: null,
    sequence_number: null,
    document_number: null,
    document_status: "N",
    cancel_reason: null,
    rejected_document_no: null,
    reference_invoice_id: null,
    system_entry_date: null,
    eac_code: null,
    agt_status: "draft",
    agt_errors: null,
    agt_submitted_at: null,
    agt_validated_at: null,
    payment_method: null,
    issued_at: null,
    due_at: null,
    paid_at: null,
    issuer_name: "Clínica",
    issuer_nif: "5000000000",
    issuer_address: null,
    issuer_phone: null,
    customer_name: "João",
    customer_nif: null,
    customer_country: "AO",
    customer_address: null,
    customer_phone: null,
    customer_email: null,
    reason: null,
    created_at: "2026-12-05T09:00:00",
    items: [line()],
    ...overrides,
  };
}

const draft = invoice({ id: 1 });
const unpaidFt = invoice({ id: 2, status: "sent", document_number: "FT PT2026/1", agt_status: "valid", issued_at: "2026-12-05T09:00:00" });
const fr = invoice({ id: 3, status: "paid", document_type: "FR", document_number: "FR PT2026/1", agt_status: "submitted", payment_method: "tpa" });
const invalidFt = invoice({
  id: 4,
  status: "sent",
  document_number: "FT PT2026/2",
  agt_status: "invalid",
  agt_errors: [{ idError: "E11", descriptionError: "NIF angolano desconhecido na AGT" }],
});

function mockApis(regime: "GERAL" | "SIMPLIFICADO" = "GERAL") {
  invoicesApi.list.mockImplementation((params: { status?: string }) => Promise.resolve({
    data: params.status === "sent" ? [unpaidFt, invalidFt] : [draft, unpaidFt, fr, invalidFt],
    headers: {},
  }));
  fiscalApi.getSettings.mockResolvedValue({ data: { vat_regime: regime } });
  fiscalApi.vatExemptions.mockResolvedValue({ data: [{ code: "M00", mention: "IVA - Regime Simplificado" }, { code: "M10", mention: "Isento nos termos da alínea a)" }] });
  ownersApi.list.mockResolvedValue({ data: [{ id: 5, name: "João", nif: null }], headers: {} });
  appointmentsApi.list.mockResolvedValue({ data: [] });
}

const kz = (value: number) => formatKz(value).replace(/\s/g, " ");

function row(id: number) {
  return within(screen.getByTestId(`invoice-row-${id}`));
}

function buttonNames(id: number) {
  return row(id).queryAllByRole("button").map((button) => button.textContent);
}

beforeEach(() => mockApis());
afterEach(() => vi.clearAllMocks());

describe("Invoices actions by state", () => {
  it("offers edit, issue and discard only on drafts", async () => {
    render(<Invoices />);
    await screen.findByTestId("invoice-row-1");
    expect(buttonNames(1)).toEqual(["invoices.actions.edit", "invoices.actions.issue", "invoices.actions.discard"]);
  });

  it("offers receipt, credit note and cancellation on an unpaid FT", async () => {
    render(<Invoices />);
    await screen.findByTestId("invoice-row-2");
    expect(buttonNames(2)).toEqual([
      "invoices.actions.receipt",
      "invoices.actions.creditNote",
      "invoices.actions.cancel",
      "invoices.actions.print",
      "invoices.actions.refreshAgt",
    ]);
    expect(row(2).getByText("FT PT2026/1")).toBeInTheDocument();
    expect(row(2).getByText("invoices.agtStatus.valid")).toBeInTheDocument();
  });

  it("offers credit note and cancellation but no receipt on an FR", async () => {
    render(<Invoices />);
    await screen.findByTestId("invoice-row-3");
    expect(buttonNames(3)).toEqual(["invoices.actions.creditNote", "invoices.actions.cancel", "invoices.actions.print", "invoices.actions.refreshAgt"]);
  });

  it("keeps legacy RC receipts readable without changing them and RG receipts cancellable", async () => {
    invoicesApi.list.mockImplementation(() => Promise.resolve({
      data: [
        invoice({ id: 5, status: "paid", document_type: "RC", document_number: "RC PT2025/1", agt_status: "invalid" }),
        invoice({ id: 6, status: "paid", document_type: "RG", document_number: "RG PT2026/1", agt_status: "valid" }),
      ],
      headers: {},
    }));
    render(<Invoices />);
    await screen.findByTestId("invoice-row-5");
    expect(row(5).getByText("invoices.documentTypeShort.RC")).toBeInTheDocument();
    expect(buttonNames(5)).toEqual(["invoices.actions.print", "invoices.actions.refreshAgt"]);
    expect(row(6).getByText("invoices.documentTypeShort.RG")).toBeInTheDocument();
    expect(buttonNames(6)).toEqual(["invoices.actions.cancel", "invoices.actions.print", "invoices.actions.refreshAgt"]);
  });

  it("filters by RG and still finds legacy RC receipts", async () => {
    const user = userEvent.setup();
    render(<Invoices />);
    await screen.findByTestId("invoice-row-1");
    await user.click(screen.getByRole("combobox", { name: "invoices.filter.documentType" }));
    expect(await screen.findByRole("option", { name: "invoices.filter.legacyReceipt" })).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "invoices.documentTypeShort.RG" }));
    await waitFor(() => expect(invoicesApi.list).toHaveBeenCalledWith(expect.objectContaining({ document_type: "RG" })));
  });

  it("shows AGT errors and the correction action for invalid documents", async () => {
    render(<Invoices />);
    await screen.findByTestId("invoice-row-4");
    expect(buttonNames(4)).toContain("invoices.actions.correct");
    expect(row(4).getByText(/E11: NIF angolano desconhecido/)).toBeInTheDocument();
    invoicesApi.correct.mockResolvedValue({ data: invoice({ id: 9 }) });
    await userEvent.click(row(4).getByRole("button", { name: /invoices.actions.correct/ }));
    expect(invoicesApi.correct).toHaveBeenCalledWith(4);
  });

  it("shows why a pending document has not reached AGT yet", async () => {
    invoicesApi.list.mockResolvedValue({ data: [invoice({ id: 2, status: "sent", document_number: "FT PT2026/1", agt_status: "pending", agt_errors: [{ idError: "", descriptionError: "A AGT não respondeu" }] })], headers: {} });
    render(<Invoices />);
    await screen.findByTestId("invoice-row-2");
    expect(row(2).getByText("invoices.agtNotice")).toBeInTheDocument();
    expect(row(2).getByText("A AGT não respondeu")).toBeInTheDocument();
  });

  it("issues a draft only after confirmation", async () => {
    invoicesApi.issue.mockResolvedValue({ data: { ...draft, document_number: "FT PT2026/3" } });
    render(<Invoices />);
    await screen.findByTestId("invoice-row-1");
    await userEvent.click(row(1).getByRole("button", { name: /invoices.actions.issue/ }));
    expect(invoicesApi.issue).not.toHaveBeenCalled();
    expect(await screen.findByText("invoices.issueDialog.consumerFinal")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "invoices.issueDialog.confirm" }));
    await waitFor(() => expect(invoicesApi.issue).toHaveBeenCalledWith(1));
  });

  it("cancels an issued document with an AGT reason code", async () => {
    invoicesApi.cancel.mockResolvedValue({ data: { ...unpaidFt, status: "cancelled", document_status: "A" } });
    render(<Invoices />);
    await screen.findByTestId("invoice-row-2");
    await userEvent.click(row(2).getByRole("button", { name: /invoices.actions.cancel/ }));
    await userEvent.type(await screen.findByLabelText("invoices.cancelDialog.reason"), "NIF errado");
    await userEvent.click(screen.getByRole("button", { name: "invoices.cancelDialog.confirm" }));
    await waitFor(() => expect(invoicesApi.cancel).toHaveBeenCalledWith(2, { reason_code: "I", reason: "NIF errado" }));
  });

  it("emits a credit note for the chosen quantities", async () => {
    invoicesApi.creditNote.mockResolvedValue({ data: invoice({ id: 10, document_type: "NC", document_number: "NC PT2026/1" }) });
    render(<Invoices />);
    await screen.findByTestId("invoice-row-2");
    await userEvent.click(row(2).getByRole("button", { name: /invoices.actions.creditNote/ }));
    fireEvent.change(await screen.findByLabelText("invoices.creditNoteDialog.quantity"), { target: { value: "1" } });
    await userEvent.type(screen.getByLabelText("invoices.creditNoteDialog.reason"), "Devolução");
    await userEvent.click(screen.getByRole("button", { name: "invoices.creditNoteDialog.confirm" }));
    await waitFor(() => expect(invoicesApi.creditNote).toHaveBeenCalledWith(2, { reason: "Devolução", lines: [{ source_line_id: 11, quantity: 1 }] }));
  });
});

describe("Credit note preview", () => {
  it("rounds the credited line up to the cent", async () => {
    invoicesApi.list.mockResolvedValue({ data: [invoice({ id: 2, status: "sent", document_number: "FT PT2026/1", items: [line({ unit_price: "10.01", unit_price_base: "10.01", tax_rate: "0.00" })] })], headers: {} });
    render(<Invoices />);
    await screen.findByTestId("invoice-row-2");
    await userEvent.click(row(2).getByRole("button", { name: /invoices.actions.creditNote/ }));
    fireEvent.change(await screen.findByLabelText("invoices.creditNoteDialog.quantity"), { target: { value: "0.333" } });
    expect(screen.getByText("invoices.creditNoteDialog.total").parentElement).toHaveTextContent(kz(3.34));
  });

  it("never previews a full credit above the invoiced line", async () => {
    invoicesApi.list.mockResolvedValue({ data: [invoice({ id: 2, status: "sent", document_number: "FT PT2026/1", items: [line({ quantity: "1.500", unit_price: "33.33", unit_price_base: "33.33", subtotal: "49.99", tax_amount: "7.00", total: "56.99" })] })], headers: {} });
    render(<Invoices />);
    await screen.findByTestId("invoice-row-2");
    await userEvent.click(row(2).getByRole("button", { name: /invoices.actions.creditNote/ }));
    fireEvent.change(await screen.findByLabelText("invoices.creditNoteDialog.quantity"), { target: { value: "1.5" } });
    expect(screen.getByText("invoices.creditNoteDialog.total").parentElement).toHaveTextContent(kz(56.99));
  });
});

describe("Invoices tax preview", () => {
  it("previews IVA per line rounded up to the cent", async () => {
    render(<Invoices />);
    await screen.findByTestId("invoice-row-1");
    await userEvent.click(screen.getByRole("button", { name: /invoices.new/ }));
    fireEvent.change(await screen.findByLabelText("invoices.form.unitPrice"), { target: { value: "100.01" } });
    const totals = screen.getByTestId("invoice-totals");
    expect(totals).toHaveTextContent(kz(100.01));
    expect(totals).toHaveTextContent(kz(14.01));
    expect(totals).toHaveTextContent(kz(114.02));
    expect(screen.getByLabelText("invoices.form.tax")).toBeInTheDocument();
  });

  it("hides the tax selector and shows the regime exemption outside the general regime", async () => {
    mockApis("SIMPLIFICADO");
    render(<Invoices />);
    await screen.findByTestId("invoice-row-1");
    await userEvent.click(screen.getByRole("button", { name: /invoices.new/ }));
    expect(await screen.findByTestId("invoice-regime-note")).toBeInTheDocument();
    expect(screen.queryByLabelText("invoices.form.tax")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("invoices.form.unitPrice"), { target: { value: "100" } });
    expect(screen.getByTestId("invoice-totals")).toHaveTextContent(kz(0));
  });
});
