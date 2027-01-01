from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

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
    settlement_amount: Decimal = Decimal(0)


@dataclass(frozen=True)
class CreditedAmounts:
    quantity: Decimal = Decimal(0)
    subtotal: Decimal = Decimal(0)
    tax_amount: Decimal = Decimal(0)


@dataclass(frozen=True)
class DocumentTotals:
    net_total: Decimal
    tax_payable: Decimal
    gross_total: Decimal


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def cent_ceil(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_CEILING)


def cent_floor(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_FLOOR)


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
    settlement = money(settlement)
    exact = quantity * Decimal(unit_price) - settlement
    if exact < 0:
        raise TaxConfigurationError("O desconto não pode exceder o valor da linha")
    subtotal = cent_floor(exact)
    tax_amount = cent_ceil(subtotal * Decimal(tax_rate) / Decimal(100))
    return LineAmounts(money(exact / quantity), subtotal, tax_amount, subtotal + tax_amount, settlement)


def compute_credit_line(
    *,
    quantity: Decimal,
    source_quantity: Decimal,
    unit_price: Decimal,
    tax_rate: Decimal,
    source_settlement: Decimal,
    source_subtotal: Decimal,
    source_tax: Decimal,
    credited: CreditedAmounts,
) -> LineAmounts:
    """Credit the cumulative share minus what was already credited.

    Rounding each note on its own would drift from the source total; rounding the
    cumulative value up and capping it at the source closes exactly on the last note.
    """
    cumulative = credited.quantity + quantity
    if cumulative >= source_quantity:
        subtotal_target, tax_target = source_subtotal, source_tax
    else:
        exact = source_quantity * unit_price - source_settlement
        basis = exact if cent_floor(exact) == source_subtotal else source_subtotal
        subtotal_target = min(source_subtotal, cent_ceil(basis * cumulative / source_quantity))
        tax_target = min(source_tax, cent_ceil(subtotal_target * tax_rate / Decimal(100)))
    subtotal = max(Decimal(0), subtotal_target - credited.subtotal)
    tax_amount = max(Decimal(0), tax_target - credited.tax_amount)
    gross_value = quantity * unit_price
    settlement = money(source_settlement * quantity / source_quantity)
    if abs(gross_value - settlement - subtotal) > CENT:
        settlement = max(Decimal(0), money(gross_value - subtotal))
    return LineAmounts(
        money((gross_value - settlement) / quantity), subtotal, tax_amount, subtotal + tax_amount, settlement
    )


def compute_totals(lines: list[LineAmounts]) -> DocumentTotals:
    net = sum((line.subtotal for line in lines), Decimal(0))
    tax = sum((line.tax_amount for line in lines), Decimal(0))
    return DocumentTotals(money(net), money(tax), money(net + tax))


def exemption_mention(code: str | None) -> str | None:
    if not code:
        return None
    return VAT_EXEMPTIONS.get(code)
