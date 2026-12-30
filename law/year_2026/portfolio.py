"""Private-asset lot calculations for German residents and one US filer.
audit_hash: sha256:1b70a78ef3fa37e223789a802b18f446dffc809bb96e8e088c68e3fdc631ba85
"""
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))
OWNERS = ("citizen", "spouse")


def cents(value):
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


# Anlage KAP-INV lines 4–13, separate for each beneficial owner.
FUND_LINES = {f"kap_inv_{kind}_{field}_eur": str(line + offset)
              for line, kind in enumerate(("equity", "mixed", "property", "foreign_property", "other"), 4)
              for field, offset in (("distribution", 0), ("advance", 5))}


# InvStG §§16,18–20. Ordinary private holdings only.
FACTORS = {"equity": _CONSTANTS["EQUITY_EXEMPT"], "mixed": _CONSTANTS["EQUITY_EXEMPT"] / 2,
               "property": _CONSTANTS["PROPERTY_EXEMPT"],
               "foreign_property": _CONSTANTS["FOREIGN_PROPERTY_EXEMPT"], "other": D(0)}
FUND_SALES = {f"kap_inv_{kind}_sale_eur": str(14 + i * 3) for i, kind in enumerate(FACTORS)}


def funds(f):
    # InvStG §§16,18(1)-(4),20(1)-(3). VZ 2026 receives the 2025 advance.
    factors = FACTORS
    detail = {}
    totals = {owner + "_fund_eur": D(0) for owner in OWNERS}
    totals.update({o + "_" + field: D(0) for o in OWNERS for field in FUND_LINES})
    for lot in f["fund_lots"]:
        owner, kind = lot["owner"], lot["class"]
        if kind not in factors or owner not in OWNERS:
            raise ValueError("Confirm private fund owner and classification")
        if owner == "citizen" and lot["us_status"] != "non_pfic":
            raise ValueError("PFIC or unresolved fund status requires separate US review")
        start = lot["opening_2025_eur"]
        paid = lot["distributed_2025_eur"]
        ceiling = lot["closing_2025_eur"] - start + paid
        base = min(start * _CONSTANTS["PRIOR_BASISZINS"] * _CONSTANTS["ADVANCE_FACTOR"], ceiling)
        advance = cents(max(D(0), base - paid) * lot["months_2025"] / 12)
        taxable = cents((advance + lot["distributed_2026_eur"]) * (1 - factors[kind]))
        # ELSTER requests the gross amounts before the Teilfreistellung.
        totals[f"{owner}_kap_inv_{kind}_distribution_eur"] += lot["distributed_2026_eur"]
        totals[f"{owner}_kap_inv_{kind}_advance_eur"] += advance
        totals[owner + "_fund_eur"] += taxable
        detail[lot["id"]] = {**lot, "base_return_eur": base, "exempt_fraction": factors[kind], "advance_eur": advance, "taxable_eur": taxable, "owner": owner}
    return totals | {"fund_detail": detail}


# 2026 Schedule D lines 1b–3 and 8b–10 aggregate paired Form 8949 boxes.
BOX_LINES = dict(zip("ABCDEFGHIJKL", ("1b", "2", "3", "8b", "9", "10") * 2, strict=True))
SCHEDULE_D = {f"schedule_d_{line}_{column}_usd": f"{line} ({column})"
              for line in dict.fromkeys(BOX_LINES.values()) for column in "degh"}


def holding_period(lot):
    # EStG §23(1), IRC §1222. Validate the holding interval once.
    owner, kind = lot["owner"], lot["kind"]
    if owner not in OWNERS or kind not in ("stock", "crypto", "fund"):
        raise ValueError("Only private stock, post-2017 funds and spot crypto lots are supported")
    acquired, sold = date.fromisoformat(lot["acquired"]), date.fromisoformat(lot["sold"])
    if sold.year != 2026 or sold < acquired or acquired.year < 2009:
        raise ValueError("Invalid sale date or pre-2009 lot")
    short = (sold.year, sold.month, sold.day) <= (acquired.year + 1, acquired.month, acquired.day)
    return acquired, short


def german_sale(lot, acquired, short):
    # EStG §§20(2),(4),23(3), InvStG §§19,20.
    owner, kind = lot["owner"], lot["kind"]
    totals = {}
    gain = lot["proceeds_eur"] - lot["basis_eur"] - lot["fees_eur"]
    if kind == "fund":
        # InvStG §§19(1),20. Deduct all gross assessed advances before
        # applying the class exemption, including on a disposal loss.
        category = lot["class"]
        if acquired.year < 2018 or category not in FACTORS:
            raise ValueError("Confirm post-2017 fund and unchanged class")
        if "box" in lot and lot["us_status"] != "non_pfic":
            raise ValueError("PFIC or unresolved fund sale")
        gain -= lot["advances_eur"]
        totals[f"{owner}_kap_inv_{category}_sale_eur"] = gain
        totals[owner + "_fund_sale_eur"] = cents(gain * (1 - FACTORS[category]))
    elif kind == "stock":
        totals[owner + ("_stock_gains_eur" if gain >= 0 else "_stock_losses_eur")] = abs(gain)
    elif short:
        totals[owner + "_crypto_net_eur"] = gain
    return gain, totals


def federal_sale(lot, short):
    # IRC §§1001,1222. Reconcile Form 8949 holding period and box.
    kind = lot["kind"]
    if "box" in lot:
        boxes = ("ABC" if short else "DEF") if kind != "crypto" else ("GHI" if short else "JKL")
        if lot["box"] not in tuple(boxes):
            raise ValueError("US disposition box disagrees with instrument or holding period")
        usd = lot["proceeds_usd"] - lot["basis_usd"] + lot["adjustment_usd"]
        return {"gain_usd": usd, "box": lot["box"]}
    return {}


def disposals(f):
    # EStG §§20(2),(4),(6),23(1),(3); IRC §§1001,1222. Supplied basis
    # includes acquisition costs. Separate EUR and USD ledgers are mandatory.
    rows = {}
    totals = {owner + suffix: D(0) for owner in OWNERS
              for suffix in ("_stock_gains_eur", "_stock_losses_eur", "_crypto_net_eur")}
    totals.update({o + "_" + field: D(0) for o in OWNERS
                   for field in (*FUND_SALES, "fund_sale_eur")})
    for lot in f["sales"]:
        acquired, short = holding_period(lot)
        gain, amounts = german_sale(lot, acquired, short)
        for key, amount in amounts.items():
            totals[key] += amount
        record = {**lot, "gain_eur": gain, "short": short, **federal_sale(lot, short)}
        rows[lot["id"]] = record
    # §20(6) joint stock loss pool. Use own losses first, transfer only
    # excess stock losses to the other spouse's remaining stock gain.
    nets = {o: totals[o + "_stock_gains_eur"] - totals[o + "_stock_losses_eur"]
            - f[o + "_stock_loss_brought_eur"] for o in OWNERS}
    combined = sum(nets.values())
    totals["stock_loss_remaining_eur"] = max(D(0), -combined)
    for o in OWNERS:
        totals[o + "_stock_taxable_eur"] = max(D(0), min(nets[o], combined))
        # §20(6) EStG. Retain the origin of each unabsorbed stock loss
        # after joint offset, including when both spouses have losses.
        totals[o + "_stock_loss_remaining_eur"] = max(D(0), min(-nets[o], -combined))
    # EStG §23(3). Apply the threshold by owner before using assessed
    # losses. Joint assessment offsets remaining private-sale results.
    private = {}
    for o in OWNERS:
        net = totals[o + "_crypto_net_eur"]
        private[o] = (D(0) if 0 < net < _CONSTANTS["PRIVATE_THRESHOLD"] else net) - f[o + "_crypto_loss_brought_eur"]
    pooled = sum(private.values())
    for o in OWNERS:
        totals[o + "_crypto_taxable_eur"] = max(D(0), min(private[o], pooled))
        totals[o + "_crypto_loss_eur"] = max(D(0), min(-private[o], -pooled))
    return totals | sale_totals(rows)


def sale_totals(rows):
    # IRC §§61(a)(3),1001,1222. Form 1116 gross gains before losses.
    totals = dict.fromkeys(SCHEDULE_D, D(0))
    totals.update(positive_sales_usd=D(0), us_short_sales_usd=D(0), us_long_sales_usd=D(0))
    for lot in rows.values():
        if "gain_usd" in lot:
            short, usd = lot["short"], lot["gain_usd"]
            totals["us_short_sales_usd" if short else "us_long_sales_usd"] += usd
            # Form 1116 lines 3d/e, §61(a)(3): gross gains before losses.
            totals["positive_sales_usd"] += max(D(0), usd)
            line = BOX_LINES[lot["box"]]
            for column, amount in zip("degh", (lot["proceeds_usd"], lot["basis_usd"], lot["adjustment_usd"], usd), strict=True):
                totals[f"schedule_d_{line}_{column}_usd"] += amount
    return totals | {"sales_detail": rows}


def us_gains(f):
    # IRC §§1256(a)(3),1211(b),1222,1(h). MFS loss limit. Carryovers
    # are supplied by term and enter before short/long netting.
    contracts = f["contracts_gain_usd"] - f["contracts_loss_usd"]
    term = cents(contracts * _CONSTANTS["CONTRACT_SHORT"])
    short = f["us_short_sales_usd"] + term - f["short_carry_in_usd"]
    long = f["us_long_sales_usd"] + contracts - term - f["long_carry_in_usd"] + f["gain_distributions_usd"]
    net = short + long
    # IRC §1211(b) halves the ordinary deduction for separate filers.
    limit = _CONSTANTS["LOSS_LIMIT"] * (2 if f.get("us_filing", "mfs") in ("single", "mfj") else 1)
    return {"short_loss_entry_usd": -f["short_carry_in_usd"], "long_loss_entry_usd": -f["long_carry_in_usd"],
            "contract_net_usd": contracts, "contract_short_usd": term, "contract_long_usd": contracts - term,
            "short_gain_usd": short, "long_gain_usd": long, "unlimited_gain_usd": net,
            "net_gains_usd": max(net, -limit),
            "preferred_gain_usd": max(D(0), min(long, net))}


def carry(f):
    # IRC §1212(b), Schedule D capital loss carryover worksheet. Reclaim
    # loss not absorbed by positive taxable income before the deduction.
    loss = max(D(0), -f["net_gains_usd"])
    used = min(loss, max(D(0), f["agi_usd"] - f["deduction_usd"] + loss))
    short = f["short_gain_usd"]
    long = f["long_gain_usd"]
    return {"short_forward_usd": max(D(0), -short - max(D(0), long) - used),
            "long_forward_usd": max(D(0), -long - max(D(0), short + used))}
