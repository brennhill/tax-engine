"""Germany resident, US citizen, investment income from US sources.
audit_hash: sha256:ec77ea41550940c584d60a6f96c55350d4a566974850db59c12aad1af4eabcb9
"""
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

from law._utils.constants import load_constants

DIVIDEND_RATE = load_constants(Path(__file__).parent / "dba_usa/art10.toml")[
    "DBA_USA_ART_10_2_B_PORTFOLIO_DIVIDEND_RATE"
]


def cents(amount):
    return amount.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def residence(f):
    # DBA-USA Arts 1(4), 4, 10(2)(b), 11(1), 23(5)(a), 28(2)(a).
    # US source, German residence. EStG §32d(5), Anlage KAP foreign tax.
    # Item amounts translated under the documented taxpayer FX method.
    items = f["treaty_items"]
    if items and not f["treaty_eligible"]:
        raise ValueError("Confirm German treaty residence, beneficial ownership and Art. 28 eligibility")
    floor = gross = euro = credit = credited = precredit = dividends = interest = D(0)
    detail = {}
    for item in items:
        kind = item["kind"]
        if kind == "portfolio_dividend":
            rate = DIVIDEND_RATE
            dividends += item["gross_usd"]
        elif kind == "ordinary_interest":
            rate = D(0)
            interest += item["gross_usd"]
        else:
            raise ValueError("Unsupported treaty class")
        if item["gross_eur"] <= 0 or item["gross_usd"] <= 0:
            raise ValueError("Treaty item must have positive gross in both currencies")
        # DBA-USA Arts 10(2)(b), 23(5), IRC §986. One documented rate
        # for both gross amounts. Allow a cent for currency rounding.
        if abs(cents(item["gross_eur"] * item["usd_per_eur"]) - item["gross_usd"]) > D("0.01"):
            raise ValueError("Reconcile treaty gross amounts with USD per EUR")
        if item["nonrefundable_us_tax_eur"] > item["gross_eur"]:
            raise ValueError("US tax exceeds gross treaty income")
        cap = cents(item["gross_eur"] * rate)
        allowed = min(cap, item["nonrefundable_us_tax_eur"])
        # IRC §986(a), taxpayer's documented applicable USD/EUR rate.
        translated = cents(allowed * item["usd_per_eur"])
        if translated > item["german_precredit_usd"]:
            raise ValueError("German credit exceeds tax on item")
        detail[item["id"]] = {**item, "source": "US", "residence": "DE", "kind": kind,
                              "rate": rate, "cap_eur": cap, "allowed_eur": allowed, "allowed_usd": translated}
        gross += item["gross_usd"]
        euro += item["gross_eur"]
        floor += cents(item["gross_usd"] * rate)
        credit += allowed
        credited += translated
        precredit += item["german_precredit_usd"]
    if gross != f["us_source_investment_usd"] or dividends < f["us_source_qualified_usd"]:
        raise ValueError("Reconcile every US source payment with treaty items")
    if dividends > f["dividends_usd"] or interest > f["interest_usd"] or euro > f["citizen_abroad_eur"]:
        raise ValueError("Treaty items exceed declared income")
    if credit > f["capital_before_credit_eur"]:
        raise ValueError("Reconcile German credit with tax after saver allowance")
    return {"treaty_detail": detail, "treaty_gross_usd": gross, "source_floor_usd": floor,
            "residence_credit_eur": credit, "residence_credit_usd": credited,
            "precredit_usd": precredit, "reserved_tax_usd": precredit - credited,
            "capital_exact_eur": f["capital_before_credit_eur"] - credit}


def resourcing(f):
    # DBA-USA Art. 23(5)(b),(c), IRC §§901, 904, 59(a). US source,
    # German residence, USD. Pub 514 additional credit worksheet, lines
    # 9–21. Form 1116 Part IV. Refigure AGI for AMT under §59(a).
    gross = f["treaty_gross_usd"]
    # Only ordinary differences are supported. §55 MFS addback changes
    # AMTI, not AGI. Treaty items have the same income under both systems.
    amt_agi = f["agi_usd"] + f["amt_agi_delta_usd"]
    if gross and min(amt_agi, f["agi_usd"]) <= 0:
        raise ValueError("Treaty worksheet requires positive AGI in both systems")
    protected = max(f["source_floor_usd"], f["residence_credit_usd"])
    residual = max(D(0), f["precredit_usd"] - protected)
    result = {"amt_agi_usd": amt_agi, "protected_usd": protected, "residual_usd": residual}
    for prefix, before in (("", f["regular_tax_usd"]), ("amt_", f["amt_before_credit_usd"])):
        attributable = cents(gross * before / (amt_agi if prefix else f["agi_usd"])) if gross else D(0)
        limit = max(D(0), attributable - protected)
        additional = min(limit, residual)
        result[prefix + "attributable_usd"] = attributable
        result[prefix + "treaty_limit_usd"] = limit
        result[prefix + "worksheet_credit_usd"] = additional
    return result

def disclosure(f):
    # IRC §§6114,904, 26 CFR §301.6114-1(c)(1)(v). DBA-USA Art. 23(5)
    # individual US-source resourcing only, DE residence, USD, Form 8833 line 5.
    return {"resourcing_disclosure": (
        "Reporting waived for individual resourcing under 26 CFR §301.6114-1(c)(1)(v)"
        if f["treaty_detail"] else "not_applicable")}
