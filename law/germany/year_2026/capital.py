"""2026 German capital.
audit_hash: sha256:78da05f1e652011aa8bc6f03808d8ef1228f6284d60f87481cb21240930594a2
"""
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .tariff import units

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def capital(f):
    # EStG §§ 20(9), 32d(1),(3). Positive private investment income
    # before the saver allowance, no foreign tax offset or church tax.
    allowance = _CONSTANTS["SAVER"] * units(f) / 2
    for owner in ("citizen", "spouse"):
        if f[owner + "_saver_used_eur"] > f[owner + "_bank_eur"]:
            raise ValueError("Saver allowance used exceeds domestic certificate income")
    if f["citizen_saver_used_eur"] + f["spouse_saver_used_eur"] > allowance:
        raise ValueError("Check saver allowance used against German certificates")
    base = max(D(0), f["citizen_capital_eur"] + f["spouse_capital_eur"] - allowance)
    # §20(9) first halves the allowance, then transfers any unused part.
    half = _CONSTANTS["SAVER"] / 2
    own = min(base, max(D(0), f["citizen_capital_eur"] - half))
    tax = base * _CONSTANTS["CAPITAL_RATE"]
    # §32d(1) specifies the rate. Keep the exact product through the
    # foreign credit. Do not apply a withholding rounding rule here.
    return {"capital_base_eur": base, "capital_citizen_base_eur": own,
            "capital_spouse_base_eur": base - own, "capital_before_credit_eur": tax}


def assessed_capital(f):
    # EStG §§32d(1),(5), 36. If the statutory result includes a fraction
    # of a cent, accept only an evidenced cent resolution from the assessment.
    exact = f["capital_exact_eur"]
    reference = f["assessment_reference"]
    amount = f["assessed_capital_eur"]
    if exact == exact.quantize(D("0.01")):
        if reference or amount:
            raise ValueError("Unexpected override of exact German capital tax")
        return {"capital_tax_eur": exact, "de_settlement_status": "exact"}
    if not reference.strip():
        if amount:
            raise ValueError("Attach the German assessment for fractional-cent resolution")
        return {"capital_tax_eur": exact, "de_settlement_status": "not_applicable: confirm fractional cent"}
    if abs(amount - exact) >= D("0.01"):
        raise ValueError("Assessed capital tax does not reconcile to §32d")
    return {"capital_tax_eur": amount, "de_settlement_status": "assessed"}

def capital_sources(f):
    # EStG §§20, 32d(3),(4) — certificate totals before saver allowance.
    result = {}
    for owner in ("citizen_", "spouse_"):
        result[owner + "foreign_report_eur"] = (f[owner + "abroad_eur"] + f[owner + "stock_gains_eur"]
                                                - f[owner + "stock_losses_eur"])
        result[owner + "capital_eur"] = (f[owner + "bank_eur"] + f[owner + "abroad_eur"]
                                        + f[owner + "stock_taxable_eur"] + f[owner + "fund_eur"] + f[owner + "fund_sale_eur"])
        if result[owner + "capital_eur"] < 0:
            raise ValueError("Unabsorbed general capital loss needs a separate loss ledger")
    return result
