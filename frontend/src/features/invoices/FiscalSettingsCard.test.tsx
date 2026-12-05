import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { FiscalSettings } from "@patas/shared-types";

import FiscalSettingsCard from "./FiscalSettingsCard";

const fiscalApi = vi.hoisted(() => ({
  getSettings: vi.fn(),
  updateSettings: vi.fn(),
  generateKeys: vi.fn(),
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
  agt_mode: "homologacao",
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
});
