"""2026 US alternative minimum tax.
audit_hash: sha256:c4601aca0997b7dcadfb6ac36571308efbbc951c0e7cd899d2296c310db8baab
"""
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .rates import cents, schedule
from .foreign_tax_credit import BASKETS

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def amt(f):
    # IRC §§55(b),(d), 56(b), 59. 2026 Form 6251 lines 1–7.
    # No Schedule A, Schedule 1-A, FEIE, or AMT-only gain adjustment.
    # Form 6251 lines 1a–2a add back only the standard deduction.
    plan = schedule(f.get("us_filing", "mfs"))
    raw = f["agi_usd"] - f.get("charity_usd", D(0)) + f["amt_additions_usd"] - f["amt_subtractions_usd"]
    if raw < 0:
        raise ValueError("Negative AMTI needs loss treatment")
    exemption = plan.amt_exempt
    start = plan.amt_start
    rate = _CONSTANTS["AMT_REDUCTION"]
    end = start + exemption / rate
    extra = min(exemption, max(D(0), raw - end) * rate)
    if plan.single or plan.scale == 2:
        extra = D(0)
    amti = raw + extra
    allowed = max(D(0), exemption - max(D(0), amti - start) * rate)
    base = max(D(0), amti - allowed)

    def tax(amount):
        split = plan.amt_break
        return (min(amount, split) * _CONSTANTS["AMT_LOW"]
                + max(D(0), amount - split) * _CONSTANTS["AMT_HIGH"])

    # Form 6251 Part III lines 16–40 use regular worksheet line 5
    # to measure remaining preferential rate space, not AMT ordinary income.
    gain = min(base, f["preferential_usd"])
    ordinary = base - gain
    space = max(D(0), plan.gain_zero - f["ordinary_base_usd"])
    free = min(space, gain)
    room = max(D(0), plan.gain_middle - space - f["ordinary_base_usd"])
    middle = min(gain - free, room)
    high = gain - free - middle
    mixed = tax(ordinary) + middle * D("0.15") + high * D("0.20")
    return {"amt_rate_adjustment": ordinary > 0 and mixed < tax(base),
            "amt_initial_usd": f["agi_usd"] - f["deduction_usd"],
            "amt_mfs_addition_usd": extra, "amti_usd": amti,
            "amt_exemption_usd": allowed, "amt_base_usd": base, "amt_ordinary_usd": ordinary,
            "amt_zero_gain_usd": free, "amt_middle_gain_usd": middle, "amt_high_gain_usd": high,
            "amt_before_credit_usd": cents(min(tax(base), mixed))}


def adjustments(f):
    # IRC §§55–59. Ordinary AMT differences only. Keep the category,
    # source and AGI effect of each adjustment for both credit worksheets.
    result = dict.fromkeys(AMT_ADJUSTMENTS, D(0))
    for row in f["amt_adjustments"]:
        delta = row["amount_usd"]
        if row["line"] not in AMT_LINES:
            raise ValueError("Unsupported Form 6251 adjustment line or preferential difference")
        result["amt_line_" + row["line"] + "_usd"] += delta
        result["amt_additions_usd" if delta > 0 else "amt_subtractions_usd"] += abs(delta)
        if row["source"] != "US":
            result["amt_" + row["source"] + "_delta_usd"] += delta
        if row["affects_agi"]:
            result["amt_agi_delta_usd"] += delta
    return result


AMT_LINES = ("2g", "2i", "2l", "2m", "2o", "2p", "2r", "3")
AMT_ADJUSTMENTS = (*(f"amt_line_{line}_usd" for line in AMT_LINES),"amt_additions_usd", "amt_subtractions_usd", "amt_agi_delta_usd",
                   *(f"amt_{k}_delta_usd" for k in BASKETS))
