import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import PrescriptionPrint from "./PrescriptionPrint";
import { treatmentDays } from "@/features/prescription";

const api = vi.hoisted(() => ({
  appointment: vi.fn(),
  pet: vi.fn(),
  owner: vi.fn(),
  record: vi.fn(),
  clinic: vi.fn(),
}));

vi.mock("@/api/appointments", () => ({ appointmentsApi: { get: api.appointment } }));
vi.mock("@/api/pets", () => ({ petsApi: { get: api.pet } }));
vi.mock("@/api/owners", () => ({ ownersApi: { get: api.owner } }));
vi.mock("@/api/encounters", () => ({ encountersApi: { get: api.record } }));
vi.mock("@/api/clinics", () => ({ clinicsApi: { get: api.clinic } }));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

function medication(overrides: Record<string, unknown>) {
  return {
    id: 1,
    name: "Meloxicam",
    dosage: "0,4 ml",
    frequency: "1x ao dia",
    route: "oral",
    start_date: "2026-10-25",
    end_date: "2026-10-29",
    instructions: "Com alimento",
    notes: null,
    status: "active",
    ...overrides,
  };
}

function mockApis() {
  api.appointment.mockResolvedValue({
    data: { id: 7, pet_id: 3, owner_id: 4, vet_id: 2, scheduled_at: "2026-10-25T10:30:00", weight: 28.5, vet_name: "Dr. Silva" },
  });
  api.pet.mockResolvedValue({ data: { id: 3, name: "Bobi", species: "Cão", breed: "Labrador", weight: null, birth_date: null } });
  api.owner.mockResolvedValue({ data: { id: 4, name: "João Mendes", phone: "+244 923 456 789" } });
  api.clinic.mockResolvedValue({ data: { id: 1, name: "Clínica Central", address: "Luanda", phone: "923456789", email: null, nif: "5417301234", logo_data_uri: null } });
  api.record.mockResolvedValue({
    data: {
      appointment_id: 7,
      exam_findings: [],
      treatment: { diagnosis: "Otite", prescription: "Retorno em 7 dias", consultation_type: "normal" },
      medications: [
        medication({ id: 1, name: "Meloxicam" }),
        medication({ id: 2, name: "Cefalexina", status: "voided" }),
        medication({ id: 3, name: "Otomax", status: "cancelled" }),
      ],
    },
  });
}

function renderPage(search = "") {
  return render(
    <MemoryRouter initialEntries={[`/appointments/7/prescription${search}`]}>
      <Routes>
        <Route path="/appointments/:id/prescription" element={<PrescriptionPrint />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("PrescriptionPrint", () => {
  it("renders the colour A4 layout and hides voided and cancelled lines", async () => {
    mockApis();
    renderPage();
    const sheet = await screen.findByTestId("prescription-a4");
    expect(sheet).toHaveClass("rx-a4--color");
    expect(screen.getByText("Meloxicam")).toBeInTheDocument();
    expect(screen.queryByText("Cefalexina")).not.toBeInTheDocument();
    expect(screen.queryByText("Otomax")).not.toBeInTheDocument();
    expect(screen.getByText("Retorno em 7 dias")).toBeInTheDocument();
    expect(screen.getByText("Otite")).toBeInTheDocument();
  });

  it("renders the black and white A4 layout", async () => {
    mockApis();
    renderPage("?format=a4-bw");
    expect(await screen.findByTestId("prescription-a4")).toHaveClass("rx-a4--bw");
  });

  it("renders the thermal layout and switches formats", async () => {
    mockApis();
    renderPage("?format=thermal");
    expect(await screen.findByTestId("prescription-thermal")).toBeInTheDocument();
    expect(screen.queryByTestId("prescription-a4")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "prescription.formats.a4Bw" }));
    expect(await screen.findByTestId("prescription-a4")).toHaveClass("rx-a4--bw");
  });

  it("prints on demand once the data is loaded", async () => {
    mockApis();
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    renderPage();
    await screen.findByTestId("prescription-a4");
    await userEvent.click(screen.getByRole("button", { name: /prescription.print/ }));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("shows an error when the record cannot be loaded", async () => {
    mockApis();
    api.record.mockRejectedValue(new Error("403"));
    renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("prescription.loadError"));
    expect(screen.queryByTestId("prescription-a4")).not.toBeInTheDocument();
  });
});

describe("treatmentDays", () => {
  it("counts both boundary days", () => {
    expect(treatmentDays("2026-10-25", "2026-10-29")).toBe(5);
    expect(treatmentDays("2026-10-25", "2026-10-25")).toBe(1);
  });

  it("returns null without a valid end date", () => {
    expect(treatmentDays("2026-10-25", null)).toBeNull();
    expect(treatmentDays("2026-10-25", "2026-10-20")).toBeNull();
  });
});
