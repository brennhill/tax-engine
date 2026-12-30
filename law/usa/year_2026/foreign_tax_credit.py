"""2026 US foreign tax credit.
audit_hash: sha256:b98914875adac40155c88fdf525d9504be2aa2d1d61067df2370d4c151a5ae53
"""
from dataclasses import dataclass
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .rates import cents, schedule, FTC_EXCEPTION_BRACKET

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def tax_events(f):
    # IRC §§901, 905(a), 986(a). Use documented payment-date or accrued
    # exchange rates. Only eligible TY 2026 German taxes belong here.
    if f["ftc_method"] not in ("paid", "accrued"):
        raise ValueError("Confirm paid/accrued under IRC §905")
    totals = {"ordinary_eligible_joint_tax_usd": D(0), "capital_eligible_joint_tax_usd": D(0)}
    ledger = {}
    payments = set()
    for row in f["foreign_tax_events"]:
        # IRC §§901,905. A local row ID or changed rate cannot establish
        # a second payment. Distinct receipts require separate evidence.
        identity = (row["kind"], row["date"], row["eligible_eur"], row["evidence"])
        if identity in payments:
            raise ValueError("Duplicate foreign tax payment")
        payments.add(identity)
        amount = cents(row["eligible_eur"] * row["usd_per_eur"])
        if amount <= 0 or row["id"] in ledger:
            raise ValueError("Expected distinct positive tax events")
        totals[row["kind"] + "_eligible_joint_tax_usd"] += amount
        ledger[row["id"]] = {**row, "eligible_usd": amount, "method": f["ftc_method"]}
    return totals | {"tax_event_detail": ledger}


def allocation(f, *, allocated=False):
    # Treas. Reg. §1.901-2(f)(3)(i),(iii): allocate each separate base
    # using reviewed foreign-law shares, independently of who paid.
    if (f["ordinary_citizen_base_eur"] + f["ordinary_spouse_base_eur"] != f["joint_zve_eur"]
            or f["ordinary_citizen_base_eur"] > f["citizen_income_eur"]
            or f["ordinary_spouse_base_eur"] > f["spouse_income_eur"]):
        raise ValueError("Ordinary allocation must reconcile with both German incomes and joint taxable income")
    result = {}
    for kind in ("ordinary", "capital"):
        own = f[kind + "_citizen_base_eur"]
        other = f[kind + "_spouse_base_eur"]
        joint = f[kind + "_eligible_joint_tax_usd"]
        if joint and not own + other:
            raise ValueError(f"{kind} tax needs a positive combined allocation base")
        result[kind + "_citizen_tax_usd"] = joint if allocated else (cents(joint * own / (own + other)) if joint else D(0))
    # Treas. Reg. §§1.861-20(e),(f), 1.904-6. German special-rate
    # investment income is passive. Separate the ordinary-rate business
    # and private sales after specifically allocable German deductions.
    base = f["ordinary_citizen_base_eur"]
    tax = result["ordinary_citizen_tax_usd"]
    branch = f["citizen_profit_eur"] if f["business_basket"] == "branch" else D(0)
    private = f["citizen_crypto_taxable_eur"]
    b, c = f["branch_deductions_eur"], f["private_sale_deductions_eur"]
    if (b > branch or c > private or b + c > f["citizen_income_eur"] - base
            or branch - b + private - c > base):
        raise ValueError("Reconcile German deductions by category")
    branch -= b
    private -= c
    branch_tax = cents(tax * branch / base) if base else D(0)
    other_tax = cents(tax * (branch + private) / base) if base else D(0)
    capital = result["capital_citizen_tax_usd"] - f["reserved_tax_usd"]
    if capital < 0:
        raise ValueError("Treaty tax exceeds citizen capital tax")
    return result | {"branch_base_eur": branch, "private_sale_base_eur": private,
                     "general_base_eur": base - branch - private,
                     "general_creditable_usd": tax - other_tax, "branch_creditable_usd": branch_tax,
                     "passive_creditable_usd": capital + other_tax - branch_tax}


BASKETS = ("general", "branch", "passive")
POOLS = tuple(p + k for p in ("", "amt_") for k in BASKETS)
CARRY = tuple(k + "_carry_usd" for k in POOLS)


def opening_credits(f):
    # IRC §§59(a), 904(c). Schedule B (Form 1116) line 3, column xiv.
    return {k + "_carry_usd": sum(f["credit_history"][k]["adjusted"].values(), D(0)) for k in POOLS}


def closing_credits(f):
    # IRC §§59(a), 904(c). Schedule B (Form 1116), lines 3–8. Consume
    # adjusted credits oldest first after current tax, then expire 2016.
    ledger = {}
    totals = {}
    for key in POOLS:
        history = f["credit_history"][key]
        room = f[key + "_limit_usd"] - (f[key + "_available_usd"] - f[key + "_carry_usd"])
        generated = max(D(0), -room)
        back = history["carryback"]
        if back > generated:
            raise ValueError(f"{key} carryback exceeds new excess credit")
        rows = {}
        for year in range(2016, 2026):
            amount = history["adjusted"].get(str(year), D(0))
            used = min(amount, max(D(0), room))
            room -= used
            expired = amount - used if year == 2016 else D(0)
            rows[str(year)] = {"3": amount, "4": -used, "5": -expired, "8": amount - used - expired}
        rows["2026"] = {"6": generated, "7": -back, "8": generated - back}
        ledger[key] = rows
        for line in "345678":
            totals[f"{key}_sb_{line}_usd"] = sum(row.get(line, D(0)) for row in rows.values())
    return totals | {"credit_ledger": ledger}

LIMIT_INPUTS = tuple(prefix + key for prefix in ("", "amt_")
                     for key in ("worldwide_usd", *(k + "_foreign_usd" for k in BASKETS)))
WORKSHEET = tuple(prefix + key for prefix in ("", "amt_")
                  for key in ("world_reduction_usd", "passive_reduction_usd"))
DOMESTIC = tuple(pool + suffix for pool in POOLS for suffix in ("_before_loss_usd", "_domestic_loss_usd"))
SHARES = ("all_gross_usd", *(k + suffix for k in BASKETS for suffix in
                            ("_gross_usd", "_gross_fraction", "_standard_share_usd")))


def differential(f, prefix, foreign):
    # IRC §904(b)(2), 26 CFR §1.904(b)-1. Standard 0/15/20 groups only.
    # Form 1116 Worksheet for line 18 and Form 6251 line 8, Step 4.
    # Allocate the preferential bands proportionately between sources.
    if not f[prefix + "rate_adjustment"] or f["adjustment_exception"]:
        return D(0), D(0)
    zero, middle, high = (f[prefix + band + "_gain_usd"] for band in ("zero", "middle", "high"))
    total = zero + middle + high
    if not total:
        return D(0), D(0)
    if prefix:
        r15 = _CONSTANTS["AMT_FTC_15_REDUCTION"]
        r20 = _CONSTANTS["AMT_FTC_20_REDUCTION"]
    else:
        r15 = _CONSTANTS["FTC_15_REDUCTION"]
        r20 = _CONSTANTS["FTC_20_REDUCTION"]
    reduction = zero + cents(middle * r15) + cents(high * r20)
    share = foreign / total
    adjusted = cents(middle * share * (1 - r15)) + cents(high * share * (1 - r20))
    return reduction, foreign - adjusted


@dataclass(frozen=True, slots=True)
class InvestmentSources:
    cash: D
    domestic: D
    domestic_qualified: D
    gains: D
    positive: D
    foreign_gain: bool


def investment_sources(f) -> InvestmentSources:
    # IRC §§861–862, 904(a),(b),(d), 59(a). Form 1116 Parts I and III.
    # German services only. Sales and distributions share one confirmed
    # source and one passive category. No COGS or investment expenses.
    if f["amtftc_method"] not in ("simplified", "standard"):
        raise ValueError("Confirm simplified AMTFTC election status under IRC §59(a)(3)")
    if f["business_basket"] not in ("general", "branch"):
        raise ValueError("Classify German services as general or branch")
    if f["gain_source"] not in ("US", "foreign", "none"):
        raise ValueError("Confirm US or foreign source of gains")
    gains = f["net_gains_usd"]
    positive = f["positive_sales_usd"] + max(D(0), f["contract_net_usd"]) + f["gain_distributions_usd"]
    if f["gain_source"] == "none" and (gains or positive or f["unlimited_gain_usd"]):
        raise ValueError("Confirm gain source including carryovers under IRC §865")
    domestic = f["us_source_investment_usd"]
    domestic_q = f["us_source_qualified_usd"]
    cash = f["interest_usd"] + f["dividends_usd"]
    if (domestic < f["treaty_gross_usd"] or domestic > cash or domestic_q > min(domestic, f["qualified_usd"])
            or f["qualified_usd"] - domestic_q > cash - domestic):
        raise ValueError("Reconcile investment source split including treaty items")
    foreign_gain = f["gain_source"] == "foreign"
    return InvestmentSources(cash, domestic, domestic_q, gains, positive, foreign_gain)


def worldwide_bases(f, sources: InvestmentSources):
    # IRC §904(b)(2), Form 1116 line 18.
    preferred = f["qualified_usd"] - sources.domestic_qualified + (f["preferred_gain_usd"] if sources.foreign_gain else 0)
    plan = schedule(f["us_filing"])
    if f["adjustment_exception"] and (preferred >= _CONSTANTS["FTC_EXCEPTION"]
            or f["ordinary_base_usd"] > FTC_EXCEPTION_BRACKET * plan.scale
            or f["amt_ordinary_usd"] > plan.amt_break):
        raise ValueError("Ineligible for joint regular and AMT rate adjustment exception")
    gross = f["wages_usd"] + f["receipts_usd"] + sources.cash + sources.positive
    result = {"all_gross_usd": gross}
    for prefix, total in (("", f["taxable_usd"]), ("amt_", f["amti_usd"])):
        world, reduction = differential(f, prefix, preferred)
        result[prefix + "world_reduction_usd"] = world
        result[prefix + "passive_reduction_usd"] = reduction
        result[prefix + "worldwide_usd"] = max(D(0), total - world)
    return result


def category_base(f, sources: InvestmentSources, worldwide, basket: str):
    # IRC §§861–862,904(d). Form 1116 lines 3 and 15.
    result = {}
    gross = worldwide["all_gross_usd"]
    income = net = {"general": f["wages_usd"], "passive": sources.cash - sources.domestic, "branch": D(0)}[basket]
    if basket == "passive" and sources.foreign_gain:
        income += sources.positive
        net += sources.gains
    if f["business_basket"] == basket:
        income += f["receipts_usd"]
        net += f["profit_usd"] - f["se_deduction_usd"]
    # Form 1116 lines 3d–3g use unadjusted positive gross income.
    result[basket + "_gross_usd"] = income
    fraction = income / gross if gross else D(0)
    result[basket + "_gross_fraction"] = fraction
    share = cents(f["standard_usd"] * fraction)
    result[basket + "_standard_share_usd"] = share
    regular = net - share
    minimum = net + f["amt_" + basket + "_delta_usd"]
    if basket == "passive":
        regular -= worldwide["passive_reduction_usd"]
        minimum -= worldwide["amt_passive_reduction_usd"]
    if f["amtftc_method"] == "simplified":
        minimum = max(D(0), regular)
    if (regular < 0 and f["taxable_usd"]) or (minimum < 0 and f["amti_usd"]):
        raise ValueError("Separate limitation loss requires review")
    result[basket + "_foreign_usd"] = max(D(0), regular)
    result["amt_" + basket + "_foreign_usd"] = max(D(0), minimum)
    return result


def domestic_loss_allocation(f, bases):
    result = dict(bases)
    # IRC §904(g), 26 CFR §§1.861-8(e)(12),1.904(g)-1. Eligible
    # domestic gifts reduce US income. Allocate any resulting domestic
    # loss proportionally on Form 1116 line 16. Keep the recapture ledger.
    for prefix in ("", "amt_"):
        pools = [prefix + k for k in BASKETS]
        if prefix and f["amtftc_method"] == "simplified":
            for k in BASKETS:
                result["amt_" + k + "_foreign_usd"] = result[k + "_foreign_usd"]
        total = sum(result[k + "_foreign_usd"] for k in pools)
        loss = max(D(0), total - result[prefix + "worldwide_usd"])
        if loss > f["charity_usd"] + D(".01"):
            raise ValueError("Domestic loss outside supported charitable contribution allocation")
        if loss <= D(".01") and not f["charity_usd"]:
            loss = D(0)
        allocated = cumulative = D(0)
        for key in pools:
            base = result[key + "_foreign_usd"]
            cumulative += base
            share = cents(loss * cumulative / total) - allocated if total else D(0)
            result[key + "_before_loss_usd"] = base
            result[key + "_domestic_loss_usd"] = -share
            result[key + "_foreign_usd"] = base - share
            allocated += share
    return result


def foreign_bases(f):
    sources = investment_sources(f)
    if not any(f[k] for k in (*CARRY, "ordinary_citizen_tax_usd", "capital_citizen_tax_usd")):
        # IRC §901. No credit to claim. Do not apply a separate limitation
        # loss test or assert a foreign allocation on a non-filed schedule.
        return dict.fromkeys(LIMIT_INPUTS + WORKSHEET + SHARES + DOMESTIC, D(0)) | {
            "worldwide_usd": f["taxable_usd"], "amt_worldwide_usd": f["amti_usd"]}
    worldwide = worldwide_bases(f, sources)
    categories = {key: value for basket in BASKETS
                  for key, value in category_base(f, sources, worldwide, basket).items()}
    return domestic_loss_allocation(f, worldwide | categories)


def credit(f):
    # IRC §§901, 904, 905, 59(a). Form 1116 Parts III–IV, regular and AMT.
    # Pub. 514 additional credit worksheet. The separately supplied
    # non-treaty passive pool excludes tax reserved for that worksheet.
    # Return unused eligible tax to the pool after the line 12 reduction.
    available = f["ordinary_citizen_tax_usd"] + f["capital_citizen_tax_usd"]
    if sum(f[k + "_creditable_usd"] for k in BASKETS) + f["reserved_tax_usd"] != available:
        raise ValueError("Credit baskets must reconcile to citizen share of German tax")
    if f["reserved_tax_usd"] > f["capital_citizen_tax_usd"]:
        raise ValueError("Treaty tax exceeds citizen capital tax")
    # IRC §904(c), §59(a). Form 1116 lines 9–14. Prior taxes are
    # already adjusted Schedule B amounts, separate for regular and AMT.
    result = {"ftc_applicable": bool(available or any(f[k] for k in CARRY))}
    for prefix, tax in (("", f["regular_tax_usd"]), ("amt_", f["amt_before_credit_usd"])):
        denominator = f[prefix + "worldwide_usd"]
        foreign = sum(f[prefix + k + "_foreign_usd"] for k in BASKETS)
        if foreign > denominator + D("0.01") or (not denominator and tax):
            raise ValueError("Foreign income does not reconcile with worldwide base")
        reduction = f[prefix + "worksheet_credit_usd"]
        for k in BASKETS:
            key = prefix + k
            current = f[k + "_creditable_usd"] + (f["reserved_tax_usd"] if k == "passive" else 0)
            pool = current + f[key + "_carry_usd"]
            eligible = pool - (reduction if k == "passive" else 0)
            result[key + "_current_usd"] = current
            result[key + "_pool_usd"] = pool
            result[key + "_available_usd"] = eligible
            amount = f[prefix + k + "_foreign_usd"]
            limit = min(tax, cents(tax * amount / denominator)) if denominator else D(0)
            result[prefix + k + "_limit_usd"] = limit
            result[key + "_allowed_usd"] = min(limit, eligible)
            result[key + "_unused_usd"] = max(D(0), eligible - limit)
        subtotal = sum(result[prefix + k + "_allowed_usd"] for k in BASKETS)
        result[prefix + "basket_credit_usd"] = subtotal
        result[prefix + "combined_credit_usd"] = subtotal + reduction
        result[prefix + "ftc_usd"] = min(tax, subtotal + reduction)
    return result
