"""Independent 2026 statutory checkpoints and return reconciliations.
audit_hash: sha256:90f7e6143d1957697ec193f58a86825baa284ff6eaf4a9705b46cdee996572a4
"""
from decimal import Decimal as D, ROUND_DOWN

from law.germany.year_2026 import tariff as de_tariff
from law.usa.year_2026 import foreign_tax_credit as us_foreign_tax_credit
from law.usa.year_2026 import rates as us_rates


def review(execution):
    facts = execution.final_facts
    checks = []

    def check(label, actual, expected, authority):
        if actual != expected:
            raise ValueError(f"2026 statutory review failed: {label}: {actual} != {expected} ({authority})")
        checks.append({"check": label, "observed": actual, "expected": expected, "authority": authority})

    for r in execution.rules:
        if not r.stage.legal_refs or not all(url.startswith("https://") for url in r.stage.authority_urls):
            raise ValueError(f"Missing official citation on {r.stage.stage_id}")
    if "de_filing" in facts:
        # EStG §32a(1),(5). Independent schedule examples at the exemption and upper rate.
        tariff = "https://www.gesetze-im-internet.de/estg/__32a.html"
        count = 2 if facts["de_filing"] == "married_joint" else 1
        for base, expected in ((12348, 0), (60000, 14233), (100000, 30864), (300000, 115529)):
            result = de_tariff.splitting(dict(de_filing=facts["de_filing"], joint_zve_eur=D(base * count),
                                       service_eur=D(0), craft_eur=D(0), minijob_eur=D(0)))
            check(f"§32a at EUR {base} per unit", result["ordinary_tax_eur"], expected * count, tariff)
        check("German taxable income", facts["joint_zve_eur"],
              max(D(0), facts["citizen_income_eur"] + facts["spouse_income_eur"] - facts["deductions_eur"]),
              "https://www.gesetze-im-internet.de/estg/__2.html")
        # EStG §§20(9),32d(1) and SolzG §§3,4.
        capital = max(D(0), facts["citizen_capital_eur"] + facts["spouse_capital_eur"] - count * 1000)
        check("§32d gross tax", facts["capital_before_credit_eur"], capital / 4,
              "https://www.gesetze-im-internet.de/estg/__32d.html")
        tax = facts["ordinary_tax_eur"]
        relief = min(tax * D(".055"), max(D(0), tax - 20350 * count) * D(".119"))
        check("Solidarity surcharge", facts["soli_eur"],
              (relief + facts["capital_tax_eur"] * D(".055")).quantize(D(".01"), rounding=ROUND_DOWN),
              "https://www.gesetze-im-internet.de/solzg_1995/__4.html")
        if facts["de_settlement_status"].startswith("not_applicable"):
            check("Pending assessment", (facts["de_due_eur"], facts["de_refund_eur"]),
                  ("not_applicable", "not_applicable"), "https://www.gesetze-im-internet.de/estg/__36.html")
        else:
            check("German settlement", facts["de_due_eur"] - facts["de_refund_eur"],
                  tax + facts["capital_tax_eur"] + facts["soli_eur"] - facts["de_paid_eur"],
                  "https://www.gesetze-im-internet.de/estg/__36.html")
    if "us_filing" in facts:
        # IRC §§1,63,170(p). Rev. Proc. 2025-32 §4.01 Tables 1,3,4.
        rp = "https://www.irs.gov/pub/irs-drop/rp-25-32.pdf"
        status = facts["us_filing"]
        joint = status == "mfj"
        amount, expected = ((768700, D("206583.50")) if joint else
                            (640600, D("192979.25")) if status == "single" else (384350, D("103291.75")))
        check("§1 top breakpoint", us_rates.rates(D(amount), status), expected, rp)
        check("§63 standard deduction", facts["standard_usd"], (32200 if joint else 16100)
              + facts["age_blind_count"] * (2050 if status == "single" else 1650), rp)
        check("§170(p) eligible gifts", facts["charity_usd"],
              min(facts["eligible_gifts_usd"], 2000 if joint else 1000), "https://www.irs.gov/taxtopics/tc506")
        # IRC §§55,59,904. Reconcile category limits and the additional credit independently.
        for prefix, before in (("", "regular_tax_usd"), ("amt_", "amt_before_credit_usd")):
            allowed = sum(min(facts[prefix + k + "_limit_usd"], facts[prefix + k + "_available_usd"])
                          for k in us_foreign_tax_credit.BASKETS)
            check(prefix + "Form 1116 credit", facts[prefix + "ftc_usd"],
                  min(facts[before], allowed + facts[prefix + "worksheet_credit_usd"]),
                  "https://www.irs.gov/pub/irs-pdf/f1116.pdf")
        check("Form 1040 balance", facts["us_due_usd"] - facts["us_refund_usd"],
              max(facts["regular_tax_usd"] - facts["ftc_usd"], facts["amt_before_credit_usd"] - facts["amt_ftc_usd"])
              + facts["other_tax_usd"] - facts["paid_usd"], "https://www.irs.gov/pub/irs-pdf/f1040.pdf")
    return checks
