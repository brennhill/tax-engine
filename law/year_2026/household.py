"""Pure return partitioning and reconciliation for full-year German residents.
audit_hash: sha256:3c29d87cbe624e7466312a6511bff8f2a091fa95916ddc7456c52dfb47fea612
"""
from decimal import Context, Decimal as D, ROUND_HALF_UP, localcontext

from law import filing_2026 as filing
from law.couple_2026 import RULES, FTC, TREATY, estg, irc, rule
from law.treaty import couple_2026 as treaty
from law.usa.year_2026 import foreign_tax_credit as us_foreign_tax_credit
from law.usa.year_2026 import income as us_income
from law.usa.year_2026 import rates as us_rates
from law.usa.year_2026 import settlement as us_settlement
from law.year_2026 import portfolio
from tax_pipeline.core.stages import execute_rule_graph

from .elections import ELECTIONS as ELECTIONS, PEOPLE, groups as groups

STAGES = {r.stage.stage_id: r for r in RULES}
DE_INPUTS = ("joint_deductions_eur", "special_10c_eur", "service_eur", "craft_eur",
             "minijob_eur", "assessment_reference", "assessed_capital_eur", "de_prepayments_eur")
US_INPUTS = ("credit_history", "ftc_method", "amtftc_method", "adjustment_exception",
             "business_basket", "gain_source", "assets_end_usd", "assets_max_usd", "amt_adjustments")
US_SUMS = ("w2_wages_usd", "foreign_wages_usd", "interest_usd", "dividends_usd", "qualified_usd",
           "us_source_investment_usd", "us_source_qualified_usd", "w2_withheld_usd", "broker_withheld_usd",
           "other_withheld_usd", "estimated_usd", "age_blind_count", "eligible_gifts_usd",
           "short_carry_in_usd", "long_carry_in_usd", "contracts_gain_usd", "contracts_loss_usd",
           "gain_distributions_usd", "social_security_wages_usd", "medicare_wages_usd",
           "receipts_usd", "expenses_usd")
US_PERSON = (*US_SUMS, "social_security_system", "coverage_evidence", "treaty_items", "treaty_eligible",
             "branch_deductions_eur", "private_sale_deductions_eur", "foreign_accounts_max_usd",
             "foreign_account_countries", "foreign_trust_event")
DE_PERSON = tuple(dict.fromkeys(
    key.removeprefix("citizen_") for r in RULES for key in r.stage.input_fact_keys
    if key.startswith("citizen_") and not any(key in other.stage.output_keys for other in RULES)
    and key not in ("citizen_is_us_citizen", "citizen_only_us_amounts", "citizen_residence")
))
def german_inputs(f):
    # §§26a,26b EStG. An absent person contributes no facts or allowances.
    members = f["members"]
    if tuple(members) not in groups(f["elections"])[0].values():
        raise ValueError("German assessment group disagrees with elections")
    result = {"de_filing": f["elections"]["german_return"], "de_owners": tuple(members)}
    for owner in PEOPLE:
        for field in DE_PERSON:
            absent = False if field.endswith(("sick_pay", "subsidized", "own_car")) else D(0)
            result[owner + "_" + field] = members[owner]["de"][field] if owner in members else absent
    return result | {k: [row for m in members.values() for row in m[k]] for k in ("sales", "fund_lots")}


def german_treaty(f):
    # DBA-USA Arts 10,11,23(5), EStG §32d(5), Anlage KAP per holder.
    credits = {}
    for owner, member in f["members"].items():
        if "us" in member:
            credits[owner] = treaty.residence(member["us"] | {
                "citizen_abroad_eur": member["de"]["abroad_eur"],
                "capital_before_credit_eur": f["capital_before_credit_eur"]})
    total = sum((v["residence_credit_eur"] for v in credits.values()), D(0))
    if total > f["capital_before_credit_eur"]:
        raise ValueError("Combined treaty credits exceed German tax")
    return {"owner_credits": credits, "capital_exact_eur": f["capital_before_credit_eur"] - total,
            **{o + "_residence_credit_eur": credits[o]["residence_credit_eur"] if o in credits else D(0)
               for o in PEOPLE}}


def ownership(de, owner, member, basket):
    # Treas. Reg. §1.901-2(f)(3). Calculate the second share as residual
    # to avoid allocating a rounding cent twice on separate returns.
    other = "spouse" if owner == "citizen" else "citizen"
    joint = len(de["de_owners"]) == 2
    inputs = {"citizen_income_eur": de[owner + "_income_eur"], "spouse_income_eur": de[other + "_income_eur"],
              "citizen_profit_eur": de[owner + "_profit_eur"], "joint_zve_eur": de["joint_zve_eur"],
              "citizen_crypto_taxable_eur": de[owner + "_crypto_taxable_eur"], "business_basket": basket,
              "reserved_tax_usd": de["owner_credits"][owner]["reserved_tax_usd"],
              **{k: member[k] for k in ("branch_deductions_eur", "private_sale_deductions_eur")}}
    for kind in ("ordinary", "capital"):
        a, b = (de[f"{kind}_{o}_base_eur"] for o in (owner, other))
        amount = de[kind + "_eligible_joint_tax_usd"]
        if joint and owner == "spouse" and a + b:
            amount -= us_rates.cents(amount * b / (a + b))
            # The tax amount is already allocated. Preserve the actual base
            # used for category apportionment below.
        inputs[kind + "_citizen_base_eur"] = a
        inputs[kind + "_spouse_base_eur"] = b
        inputs[kind + "_eligible_joint_tax_usd"] = amount
    return us_foreign_tax_credit.allocation(inputs, allocated=joint and owner == "spouse")


def aggregate(rows, names):
    return {name: sum((row[name] for row in rows), D(0)) for name in names}


def federal_inputs(f):
    # IRC §§1,61,6013(g),904,1401,1411. Combine worldwide amounts only
    # after per-person SE, tax ownership and treaty checks.
    people, records = f["filers"], f["assessments"]
    status, basket = f["elections"]["us_return"], f["business_basket"]
    if tuple(people) not in groups(f["elections"])[1].values():
        raise ValueError("Federal assessment group disagrees with elections")
    results = aggregate(people.values(), US_SUMS)
    businesses, allocated, accounts, credits, sales = {}, {}, {}, {}, {}
    for owner, person in people.items():
        de = records[owner]
        # Schedule C and SE must remain separate for each individual.
        businesses[owner] = us_income.business(person | {"us_filing": status}) | {
            k: person[k] for k in ("receipts_usd", "expenses_usd", "social_security_wages_usd", "coverage_evidence")}
        allocated[owner] = ownership(de, owner, person, basket)
        accounts[owner] = us_settlement.accounts(person | {"us_filing": status,
            "assets_end_usd": f["assets_end_usd"], "assets_max_usd": f["assets_max_usd"]})
        credits[owner] = de["owner_credits"][owner]
        sales.update({k: v for k, v in de["sales_detail"].items() if v["owner"] == owner})
    results.update(portfolio.sale_totals(sales))
    results.update(aggregate(allocated.values(), STAGES["US26-ALLOCATION"].stage.output_keys))
    results.update(aggregate(credits.values(), ("treaty_gross_usd", "source_floor_usd", "residence_credit_usd",
                                               "precredit_usd", "reserved_tax_usd")))
    results.update(aggregate(businesses.values(), ("profit_usd", "se_earnings_usd", "se_social_usd",
                                                   "se_hospital_usd", "se_tax_usd", "se_deduction_usd")))
    # Form 8959 Parts I and IV combine spouses after separate SE wage caps.
    results.update(us_income.medicare(results["medicare_wages_usd"], results["se_earnings_usd"], status))
    countries = sorted({c for p in people.values() for c in p["foreign_account_countries"]})
    required = sorted({c for o, p in people.items() if accounts[o]["fbar_required"]
                       for c in p["foreign_account_countries"]})
    return results | {
        "us_filing": status, "owner_business": businesses, "owner_accounts": accounts,
        "owner_allocation": allocated, "foreign_account_present": bool(countries),
        "fbar_required": bool(required), "fbar_countries": ", ".join(required) if required else "not_applicable",
        "foreign_trust_event": any(p["foreign_trust_event"] for p in people.values()),
        "form8938_required": accounts["citizen" if "citizen" in accounts else "spouse"]["form8938_required"],
        "coverage_position": "individual" if len(people) == 2 else next(iter(businesses.values()))["coverage_position"],
        "treaty_detail": {k: v | {"owner": o} for o, row in credits.items() for k, v in row["treaty_detail"].items()},
        "tax_event_detail": {o: rec["tax_event_detail"] for o, rec in records.items()},
    }


def investment_tax(f):
    # 26 CFR §1.1411-2(a)(2), Form 8960. A §6013(g) election alone
    # does not combine spouses for NIIT.
    e = f["elections"]
    if e["spouse_status"] not in ("nra_election", "continuing_election") or e["niit_joint_election"]:
        values = {k: f[k] for k in ("us_filing", "agi_usd", "investment_usd")}
    elif "citizen" not in f["filers"]:
        values = {"us_filing": "mfs", "agi_usd": D(0), "investment_usd": D(0)}
    else:
        person = f["filers"]["citizen"] | {"us_filing": "mfs"}
        lots = portfolio.sale_totals({k: v for k, v in f["sales_detail"].items() if v["owner"] == "citizen"})
        gains = portfolio.us_gains(person | lots)
        values = person | us_income.income(person | gains | f["owner_business"]["citizen"])
    return us_rates.niit(values) | {"niit_agi_usd": values["agi_usd"], "niit_investment_usd": values["investment_usd"],
                              "niit_joint_elected": e["niit_joint_election"]}


def project_rule(country, owners, married):
    # IRC §6011, EStG §25. Keep each projection tied to its source fact.
    refs, schedules = filing.return_destinations(country, owners, married)

    def project(f):
        entries = {"entry." + k: f[k] for k in refs if k not in schedules}
        for name, (owner, key) in schedules.items():
            entries["entry." + name] = f["owner_business"][owner][key]
        return entries

    inputs = [k for k in refs if k not in schedules] + (["owner_business"] if schedules else [])
    return rule("BRIDGE26-ENTRIES", project,
                " ".join(inputs), " ".join("entry." + k for k in refs), estg(25) | irc(6011),
                "Transfer return-specific values without changing amounts.", destinations=refs)


def german_graph(owners):
    inputs = "de_filing de_owners sales fund_lots " + " ".join(
        o + "_" + field for o in PEOPLE for field in DE_PERSON)
    first = rule("BRIDGE26-HOUSEHOLD", german_inputs, "members elections", inputs,
                 estg(25, 26, "26a", "26b"), "Use only the members of this German assessment.")
    residence = rule("TREATY26-RESIDENCE", german_treaty, "members capital_before_credit_eur",
                     "owner_credits capital_exact_eur citizen_residence_credit_eur spouse_residence_credit_eur",
                     TREATY | estg("32d") | irc(986),
                     "Limit US source credit per payment and German resident owner. Reconcile EUR and USD before KAP line 43.")
    selected = tuple(residence if key == "TREATY26-RESIDENCE" else stage
                     for key, stage in STAGES.items() if key.startswith("DE26-")
                     or key in ("BRIDGE26-DISPOSALS", "TREATY26-RESIDENCE", "US26-TAX-EVENTS"))
    return first, *selected, project_rule("DE", owners, len(owners) == 2)


def federal_graph(owners, married):
    niit = rule("US26-NIIT", investment_tax,
                "elections filers sales_detail owner_business agi_usd investment_usd us_filing",
                "niit_usd niit_agi_usd niit_investment_usd niit_joint_elected",
                irc(1411, 6013) | {"Form 8960": "https://www.irs.gov/instructions/i8960"},
                "Use the NIIT election to select taxpayers and apply 3.8% to the smaller of NII and excess MAGI.")
    selected = tuple(niit if key == "US26-NIIT" else stage for key, stage in STAGES.items()
                     if (key.startswith("US26-") and key not in (
                         "US26-ALLOCATION", "US26-TAX-EVENTS", "US26-BUSINESS", "US26-ACCOUNTS"))
                     or key in ("TREATY26-RESOURCING", "TREATY26-DISCLOSURE"))
    produced = tuple(dict.fromkeys((
        *US_SUMS, *portfolio.SCHEDULE_D, "positive_sales_usd", "us_short_sales_usd", "us_long_sales_usd",
        "sales_detail", *STAGES["US26-ALLOCATION"].stage.output_keys, *STAGES["US26-BUSINESS"].stage.output_keys,
        *STAGES["US26-ACCOUNTS"].stage.output_keys, "foreign_trust_event", "owner_business", "owner_allocation",
        "owner_accounts", "us_filing", "tax_event_detail", "treaty_detail", "treaty_gross_usd",
        "source_floor_usd", "residence_credit_usd", "precredit_usd", "reserved_tax_usd")))
    sources = TREATY | FTC | irc(61, 904, 6013, 1401, 3101) | {
        "IRS §6013(g) election": "https://www.irs.gov/individuals/international-taxpayers/nonresident-spouse"}
    for name in ("ALLOCATION", "BUSINESS", "ACCOUNTS"):
        stage = STAGES["US26-" + name].stage
        sources.update(zip(stage.legal_refs, stage.authority_urls, strict=True))
    first = rule("BRIDGE26-FEDERAL", federal_inputs,
                 "elections filers assessments business_basket assets_end_usd assets_max_usd",
                 " ".join(produced), sources,
                 "Allocate German tax by owner and category, compute each SE wage cap, then combine only this return's "
                 "income and payments. Apply the Medicare threshold once. FBAR stays individual.")
    return first, *selected, project_rule("US", owners, married)


def execute(data):
    with localcontext(Context(prec=38, rounding=ROUND_HALF_UP)):
        return _execute(data)


def _execute(data):
    e = data["elections"]
    german, federal = groups(e)
    results, assessments = {}, {}
    for key, owners in german.items():
        members = {o: data["members"][o] for o in owners}
        facts = data["de_returns"][key] | {"members": members, "elections": e}
        execution = execute_rule_graph(facts, german_graph(owners))
        results["DE-" + key] = execution
        out = execution.final_facts
        # 26 CFR §1.901-2(f)(3). One reviewed allocation for both filers.
        bases = (facts["ordinary_citizen_base_eur"], facts["ordinary_spouse_base_eur"]) if len(owners) == 2 else tuple(
            out["joint_zve_eur"] if o in owners else D(0) for o in PEOPLE)
        if sum(bases) != out["joint_zve_eur"] or any(
                amount > out[o + "_income_eur"] for o, amount in zip(PEOPLE, bases, strict=True)):
            raise ValueError("Reconcile German taxable bases to each owner's income")
        for owner in owners:
            assessments[owner] = {k: out[k] for k in (
                "de_owners", "joint_zve_eur", "owner_credits", "sales_detail", "tax_event_detail",
                "ordinary_eligible_joint_tax_usd", "capital_eligible_joint_tax_usd",
                "capital_citizen_base_eur", "capital_spouse_base_eur", "citizen_income_eur", "spouse_income_eur",
                "citizen_profit_eur", "spouse_profit_eur", "citizen_crypto_taxable_eur", "spouse_crypto_taxable_eur"
            )} | {"ordinary_citizen_base_eur": bases[0], "ordinary_spouse_base_eur": bases[1]}
    for key, owners in federal.items():
        facts = data["us_returns"][key] | {
            "elections": e, "filers": {o: data["members"][o]["us"] for o in owners},
            "assessments": {o: assessments[o] for o in owners}}
        if any(facts["ftc_method"] != data["de_returns"]["joint" if "joint" in german else o]["ftc_method"]
               for o in owners):
            raise ValueError("Use the documented foreign tax method for each allocated event")
        results["US-" + key] = execute_rule_graph(facts, federal_graph(owners, e["us_return"] != "single"))
    return results
