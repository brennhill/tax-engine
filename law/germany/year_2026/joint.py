"""German joint assessment for two resident spouses, VZ 2026.
audit_hash: sha256:97e3c85fd43192c302cd6814a5243132dbc4b0f0ee1c1292893c0244fa436835
"""
from decimal import Decimal as D, ROUND_DOWN, ROUND_CEILING
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def ordinary(f):
    result = {}
    for person in ("citizen", "spouse"):
        # EStG §§ 9a S. 1 Nr. 1a, 19, 4(3), 18, 2(2)-(5).
        wages = f[person + "_wages_eur"]
        costs = max(_CONSTANTS["EMPLOYEE_ALLOWANCE"], f[person + "_work_expenses_eur"])
        profit = f[person + "_receipts_eur"] - f[person + "_business_expenses_eur"]
        if profit < 0 or f[person + "_work_expenses_eur"] > wages:
            raise ValueError("Loss cases require separate review")
        result[person + "_profit_eur"] = profit
        result[person + "_income_eur"] = wages - min(wages, costs) + profit + f[person + "_crypto_taxable_eur"]
    # EStG §§26, 26b, 10c. The minimum applies only to the §10c
    # group. Pension/health and other allowable deductions are separate.
    result["special_allowed_eur"] = max(f["special_10c_eur"], _CONSTANTS["MINIMUM_JOINT_SPECIAL"])
    result["deductions_eur"] = f["joint_deductions_eur"] + result["special_allowed_eur"] + f["insurance_eur"]
    result["joint_zve_eur"] = max(D(0), result["citizen_income_eur"]
                                  + result["spouse_income_eur"] - result["deductions_eur"])
    return result


def splitting(f):
    # EStG § 32a(1), (5), VZ 2026. Floor before applying the tariff
    # and again before doubling the tax.
    x = f["joint_zve_eur"] // 2
    if x <= _CONSTANTS["GROUND"]:
        tax = D(0)
    elif x <= _CONSTANTS["ZONE_ONE"]:
        y = (x - _CONSTANTS["GROUND"]) / 10000
        tax = (_CONSTANTS["Y_FACTOR"] * y + _CONSTANTS["Y_LINEAR"]) * y
    elif x <= _CONSTANTS["ZONE_TWO"]:
        z = (x - _CONSTANTS["ZONE_ONE"]) / 10000
        tax = (_CONSTANTS["Z_FACTOR"] * z + _CONSTANTS["Z_LINEAR"]) * z + _CONSTANTS["Z_OFFSET"]
    elif x <= _CONSTANTS["TOP_BOUND"]:
        tax = _CONSTANTS["HIGH_RATE"] * x - _CONSTANTS["HIGH_OFFSET"]
    else:
        tax = _CONSTANTS["TOP_RATE"] * x - _CONSTANTS["TOP_OFFSET"]
    return {"half_zve_eur": x, "ordinary_tax_eur": (tax // 1) * 2}


def capital(f):
    # EStG §§ 20(9), 32d(1),(3). Positive private investment income
    # before the saver allowance, no foreign tax offset or church tax.
    if f["citizen_saver_used_eur"] + f["spouse_saver_used_eur"] > _CONSTANTS["SAVER"]:
        raise ValueError("Check saver allowance used against German certificates")
    base = max(D(0), f["citizen_capital_eur"] + f["spouse_capital_eur"] - _CONSTANTS["SAVER"])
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


def assessment(f):
    # SolzG 1995 §§ 3(2)-(3), 4. No children. § 32d tax is outside
    # the mitigation calculation and carries the full surcharge.
    ordinary = f["ordinary_tax_eur"]
    capital = f["capital_tax_eur"]
    surcharge = min(ordinary * _CONSTANTS["SOLI_RATE"], max(D(0), ordinary - _CONSTANTS["SOLI_THRESHOLD"]) * _CONSTANTS["SOLI_PHASE"])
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


def capital_sources(f):
    # EStG §§20, 32d(3),(4) — certificate totals before saver allowance.
    result = {}
    for owner in ("citizen_", "spouse_"):
        result[owner + "foreign_report_eur"] = (f[owner + "abroad_eur"] + f[owner + "stock_gains_eur"]
                                                - f[owner + "stock_losses_eur"])
        result[owner + "capital_eur"] = (f[owner + "bank_eur"] + f[owner + "abroad_eur"]
                                        + f[owner + "stock_taxable_eur"] + f[owner + "fund_eur"])
    return result


def insurance(f):
    # EStG §10(1) nos. 2, 3 and 3a, §10(3),(4). Joint caps before
    # employer subtraction. Premium inputs are net of applicable refunds.
    employer = own = basic = secondary = ceiling = D(0)
    for owner in ("citizen_", "spouse_"):
        employer += f[owner + "employer_pension_eur"]
        own += f[owner + "own_pension_eur"]
        health = f[owner + "health_eur"]
        excluded = (health * _CONSTANTS["SICK_PAY_REDUCTION"] if f[owner + "sick_pay"] else D(0))
        basic += health - excluded + f[owner + "nursing_eur"]
        secondary += f[owner + "other_insurance_eur"] + excluded
        ceiling += (_CONSTANTS["EMPLOYEE_LIMIT"] if f[owner + "subsidized"]
                    else _CONSTANTS["SELF_PAID_LIMIT"])
    pension = max(D(0), min(_CONSTANTS["RETIREMENT_JOINT"], employer + own) - employer)
    extra = min(secondary, max(D(0), ceiling - basic))
    return {"pension_allowed_eur": pension, "basic_allowed_eur": basic.quantize(D("0.01")),
            "other_allowed_eur": extra.quantize(D("0.01")),
            "insurance_eur": pension + (basic + extra).quantize(D("0.01"))}


def workplace(f):
    # EStG §9(1) sentence 3 no. 4, §9(5) and §4(5) sentence 1 no. 6c.
    # Single first workplace, confirmed qualifying days, no reimbursements.
    result = {}
    for owner in ("citizen_", "spouse_"):
        travel = f[owner + "commute_days"]
        home = f[owner + "home_days"]
        if travel + home > 365:
            raise ValueError("Check qualifying employee home and travel days")
        commute = travel * f[owner + "one_way_km"] * _CONSTANTS["COMMUTE_RATE"]
        if not f[owner + "own_car"]:
            commute = min(_CONSTANTS["COMMUTE_LIMIT"], commute)
        remote = min(_CONSTANTS["HOME_LIMIT"], home * _CONSTANTS["HOME_RATE"])
        result[owner + "commute_eur"] = commute
        result[owner + "remote_eur"] = remote
        result[owner + "work_expenses_eur"] = commute + remote + f[owner + "other_work_eur"]
    return result
