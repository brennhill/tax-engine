"""TY 2026 entry destinations. Each value is projected by a declared rule.
audit_hash: sha256:650a50ed1b648284f2f0102abf4840ba69acafbbedb3a52720afb4d54fcafd5d
"""
from tax_pipeline.core.stages import FormLineRef
from law.usa.year_2026.amt import AMT_LINES
from law.year_2026.portfolio import SCHEDULE_D, FUND_LINES, FUND_SALES

ELSTER = "https://www.elster.de/eportal/helpGlobal?themaGlobal=help_est_ufa_10_2026"
IRS = "https://www.irs.gov/pub/irs-pdf/"

# 2026 ELSTER instructions and final IRS forms. Each destination identifies
# a taxpayer and form. Multiple lines may consume the same graph output.
FORMS = {
    "DE Anlage Haushaltsnahe Aufwendungen": (ELSTER, {
        "Minijob": "minijob_eur", "Dienstleistungen": "service_eur", "Handwerker": "craft_eur"}),
    "DE ESt 1 A": (ELSTER, {"19": "de_filing"}),
    "DE Anlage KAP citizen": (ELSTER, {"7": "citizen_bank_eur", "16": "citizen_foreign_report_eur",
                                       "43": "residence_credit_eur"}),
    "DE Anlage KAP spouse": (ELSTER, {"7": "spouse_bank_eur", "16": "spouse_foreign_report_eur"}),
    "US Form 1040": ("f1040", {
        "Filing status": "us_filing", "Spouse": "spouse_name", "Spouse identifier": "spouse_identifier",
        "1a": "w2_wages_usd", "1h": "foreign_wages_usd", "1z": "wages_usd", "2b": "interest_usd",
        "3a": "qualified_usd", "3b": "dividends_usd", "7a": "net_gains_usd", "8": "profit_usd",
        "9": "total_income_usd", "10": "se_deduction_usd", "11a": "agi_usd", "11b": "agi_usd",
        "12e": "standard_usd", "12f": "charity_usd", "14": "deduction_usd", "15": "taxable_usd", "16": "regular_tax_usd",
        "17": "amt_due_usd", "18": "income_tax_usd", "20": "ftc_usd", "21": "ftc_usd",
        "22": "net_income_tax_usd", "23": "other_tax_usd", "24a": "total_tax_usd",
        "24c": "total_tax_usd", "25a": "w2_withheld_usd", "25b": "broker_withheld_usd",
        "25c": "other_withheld_usd", "25d": "withheld_usd", "26": "estimated_usd",
        "33": "paid_usd", "34": "us_refund_usd", "37": "us_due_usd",
    }),
    "US Schedule 1": ("f1040s1", {"3": "profit_usd", "10": "profit_usd",
                                  "15": "se_deduction_usd", "26": "se_deduction_usd"}),
    "US Schedule 2": ("f1040s2", {"2": "amt_due_usd", "3": "amt_due_usd", "4": "se_tax_usd",
                                  "6": "niit_usd", "11": "se_medicare_extra_usd",
                                  "17b": "wage_medicare_extra_usd", "21": "other_tax_usd"}),
    "US Schedule 3": ("f1040s3", {"1": "ftc_usd", "8": "ftc_usd"}),
    "US Schedule B": ("f1040sb", {"4": "interest_usd", "6": "dividends_usd",
                                   "7a · account or signature authority": "foreign_account_present",
                                   "7a · FBAR required": "fbar_required", "7b": "fbar_countries",
                                   "8": "foreign_trust_event"}),
    "US Schedule C": ("f1040sc", {"1": "receipts_usd", "7": "receipts_usd",
                                   "28": "expenses_usd", "31": "profit_usd"}),
    "US Schedule D": ("f1040sd", {**{line: key for key, line in SCHEDULE_D.items()}, "4": "contract_short_usd", "6": "short_loss_entry_usd",
                                   "7": "short_gain_usd", "11": "contract_long_usd", "13": "gain_distributions_usd",
                                   "14": "long_loss_entry_usd", "15": "long_gain_usd", "16": "unlimited_gain_usd"}),
    "US Schedule SE": ("f1040sse", {"2": "profit_usd", "6": "se_earnings_usd", "8a": "social_security_wages_usd",
                                     "10": "se_social_usd", "11": "se_hospital_usd",
                                     "12": "se_tax_usd", "13": "se_deduction_usd"}),
    "US Form 6781": ("f6781", {"7": "contract_net_usd", "8": "contract_short_usd", "9": "contract_long_usd"}),
    "US Form 6251": ("f6251", {"1a": "deduction_usd", "1b": "amt_initial_usd", "2a": "standard_usd",
                               **{line: f"amt_line_{line}_usd" for line in AMT_LINES},
                               "4": "amti_usd", "5": "amt_exemption_usd", "6": "amt_base_usd",
                               "7": "amt_before_credit_usd", "8": "amt_ftc_usd", "9": "tentative_usd",
                               "10": "regular_net_usd", "11": "amt_due_usd", "17": "amt_ordinary_usd",
                               "23": "amt_zero_gain_usd", "30": "amt_middle_gain_usd"}),
    "US Form 8959": ("f8959", {"7": "wage_medicare_extra_usd", "18": "se_medicare_extra_usd"}),
    "US Form 8960": ("f8960", {"12": "investment_usd", "13": "agi_usd", "17": "niit_usd"}),
    "US Form 8938 review": ("https://www.irs.gov/instructions/i8938", {"Required": "form8938_required"}),
    "US FinCEN 114 review": ("https://www.fincen.gov/report-foreign-bank-and-financial-accounts",
                             {"Required": "fbar_required"}),
}
for owner in ("citizen", "spouse"):
    FORMS[f"DE Anlage KAP-INV {owner}"] = (ELSTER, {
        line: owner + "_" + key for key, line in (FUND_LINES | FUND_SALES).items()})
    FORMS[f"DE Anlage KAP {owner}"][1].update({
        "13": owner + "_saver_used_eur", "17": owner + "_stock_gains_eur", "19": owner + "_stock_losses_eur",
        "39": owner + "_bank_tax_eur", "41": owner + "_bank_soli_eur"})
    FORMS[f"DE Anlage N {owner}"] = (ELSTER, {
        "5": owner + "_wages_eur", "Lohnsteuer": owner + "_wage_tax_eur",
        "Solidaritätszuschlag": owner + "_wage_soli_eur",
        "Werbungskosten · Nachweis": owner + "_work_expenses_eur"})
    FORMS[f"DE Anlage Vorsorgeaufwand {owner}"] = (ELSTER, {
        "Arbeitgeberanteil Rentenversicherung": owner + "_employer_pension_eur",
        "Eigene Altersvorsorge": owner + "_own_pension_eur",
        "Krankenversicherung": owner + "_health_eur", "Pflegeversicherung": owner + "_nursing_eur",
        "Weitere Versicherungen": owner + "_other_insurance_eur"})
    FORMS[f"DE Anlage SO {owner}"] = (ELSTER, {"Kryptowerte 44–49 · Saldo": owner + "_crypto_net_eur"})
    FORMS[f"DE Anlage S {owner}"] = (ELSTER, {"Gewinn": owner + "_profit_eur"})
    FORMS[f"DE Anlage EÜR {owner}"] = (ELSTER, {
        "Betriebseinnahmen": owner + "_receipts_eur", "Betriebsausgaben": owner + "_business_expenses_eur",
        "Gewinn": owner + "_profit_eur"})
for prefix, label, tax in (("", "", "regular_tax_usd"), ("amt_", "AMT ", "amt_before_credit_usd")):
    for basket in ("general", "branch", "passive"):
        FORMS[f"US {label}Form 1116 Schedule B {basket}"] = ("f1116sb", {
            f"{line} (xiv)": f"{prefix}{basket}_sb_{line}_usd" for line in "345678"})
        FORMS[f"US {label}Form 1116 {basket}"] = ("f1116", {
            "9": prefix + basket + "_current_usd", "10": prefix + basket + "_carry_usd",
            "11": prefix + basket + "_pool_usd", "14": prefix + basket + "_available_usd", "15": prefix + basket + "_before_loss_usd",
            "16": prefix + basket + "_domestic_loss_usd", "17": prefix + basket + "_foreign_usd",
            "18": prefix + "worldwide_usd", "20": tax, "21": prefix + basket + "_limit_usd",
            "24": prefix + basket + "_allowed_usd"})
        if not prefix:
            FORMS[f"US {label}Form 1116 {basket}"][1].update({
                "3a": "standard_usd", "3c": "standard_usd", "3d": basket + "_gross_usd",
                "3e": "all_gross_usd", "3f": basket + "_gross_fraction", "3g": basket + "_standard_share_usd"})
    # IRS Publication 514 additional credit worksheet, step III.
    FORMS[f"US {label}Form 1116 passive"][1].update({
        "12": prefix + "worksheet_credit_usd"})
    FORMS[f"US {label}Publication 514 passive worksheet"] = ("https://www.irs.gov/publications/p514", {
        "8B": "treaty_gross_usd", "9": tax, "10": prefix + "agi_usd", "12": prefix + "attributable_usd",
        "16": "source_floor_usd", "17": "precredit_usd", "18": "residence_credit_usd",
        "19": prefix + "treaty_limit_usd", "20b": "protected_usd", "20c": "residual_usd",
        "21": prefix + "worksheet_credit_usd"})
    FORMS[f"US {label}Form 1116 summary"] = ("f1116", {
        "26": prefix + "branch_allowed_usd", "27": prefix + "passive_allowed_usd",
        "28": prefix + "general_allowed_usd", "32": prefix + "combined_credit_usd",
        "33": prefix + "ftc_usd", "35": prefix + "ftc_usd"})


def destinations():
    result = {}
    for form, (source, lines) in FORMS.items():
        url = source if source.startswith("https:") else IRS + source + ".pdf"
        for line, key in lines.items():
            result.setdefault(key, []).append(FormLineRef(form, line, url))
    return {key: tuple(refs) for key, refs in result.items()}


REFS = destinations()


def project(f):
    # EStG §§25, 26b, 46 and IRC §§6011, 6012. Preserve amounts from
    # audited source facts and calculations. Renderers do no arithmetic.
    return {"entry." + key: f[key] for key in REFS}


def return_destinations(country, owners, married):
    # IRC §6011, EStG §25. Select only destinations for this assessment.
    refs = {key: tuple(ref for ref in dest if ref.form.startswith(country + " "))
            for key, dest in REFS.items()}
    refs = {k: v for k, v in refs.items() if v and not (
        country == "DE" and any(k.startswith(o + "_") and o not in owners for o in ("citizen", "spouse"))
        or country == "US" and not married and k in ("spouse_name", "spouse_identifier"))}
    if country == "DE":
        refs.pop("residence_credit_eur", None)
        for owner in owners:
            refs[owner + "_residence_credit_eur"] = (FormLineRef("DE Anlage KAP " + owner, "43", ELSTER),)
        return refs, {}
    return federal_destinations(refs, owners)


def federal_destinations(destinations_by_key, owners):
    # IRC §§1411,1401. NIIT and owner-specific business schedules.
    refs = dict(destinations_by_key)
    for source, target in (("agi_usd", "niit_agi_usd"), ("investment_usd", "niit_investment_usd")):
        refs[target] = tuple(r for r in refs[source] if r.form == "US Form 8960")
        refs[source] = tuple(r for r in refs[source] if r.form != "US Form 8960")
    refs = {k: v for k, v in refs.items() if v}
    schedules = {}
    if len(owners) == 2:
        for key, destinations in list(refs.items()):
            remaining = []
            for ref in destinations:
                if ref.form in ("US Schedule C", "US Schedule SE"):
                    for owner in owners:
                        name = owner + "_" + key
                        schedules[name] = (owner, key)
                        refs[name] = (*refs.get(name, ()), FormLineRef(ref.form + " " + owner, ref.line, ref.url))
                else:
                    remaining.append(ref)
            refs[key] = tuple(remaining)
        refs = {k: v for k, v in refs.items() if v}

    return refs, schedules
