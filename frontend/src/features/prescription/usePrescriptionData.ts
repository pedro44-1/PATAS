import { useEffect, useState } from "react";

import { appointmentsApi, Appointment } from "@/api/appointments";
import { Clinic, clinicsApi } from "@/api/clinics";
import { encountersApi } from "@/api/encounters";
import { Owner, ownersApi } from "@/api/owners";
import { Pet, petsApi } from "@/api/pets";

export interface PrescriptionMedication {
  id?: number;
  name: string;
  dosage: string;
  frequency: string;
  route: string;
  startDate: string;
  endDate: string | null;
  instructions: string | null;
}

export interface PrescriptionData {
  clinic: Clinic;
  appointment: Appointment;
  pet: Pet;
  owner: Owner;
  diagnosis: string | null;
  freeText: string | null;
  consultationType: string;
  medications: PrescriptionMedication[];
}

export type PrescriptionFormat = "a4-color" | "a4-bw" | "thermal";

export const PRESCRIPTION_FORMATS: PrescriptionFormat[] = ["a4-color", "a4-bw", "thermal"];

export function parsePrescriptionFormat(value: string | null): PrescriptionFormat {
  return PRESCRIPTION_FORMATS.find((format) => format === value) ?? "a4-color";
}

export function prescriptionNumber(appointmentId: number): string {
  return String(appointmentId).padStart(6, "0");
}

export function treatmentDays(start: string, end: string | null): number | null {
  if (!end) return null;
  const from = Date.parse(`${start.slice(0, 10)}T00:00:00Z`);
  const to = Date.parse(`${end.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(from) || Number.isNaN(to) || to < from) return null;
  return Math.round((to - from) / 86_400_000) + 1;
}

const HIDDEN_STATUSES = new Set(["voided", "cancelled"]);

export function usePrescriptionData(appointmentId: number) {
  const [data, setData] = useState<PrescriptionData | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!appointmentId) {
      setFailed(true);
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setFailed(false);
    appointmentsApi.get(appointmentId)
      .then(async ({ data: appointment }) => {
        const [pet, owner, record, clinic] = await Promise.all([
          petsApi.get(appointment.pet_id),
          ownersApi.get(appointment.owner_id),
          encountersApi.get(appointmentId),
          clinicsApi.get(),
        ]);
        if (!active) return;
        const medications = (record.data.medications as (typeof record.data.medications[number] & { status?: string })[])
          .filter((medication) => !HIDDEN_STATUSES.has(medication.status ?? ""))
          .map((medication) => ({
            id: medication.id,
            name: medication.name,
            dosage: medication.dosage,
            frequency: medication.frequency,
            route: medication.route,
            startDate: medication.start_date,
            endDate: medication.end_date ?? null,
            instructions: medication.instructions?.trim() || null,
          }));
        setData({
          clinic: clinic.data,
          appointment,
          pet: pet.data,
          owner: owner.data,
          diagnosis: record.data.treatment?.diagnosis?.trim() || null,
          freeText: record.data.treatment?.prescription?.trim() || null,
          consultationType: record.data.treatment?.consultation_type ?? "normal",
          medications,
        });
      })
      .catch(() => { if (active) setFailed(true); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [appointmentId]);

  return { data, loading, failed };
}
