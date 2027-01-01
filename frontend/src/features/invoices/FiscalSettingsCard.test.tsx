import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axios from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { FiscalSettings } from "@patas/shared-types";

import FiscalSettingsCard from "./FiscalSettingsCard";

const fiscalApi = vi.hoisted(() => ({
  getSettings: vi.fn(),
  updateSettings: vi.fn(),
  generateKeys: vi.fn(),
  importKey: vi.fn(),
  listSeries: vi.fn(),
  syncSeries: vi.fn(),
  requestSeries: vi.fn(),
}));

vi.mock("@/api/fiscal", () => ({ fiscalApi }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const settings: FiscalSettings = {
  enabled: false,
  agt_username: "clinica",
  has_agt_password: true,
  has_private_key: true,
  public_key_pem: "-----BEGIN PUBLIC KEY-----\nABC\n-----END PUBLIC KEY-----",
  key_generated_at: "2026-12-01T10:00:00",
  vat_regime: "GERAL",
  eac_code: "75000",
  establishment_number: "1",
  key_source: "generated",
  agt_mode: "mock",
  agt_environment: "mock",
  software_validation_number: "123/AGT/2026",
};

const series = [{ id: 1, document_type: "FT", series_code: "PT2026", series_year: 2026, contingency: false, establishment_number: "1", first_number: 1, last_number: 500, next_number: 12, status: "U", created_at: null }];

function mockApis(overrides: Partial<FiscalSettings> = {}) {
  fiscalApi.getSettings.mockResolvedValue({ data: { ...settings, ...overrides } });
  fiscalApi.listSeries.mockResolvedValue({ data: series });
}

afterEach(() => vi.clearAllMocks());

describe("FiscalSettingsCard", () => {
  it("shows the stored settings without secrets, the public key and the series", async () => {
    mockApis();
    render(<FiscalSettingsCard />);
    expect(await screen.findByTestId("agt-password-state")).toHaveTextContent("settings.fiscal.passwordSet");
    expect(screen.getByLabelText("settings.fiscal.password")).toHaveValue("");
    expect(screen.getByLabelText("settings.fiscal.keys.publicKey")).toHaveValue(settings.public_key_pem);
    expect(screen.getByText("123/AGT/2026")).toBeInTheDocument();
    expect(screen.getByText("PT2026")).toBeInTheDocument();
    expect(screen.getByText("1–500")).toBeInTheDocument();
    expect(screen.getByText("settings.fiscal.series.status.U")).toBeInTheDocument();
  });

  it("saves without resending a blank password and validates the CAE", async () => {
    mockApis();
    fiscalApi.updateSettings.mockResolvedValue({ data: { ...settings, enabled: true } });
    render(<FiscalSettingsCard />);
    const eac = await screen.findByLabelText("settings.fiscal.eac");
    fireEvent.change(eac, { target: { value: "750" } });
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(await screen.findByText("settings.fiscal.eacInvalid")).toBeInTheDocument();
    expect(fiscalApi.updateSettings).not.toHaveBeenCalled();

    fireEvent.change(eac, { target: { value: "75000" } });
    await userEvent.click(screen.getByLabelText("settings.fiscal.enabled"));
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));
    await waitFor(() => expect(fiscalApi.updateSettings).toHaveBeenCalledWith({
      enabled: true,
      agt_username: "clinica",
      vat_regime: "GERAL",
      eac_code: "75000",
      establishment_number: "1",
    }));
  });

  it("sends a new password when one is typed", async () => {
    mockApis({ has_agt_password: false });
    fiscalApi.updateSettings.mockResolvedValue({ data: { ...settings } });
    render(<FiscalSettingsCard />);
    await userEvent.type(await screen.findByLabelText("settings.fiscal.password"), "segredo");
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));
    await waitFor(() => expect(fiscalApi.updateSettings).toHaveBeenCalledWith(expect.objectContaining({ agt_password: "segredo" })));
  });

  it("generates the first key pair directly", async () => {
    mockApis({ has_private_key: false, public_key_pem: null, key_generated_at: null });
    fiscalApi.generateKeys.mockResolvedValue({ data: { public_key_pem: "PEM", key_generated_at: "2026-12-05T10:00:00" } });
    render(<FiscalSettingsCard />);
    await userEvent.click(await screen.findByRole("button", { name: /settings.fiscal.keys.generate/ }));
    await waitFor(() => expect(fiscalApi.generateKeys).toHaveBeenCalledWith(false));
    expect(await screen.findByLabelText("settings.fiscal.keys.publicKey")).toHaveValue("PEM");
  });

  it("asks for confirmation before rotating keys", async () => {
    mockApis();
    fiscalApi.generateKeys.mockResolvedValue({ data: { public_key_pem: "NEW", key_generated_at: "2026-12-05T10:00:00" } });
    render(<FiscalSettingsCard />);
    await userEvent.click(await screen.findByRole("button", { name: /settings.fiscal.keys.rotate/ }));
    expect(fiscalApi.generateKeys).not.toHaveBeenCalled();
    expect(await screen.findByText("settings.fiscal.keys.rotateTitle")).toBeInTheDocument();
    const rotateButtons = screen.getAllByRole("button", { name: "settings.fiscal.keys.rotate" });
    const confirm = rotateButtons[rotateButtons.length - 1];
    await userEvent.click(confirm);
    await waitFor(() => expect(fiscalApi.generateKeys).toHaveBeenCalledWith(true));
  });

  it("synchronises series with AGT", async () => {
    mockApis();
    fiscalApi.syncSeries.mockResolvedValue({ data: [{ ...series[0], id: 2, series_code: "PT2027", series_year: 2027 }] });
    render(<FiscalSettingsCard />);
    await userEvent.click(await screen.findByRole("button", { name: /settings.fiscal.series.sync/ }));
    expect(await screen.findByText("PT2027")).toBeInTheDocument();
  });

  it("requests RG series and never offers the legacy RC", async () => {
    mockApis();
    fiscalApi.requestSeries.mockResolvedValue({ data: { ...series[0], id: 3, document_type: "RG", series_code: "RG2026" } });
    const user = userEvent.setup();
    render(<FiscalSettingsCard />);
    await user.click(await screen.findByRole("button", { name: /settings.fiscal.series.request/ }));
    await user.click(await screen.findByRole("combobox", { name: "settings.fiscal.series.documentType" }));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent?.slice(0, 2))).toEqual(["FT", "FR", "NC", "RG"]);
    await user.click(screen.getByRole("option", { name: /^RG/ }));
    fireEvent.submit(screen.getByLabelText("settings.fiscal.series.year").closest("form") as HTMLFormElement);
    await waitFor(() => expect(fiscalApi.requestSeries).toHaveBeenCalledWith(expect.objectContaining({ document_type: "RG" })));
  });
});

describe("FiscalSettingsCard signing key", () => {
  const privateKey = "-----BEGIN PRIVATE KEY-----\nc2VjcmV0\n-----END PRIVATE KEY-----";

  async function openImport() {
    await userEvent.click(await screen.findByRole("button", { name: /settings.fiscal.keys.import.action/ }));
    return screen.findByLabelText("settings.fiscal.keys.import.pem");
  }

  const confirmImport = () => userEvent.click(screen.getByRole("button", { name: "settings.fiscal.keys.import.confirm" }));

  it("shows where the key came from", async () => {
    mockApis({ key_source: "imported" });
    render(<FiscalSettingsCard />);
    expect(await screen.findByTestId("fiscal-key-source")).toHaveTextContent("settings.fiscal.keys.source.imported");
  });

  it("hides key generation in agt mode, explains the portal and warns about a generated key", async () => {
    mockApis({ agt_mode: "agt" });
    render(<FiscalSettingsCard />);
    expect(await screen.findByText("settings.fiscal.keys.agtHint")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /settings.fiscal.keys.(generate|rotate)/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /settings.fiscal.keys.import.action/ })).toBeInTheDocument();
    expect(screen.getByText("settings.fiscal.keys.generatedInAgt")).toBeInTheDocument();
  });

  it("imports a pasted key, shows the new source and keeps no copy in the browser", async () => {
    mockApis({ agt_mode: "agt", has_private_key: false, public_key_pem: null, key_generated_at: null, key_source: null });
    fiscalApi.importKey.mockResolvedValue({ data: { public_key_pem: "PUBLIC", key_generated_at: "2026-12-05T10:00:00" } });
    render(<FiscalSettingsCard />);
    fireEvent.change(await openImport(), { target: { value: `\n${privateKey}\n` } });
    await confirmImport();
    await waitFor(() => expect(fiscalApi.importKey).toHaveBeenCalledWith({ private_key_pem: privateKey }));
    expect(await screen.findByTestId("fiscal-key-source")).toHaveTextContent("settings.fiscal.keys.source.imported");
    expect(screen.getByLabelText("settings.fiscal.keys.publicKey")).toHaveValue("PUBLIC");
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("c2VjcmV0");
    expect(await openImport()).toHaveValue("");
  });

  it("clears the key and shows the server message when the import fails", async () => {
    mockApis();
    fiscalApi.importKey.mockRejectedValue(new axios.AxiosError("bad", undefined, undefined, undefined, {
      status: 422, statusText: "", headers: {}, config: { headers: {} } as never, data: { detail: "A chave tem de ser RSA de 2048 bits ou mais" },
    }));
    render(<FiscalSettingsCard />);
    const field = await openImport();
    expect(screen.getByText("settings.fiscal.keys.import.replaceWarning")).toBeInTheDocument();
    fireEvent.change(field, { target: { value: privateKey } });
    await confirmImport();
    expect(await screen.findByText("A chave tem de ser RSA de 2048 bits ou mais")).toBeInTheDocument();
    expect(field).toHaveValue("");
    expect(screen.getByTestId("fiscal-key-source")).toHaveTextContent("settings.fiscal.keys.source.generated");
  });

  it("reads the key from a file", async () => {
    mockApis();
    fiscalApi.importKey.mockResolvedValue({ data: { public_key_pem: "PUBLIC", key_generated_at: "2026-12-05T10:00:00" } });
    render(<FiscalSettingsCard />);
    const field = await openImport();
    const fileInput = screen.getByLabelText("settings.fiscal.keys.import.file");
    // jsdom does not implement File.text().
    await userEvent.upload(fileInput, Object.assign(new File([privateKey], "chave.pem"), { text: () => Promise.resolve(privateKey) }));
    await waitFor(() => expect(field).toHaveValue(privateKey));
    expect((fileInput as HTMLInputElement).value).toBe("");
    await confirmImport();
    await waitFor(() => expect(fiscalApi.importKey).toHaveBeenCalledWith({ private_key_pem: privateKey }));
  });

  it.each([
    ["a public key", "-----BEGIN PUBLIC KEY-----\nABC\n-----END PUBLIC KEY-----"],
    ["an encrypted key", "-----BEGIN ENCRYPTED PRIVATE KEY-----\nABC\n-----END ENCRYPTED PRIVATE KEY-----"],
  ])("refuses %s without sending it", async (_label, text) => {
    mockApis();
    render(<FiscalSettingsCard />);
    const field = await openImport();
    fireEvent.change(field, { target: { value: text } });
    await confirmImport();
    expect(await screen.findByText("settings.fiscal.keys.import.invalid")).toBeInTheDocument();
    expect(field).toHaveValue("");
    expect(fiscalApi.importKey).not.toHaveBeenCalled();
  });
});
