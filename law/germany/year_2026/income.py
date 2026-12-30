"""2026 German income.
audit_hash: sha256:acb460fc8b265c49f64dfe2141f1c8007097c9a6f20850d8007e4e2d72228251
"""
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .tariff import units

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
    result["special_allowed_eur"] = max(f["special_10c_eur"], _CONSTANTS["MINIMUM_JOINT_SPECIAL"] * units(f) / 2)
    result["deductions_eur"] = f["joint_deductions_eur"] + result["special_allowed_eur"] + f["insurance_eur"]
    result["joint_zve_eur"] = max(D(0), result["citizen_income_eur"]
                                  + result["spouse_income_eur"] - result["deductions_eur"])
    return result

def insurance(f):
    # EStG §10(1) nos. 2, 3 and 3a, §10(3),(4). Joint caps before
    # employer subtraction. Premium inputs are net of applicable refunds.
    employer = own = basic = secondary = ceiling = D(0)
    for person in f.get("de_owners", ("citizen", "spouse")):
        owner = person + "_"
        employer += f[owner + "employer_pension_eur"]
        own += f[owner + "own_pension_eur"]
        health = f[owner + "health_eur"]
        excluded = (health * _CONSTANTS["SICK_PAY_REDUCTION"] if f[owner + "sick_pay"] else D(0))
        basic += health - excluded + f[owner + "nursing_eur"]
        secondary += f[owner + "other_insurance_eur"] + excluded
        ceiling += (_CONSTANTS["EMPLOYEE_LIMIT"] if f[owner + "subsidized"]
                    else _CONSTANTS["SELF_PAID_LIMIT"])
    pension = max(D(0), min(_CONSTANTS["RETIREMENT_JOINT"] * units(f) / 2, employer + own) - employer)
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
