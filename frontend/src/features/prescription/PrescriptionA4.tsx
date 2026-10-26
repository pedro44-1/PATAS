import { useTranslation } from "react-i18next";
import { PawPrint } from "lucide-react";

import { formatClinicDateTime, formatDateOnly } from "@/lib/format";
import { PrescriptionData, prescriptionNumber, treatmentDays } from "./usePrescriptionData";

const CONSULTATION_TYPE_KEYS: Record<string, string> = { normal: "normal", urgente: "urgent", retorno: "return" };

export default function PrescriptionA4({ data, mode }: { data: PrescriptionData; mode: "color" | "bw" }) {
  const { t } = useTranslation();
  const { clinic, appointment, pet, owner, medications } = data;
  const weight = appointment.weight ?? pet.weight;
  const contact = [clinic.phone && t("prescription.phoneShort", { phone: clinic.phone }), clinic.email, clinic.nif && t("prescription.nif", { nif: clinic.nif })].filter(Boolean).join(" · ");

  return (
    <article className={`rx-sheet rx-a4 rx-a4--${mode}`} data-testid="prescription-a4">
      <header className="rx-a4__header">
        <div className="rx-a4__logo">
          {clinic.logo_data_uri ? <img src={clinic.logo_data_uri} alt="" /> : <PawPrint aria-hidden="true" />}
        </div>
        <div className="rx-a4__clinic">
          <h1>{clinic.name}</h1>
          {clinic.address && <p>{clinic.address}</p>}
          {contact && <p>{contact}</p>}
        </div>
        <div className="rx-a4__title">
          <h2>{t("prescription.title")}</h2>
          <p className="rx-a4__number">{t("prescription.number", { number: prescriptionNumber(appointment.id) })}</p>
          <p>{formatClinicDateTime(appointment.scheduled_at)}</p>
        </div>
      </header>

      <div className="rx-a4__cards">
        <section className="rx-a4__card">
          <h3>{t("prescription.patient")}</h3>
          <dl>
            <dt>{t("prescription.name")}</dt><dd>{pet.name}</dd>
            <dt>{t("prescription.species")}</dt><dd>{[t(`pets.species.${pet.species}`, { defaultValue: pet.species }), pet.breed].filter(Boolean).join(" · ")}</dd>
            {weight ? <><dt>{t("prescription.weight")}</dt><dd>{t("prescription.kg", { value: String(weight).replace(".", ",") })}</dd></> : null}
            {pet.birth_date ? <><dt>{t("prescription.birth")}</dt><dd>{formatDateOnly(pet.birth_date)}</dd></> : null}
          </dl>
        </section>
        <section className="rx-a4__card">
          <h3>{t("prescription.owner")}</h3>
          <dl>
            <dt>{t("prescription.name")}</dt><dd>{owner.name}</dd>
            {owner.phone ? <><dt>{t("prescription.phone")}</dt><dd>{owner.phone}</dd></> : null}
            <dt>{t("prescription.vet")}</dt><dd>{appointment.vet_name ?? "—"}</dd>
            <dt>{t("prescription.type")}</dt><dd>{t(`clinicalAppointment.types.${CONSULTATION_TYPE_KEYS[data.consultationType] ?? "normal"}`)}</dd>
          </dl>
        </section>
      </div>

      {data.diagnosis && (
        <section className="rx-a4__section">
          <h3>{t("prescription.diagnosis")}</h3>
          <p className="rx-a4__text">{data.diagnosis}</p>
        </section>
      )}

      {medications.length > 0 && (
        <section className="rx-a4__section">
          <h3>{t("prescription.medications")}</h3>
          <table className="rx-a4__table">
            <thead>
              <tr>
                <th className="rx-a4__col-n">#</th>
                <th className="rx-a4__col-name">{t("prescription.medication")}</th>
                <th>{t("prescription.dosage")}</th>
                <th>{t("prescription.frequency")}</th>
                <th>{t("prescription.route")}</th>
                <th>{t("prescription.duration")}</th>
              </tr>
            </thead>
            {medications.map((medication, index) => {
              const days = treatmentDays(medication.startDate, medication.endDate);
              return (
                <tbody key={medication.id ?? index}>
                  <tr>
                    <td className="rx-a4__col-n">{index + 1}</td>
                    <td className="rx-a4__col-name">{medication.name}</td>
                    <td>{medication.dosage}</td>
                    <td>{medication.frequency}</td>
                    <td>{medication.route}</td>
                    <td>{days ? t("prescription.days", { count: days }) : "—"}</td>
                  </tr>
                  {medication.instructions && (
                    <tr className="rx-a4__note">
                      <td />
                      <td colSpan={5}>{medication.instructions}</td>
                    </tr>
                  )}
                </tbody>
              );
            })}
          </table>
        </section>
      )}

      {data.freeText && (
        <section className="rx-a4__section">
          <h3>{t("prescription.generalInstructions")}</h3>
          <p className="rx-a4__box">{data.freeText}</p>
        </section>
      )}

      <div className="rx-a4__spacer" />

      <footer className="rx-a4__footer">
        <div className="rx-a4__signature">
          <div className="rx-a4__line" />
          <strong>{appointment.vet_name ?? "—"}</strong>
          <span>{t("prescription.vetRole")} · {t("prescription.signature")}</span>
        </div>
        <div className="rx-a4__stamp">{t("prescription.stamp")}</div>
      </footer>
      <p className="rx-a4__fine">
        <span>{t("prescription.issuedAt", { date: formatClinicDateTime(new Date()) })}</span>
        <span>{t("prescription.brand")}</span>
      </p>
    </article>
  );
}
