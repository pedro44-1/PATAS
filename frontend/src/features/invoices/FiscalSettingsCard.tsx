import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { Copy, KeyRound, Plus, RefreshCw, ShieldCheck, Upload } from "lucide-react";

import type { FiscalKeySource } from "@patas/shared-types";

import { apiErrorMessage } from "@/api/errors";
import { FiscalKeyResponse, FiscalSeries, FiscalSeriesRequest, FiscalSettings, fiscalApi, VatRegime } from "@/api/fiscal";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { FormDialog } from "@/components/ui/form-dialog";
import { FormError } from "@/components/ui/form-error";
import { FormSelect } from "@/components/ui/form-select";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/contexts/ToastContext";
import { clinicDateInput } from "@/lib/date";
import { formatClinicDateTime } from "@/lib/format";
import { FiscalKeyImportDialog } from "./FiscalKeyImportDialog";

const REGIMES: VatRegime[] = ["GERAL", "SIMPLIFICADO", "EXCLUSAO"];
const SERIES_DOCUMENT_TYPES: FiscalSeriesRequest["document_type"][] = ["FT", "FR", "NC", "RG"];
const EAC_PATTERN = /^\d{5}$/;

type SettingsDraft = { enabled: boolean; agt_username: string; agt_password: string; vat_regime: VatRegime; eac_code: string; establishment_number: string };

function toDraft(settings: FiscalSettings): SettingsDraft {
  return {
    enabled: settings.enabled,
    agt_username: settings.agt_username ?? "",
    agt_password: "",
    vat_regime: settings.vat_regime,
    eac_code: settings.eac_code || "75000",
    establishment_number: settings.establishment_number ?? "",
  };
}

export default function FiscalSettingsCard() {
  const { t } = useTranslation();
  const toast = useToast();
  const ids = { enabled: useId(), username: useId(), password: useId(), regime: useId(), eac: useId(), establishment: useId(), seriesType: useId(), seriesYear: useId() };
  const [settings, setSettings] = useState<FiscalSettings | null>(null);
  const [draft, setDraft] = useState<SettingsDraft | null>(null);
  const [series, setSeries] = useState<FiscalSeries[]>([]);
  const [loadError, setLoadError] = useState("");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmRotate, setConfirmRotate] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [requestOpen, setRequestOpen] = useState(false);
  const [requestDraft, setRequestDraft] = useState<FiscalSeriesRequest>({ document_type: "FT", series_year: Number(clinicDateInput().slice(0, 4)) });
  const [requestError, setRequestError] = useState("");

  useEffect(() => {
    Promise.all([fiscalApi.getSettings(), fiscalApi.listSeries()])
      .then(([settingsResponse, seriesResponse]) => {
        setSettings(settingsResponse.data);
        setDraft(toDraft(settingsResponse.data));
        setSeries(seriesResponse.data);
      })
      .catch((requestError: unknown) => setLoadError(apiErrorMessage(requestError, t, "settings.fiscal.loadError")));
  }, []);

  async function run<T>(action: () => Promise<T>, onSuccess: (result: T) => void, onError: (message: string) => void = (message) => toast.error(message)) {
    setBusy(true);
    try {
      onSuccess(await action());
      return true;
    } catch (requestError: unknown) {
      onError(apiErrorMessage(requestError, t, "settings.saveError"));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!draft) return;
    if (!EAC_PATTERN.test(draft.eac_code)) {
      setFormError(t("settings.fiscal.eacInvalid"));
      return;
    }
    setFormError("");
    await run(
      () => fiscalApi.updateSettings({
        enabled: draft.enabled,
        agt_username: draft.agt_username.trim(),
        ...(draft.agt_password ? { agt_password: draft.agt_password } : {}),
        vat_regime: draft.vat_regime,
        eac_code: draft.eac_code,
        establishment_number: draft.establishment_number.trim(),
      }),
      (response) => {
        setSettings(response.data);
        setDraft(toDraft(response.data));
        toast.success(t("settings.fiscal.saved"));
      },
      setFormError,
    );
  }

  function applyKey(key: FiscalKeyResponse, source: FiscalKeySource) {
    setSettings((current) => current && { ...current, has_private_key: true, public_key_pem: key.public_key_pem, key_generated_at: key.key_generated_at, key_source: source });
    toast.success(t(`settings.fiscal.keys.${source}`));
  }

  async function generateKeys(rotate: boolean) {
    await run(() => fiscalApi.generateKeys(rotate), (response) => applyKey(response.data, "generated"));
    setConfirmRotate(false);
  }

  async function copyPublicKey() {
    if (!settings?.public_key_pem) return;
    try {
      await navigator.clipboard.writeText(settings.public_key_pem);
      toast.success(t("settings.fiscal.keys.copied"));
    } catch {
      toast.error(t("settings.fiscal.keys.copyError"));
    }
  }

  function syncSeries() {
    return run(() => fiscalApi.syncSeries(), (response) => {
      setSeries(response.data);
      toast.success(t("settings.fiscal.series.synced"));
    });
  }

  async function requestSeries(event: React.FormEvent) {
    event.preventDefault();
    setRequestError("");
    const ok = await run(() => fiscalApi.requestSeries(requestDraft), (response) => {
      setSeries((current) => [response.data, ...current.filter((item) => item.id !== response.data.id)]);
      toast.success(t("settings.fiscal.series.requested", { code: response.data.series_code }));
    }, setRequestError);
    if (ok) setRequestOpen(false);
  }

  const agtMode = settings?.agt_mode === "agt";
  const currentYear = Number(clinicDateInput().slice(0, 4));

  return <Card className="max-w-5xl" data-testid="fiscal-settings">
    <div className="flex items-center justify-between border-b border-border/70 px-5 py-4 sm:px-6"><div><h3 className="font-bold text-foreground">{t("settings.fiscal.title")}</h3><p className="mt-1 text-xs text-muted-foreground">{t("settings.fiscal.hint")}</p></div><ShieldCheck className="size-5 text-primary" /></div>
    <CardContent className="space-y-6 p-5 sm:p-6">
      {loadError && <FormError message={loadError} />}
      {draft && settings && <>
        <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2"><FormError message={formError} /></div>
          <label htmlFor={ids.enabled} className="flex items-center gap-2 text-sm font-semibold sm:col-span-2"><input id={ids.enabled} type="checkbox" className="size-4 accent-primary" checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />{t("settings.fiscal.enabled")}</label>
          <div className="space-y-1.5"><Label htmlFor={ids.username}>{t("settings.fiscal.username")}</Label><Input id={ids.username} value={draft.agt_username} autoComplete="off" maxLength={100} onChange={(event) => setDraft({ ...draft, agt_username: event.target.value })} /></div>
          <div className="space-y-1.5"><Label htmlFor={ids.password}>{t("settings.fiscal.password")}</Label><Input id={ids.password} type="password" autoComplete="new-password" value={draft.agt_password} maxLength={200} placeholder={settings.has_agt_password ? t("settings.fiscal.passwordSet") : t("settings.fiscal.passwordUnset")} onChange={(event) => setDraft({ ...draft, agt_password: event.target.value })} /><p className="text-xs text-muted-foreground" data-testid="agt-password-state">{settings.has_agt_password ? t("settings.fiscal.passwordSet") : t("settings.fiscal.passwordUnset")}</p></div>
          <div className="space-y-1.5"><Label htmlFor={ids.regime}>{t("settings.fiscal.regime")}</Label><FormSelect id={ids.regime} ariaLabel={t("settings.fiscal.regime")} value={draft.vat_regime} onValueChange={(value) => setDraft({ ...draft, vat_regime: value as VatRegime })} options={REGIMES.map((value) => ({ value, label: t(`invoices.regime.${value}`) }))} /></div>
          <div className="space-y-1.5"><Label htmlFor={ids.eac}>{t("settings.fiscal.eac")}</Label><Input id={ids.eac} inputMode="numeric" maxLength={5} value={draft.eac_code} onChange={(event) => setDraft({ ...draft, eac_code: event.target.value.replace(/\D/g, "") })} /><p className="text-xs text-muted-foreground">{t("settings.fiscal.eacHint")}</p></div>
          <div className="space-y-1.5"><Label htmlFor={ids.establishment}>{t("settings.fiscal.establishment")}</Label><Input id={ids.establishment} value={draft.establishment_number} maxLength={20} onChange={(event) => setDraft({ ...draft, establishment_number: event.target.value })} /></div>
          <dl className="grid grid-cols-2 gap-2 self-end rounded-xl bg-muted/50 p-3 text-sm">
            <dt className="text-muted-foreground">{t("settings.fiscal.mode")}</dt><dd className="text-right font-semibold">{settings.agt_mode || t("settings.fiscal.notDefined")}</dd>
            <dt className="text-muted-foreground">{t("settings.fiscal.validationNumber")}</dt><dd className="text-right font-semibold">{settings.software_validation_number || t("settings.fiscal.notDefined")}</dd>
          </dl>
          <div className="sm:col-span-2"><Button type="submit" disabled={busy}>{busy ? t("common.saving") : t("common.save")}</Button></div>
        </form>

        <section className="space-y-3 border-t border-border/70 pt-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h4 className="font-bold text-foreground">{t("settings.fiscal.keys.title")}</h4>
              {settings.has_private_key && <p className="text-xs text-muted-foreground" data-testid="fiscal-key-source">
                {t(`settings.fiscal.keys.source.${settings.key_source ?? "unknown"}`)}
                {settings.key_generated_at && ` · ${t("settings.fiscal.keys.updatedAt", { date: formatClinicDateTime(settings.key_generated_at) })}`}
              </p>}
            </div>
            <div className="flex flex-wrap gap-2">
              {!agtMode && (settings.has_private_key
                ? <Button type="button" variant="outline" disabled={busy} onClick={() => setConfirmRotate(true)}><KeyRound className="mr-1.5 size-4" />{t("settings.fiscal.keys.rotate")}</Button>
                : <Button type="button" variant="outline" disabled={busy} onClick={() => generateKeys(false)}><KeyRound className="mr-1.5 size-4" />{t("settings.fiscal.keys.generate")}</Button>)}
              <Button type="button" disabled={busy} onClick={() => setImportOpen(true)}><Upload className="mr-1.5 size-4" />{t("settings.fiscal.keys.import.action")}</Button>
            </div>
          </div>
          <p className="text-sm text-muted-foreground">{t(agtMode ? "settings.fiscal.keys.agtHint" : "settings.fiscal.keys.mockHint")}</p>
          {agtMode && settings.has_private_key && settings.key_source === "generated" && <p role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{t("settings.fiscal.keys.generatedInAgt")}</p>}
          {settings.public_key_pem
            ? <div className="space-y-2">
              <Label htmlFor="fiscal-public-key">{t("settings.fiscal.keys.publicKey")}</Label>
              <p className="text-xs text-muted-foreground">{t("settings.fiscal.keys.instructions")}</p>
              <textarea id="fiscal-public-key" readOnly value={settings.public_key_pem} rows={8} className="w-full rounded-lg border border-input bg-muted/30 p-2 font-mono text-[11px]" />
              <Button type="button" size="sm" variant="outline" onClick={copyPublicKey}><Copy className="mr-1.5 size-3.5" />{t("settings.fiscal.keys.copy")}</Button>
            </div>
            : <p className="text-sm text-muted-foreground">{t("settings.fiscal.keys.none")}</p>}
        </section>

        <section className="space-y-3 border-t border-border/70 pt-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h4 className="font-bold text-foreground">{t("settings.fiscal.series.title")}</h4>
            <div className="flex gap-2">
              <Button type="button" variant="outline" disabled={busy} onClick={syncSeries}><RefreshCw className="mr-1.5 size-4" />{t("settings.fiscal.series.sync")}</Button>
              <Button type="button" disabled={busy} onClick={() => { setRequestError(""); setRequestDraft({ document_type: "FT", series_year: currentYear }); setRequestOpen(true); }}><Plus className="mr-1.5 size-4" />{t("settings.fiscal.series.request")}</Button>
            </div>
          </div>
          {series.length === 0 ? <p className="text-sm text-muted-foreground">{t("settings.fiscal.series.empty")}</p> : <Table>
            <TableHeader><TableRow><TableHead>{t("settings.fiscal.series.table.type")}</TableHead><TableHead>{t("settings.fiscal.series.table.code")}</TableHead><TableHead>{t("settings.fiscal.series.table.year")}</TableHead><TableHead>{t("settings.fiscal.series.table.range")}</TableHead><TableHead>{t("settings.fiscal.series.table.next")}</TableHead><TableHead>{t("settings.fiscal.series.table.status")}</TableHead></TableRow></TableHeader>
            <TableBody>{series.map((item) => <TableRow key={item.id}>
              <TableCell className="font-semibold">{item.document_type}</TableCell>
              <TableCell>{item.series_code}{item.contingency && <span className="ml-1.5 text-[11px] text-amber-700">{t("settings.fiscal.series.contingency")}</span>}</TableCell>
              <TableCell>{item.series_year}</TableCell>
              <TableCell className="tabular-nums">{item.first_number}–{item.last_number ?? "…"}</TableCell>
              <TableCell className="tabular-nums">{item.next_number}</TableCell>
              <TableCell>{t(`settings.fiscal.series.status.${item.status}`)}</TableCell>
            </TableRow>)}</TableBody>
          </Table>}
        </section>
      </>}
    </CardContent>

    <ConfirmDialog
      open={confirmRotate}
      onOpenChange={setConfirmRotate}
      title={t("settings.fiscal.keys.rotateTitle")}
      description={t("settings.fiscal.keys.rotateDescription")}
      confirmLabel={t("settings.fiscal.keys.rotate")}
      cancelLabel={t("common.cancel")}
      destructive
      pending={busy}
      onConfirm={() => generateKeys(true)}
    />

    <FiscalKeyImportDialog open={importOpen} onOpenChange={setImportOpen} replacing={settings?.has_private_key ?? false} onImported={(key) => applyKey(key, "imported")} />

    <FormDialog open={requestOpen} onOpenChange={setRequestOpen} title={t("settings.fiscal.series.requestTitle")}>
      <form onSubmit={requestSeries} className="space-y-4 p-6">
        <FormError message={requestError} />
        <div className="space-y-1.5"><Label htmlFor={ids.seriesType}>{t("settings.fiscal.series.documentType")}</Label><FormSelect id={ids.seriesType} ariaLabel={t("settings.fiscal.series.documentType")} value={requestDraft.document_type} onValueChange={(value) => setRequestDraft((current) => ({ ...current, document_type: value as FiscalSeriesRequest["document_type"] }))} options={SERIES_DOCUMENT_TYPES.map((value) => ({ value, label: `${value} — ${t(`invoices.documentTypeShort.${value}`)}` }))} /></div>
        <div className="space-y-1.5"><Label htmlFor={ids.seriesYear}>{t("settings.fiscal.series.year")}</Label><Input id={ids.seriesYear} type="number" min={currentYear} max={currentYear + 1} value={requestDraft.series_year} onChange={(event) => setRequestDraft((current) => ({ ...current, series_year: Number(event.target.value) }))} required /></div>
        <div className="flex justify-end gap-3"><Button type="button" variant="outline" onClick={() => setRequestOpen(false)}>{t("common.cancel")}</Button><Button type="submit" disabled={busy}>{t("settings.fiscal.series.request")}</Button></div>
      </form>
    </FormDialog>
  </Card>;
}
