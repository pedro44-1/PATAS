import type { VatRegime, VatTaxCode } from "@patas/shared-types";

export const VAT_RATES: Record<VatTaxCode, number> = { NOR: 14, INT: 7, RED: 5, ISE: 0 };
export const VAT_TAX_CODES: VatTaxCode[] = ["NOR", "INT", "RED", "ISE"];

const REGIME_EXEMPTION_CODES: Partial<Record<VatRegime, string>> = { SIMPLIFICADO: "M00", EXCLUSAO: "M04" };

export function regimeExemptionCode(regime: VatRegime | null | undefined): string | null {
  return regime ? REGIME_EXEMPTION_CODES[regime] ?? null : null;
}

export interface LinePreview {
  subtotal: number;
  tax: number;
  total: number;
}

function cents(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.sign(value) * Math.round(Math.abs(value) * 100 + 1e-6);
}

export function previewLine(quantity: number, unitPrice: number, taxRate: number): LinePreview {
  if (!(quantity > 0) || !Number.isFinite(unitPrice)) return { subtotal: 0, tax: 0, total: 0 };
  let subtotal = cents(quantity * unitPrice);
  const base = cents(subtotal / 100 / quantity);
  if (cents((quantity * base) / 100) !== subtotal) subtotal = cents((quantity * cents(unitPrice)) / 100);
  const tax = Math.ceil((subtotal * taxRate) / 100);
  return { subtotal: subtotal / 100, tax: tax / 100, total: (subtotal + tax) / 100 };
}

export function previewTotals(lines: LinePreview[]): LinePreview {
  const subtotal = lines.reduce((sum, line) => sum + Math.round(line.subtotal * 100), 0);
  const tax = lines.reduce((sum, line) => sum + Math.round(line.tax * 100), 0);
  return { subtotal: subtotal / 100, tax: tax / 100, total: (subtotal + tax) / 100 };
}
