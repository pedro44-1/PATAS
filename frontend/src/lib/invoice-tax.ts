import type { InvoiceDocumentType, VatRegime, VatTaxCode } from "@patas/shared-types";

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

interface ExactDecimal {
  units: bigint;
  scale: number;
}

const ZERO_LINE: LinePreview = { subtotal: 0, tax: 0, total: 0 };

// The shortest decimal text of a number is the value the user typed, so the arithmetic below is exact.
function exactDecimal(value: number | string): ExactDecimal | null {
  const match = /^(\d+)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(String(value).trim());
  if (!match) return null;
  const fraction = match[2] ?? "";
  const scale = fraction.length - Number(match[3] ?? 0);
  const units = BigInt(match[1] + fraction);
  return scale >= 0 ? { units, scale } : { units: units * 10n ** BigInt(-scale), scale: 0 };
}

function toCents({ units, scale }: ExactDecimal, rounding: "down" | "up"): bigint {
  if (scale <= 2) return units * 10n ** BigInt(2 - scale);
  const divisor = 10n ** BigInt(scale - 2);
  const truncated = units / divisor;
  return rounding === "up" && units % divisor !== 0n ? truncated + 1n : truncated;
}

const multiply = (a: ExactDecimal, b: ExactDecimal): ExactDecimal => ({ units: a.units * b.units, scale: a.scale + b.scale });

export function previewLine(
  quantity: number | string,
  unitPrice: number | string,
  taxRate: number | string,
  documentType: InvoiceDocumentType = "FT",
): LinePreview {
  const exactQuantity = exactDecimal(quantity);
  const exactPrice = exactDecimal(unitPrice);
  const exactRate = exactDecimal(taxRate);
  if (!exactQuantity?.units || !exactPrice || !exactRate) return ZERO_LINE;
  const subtotal = toCents(multiply(exactQuantity, exactPrice), documentType === "NC" ? "up" : "down");
  const tax = toCents({ units: subtotal * exactRate.units, scale: exactRate.scale + 4 }, "up");
  return { subtotal: Number(subtotal) / 100, tax: Number(tax) / 100, total: Number(subtotal + tax) / 100 };
}

export function previewTotals(lines: LinePreview[]): LinePreview {
  const subtotal = lines.reduce((sum, line) => sum + Math.round(line.subtotal * 100), 0);
  const tax = lines.reduce((sum, line) => sum + Math.round(line.tax * 100), 0);
  return { subtotal: subtotal / 100, tax: tax / 100, total: (subtotal + tax) / 100 };
}
