"""2026 US income.
audit_hash: sha256:a60ffe508159720d4fb516d6ad912cc4a226ca7eb9555ecb3a82d90cfc247879
"""
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .rates import cents, schedule

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def business(f):
    # IRC §§61, 162, 1401(c), 1402(a),(b), 164(f), 3101(b)(2).
    # All freelance activity is covered by one system for the full year.
    profit = f["receipts_usd"] - f["expenses_usd"]
    if profit < 0:
        raise ValueError("Business losses unsupported")
    system = f["social_security_system"]
    if system not in ("DE", "US", "none") or (system == "none") != (not f["receipts_usd"]):
        raise ValueError("Specify DE or US coverage for freelance receipts, none otherwise")
    if system == "DE" and not f["coverage_evidence"]:
        raise ValueError("German coverage requires the reviewed certificate attachment")
    if system != "DE" and f["coverage_evidence"]:
        raise ValueError("Unexpected German coverage attachment")
    net = cents(profit * _CONSTANTS["SE_FACTOR"])
    earnings = net if system == "US" and net >= _CONSTANTS["SE_MINIMUM"] else D(0)
    remaining = max(D(0), _CONSTANTS["SS_MAX"] - f["social_security_wages_usd"])
    social = cents(min(earnings, remaining) * _CONSTANTS["SE_SS"])
    hospital = cents(earnings * _CONSTANTS["SE_HI"])
    status = f["us_filing"] if "us_filing" in f else f["us_return"]
    return {"coverage_position": system, "profit_usd": profit, "se_earnings_usd": earnings, "se_social_usd": social,
            "se_hospital_usd": hospital, "se_tax_usd": social + hospital,
            "se_deduction_usd": cents((social + hospital) / 2),
            **medicare(f["medicare_wages_usd"], earnings, status)}


def medicare(wages, earnings, status):
    # IRC §§3101(b)(2), 1401(b)(2), Form 8959 Parts I and IV.
    threshold = schedule(status).surtax
    rate = _CONSTANTS["MEDICARE_EXTRA"]
    return {"wage_medicare_extra_usd": cents(max(D(0), wages - threshold) * rate),
            "se_medicare_extra_usd": cents(max(D(0), earnings - max(D(0), threshold - wages)) * rate)}


def income(f):
    # IRC §§61, 63, 1(h), 164(f), 6013(g), Rev. Proc. 2025-32 §4.
    # Foreign business only (§199A(c)(3)). Qualified dividends are a subset.
    if f["qualified_usd"] > f["dividends_usd"]:
        raise ValueError("Qualified dividends exceed ordinary dividends")
    gains = f["net_gains_usd"]
    investments = f["interest_usd"] + f["dividends_usd"] + gains
    wages = f["w2_wages_usd"] + f["foreign_wages_usd"]
    gross = wages + f["profit_usd"] + investments
    agi = gross - f["se_deduction_usd"]
    # IRC §§63(f),170(p). Qualified US cash gifts only, Form 1040 line 12f.
    plan = schedule(f["us_filing"])
    count = f["age_blind_count"]
    if not 0 <= count <= 2 * plan.scale:
        raise ValueError("Review age and blindness qualifications per return")
    increment = _CONSTANTS["AGED_SINGLE"] if plan.single else _CONSTANTS["AGED_MARRIED"]
    standard = _CONSTANTS["STANDARD"] * plan.scale + count * increment
    charity = min(f["eligible_gifts_usd"], _CONSTANTS["CHARITY"] * plan.scale)
    deduction = standard + charity
    return {"standard_usd": standard, "charity_usd": charity, "wages_usd": wages, "investment_usd": max(D(0), investments),
            "preferential_usd": f["qualified_usd"] + f["preferred_gain_usd"],
            "total_income_usd": gross, "agi_usd": agi, "deduction_usd": deduction,
            "taxable_usd": max(D(0), agi - deduction)}
