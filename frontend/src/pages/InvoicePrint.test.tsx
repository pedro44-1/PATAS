import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import InvoicePrint from "./InvoicePrint";
import { formatKz } from "@/lib/format";
import { agtQrUrl, createAgtQr } from "@/features/invoices/AgtQrCode";

const api = vi.hoisted(() => ({ invoice: vi.fn(), clinic: vi.fn(), fiscal: vi.fn(), agtStatus: vi.fn() }));

vi.mock("@/api/invoices", () => ({ invoicesApi: { get: api.invoice, agtStatus: api.agtStatus } }));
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
  api.fiscal.mockResolvedValue({ data: { agt_mode: "agt", agt_environment: "production", software_validation_number: "123/AGT/2026" } });
  api.agtStatus.mockResolvedValue({ data: { request_id: "REQ-1" } });
}

const kz = (value: number) => formatKz(value).replace(/\s/g, " ");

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

  it.each(["RG", "RC"])("lists the settled document on a %s receipt", async (type) => {
    api.invoice.mockImplementation((id: number) =>
      Promise.resolve({ data: id === 12 ? invoice({ document_type: type, document_number: `${type} PATAS2026/7`, payment_method: "cash", reference_invoice_id: 99, items: [] }) : invoice({ id: 99 }) }),
    );
    api.clinic.mockResolvedValue({ data: null });
    api.fiscal.mockResolvedValue({ data: null });
    api.agtStatus.mockResolvedValue({ data: { request_id: null } });
    renderPage();
    const settled = await screen.findByTestId("invoice-settled");
    expect(settled).toHaveTextContent("FT PATAS2026/12");
    expect(screen.getByText("invoices.paymentMethod.cash")).toBeInTheDocument();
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

describe("InvoicePrint legal requirements", () => {
  it.each([["a4-color", "invoice-a4"], ["thermal", "invoice-thermal"]])("shows every mandatory element in %s", async (format, testId) => {
    mockApis({
      amount: "47100.00", subtotal: "45000.00",
      items: [
        line({ quantity: "2.5", unit_price: "6000.00" }),
        line({ id: 2, description: "Vacina", unit_price: "30000.00", subtotal: "30000.00", tax_code: "ISE", tax_rate: "0", tax_amount: "0.00", tax_exemption_code: "M10", tax_exemption_mention: "Isento nos termos da alínea a)" }),
      ],
    });
    renderPage(`?format=${format}`);
    const text = (await screen.findByTestId(testId)).textContent?.replace(/\s/g, " ") ?? "";
    for (const expected of [
      "5417038291", "Luanda", "004512398LA045", "Talatona", "FT PATAS2026/12", "05/12/2026, 11:00", "2,5", kz(6000), "14%", kz(2100), kz(15000),
      "(M10) Isento nos termos da alínea a)", kz(47100), "quarenta e sete mil e cem kwanzas", "123/AGT/2026",
    ]) expect(text).toContain(expected);
    expect(screen.getByRole("img", { name: "invoicePrint.qrLabel" })).toBeInTheDocument();
    expect(screen.queryByText("invoicePrint.noFiscalValue")).not.toBeInTheDocument();
  });

  it("states a missing customer address instead of hiding it", async () => {
    mockApis({ customer_address: null });
    renderPage();
    await screen.findByTestId("invoice-a4");
    expect(screen.getByText('invoicePrint.addressLine:{"address":"invoicePrint.notProvided"}')).toBeInTheDocument();
  });

  it("shows a line discount", async () => {
    mockApis({ items: [line({ settlement_amount: "500.00" })] });
    renderPage();
    await screen.findByTestId("invoice-a4");
    expect(screen.getByText(/invoicePrint.discount/)).toBeInTheDocument();
  });

  it.each([
    ["mock", { agt_status: "valid" }, { agt_mode: "mock" }, "REQ-1"],
    ["mock", { agt_status: "valid" }, { agt_mode: "agt", agt_environment: "production" }, "MOCK-00000001"],
    ["homologation", { agt_status: "valid" }, { agt_mode: "agt", agt_environment: "homologation" }, "REQ-1"],
    ["pending", { agt_status: "pending" }, { agt_mode: "agt", agt_environment: "production" }, null],
    ["pending", { agt_status: "submitted" }, { agt_mode: "agt", agt_environment: "production" }, "REQ-1"],
    ["invalid", { agt_status: "invalid" }, { agt_mode: "agt", agt_environment: "production" }, "REQ-1"],
    ["draft", { document_number: null, agt_status: "draft" }, { agt_mode: "agt", agt_environment: "production" }, null],
    ["cancelled", { document_status: "A" }, { agt_mode: "agt", agt_environment: "production" }, "REQ-1"],
    ["unknownMode", { agt_status: "valid" }, null, "REQ-1"],
  ])("states that there is no fiscal validity: %s (%j)", async (notice, data, fiscal, requestId) => {
    for (const [format, testId] of [["a4-bw", "invoice-a4"], ["thermal", "invoice-thermal"]]) {
      mockApis(data);
      api.fiscal.mockResolvedValue({ data: fiscal });
      api.agtStatus.mockResolvedValue({ data: { request_id: requestId } });
      const { unmount } = renderPage(`?format=${format}`);
      const note = within(await screen.findByTestId(testId)).getByRole("note");
      expect(note).toHaveTextContent("invoicePrint.noFiscalValue");
      expect(note).toHaveTextContent(`invoicePrint.fiscalNotice.${notice}`);
      if (notice === "mock") expect(screen.queryByText(/invoices.agtStatus.valid/)).not.toBeInTheDocument();
      unmount();
    }
  });
});

describe("AGT QR symbol", () => {
  const symbol = (documentNumber: string) => createAgtQr(agtQrUrl("5417038291", documentNumber));

  it("uses error correction M and version 4 whenever the data fits", () => {
    const short = createAgtQr("x".repeat(62));
    expect([short.version, short.modules.size, short.errorCorrectionLevel.bit]).toEqual([4, 33, 0]);
    expect(createAgtQr("x").version).toBe(4);
    expect(createAgtQr("x".repeat(63)).version).toBe(5);
  });

  it("grows past version 4 for the AGT URL instead of cutting data", () => {
    const longNumber = `FT ${"A".repeat(50)}/123456`;
    expect(longNumber).toHaveLength(60);
    for (const documentNumber of ["FT A/1", "FT PATAS2026/12", longNumber]) {
      const value = agtQrUrl("5417038291", documentNumber);
      const qr = symbol(documentNumber);
      expect(qr.version).toBeGreaterThan(4);
      expect(qr.segments).toHaveLength(1);
      expect(new TextDecoder().decode(qr.segments[0].data as Uint8Array)).toBe(value);
    }
  });
});

describe("agtQrUrl", () => {
  it("builds the AGT consultation URL with encoded spaces", () => {
    expect(agtQrUrl("5417038291", "FT PATAS2026/12")).toBe(
      "https://quiosqueagt.minfin.gov.ao/facturacao-eletronica/consultar-fe?emissor=5417038291&document=FT%20PATAS2026/12",
    );
  });
});
