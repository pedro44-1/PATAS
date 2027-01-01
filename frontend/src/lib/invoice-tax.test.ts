import { describe, expect, it } from "vitest";

import { previewLine, previewTotals, regimeExemptionCode } from "./invoice-tax";

describe("invoice tax preview", () => {
  it("rounds the line IVA up to the cent", () => {
    expect(previewLine(1, 100.01, 14)).toEqual({ subtotal: 100.01, tax: 14.01, total: 114.02 });
    expect(previewLine(3, 33.33, 7)).toEqual({ subtotal: 99.99, tax: 7, total: 106.99 });
    expect(previewLine(1, 10.03, 5)).toEqual({ subtotal: 10.03, tax: 0.51, total: 10.54 });
  });

  it("rounds the line value half up and handles exempt lines", () => {
    expect(previewLine(1, 1.005, 0)).toEqual({ subtotal: 1.01, tax: 0, total: 1.01 });
    expect(previewLine(0, 50, 14)).toEqual({ subtotal: 0, tax: 0, total: 0 });
  });

  it("sums line previews", () => {
    expect(previewTotals([previewLine(1, 100.01, 14), previewLine(2, 5000, 0)])).toEqual({ subtotal: 10100.01, tax: 14.01, total: 10114.02 });
  });

  it("maps special regimes to their exemption codes", () => {
    expect(regimeExemptionCode("SIMPLIFICADO")).toBe("M00");
    expect(regimeExemptionCode("EXCLUSAO")).toBe("M04");
    expect(regimeExemptionCode("GERAL")).toBeNull();
  });
});
