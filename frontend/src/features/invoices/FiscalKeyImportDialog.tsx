import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import type { FiscalKeyResponse } from "@patas/shared-types";

import { apiErrorMessage } from "@/api/errors";
import { fiscalApi } from "@/api/fiscal";
import { Button } from "@/components/ui/button";
import { FormDialog } from "@/components/ui/form-dialog";
import { FormError } from "@/components/ui/form-error";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const PRIVATE_KEY_PATTERN = /^-----BEGIN (RSA )?PRIVATE KEY-----[\s\S]+-----END (RSA )?PRIVATE KEY-----$/;
const MAX_KEY_FILE_BYTES = 32 * 1024;

interface FiscalKeyImportDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  replacing: boolean;
  onImported: (key: FiscalKeyResponse) => void;
}

export function FiscalKeyImportDialog({ open, onOpenChange, replacing, onImported }: FiscalKeyImportDialogProps) {
  const { t } = useTranslation();
  const pemId = useId();
  const fileId = useId();
  const [pem, setPem] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (!open) {
      setPem("");
      setError("");
    }
  }, [open]);

  async function readFile(event: React.ChangeEvent<HTMLInputElement>) {
    const input = event.target;
    const file = input.files?.[0];
    if (!file) return;
    setPem("");
    setError("");
    try {
      if (file.size > MAX_KEY_FILE_BYTES) setError(t("settings.fiscal.keys.import.invalid"));
      else setPem(await file.text());
    } catch {
      setError(t("settings.fiscal.keys.import.fileError"));
    } finally {
      input.value = "";
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const privateKey = pem.trim();
    setPem("");
    if (!PRIVATE_KEY_PATTERN.test(privateKey)) {
      setError(t("settings.fiscal.keys.import.invalid"));
      return;
    }
    setError("");
    setPending(true);
    try {
      const response = await fiscalApi.importKey({ private_key_pem: privateKey });
      onImported(response.data);
      onOpenChange(false);
    } catch (requestError: unknown) {
      setError(apiErrorMessage(requestError, t, "settings.fiscal.keys.import.error"));
    } finally {
      setPending(false);
    }
  }

  return (
    <FormDialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)} size="lg" title={t("settings.fiscal.keys.import.title")} description={t("settings.fiscal.keys.import.description")}>
      <form onSubmit={submit} className="space-y-4 p-6" autoComplete="off">
        <FormError message={error} />
        {replacing && <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{t("settings.fiscal.keys.import.replaceWarning")}</p>}
        <div className="space-y-1.5">
          <Label htmlFor={fileId}>{t("settings.fiscal.keys.import.file")}</Label>
          <Input id={fileId} type="file" accept=".pem,.key,.txt" disabled={pending} onChange={readFile} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={pemId}>{t("settings.fiscal.keys.import.pem")}</Label>
          <textarea id={pemId} value={pem} onChange={(event) => setPem(event.target.value)} disabled={pending} rows={8} spellCheck={false} autoComplete="off" autoCapitalize="off" placeholder="-----BEGIN PRIVATE KEY-----" className="w-full rounded-lg border border-input bg-background p-2 font-mono text-[11px]" />
          <p className="text-xs text-muted-foreground">{t("settings.fiscal.keys.import.privacy")}</p>
        </div>
        <div className="flex justify-end gap-3">
          <Button type="button" variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button type="submit" disabled={pending || !pem.trim()}>{pending ? t("common.saving") : t("settings.fiscal.keys.import.confirm")}</Button>
        </div>
      </form>
    </FormDialog>
  );
}
