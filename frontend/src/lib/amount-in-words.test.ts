import { describe, expect, it } from "vitest";

import { amountInWords } from "./amount-in-words";

describe("amountInWords", () => {
  it.each([
    ["0.00", "zero kwanzas"],
    ["0.01", "zero kwanzas e um cêntimo"],
    ["1.00", "um kwanza"],
    ["16.16", "dezasseis kwanzas e dezasseis cêntimos"],
    ["100.00", "cem kwanzas"],
    ["101.00", "cento e um kwanzas"],
    ["1000.00", "mil kwanzas"],
    ["1100.00", "mil e cem kwanzas"],
    ["1234.56", "mil duzentos e trinta e quatro kwanzas e cinquenta e seis cêntimos"],
    ["17100.00", "dezassete mil e cem kwanzas"],
    ["21005.00", "vinte e um mil e cinco kwanzas"],
    ["1000000.00", "um milhão de kwanzas"],
    ["1100000.00", "um milhão e cem mil kwanzas"],
    ["1345000.00", "um milhão trezentos e quarenta e cinco mil kwanzas"],
    ["2000100.00", "dois milhões e cem kwanzas"],
    ["2345678.90", "dois milhões trezentos e quarenta e cinco mil seiscentos e setenta e oito kwanzas e noventa cêntimos"],
    ["1000000000.00", "mil milhões de kwanzas"],
    ["999999999999.99", "novecentos e noventa e nove mil novecentos e noventa e nove milhões novecentos e noventa e nove mil novecentos e noventa e nove kwanzas e noventa e nove cêntimos"],
    ["1000000000000.00", "um bilião de kwanzas"],
  ])("writes %s", (amount, words) => {
    expect(amountInWords(amount)).toBe(words);
  });
});
