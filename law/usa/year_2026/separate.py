"""TY 2026 federal MFS workpaper, citizen only.
audit_hash: sha256:78b87b5d4140aa7ac539eb5947bc069684214208b23ff715b1d64293f4c4ee41
"""
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def cents(value):
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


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
    medicare_wages = f["medicare_wages_usd"]
    threshold = _CONSTANTS["MEDICARE_MFS"]
    extra_wage = cents(max(D(0), medicare_wages - threshold) * _CONSTANTS["MEDICARE_EXTRA"])
    extra_business = cents(max(D(0), earnings - max(D(0), threshold - medicare_wages))
                           * _CONSTANTS["MEDICARE_EXTRA"])
    return {"coverage_position": system, "profit_usd": profit, "se_earnings_usd": earnings, "se_social_usd": social,
            "se_hospital_usd": hospital, "se_tax_usd": social + hospital,
            "se_deduction_usd": cents((social + hospital) / 2),
            "wage_medicare_extra_usd": extra_wage, "se_medicare_extra_usd": extra_business}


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
    deduction = _CONSTANTS["STANDARD"]
    return {"wages_usd": wages, "investment_usd": max(D(0), investments),
            "preferential_usd": f["qualified_usd"] + f["preferred_gain_usd"],
            "total_income_usd": gross, "agi_usd": agi, "deduction_usd": deduction,
            "taxable_usd": max(D(0), agi - deduction)}


# IRC §1(j)(2)(D), Rev. Proc. 2025-32 §4.01 Table 4 (MFS).
BRACKETS = ((0, 10), (_CONSTANTS["MFS_FIRST"], 12), (_CONSTANTS["MFS_SECOND"], 22), (_CONSTANTS["MFS_THIRD"], 24),
            (_CONSTANTS["MFS_FOURTH"], 32), (_CONSTANTS["MFS_FIFTH"], 35), (_CONSTANTS["MFS_SIXTH"], 37))


def rates(amount):
    tax = D(0)
    for lower, percent in reversed(BRACKETS):
        if amount > lower:
            tax += (amount - lower) * percent / 100
            amount = D(lower)
    return tax


def ordinary_tax(amount):
    # IRC §3 and 2026 IRS Publication 1040 pp. 2–14. All MFS breakpoints
    # below the worksheet cutoff fall on table row boundaries.
    if amount >= 100000:
        return rates(amount)
    if amount < 25:
        return D(0) if amount < 5 else D(1) if amount < 15 else D(2)
    width = D(25) if amount < 3000 else D(50)
    midpoint = (amount // width) * width + width / 2
    return rates(midpoint).quantize(D(1), rounding=ROUND_HALF_UP)


def regular(f):
    # IRC §1(h), Rev. Proc. 2025-32 §4.03. Only standard 0/15/20%
    # qualified dividends and net long-term gains. Use §3 for ordinary tax.
    total = f["taxable_usd"]
    ordinary = max(D(0), total - f["preferential_usd"])
    middle = max(D(0), min(total, _CONSTANTS["GAIN_MIDDLE"]) - max(ordinary, _CONSTANTS["GAIN_ZERO"]))
    upper = max(D(0), total - max(ordinary, _CONSTANTS["GAIN_MIDDLE"]))
    mixed = ordinary_tax(ordinary) + middle * D("0.15") + upper * D("0.20")
    scale = ordinary_tax(total)
    tax = min(scale, mixed)
    return {"ordinary_base_usd": ordinary, "regular_tax_usd": cents(tax),
            "rate_adjustment": ordinary > 0 and mixed < scale,
            "zero_gain_usd": total - ordinary - middle - upper,
            "middle_gain_usd": middle, "high_gain_usd": upper}


def niit(f):
    # IRC §1411(a),(b),(c). MAGI = AGI, no allocable investment expenses.
    excess = max(D(0), f["agi_usd"] - _CONSTANTS["NIIT_THRESHOLD"])
    return {"niit_usd": cents(min(excess, f["investment_usd"]) * _CONSTANTS["NIIT_RATE"])}


def tax_events(f):
    # IRC §§901, 905(a), 986(a). Use documented payment-date or accrued
    # exchange rates. Only eligible TY 2026 German taxes belong here.
    if f["ftc_method"] not in ("paid", "accrued"):
        raise ValueError("Confirm paid/accrued under IRC §905")
    totals = {"ordinary_eligible_joint_tax_usd": D(0), "capital_eligible_joint_tax_usd": D(0)}
    ledger = {}
    for row in f["foreign_tax_events"]:
        amount = cents(row["eligible_eur"] * row["usd_per_eur"])
        if amount <= 0 or row["id"] in ledger:
            raise ValueError("Expected distinct positive tax events")
        totals[row["kind"] + "_eligible_joint_tax_usd"] += amount
        ledger[row["id"]] = {**row, "eligible_usd": amount, "method": f["ftc_method"]}
    return totals | {"tax_event_detail": ledger}


def allocation(f):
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
        result[kind + "_citizen_tax_usd"] = cents(joint * own / (own + other)) if joint else D(0)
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


def amt(f):
    # IRC §§55(b),(d), 56(b), 59. 2026 Form 6251 lines 1–7.
    # No Schedule A, Schedule 1-A, FEIE, or AMT-only gain adjustment.
    raw = f["agi_usd"] + f["amt_additions_usd"] - f["amt_subtractions_usd"]
    if raw < 0:
        raise ValueError("Negative AMTI needs loss treatment")
    exemption = _CONSTANTS["AMT_EXEMPT"]
    start = _CONSTANTS["AMT_START"]
    rate = _CONSTANTS["AMT_REDUCTION"]
    end = start + exemption / rate
    extra = min(exemption, max(D(0), raw - end) * rate)
    amti = raw + extra
    allowed = max(D(0), exemption - max(D(0), amti - start) * rate)
    base = max(D(0), amti - allowed)

    def tax(amount):
        split = _CONSTANTS["AMT_BREAK"]
        return (min(amount, split) * _CONSTANTS["AMT_LOW"]
                + max(D(0), amount - split) * _CONSTANTS["AMT_HIGH"])

    # Form 6251 Part III lines 16–40 use regular worksheet line 5
    # to measure remaining preferential rate space, not AMT ordinary income.
    gain = min(base, f["preferential_usd"])
    ordinary = base - gain
    space = max(D(0), _CONSTANTS["GAIN_ZERO"] - f["ordinary_base_usd"])
    free = min(space, gain)
    room = max(D(0), _CONSTANTS["GAIN_MIDDLE"] - space - f["ordinary_base_usd"])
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
LIMIT_INPUTS = tuple(prefix + key for prefix in ("", "amt_")
                     for key in ("worldwide_usd", *(k + "_foreign_usd" for k in BASKETS)))
WORKSHEET = tuple(prefix + key for prefix in ("", "amt_")
                  for key in ("world_reduction_usd", "passive_reduction_usd"))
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


def foreign_bases(f):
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
    if not any(f[k] for k in (*CARRY, "ordinary_citizen_tax_usd", "capital_citizen_tax_usd")):
        # IRC §901. No credit to claim. Do not apply a separate limitation
        # loss test or assert a foreign allocation on a non-filed schedule.
        return dict.fromkeys(LIMIT_INPUTS + WORKSHEET + SHARES, D(0)) | {
            "worldwide_usd": f["taxable_usd"], "amt_worldwide_usd": f["amti_usd"]}
    preferred = f["qualified_usd"] - domestic_q + (f["preferred_gain_usd"] if foreign_gain else 0)
    if f["adjustment_exception"] and (preferred >= _CONSTANTS["FTC_EXCEPTION"]
            or f["ordinary_base_usd"] > _CONSTANTS["MFS_FOURTH"]
            or f["amt_ordinary_usd"] > _CONSTANTS["AMT_BREAK"]):
        raise ValueError("Ineligible for joint regular and AMT rate adjustment exception")
    gross = f["wages_usd"] + f["receipts_usd"] + cash + positive
    result = {"all_gross_usd": gross}
    for prefix, total in (("", f["taxable_usd"]), ("amt_", f["amti_usd"])):
        world, reduction = differential(f, prefix, preferred)
        result[prefix + "world_reduction_usd"] = world
        result[prefix + "passive_reduction_usd"] = reduction
        result[prefix + "worldwide_usd"] = max(D(0), total - world)
    for basket in BASKETS:
        income = net = {"general": f["wages_usd"], "passive": cash - domestic, "branch": D(0)}[basket]
        if basket == "passive" and foreign_gain:
            income += positive
            net += gains
        if f["business_basket"] == basket:
            income += f["receipts_usd"]
            net += f["profit_usd"] - f["se_deduction_usd"]
        # Form 1116 lines 3d–3g use unadjusted positive gross income.
        result[basket + "_gross_usd"] = income
        fraction = income / gross if gross else D(0)
        result[basket + "_gross_fraction"] = fraction
        share = cents(f["deduction_usd"] * fraction)
        result[basket + "_standard_share_usd"] = share
        regular = net - share
        minimum = net + f["amt_" + basket + "_delta_usd"]
        if basket == "passive":
            regular -= result["passive_reduction_usd"]
            minimum -= result["amt_passive_reduction_usd"]
        if f["amtftc_method"] == "simplified":
            minimum = max(D(0), regular)
        if (regular < 0 and f["taxable_usd"]) or (minimum < 0 and f["amti_usd"]):
            raise ValueError("Separate limitation loss requires review")
        result[basket + "_foreign_usd"] = max(D(0), regular)
        result["amt_" + basket + "_foreign_usd"] = max(D(0), minimum)
    return result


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


def settlement(f):
    # IRC §§27, 55, 59, 1411, 31, 6402. Form 6251 lines 8–11 and
    # 2026 Form 1040 lines 16–37. No other credits or refundable items.
    regular = f["regular_tax_usd"] - f["ftc_usd"]
    tentative = max(D(0), f["amt_before_credit_usd"] - f["amt_ftc_usd"])
    additional = max(D(0), tentative - regular)
    other = f["niit_usd"] + f["se_tax_usd"] + f["wage_medicare_extra_usd"] + f["se_medicare_extra_usd"]
    tax = regular + additional + other
    withheld = f["w2_withheld_usd"] + f["broker_withheld_usd"] + f["other_withheld_usd"]
    paid = withheld + f["estimated_usd"]
    return {"withheld_usd": withheld, "regular_net_usd": regular, "tentative_usd": tentative, "amt_due_usd": additional,
            "income_tax_usd": f["regular_tax_usd"] + additional,
            "net_income_tax_usd": regular + additional, "other_tax_usd": other,
            "total_tax_usd": tax, "paid_usd": paid, "us_due_usd": max(D(0), tax - paid),
            "us_refund_usd": max(D(0), paid - tax)}


def accounts(f):
    # 31 CFR §1010.350 and IRC §6038D. MFS, foreign tax home and
    # qualifying presence abroad, reviewed aggregate values in USD.
    if f["assets_end_usd"] > f["assets_max_usd"]:
        raise ValueError("Year-end assets exceed annual maximum")
    # Schedule B Part III 7a asks two separate questions. Even an
    # account with a zero balance can give rise to a Yes on the first.
    countries = f["foreign_account_countries"]
    if f["foreign_accounts_max_usd"] and not countries:
        raise ValueError("List foreign account countries, including signature authority")
    required = f["foreign_accounts_max_usd"] > _CONSTANTS["FBAR_MAX"]
    return {"foreign_account_present": bool(countries), "fbar_required": required,
            "fbar_countries": ", ".join(countries) if required else "not_applicable",
            "form8938_required": (f["assets_end_usd"] > _CONSTANTS["ASSET_END"]
                                  or f["assets_max_usd"] > _CONSTANTS["ASSET_MAX"])}
