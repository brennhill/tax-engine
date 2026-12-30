"""Schema and evidence boundary for per-owner 2026 inputs."""
import argparse
import json
from copy import deepcopy

from law.year_2026 import household as law
from tax_pipeline.y2026.evidence import KEYS, attachments_for, resolve
from tax_pipeline.y2026.inputs import convert, template


def layout(elections):
    german, federal = law.groups(elections)
    us_owners = {o for group in federal.values() for o in group}
    sample = template()

    def fields(keys):
        return {key: deepcopy(sample.get(key)) for key in keys}

    def member(owner):
        personal = {"de": fields(law.DE_PERSON), "fund_lots": [], "sales": []}
        if owner in us_owners:
            personal["us"] = fields(law.US_PERSON)
        return personal

    def german_return(key):
        inputs = fields((*law.DE_INPUTS, "foreign_tax_events", "ftc_method"))
        if key == "joint":
            inputs.update(fields(("ordinary_citizen_base_eur", "ordinary_spouse_base_eur")))
        return inputs

    def federal_return():
        inputs = fields(law.US_INPUTS)
        if elections["us_return"] != "single":
            inputs.update(spouse_name=None, spouse_identifier="NRA" if elections["spouse_status"] == "nra" else None)
        return inputs

    return {"elections": dict(elections), "members": {o: member(o) for group in german.values() for o in group},
            "de_returns": {key: german_return(key) for key in german},
            "us_returns": {key: federal_return() for key in federal}}


def household_template(germany, usa, spouse):
    e = dict(tax_year=2026, german_return=germany, us_return=usa, spouse_status=spouse,
             scope_reviewed=True, full_year_abroad=True, joint_assessment_eligible=spouse != "none",
             foreign_custody_confirmed=True, niit_joint_election=False)
    data = layout(e)
    data["elections"].update(scope_reviewed=False, full_year_abroad=None, foreign_custody_confirmed=None)
    if spouse in ("nra_election", "continuing_election") and usa == "mfj":
        data["elections"]["niit_joint_election"] = None
    return data


def exact(value, keys, label):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError(f"Check {label} fields against the 2026 household template")


def validate_shape(data):
    exact(data, ("elections", "members", "de_returns", "us_returns"), "household")
    exact(data["elections"], law.ELECTIONS, "elections")
    expected = layout(data["elections"])
    for section in ("members", "de_returns", "us_returns"):
        exact(data[section], expected[section], section)
        for key, fields in expected[section].items():
            record = data[section][key]
            exact(record, fields, key)
            if section == "members":
                for country in ("de", "us"):
                    if country in fields:
                        exact(record[country], fields[country], country)


def convert_member(owner, row, elections, us_owners):
    lots = convert({k: row[k] for k in ("sales", "fund_lots")}, us_owners=us_owners)
    for lot in lots["sales"] + lots["fund_lots"]:
        if lot["owner"] != owner or (owner in us_owners and lot.get("us_status", "non_pfic") != "non_pfic"):
            raise ValueError("Check owner and PFIC status")
    person = lots | {"de": convert(row["de"])}
    if "us" in row:
        person["us"] = convert(row["us"])
        if not 0 <= person["us"]["age_blind_count"] <= 2:
            raise ValueError("Check personal age and blindness qualifications")
        if owner == "spouse" and elections["spouse_status"] != "us" and person["us"]["social_security_system"] == "US":
            raise ValueError("Review nonresident spouse self-employment coverage separately")
    return person


def typed_household(data):
    validate_shape(data)
    elections = data["elections"]
    us_owners = tuple(o for o, m in data["members"].items() if "us" in m)
    members = {}
    seen = set()
    for owner in law.PEOPLE:
        if owner not in data["members"]:
            continue
        row = data["members"][owner]
        person = convert_member(owner, row, elections, us_owners)
        for group in ("sales", "fund_lots", "treaty_items"):
            for item in person.get(group, person.get("us", {}).get(group, [])):
                identity = (group, item["id"])
                if identity in seen:
                    raise ValueError(f"Repeated household {group} ID")
                seen.add(identity)
        members[owner] = person
    returns = {section: {k: convert(v) for k, v in data[section].items()} for section in ("de_returns", "us_returns")}
    for row in returns["us_returns"].values():
        if row.get("spouse_identifier") == "NRA" and elections["spouse_status"] != "nra":
            raise ValueError("Enter spouse TIN for a US filer or elected spouse")
    return {"elections": dict(elections), "members": members} | returns


def prepare(paths, raw, persist):
    data = deepcopy(raw)
    bindings = {"reviewed_documents": data.pop("reviewed_documents", {})}
    validate_shape(data)
    targets = {}
    for owner, member in data["members"].items():
        for country in ("de", "us"):
            for field, value in member.get(country, {}).items():
                name = owner + "_" + field
                if isinstance(value, dict) and (name in KEYS or field in KEYS):
                    bindings[name] = value
                    targets[name] = (member[country], field)
    evidence = resolve(paths, bindings, persist=persist)
    for name, (record, field) in targets.items():
        record[field] = bindings[name]
    typed = typed_household(data)
    records = [*typed["de_returns"].values(), *typed["us_returns"].values(),
               *(m["us"] for m in typed["members"].values() if "us" in m)]
    evidence["attachments"] = attachments_for(paths, records)
    return typed, evidence


def main():
    parser = argparse.ArgumentParser(description="Print an unreviewed 2026 household JSON template")
    parser.add_argument("germany", choices=("single", "married_joint", "married_separate"))
    parser.add_argument("usa", choices=("single", "mfj", "mfs"))
    parser.add_argument("spouse", choices=("none", "us", "nra", "nra_election", "continuing_election"))
    args = parser.parse_args()
    print(json.dumps(household_template(args.germany, args.usa, args.spouse), indent=2))


if __name__ == "__main__":
    main()
