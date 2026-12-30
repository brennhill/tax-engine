"""2026 US settlement.
audit_hash: sha256:8b3a90e63bdac7ebad04e051c5a82689c4a6ac7662cdd2b183ebdd4c555bff80
"""
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants
from .rates import schedule

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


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
    scale = schedule(f.get("us_filing", "mfs")).scale
    required = f["foreign_accounts_max_usd"] > _CONSTANTS["FBAR_MAX"]
    return {"foreign_account_present": bool(countries), "fbar_required": required,
            "fbar_countries": ", ".join(countries) if required else "not_applicable",
            "form8938_required": (f["assets_end_usd"] > _CONSTANTS["ASSET_END"] * scale
                                  or f["assets_max_usd"] > _CONSTANTS["ASSET_MAX"] * scale)}
