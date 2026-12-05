import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import InvoicePrint from "./InvoicePrint";

const api = vi.hoisted(() => ({ invoice: vi.fn(), clinic: vi.fn(), fiscal: vi.fn() }));

vi.mock("@/api/invoices", () => ({ invoicesApi: { get: api.invoice } }));
vi.mock("@/api/clinics", () => ({ clinicsApi: { get: api.clinic } }));
vi.mock("@/api/fiscal", () => ({ fiscalApi: { getSettings: api.fiscal } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, options?: Record<string, unknown>) => options?.number ? `${key}:${options.number}` : key }),
}));

function line(overrides: Record<string, unknown>) {
  return {
    id: 1,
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

function invoice(overrides: Record<string, unknown> = {}) {
  return {
    id: 7,
    owner_id: 4,
    appointment_id: null,
    amount: "13400.00",
    subtotal: "12000.00",
    tax_total: "1400.00",
    status: "sent",
    document_type: "FT",
    document_number: "FT PT2026/15",
    document_status: "N",
    reference_invoice_id: null,
    rejected_document_no: null,
    agt_status: "valid",
    payment_method: null,
    issued_at: "2026-12-05T09:30:00",
    created_at: "2026-12-05T09:00:00",
    issuer_name: "Clínica Central",
    issuer_nif: "5417301234",
    issuer_address: "Luanda",
    issuer_phone: "923456789",
    customer_name: "João Mendes",
    customer_nif: "004567890LA042",
    customer_address: null,
    reason: null,
    items: [
      line({}),
      line({ id: 2, line_number: 2, description: "Vacina", tax_code: "ISE", tax_rate: "0.00", tax_exemption_code: "M10", tax_exemption_mention: "Isento nos termos da alínea a)", unit_price: "2000.00", subtotal: "2000.00", tax_amount: "0.00", total: "2000.00" }),
    ],
    ...overrides,
  };
}

function mockApis(overrides: Record<string, unknown> = {}, references: Record<number, unknown> = {}) {
  api.invoice.mockImplementation((id: number) => Promise.resolve({ data: id === 7 ? invoice(overrides) : references[id] }));
  api.clinic.mockResolvedValue({ data: { id: 1, name: "Clínica Central", address: "Luanda", phone: null, email: null, nif: "5417301234", logo_data_uri: null } });
  api.fiscal.mockResolvedValue({ data: { software_validation_number: "321/AGT/2026" } });
}

function renderPage(search = "") {
  return render(
    <MemoryRouter initialEntries={[`/invoices/7/print${search}`]}>
      <Routes>
        <Route path="/invoices/:id/print" element={<InvoicePrint />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => vi.clearAllMocks());

describe("InvoicePrint", () => {
  it("renders the colour A4 invoice with tax summary, exemptions and validation footer", async () => {
    mockApis();
    renderPage();
    const sheet = await screen.findByTestId("invoice-a4");
    expect(sheet).toHaveClass("rx-a4--color");
    const scope = within(sheet);
    expect(scope.getByText("invoices.documentTypeShort.FT")).toBeInTheDocument();
    expect(scope.getByText("FT PT2026/15")).toBeInTheDocument();
    expect(scope.getByText("João Mendes")).toBeInTheDocument();
    expect(scope.getByText("004567890LA042")).toBeInTheDocument();
    expect(scope.getByText("Vacina")).toBeInTheDocument();
    expect(scope.getByText("M10 — Isento nos termos da alínea a)")).toBeInTheDocument();
    expect(scope.getByText("invoicePrint.software:321/AGT/2026")).toBeInTheDocument();
    expect(scope.getByText("invoices.agtStatus.valid")).toBeInTheDocument();
    expect(scope.queryByText("invoicePrint.cancelled")).not.toBeInTheDocument();
  });

  it("prints final consumer, cancelled watermark and reference for a cancelled credit note", async () => {
    mockApis(
      { document_type: "NC", document_number: "NC PT2026/2", document_status: "A", customer_nif: null, reference_invoice_id: 3, reason: "Devolução" },
      { 3: invoice({ id: 3, document_number: "FT PT2026/9" }) },
    );
    renderPage("?format=a4-bw");
    const sheet = await screen.findByTestId("invoice-a4");
    expect(sheet).toHaveClass("rx-a4--bw");
    const scope = within(sheet);
    expect(scope.getByText("invoicePrint.cancelled")).toBeInTheDocument();
    expect(scope.getByText("invoicePrint.consumerFinal")).toBeInTheDocument();
    expect(await scope.findByText("FT PT2026/9")).toBeInTheDocument();
    expect(scope.getByText("Devolução")).toBeInTheDocument();
    expect(api.invoice).toHaveBeenCalledWith(3);
  });

  it("renders the thermal layout with the payment method of an FR", async () => {
    mockApis({ document_type: "FR", document_number: "FR PT2026/1", payment_method: "tpa", status: "paid" });
    renderPage("?format=thermal");
    const sheet = await screen.findByTestId("invoice-thermal");
    expect(within(sheet).getByText("invoices.paymentMethod.tpa")).toBeInTheDocument();
    expect(screen.queryByTestId("invoice-a4")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "prescription.formats.a4Color" }));
    expect(await screen.findByTestId("invoice-a4")).toHaveClass("rx-a4--color");
  });

  it("prints on demand once loaded", async () => {
    mockApis();
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    renderPage();
    await screen.findByTestId("invoice-a4");
    await userEvent.click(screen.getByRole("button", { name: /prescription.print/ }));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("shows an error when the document cannot be loaded", async () => {
    mockApis();
    api.invoice.mockRejectedValue(new Error("404"));
    renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("invoicePrint.loadError"));
  });
});
