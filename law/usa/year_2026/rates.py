"""2026 US rates.
audit_hash: sha256:c75c25814f83186e5375595abae7aa513a81e73472c5b6ba645aed9ee31a74e9
"""
from dataclasses import dataclass
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def cents(value):
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class RateSchedule:
    scale: int
    single: bool
    surtax: D
    niit: D
    gain_zero: D
    gain_middle: D
    amt_break: D
    amt_exempt: D
    amt_start: D


def schedule(status: str) -> RateSchedule:
    # IRC §§1,55,63,1411,3101,6038D. Rev. Proc. 2025-32 §4, Tables 1,3,4.
    # Joint thresholds below are exactly twice their MFS counterparts.
    if status not in ("single", "mfj", "mfs", "mfs_nra_spouse"):
        raise ValueError("Unknown federal filing status")
    single = status == "single"
    scale = 2 if status == "mfj" else 1
    return RateSchedule(
        scale=scale,
        single=single,
        surtax=_CONSTANTS["SINGLE_SURTAX"] if single else _CONSTANTS["MEDICARE_MFS"] * scale,
        niit=_CONSTANTS["SINGLE_SURTAX"] if single else _CONSTANTS["NIIT_THRESHOLD"] * scale,
        gain_zero=_CONSTANTS["GAIN_ZERO"] * scale,
        gain_middle=_CONSTANTS["SINGLE_GAIN"] if single else _CONSTANTS["GAIN_MIDDLE"] * scale,
        amt_break=_CONSTANTS["AMT_BREAK"] * (2 if single else scale),
        amt_exempt=_CONSTANTS["SINGLE_AMT"] if single else _CONSTANTS["AMT_EXEMPT"] * scale,
        amt_start=_CONSTANTS["AMT_START"] * scale,
    )

# IRC §1(j)(2)(D), Rev. Proc. 2025-32 §4.01 Table 4 (MFS).
BRACKETS = ((0, 10), (_CONSTANTS["MFS_FIRST"], 12), (_CONSTANTS["MFS_SECOND"], 22), (_CONSTANTS["MFS_THIRD"], 24),
            (_CONSTANTS["MFS_FOURTH"], 32), (_CONSTANTS["MFS_FIFTH"], 35), (_CONSTANTS["MFS_SIXTH"], 37))


def rates(amount, status="mfs"):
    tax = D(0)
    plan = schedule(status)
    for lower, percent in reversed(BRACKETS):
        lower = (_CONSTANTS["SINGLE_TOP"] if plan.single and percent == 37
                 else lower * plan.scale)
        if amount > lower:
            tax += (amount - lower) * percent / 100
            amount = D(lower)
    return tax


def ordinary_tax(amount, status="mfs"):
    # IRC §3 and 2026 IRS Publication 1040 pp. 2–14. All MFS breakpoints
    # below the worksheet cutoff fall on table row boundaries.
    if amount >= 100000:
        return rates(amount, status)
    if amount < 25:
        return D(0) if amount < 5 else D(1) if amount < 15 else D(2)
    width = D(25) if amount < 3000 else D(50)
    midpoint = (amount // width) * width + width / 2
    return rates(midpoint, status).quantize(D(1), rounding=ROUND_HALF_UP)


def regular(f):
    # IRC §1(h), Rev. Proc. 2025-32 §4.03. Only standard 0/15/20%
    # qualified dividends and net long-term gains. Use §3 for ordinary tax.
    status = f.get("us_filing", "mfs")
    plan = schedule(status)
    total = f["taxable_usd"]
    ordinary = max(D(0), total - f["preferential_usd"])
    middle = max(D(0), min(total, plan.gain_middle) - max(ordinary, plan.gain_zero))
    upper = max(D(0), total - max(ordinary, plan.gain_middle))
    mixed = ordinary_tax(ordinary, status) + middle * D("0.15") + upper * D("0.20")
    scale = ordinary_tax(total, status)
    tax = min(scale, mixed)
    return {"ordinary_base_usd": ordinary, "regular_tax_usd": cents(tax),
            "rate_adjustment": ordinary > 0 and mixed < scale,
            "zero_gain_usd": total - ordinary - middle - upper,
            "middle_gain_usd": middle, "high_gain_usd": upper}


def niit(f):
    # IRC §1411(a),(b),(c). MAGI = AGI, no allocable investment expenses.
    excess = max(D(0), f["agi_usd"] - schedule(f["us_filing"]).niit)
    return {"niit_usd": cents(min(excess, f["investment_usd"]) * _CONSTANTS["NIIT_RATE"])}

FTC_EXCEPTION_BRACKET = _CONSTANTS["MFS_FOURTH"]
