"""2026 input schemas and conversion shared by both workspace formats."""
import json
import re
from copy import deepcopy
from datetime import date
from decimal import Decimal

from law.couple_2026 import POSTURE, RULES
from law.usa.year_2026.foreign_tax_credit import POOLS

PRODUCED = {k for rule in RULES for k in rule.stage.output_keys}
INPUTS = tuple(dict.fromkeys(k for r in RULES for k in r.stage.input_fact_keys if k not in PRODUCED))


def template():
    return {key: None for key in INPUTS} | POSTURE | {
        "credit_history": {k: {"adjusted": {}, "carryback": None} for k in POOLS},
        "scope_reviewed": False, "foreign_custody_confirmed": None, "coverage_evidence": "", "assessment_reference": "", "assessed_capital_eur": "0",
        "amt_adjustments": [], "foreign_tax_events": [], "fund_lots": [], "sales": [], "treaty_items": [], "treaty_eligible": False, "spouse_identifier": "NRA",
    }


def unique(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate return field")
    return values


def money(key, value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,2})?", value):
        raise ValueError(f"{key} requires a nonnegative decimal string, including explicit zeros")
    return Decimal(value)


def parse(text):
    return typed(json.loads(text, object_pairs_hook=unique))


def exchange_rate(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,10})?", value) or Decimal(value) <= 0:
        raise ValueError("Supply the documented positive USD per EUR rate under IRC §986")
    return Decimal(value)


def supporting_rows(group, rows):
    fields = ({"kind", "date", "eligible_eur", "usd_per_eur"} if group == "foreign_tax_events"
              else {"source", "amount_usd", "affects_agi", "line"})
    if not isinstance(rows, list):
        raise ValueError(f"Expected a list for {group}")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != fields | {"id", "evidence"}
                or any(not isinstance(row[k], str) or not row[k].strip() for k in row if k != "affects_agi")
                or row["id"] in seen):
            raise ValueError(f"Expected unique IDs, evidence and {sorted(fields)} in {group}")
        seen.add(row["id"])
        if group == "foreign_tax_events":
            if row["kind"] not in ("ordinary", "capital") or date.fromisoformat(row["date"]).year != 2026:
                raise ValueError("Document ordinary or capital German taxes for 2026")
            row["date"] = date.fromisoformat(row["date"]).isoformat()
            row["eligible_eur"] = money("eligible_eur", row["eligible_eur"])
            row["usd_per_eur"] = exchange_rate(row["usd_per_eur"])
        else:
            if (row["source"] not in ("US", "general", "branch", "passive")
                    or type(row["affects_agi"]) is not bool):
                raise ValueError("Confirm AMT source and AGI treatment")
            value = row["amount_usd"]
            row["amount_usd"] = money("amount_usd", value.removeprefix("-")) * (-1 if value.startswith("-") else 1)


def typed(facts):
    if not isinstance(facts, dict) or set(facts) != set(INPUTS):
        raise ValueError("Expected exactly the fields in the 2026 template"
                         + (f", check {sorted(set(INPUTS) ^ facts.keys())}" if isinstance(facts, dict) else ""))
    return convert(facts)


def convert(facts, *, us_owners=("citizen",)):
    """Convert a schema-checked copy, never the caller's document."""
    facts = deepcopy(facts)
    convert_fields(facts)
    convert_treaty(facts)
    convert_lots(facts, us_owners)
    return facts


def convert_history(history):
    if not isinstance(history, dict) or set(history) != set(POOLS):
        raise ValueError("Confirm regular and AMT credit histories")
    for pool, row in history.items():
        if (not isinstance(row, dict) or set(row) != {"adjusted", "carryback"}
                or not isinstance(row["adjusted"], dict)
                or set(row["adjusted"]) - {str(y) for y in range(2016, 2026)}):
            raise ValueError(f"Expected adjusted 2016–2025 credits and carryback for {pool}")
        row["adjusted"] = {y: money(pool, v) for y, v in row["adjusted"].items()}
        row["carryback"] = money(pool, row["carryback"])


def convert_fields(facts):
    for key in facts:
        if key in ("foreign_tax_events", "amt_adjustments"):
            supporting_rows(key, facts[key])
        elif key == "credit_history":
            convert_history(facts[key])
        elif key == "foreign_account_countries":
            validate_countries(facts[key])
        elif key.endswith(("_eur", "_usd")):
            facts[key] = money(key, facts[key])
        else:
            validate_scalar(key, facts[key])
    if "spouse_name" in facts and (not facts["spouse_name"].strip() or not re.fullmatch(r"NRA|[0-9]{9}|[0-9]{3}-[0-9]{2}-[0-9]{4}", facts["spouse_identifier"])):
        raise ValueError("Enter spouse name and identifier, or NRA where eligible")


def validate_countries(countries: list[str]):
    if (not isinstance(countries, list)
            or any(not isinstance(c, str) or not c.strip() or any(ch in c for ch in "|\r\n") for c in countries)
            or len(countries) != len(set(countries))):
        raise ValueError("List unique foreign account countries")


def validate_scalar(key: str, value):
    if key in ("foreign_trust_event", "adjustment_exception"):
        if type(value) is not bool:
            raise ValueError(f"Confirm {key} as a boolean")
    elif key == "age_blind_count":
        if type(value) is not int:
            raise ValueError("Confirm age and blindness count")
    elif key in ("sick_pay", "subsidized", "own_car") or key.endswith(("_sick_pay", "_subsidized", "_own_car")):
        if type(value) is not bool:
            raise ValueError(f"{key} must be a boolean")
    elif key.endswith(("_days", "_km")):
        if type(value) is not int or not 0 <= value <= 9999:
            raise ValueError(f"{key} must be a nonnegative whole number up to 9999")
    elif (key not in POSTURE and key not in ("treaty_items", "treaty_eligible", "fund_lots", "sales")
          and (not isinstance(value, str) or any(c in value for c in "\n\r|"))):
        raise ValueError(f"{key} requires single-line text")


def convert_treaty(facts):
    if "treaty_items" in facts and (not isinstance(facts["treaty_items"], list) or type(facts["treaty_eligible"]) is not bool):
        raise ValueError("Review treaty eligibility and items")
    amounts = ("gross_eur", "gross_usd", "nonrefundable_us_tax_eur", "german_precredit_usd")
    ids = set()
    for item in facts.get("treaty_items", ()):
        if (not isinstance(item, dict) or set(item) != {"id", "kind", "payer", "usd_per_eur", *amounts}
                or not isinstance(item["id"], str) or not item["id"].strip() or item["id"] in ids):
            raise ValueError("Each treaty item needs a unique ID, kind and all amounts")
        ids.add(item["id"])
        if not isinstance(item["payer"], str) or not item["payer"].strip():
            raise ValueError("Treaty item needs payer details")
        item["usd_per_eur"] = exchange_rate(item["usd_per_eur"])
        for key in amounts:
            item[key] = money(key, item[key])


def convert_lots(facts, us_owners):
    for group in ("sales", "fund_lots"):
        if group not in facts:
            continue
        if not isinstance(facts[group], list):
            raise ValueError(f"{group} must be a list")
        ids = set()
        for row in facts[group]:
            if not isinstance(row, dict):
                raise ValueError(f"Expected object in {group}")
            fields = lot_fields(group, row, us_owners)
            if set(row) != fields or any(not isinstance(row[k], str) for k in fields - {"months_2025"}):
                raise ValueError(f"Expected {group} fields {sorted(fields)}")
            if not row["id"].strip() or row["id"] in ids:
                raise ValueError(f"Repeated or empty ID in {group}")
            ids.add(row["id"])
            for key in fields:
                if key == "adjustment_usd":
                    amount = money(key, row[key].removeprefix("-"))
                    if amount and not row["adjustment_code"].strip():
                        raise ValueError("Specify a US disposition adjustment code")
                    row[key] = -amount if row[key].startswith("-") else amount
                elif key.endswith(("_eur", "_usd")):
                    row[key] = money(key, row[key])


def lot_fields(group, row, us_owners):
    if group == "sales":
        fields = {"id", "owner", "kind", "acquired", "sold", "proceeds_eur", "basis_eur", "fees_eur"}
        if row.get("kind") == "fund":
            fields.update({"class", "advances_eur", "us_status"})
        if row.get("owner") in us_owners:
            fields.update({"box", "proceeds_usd", "basis_usd", "adjustment_usd", "adjustment_code"})
    else:
        fields = {"id", "owner", "class", "us_status", "opening_2025_eur", "closing_2025_eur",
                  "distributed_2025_eur", "distributed_2026_eur", "months_2025"}
        months = row.get("months_2025")
        if type(months) is not int or not 0 <= months <= 12:
            raise ValueError("Confirm advance holding months from 0 to 12")
    return fields
