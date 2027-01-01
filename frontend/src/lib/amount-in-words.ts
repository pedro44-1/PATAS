const UNITS = ["", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze", "treze", "catorze", "quinze", "dezasseis", "dezassete", "dezoito", "dezanove"];
const TENS = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"];
const HUNDREDS = ["", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos", "novecentos"];

function underThousand(value: number): string {
  if (value === 100) return "cem";
  const rest = value % 100;
  const tens = rest < 20 ? UNITS[rest] : [TENS[Math.floor(rest / 10)], UNITS[rest % 10]].filter(Boolean).join(" e ");
  return [HUNDREDS[Math.floor(value / 100)], tens].filter(Boolean).join(" e ");
}

function joinGroups(head: string, tail: string, tailValue: number): string {
  if (!tailValue) return head;
  if (!head) return tail;
  const lead = tailValue % 1000 === 0 ? tailValue / 1000 : tailValue;
  return `${head}${lead < 100 || (lead < 1000 && lead % 100 === 0) ? " e " : " "}${tail}`;
}

function underMillion(value: number): string {
  const thousands = Math.floor(value / 1000);
  const rest = value % 1000;
  const head = thousands === 0 ? "" : thousands === 1 ? "mil" : `${underThousand(thousands)} mil`;
  return joinGroups(head, underThousand(rest), rest);
}

function integerInWords(value: number): string {
  if (value === 0) return "zero";
  const billions = Math.floor(value / 1e12);
  const millions = Math.floor((value % 1e12) / 1e6);
  const rest = value % 1e6;
  const billionWords = billions ? `${underMillion(billions)} ${billions === 1 ? "bilião" : "biliões"}` : "";
  const millionWords = millions ? `${underMillion(millions)} ${millions === 1 ? "milhão" : "milhões"}` : "";
  return joinGroups(joinGroups(billionWords, millionWords, millions), underMillion(rest), rest);
}

export function amountInWords(amount: string | number): string {
  const [integerText, centsText] = Number(amount).toFixed(2).split(".");
  const kwanzas = Number(integerText);
  const cents = Number(centsText);
  const currency = kwanzas === 1 ? "kwanza" : kwanzas >= 1e6 && kwanzas % 1e6 === 0 ? "de kwanzas" : "kwanzas";
  const words = `${integerInWords(kwanzas)} ${currency}`;
  return cents ? `${words} e ${underThousand(cents)} ${cents === 1 ? "cêntimo" : "cêntimos"}` : words;
}
