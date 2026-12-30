"""2026 German settlement.
audit_hash: sha256:9e207537c71a1d72da1a95cd310b9e583f712ea1759dfc209045bf52d50be4dc
"""
from decimal import Decimal as D, ROUND_CEILING, ROUND_DOWN
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .tariff import units

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def assessment(f):
    # SolzG 1995 §§ 3(2)-(3), 4. No children. § 32d tax is outside
    # the mitigation calculation and carries the full surcharge.
    ordinary = f["ordinary_tax_eur"]
    capital = f["capital_tax_eur"]
    surcharge = min(ordinary * _CONSTANTS["SOLI_RATE"], max(D(0), ordinary - _CONSTANTS["SOLI_THRESHOLD"] * units(f) / 2) * _CONSTANTS["SOLI_PHASE"])
    soli = (surcharge + capital * _CONSTANTS["SOLI_RATE"]).quantize(D("0.01"), rounding=ROUND_DOWN)
    return {"soli_eur": soli, "joint_tax_with_soli_eur": ordinary + capital + soli}


def settlement(f):
    # EStG §36(2),(4), SolzG §1(2). Positive balance is due.
    # EStG §36(3). Ceiling per kind of tax withheld after combining spouses.
    wage = f["citizen_wage_tax_eur"] + f["spouse_wage_tax_eur"]
    capital = f["citizen_bank_tax_eur"] + f["spouse_bank_tax_eur"]
    soli = (f["citizen_wage_soli_eur"] + f["spouse_wage_soli_eur"] +
            f["citizen_bank_soli_eur"] + f["spouse_bank_soli_eur"])
    paid = sum(amount.to_integral_value(rounding=ROUND_CEILING)
               for amount in (wage, capital, soli)) + f["de_prepayments_eur"]
    balance = f["joint_tax_with_soli_eur"] - paid
    if balance != balance.quantize(D("0.01")):
        return {"de_paid_eur": paid, "de_due_eur": "not_applicable", "de_refund_eur": "not_applicable"}
    return {"de_paid_eur": paid, "de_due_eur": max(D(0), balance),
            "de_refund_eur": max(D(0), -balance)}
