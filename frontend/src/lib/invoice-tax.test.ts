import { describe, expect, it } from "vitest";

import { previewLine, previewTotals, regimeExemptionCode } from "./invoice-tax";

describe("invoice tax preview", () => {
  it("rounds the line IVA up to the cent", () => {
    expect(previewLine(1, 100.01, 14)).toEqual({ subtotal: 100.01, tax: 14.01, total: 114.02 });
    expect(previewLine(3, 33.33, 7)).toEqual({ subtotal: 99.99, tax: 7, total: 106.99 });
    expect(previewLine(1, 10.03, 5)).toEqual({ subtotal: 10.03, tax: 0.51, total: 10.54 });
  });

  it("does not add a cent when the IVA is already exact", () => {
    expect(previewLine(1, 1.5, 14).tax).toBe(0.21);
    expect(previewLine(1, 0.5, 14).tax).toBe(0.07);
    expect(previewLine(1, 4.1, 10).tax).toBe(0.41);
    expect(previewLine(1, 100, 7).tax).toBe(7);
  });

  it("truncates the line value of invoices to the cent", () => {
    expect(previewLine(0.333, 10, 0).subtotal).toBe(3.33);
    expect(previewLine(1.157, 20.0, 0).subtotal).toBe(23.14);
    expect(previewLine(0.999, 0.01, 14)).toEqual({ subtotal: 0, tax: 0, total: 0 });
    expect(previewLine(0.667, 10, 14)).toEqual({ subtotal: 6.67, tax: 0.94, total: 7.61 });
    expect(previewLine(1.005, 1.99, 0).subtotal).toBe(1.99);
  });

  it("is immune to binary floating point drift", () => {
    expect(previewLine(0.1, 3, 0).subtotal).toBe(0.3);
    expect(previewLine(3, 0.1, 0, "NC").subtotal).toBe(0.3);
    expect(previewLine(3, 19.99, 14)).toEqual({ subtotal: 59.97, tax: 8.4, total: 68.37 });
    expect(previewLine(1.005, 100, 0).subtotal).toBe(100.5);
    expect(previewLine(1.005, 100, 0, "NC").subtotal).toBe(100.5);
    expect(previewLine(1.1, 1.1, 0, "NC").subtotal).toBe(1.21);
    expect(previewLine(0.001, 99999999999.99, 14)).toEqual({ subtotal: 99999999.99, tax: 14000000, total: 113999999.99 });
  });

  it("matches exact rational arithmetic over a grid of quantities and prices", () => {
    for (let thousandths = 1; thousandths <= 3000; thousandths += 37) {
      for (let priceCents = 1; priceCents <= 30000; priceCents += 311) {
        const product = thousandths * priceCents;
        const down = Math.floor(product / 1000);
        const up = Math.ceil(product / 1000);
        expect(previewLine(thousandths / 1000, priceCents / 100, 14)).toMatchObject({ subtotal: down / 100, tax: Math.ceil((down * 14) / 100) / 100 });
        expect(previewLine(thousandths / 1000, priceCents / 100, 14, "NC")).toMatchObject({ subtotal: up / 100, tax: Math.ceil((up * 14) / 100) / 100 });
      }
    }
  });

  it("rounds the line value of credit notes up to the cent", () => {
    expect(previewLine(0.333, 10.01, 0).subtotal).toBe(3.33);
    expect(previewLine(0.333, 10.01, 0, "NC").subtotal).toBe(3.34);
    expect(previewLine("1.157", "20.01", "14.00", "NC")).toEqual({ subtotal: 23.16, tax: 3.25, total: 26.41 });
  });

  it("returns zero for incomplete or invalid input", () => {
    for (const [quantity, price] of [[0, 50], [NaN, 50], [1, NaN], [-1, 50], [1, -50]]) {
      expect(previewLine(quantity, price, 14)).toEqual({ subtotal: 0, tax: 0, total: 0 });
    }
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
