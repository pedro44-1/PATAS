from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from src.services.agt.constants import REGIME_EXEMPTION_CODES, VAT_EXEMPTIONS, VAT_RATES

CENT = Decimal("0.01")


class TaxConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class LineTax:
    tax_type: str
    tax_code: str
    tax_rate: Decimal
    tax_exemption_code: str | None


@dataclass(frozen=True)
class LineAmounts:
    unit_price_base: Decimal
    subtotal: Decimal
    tax_amount: Decimal
    total: Decimal


@dataclass(frozen=True)
class DocumentTotals:
    net_total: Decimal
    tax_payable: Decimal
    gross_total: Decimal


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def tax_ceil(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_CEILING)


def resolve_line_tax(regime: str, tax_code: str | None, exemption_code: str | None) -> LineTax:
    regime_exemption = REGIME_EXEMPTION_CODES.get(regime)
    if regime_exemption:
        return LineTax("IVA", "ISE", Decimal(0), regime_exemption)
    code = (tax_code or ("ISE" if exemption_code else "NOR")).upper()
    if code not in VAT_RATES:
        raise TaxConfigurationError(f"Código de IVA inválido: {code}")
    if code == "ISE":
        if not exemption_code:
            raise TaxConfigurationError("Linhas isentas exigem um código de isenção (M..)")
        exemption = exemption_code.upper()
        if exemption not in VAT_EXEMPTIONS:
            raise TaxConfigurationError(f"Código de isenção desconhecido: {exemption}")
        return LineTax("IVA", "ISE", Decimal(0), exemption)
    if exemption_code:
        raise TaxConfigurationError("O código de isenção só se aplica a linhas isentas (ISE)")
    return LineTax("IVA", code, VAT_RATES[code], None)


def compute_line(quantity: Decimal, unit_price: Decimal, tax_rate: Decimal, settlement: Decimal = Decimal(0)) -> LineAmounts:
    quantity = Decimal(quantity)
    gross_value = money(quantity * Decimal(unit_price))
    settlement = money(settlement)
    if settlement > gross_value:
        raise TaxConfigurationError("O desconto não pode exceder o valor da linha")
    subtotal = gross_value - settlement
    unit_price_base = money(subtotal / quantity) if quantity else money(unit_price)
    if money(quantity * unit_price_base) != subtotal:
        unit_price_base = money(unit_price)
        subtotal = money(quantity * unit_price_base)
    tax_amount = tax_ceil(subtotal * Decimal(tax_rate) / Decimal(100))
    return LineAmounts(unit_price_base, subtotal, tax_amount, subtotal + tax_amount)


def compute_totals(lines: list[LineAmounts]) -> DocumentTotals:
    net = sum((line.subtotal for line in lines), Decimal(0))
    tax = sum((line.tax_amount for line in lines), Decimal(0))
    return DocumentTotals(money(net), money(tax), money(net + tax))


def exemption_mention(code: str | None) -> str | None:
    if not code:
        return None
    return VAT_EXEMPTIONS.get(code)
