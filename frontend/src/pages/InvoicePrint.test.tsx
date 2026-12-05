import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import InvoicePrint from "./InvoicePrint";
import { agtQrUrl } from "@/features/invoices/AgtQrCode";

const api = vi.hoisted(() => ({ invoice: vi.fn(), clinic: vi.fn(), fiscal: vi.fn() }));

vi.mock("@/api/invoices", () => ({ invoicesApi: { get: api.invoice } }));
vi.mock("@/api/clinics", () => ({ clinicsApi: { get: api.clinic } }));
vi.mock("@/api/fiscal", () => ({ fiscalApi: { getSettings: api.fiscal } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, options?: Record<string, unknown>) => (options ? `${key}:${JSON.stringify(options)}` : key) }),
}));

function line(overrides: Record<string, unknown> = {}) {
  return {
    id: 1, line_number: 1, description: "Consulta geral", code: "SRV-001", kind: "SERVICE", unit: "un",
    quantity: "1", unit_price: "15000.00", unit_price_base: "15000.00", settlement_amount: "0",
    tax_type: "IVA", tax_code: "NOR", tax_rate: "14", tax_exemption_code: null, tax_exemption_mention: null,
    subtotal: "15000.00", tax_amount: "2100.00", total: "17100.00", reference_line_id: null,
    ...overrides,
  };
}

function invoice(overrides: Record<string, unknown> = {}) {
  return {
    id: 12, clinic_id: 1, owner_id: 4, appointment_id: 1042, amount: "17100.00", subtotal: "15000.00", tax_total: "2100.00",
    status: "sent", currency: "AOA", description: null, document_type: "FT", series: "PATAS2026", sequence_number: 12,
    document_number: "FT PATAS2026/12", document_status: "N", cancel_reason: null, rejected_document_no: null,
    reference_invoice_id: null, system_entry_date: null, eac_code: null, agt_status: "valid", agt_errors: null,
    agt_submitted_at: null, agt_validated_at: null, payment_method: null, issued_at: "2026-12-05T10:00:00Z",
    due_at: "2027-01-04T00:00:00Z", paid_at: null, issuer_name: "Patas Felizes, Lda.", issuer_nif: "5417038291",
    issuer_address: "Luanda", issuer_phone: null, customer_name: "Ana Tavares", customer_nif: "004512398LA045",
    customer_country: "AO", customer_address: "Talatona", customer_phone: null, customer_email: null, reason: null,
    created_at: "2026-12-05T09:00:00Z", items: [line()],
    ...overrides,
  };
}

function mockApis(data: Record<string, unknown> = {}) {
  api.invoice.mockImplementation((id: number) => Promise.resolve({ data: id === 12 ? invoice(data) : invoice() }));
  api.clinic.mockResolvedValue({ data: { id: 1, name: "Patas Felizes", address: "Luanda", phone: null, email: null, nif: "5417038291", logo_data_uri: null } });
  api.fiscal.mockResolvedValue({ data: { software_validation_number: "123/AGT/2026" } });
}

function renderPage(search = "") {
  return render(
    <MemoryRouter initialEntries={[`/invoices/12/print${search}`]}>
      <Routes>
        <Route path="/invoices/:id/print" element={<InvoicePrint />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => vi.clearAllMocks());

describe("InvoicePrint", () => {
  it("renders the A4 invoice with parties, lines, totals and the AGT QR code", async () => {
    mockApis();
    renderPage();
    const sheet = await screen.findByTestId("invoice-a4");
    expect(sheet).toHaveClass("inv-a4--color");
    expect(screen.getByText("FT PATAS2026/12")).toBeInTheDocument();
    expect(screen.getByText("Ana Tavares")).toBeInTheDocument();
    expect(screen.getByText("Consulta geral")).toBeInTheDocument();
    expect(screen.getByText("SRV-001")).toBeInTheDocument();
    const qr = screen.getByRole("img", { name: "invoicePrint.qrLabel" });
    expect(qr).toHaveAttribute("data-qr-value", agtQrUrl("5417038291", "FT PATAS2026/12"));
    expect(screen.getByText(/invoicePrint.software/)).toHaveTextContent("123/AGT/2026");
  });

  it("omits the QR code on drafts and shows the draft label", async () => {
    mockApis({ document_number: null, agt_status: "draft", status: "draft" });
    renderPage();
    await screen.findByTestId("invoice-a4");
    expect(screen.queryByRole("img", { name: "invoicePrint.qrLabel" })).not.toBeInTheDocument();
    expect(screen.getByText("invoicePrint.draft")).toBeInTheDocument();
  });

  it("prints final-consumer documents without the anonymous NIF", async () => {
    mockApis({ customer_nif: "999999999", customer_name: "Consumidor final" });
    renderPage();
    await screen.findByTestId("invoice-a4");
    expect(screen.queryByText(/999999999/)).not.toBeInTheDocument();
  });

  it("shows the source document and reason on a credit note", async () => {
    mockApis();
    api.invoice.mockImplementation((id: number) =>
      Promise.resolve({ data: id === 12 ? invoice({ id: 13, document_type: "NC", document_number: "NC PATAS2026/3", reference_invoice_id: 99, reason: "Devolução" }) : invoice() }),
    );
    renderPage();
    await screen.findByTestId("invoice-a4");
    expect(screen.getByText("invoicePrint.reference")).toBeInTheDocument();
    expect(screen.getByText(/invoicePrint.reasonLine/)).toHaveTextContent("Devolução");
  });

  it("lists the settled document on a receipt", async () => {
    api.invoice.mockImplementation((id: number) =>
      Promise.resolve({ data: id === 12 ? invoice({ document_type: "RC", document_number: "RC PATAS2026/7", reference_invoice_id: 99, items: [] }) : invoice({ id: 99 }) }),
    );
    api.clinic.mockResolvedValue({ data: null });
    api.fiscal.mockResolvedValue({ data: null });
    renderPage();
    const settled = await screen.findByTestId("invoice-settled");
    expect(settled).toHaveTextContent("FT PATAS2026/12");
  });

  it("marks cancelled documents with a watermark", async () => {
    mockApis({ document_status: "A", reason: "Erro" });
    renderPage("?format=a4-bw");
    const sheet = await screen.findByTestId("invoice-a4");
    expect(sheet).toHaveClass("inv-a4--bw");
    expect(sheet.querySelector(".inv-watermark")).not.toBeNull();
    expect(screen.getByText(/invoicePrint.cancelReasonLine/)).toBeInTheDocument();
  });

  it("renders the thermal receipt with the FR payment method and switches formats", async () => {
    mockApis({ document_type: "FR", document_number: "FR PATAS2026/48", payment_method: "tpa", status: "paid" });
    renderPage("?format=thermal");
    const sheet = await screen.findByTestId("invoice-thermal");
    expect(screen.getByRole("img", { name: "invoicePrint.qrLabel" })).toBeInTheDocument();
    expect(within(sheet).getByText(/invoices.paymentMethod.tpa/)).toBeInTheDocument();
    expect(screen.queryByTestId("invoice-a4")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "prescription.formats.a4Color" }));
    expect(await screen.findByTestId("invoice-a4")).toHaveClass("inv-a4--color");
  });

  it("prints exemption mentions and treats a missing NIF as final consumer", async () => {
    mockApis({
      customer_nif: null,
      items: [line(), line({ id: 2, description: "Vacina", tax_code: "ISE", tax_rate: "0", tax_exemption_code: "M10", tax_exemption_mention: "Isento nos termos da alínea a)" })],
    });
    renderPage();
    const sheet = await screen.findByTestId("invoice-a4");
    expect(within(sheet).getByText("(M10) Isento nos termos da alínea a)")).toBeInTheDocument();
    expect(within(sheet).getAllByText("invoicePrint.consumerFinal").length).toBeGreaterThan(0);
    expect(within(sheet).queryByText("Ana Tavares")).not.toBeInTheDocument();
  });

  it("prints on demand once loaded", async () => {
    mockApis();
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    renderPage();
    await screen.findByTestId("invoice-a4");
    await userEvent.click(screen.getByRole("button", { name: /prescription.print/ }));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("shows an error when the invoice cannot be loaded", async () => {
    api.invoice.mockRejectedValue(new Error("404"));
    renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("invoicePrint.loadError"));
  });
});

describe("agtQrUrl", () => {
  it("builds the AGT consultation URL with encoded spaces", () => {
    expect(agtQrUrl("5417038291", "FT PATAS2026/12")).toBe(
      "https://quiosqueagt.minfin.gov.ao/facturacao-eletronica/consultar-fe?emissor=5417038291&document=FT%20PATAS2026/12",
    );
  });
});
