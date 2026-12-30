"""TY 2026 workpaper graph. No workspace access or renderer calculations.
audit_hash: sha256:56455bf24f03908764922bd2627fc087e45ce724f37067479824eced31d648bb
"""
from decimal import Context, ROUND_HALF_UP, localcontext

from law import filing_2026 as filing
from law.year_2026 import portfolio
from law.germany.year_2026 import capital as de_capital
from law.germany.year_2026 import income as de_income
from law.germany.year_2026 import settlement as de_settlement
from law.germany.year_2026 import tariff as de_tariff
from law.treaty import couple_2026 as treaty
from law.usa.year_2026 import amt as us_amt
from law.usa.year_2026 import foreign_tax_credit as us_foreign_tax_credit
from law.usa.year_2026 import income as us_income
from law.usa.year_2026 import rates as us_rates
from law.usa.year_2026 import settlement as us_settlement
from tax_pipeline.core.stages import AuditWaypoint, LawRule, LawStage, OutputDeclaration, execute_rule_graph


def estg(*sections):
    return {f"EStG § {s}": f"https://www.gesetze-im-internet.de/estg/__{s}.html" for s in sections}


def irc(*sections):
    return {f"IRC § {s}": f"https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title26-section{s}"
            for s in sections}


def rule(name, calculate, inputs, outputs, sources, formula, rounding="Exact decimal amounts", *, destinations=filing.REFS):
    scope = name.split("26-")[0]
    stage = LawStage(
        stage_id=name, country_or_scope=scope, legal_refs=tuple(sources),
        authority_urls=tuple(sources.values()), input_fact_keys=tuple(inputs.split()),
        outputs=tuple(OutputDeclaration(
            key=key, form_line_refs=destinations[key[6:]] if key.startswith("entry.") else (),
            audit_waypoints=frozenset({AuditWaypoint.INTERMEDIATE_MATH}))
                      for key in outputs.split()),
        legal_formula=formula, rounding_policy=rounding,
        law_order_note=f"Compute {outputs.split()[0]} after resolving the declared inputs.",
        narrative_templates={"en": name},
    )
    return LawRule(stage, f"{calculate.__module__}.{calculate.__name__}", calculate)


POSTURE = {
    "tax_year": 2026, "german_return": "married_joint", "us_return": "mfs_nra_spouse",
    "citizen_residence": "DE", "spouse_residence": "DE", "citizen_is_us_citizen": True,
    "spouse_is_nonresident_alien": True, "resident_election_in_effect": False,
    "joint_assessment_eligible": True, "scope_reviewed": True,
    "foreign_custody_confirmed": True, "full_year_abroad": True, "spouse_no_us_return": True, "citizen_only_us_amounts": True,
}


def posture(f):
    # EStG §§26, 26b and IRC §§1, 6013(g),(h). Require affirmative facts.
    for key, expected in POSTURE.items():
        if type(f[key]) is not type(expected) or f[key] != expected:
            raise ValueError(f"Unsupported or unconfirmed {key}, expected {expected!r}")
    return {"de_filing": f["german_return"], "de_owners": ("citizen", "spouse"), "us_filing": f["us_return"]}


RP = {"Rev. Proc. 2025-32 §4": "https://www.irs.gov/pub/irs-drop/rp-25-32.pdf"}
CENTS = "Round USD to cents, half up"
FTC = {"Form 1116": "https://www.irs.gov/pub/irs-pdf/f1116.pdf"}
SCHEDULE_B = {"Schedule B (Form 1116)": "https://www.irs.gov/pub/irs-pdf/f1116sb.pdf",
              "Schedule B instructions": "https://www.irs.gov/instructions/i1116sb"}
TREATY = {
    "DBA-USA Arts. 1, 4, 10(2)(b), 11, 23(5), 28": "https://www.irs.gov/pub/irs-trty/germanprot06.pdf",
    "US–Germany Convention": "https://www.irs.gov/pub/irs-trty/germany.pdf",
}
def spouses(fields):
    return " ".join(person + "_" + field for person in ("citizen", "spouse") for field in fields.split())


RULES = (
    rule("BRIDGE26-POSTURE", posture, " ".join(POSTURE), "de_filing de_owners us_filing",
         estg(26, "26b") | irc(1, 6013) | {
             "IRS nonresident spouse": "https://www.irs.gov/individuals/international-taxpayers/nonresident-spouse"},
         "Require German joint eligibility, US citizen MFS and NRA spouse without a resident election."),
    rule("BRIDGE26-DISPOSALS", portfolio.disposals,
         "sales citizen_stock_loss_brought_eur spouse_stock_loss_brought_eur citizen_crypto_loss_brought_eur spouse_crypto_loss_brought_eur",
         spouses("stock_gains_eur stock_losses_eur stock_taxable_eur stock_loss_remaining_eur crypto_net_eur crypto_taxable_eur crypto_loss_eur fund_sale_eur " + " ".join(portfolio.FUND_SALES))
         + " positive_sales_usd us_short_sales_usd us_long_sales_usd stock_loss_remaining_eur sales_detail " + " ".join(portfolio.SCHEDULE_D),
         estg(20, 23) | {f"InvStG §{i}": f"https://www.gesetze-im-internet.de/invstg_2018/__{i}.html" for i in (19,20)} | irc(61, 1001, 1222) | FTC | {"Schedule D": "https://www.irs.gov/pub/irs-pdf/f1040sd.pdf"},
         "Separate EUR and USD lot gains. Pool German stock losses against stock gains. "
         "Test the private-sale threshold per spouse. Offset assessed private losses. Subtract gross advances from fund gains before exemption."),
    rule("DE26-FUNDS", portfolio.funds, "fund_lots", "citizen_fund_eur spouse_fund_eur fund_detail "
         + spouses(" ".join(portfolio.FUND_LINES)),
         {f"InvStG §{i}": f"https://www.gesetze-im-internet.de/invstg_2018/__{i}.html" for i in (16,18,20)}
         | {"ELSTER KAP-INV 4–13": filing.ELSTER, "BMF 10 January 2025, receipt 2 January 2026":
            "https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Investmentsteuer/2025-01-10-basiszins-vorabpauschale-zum-2-1-2025.pdf?__blob=publicationFile"},
         "Cap prior-year base return at appreciation plus distributions, subtract distributions, "
         "prorate by holding months and apply private-investor exemption.", "EUR cents, half up per lot"),
    rule("DE26-INSURANCE", de_income.insurance,
         "de_filing de_owners " + spouses("employer_pension_eur own_pension_eur health_eur nursing_eur other_insurance_eur sick_pay subsidized"),
         "pension_allowed_eur basic_allowed_eur other_allowed_eur insurance_eur", estg(10) | {
             "BMF 2026 p.63": "https://www.bundesfinanzministerium.de/Content/DE/Downloads/Broschueren_Bestellservice/datensammlung-zur-steuerpolitik-2026.pdf?__blob=publicationFile&v=8#page=63"},
         "Use the assessment pension ceiling less employer share. Deduct basic insurance and other premiums within remaining cap.",
         "Round insurance to EUR cents half up"),
    rule("DE26-WORKPLACE", de_income.workplace,
         spouses("commute_days home_days one_way_km own_car other_work_eur"),
         spouses("commute_eur remote_eur work_expenses_eur"), estg(4, 9),
         "Apply 38 cents per full one-way km per commuting day and EUR 6 per eligible home day subject to caps."),
    rule("DE26-INCOME", de_income.ordinary,
         "de_filing citizen_wages_eur citizen_work_expenses_eur citizen_receipts_eur "
         "citizen_business_expenses_eur spouse_wages_eur spouse_work_expenses_eur "
         "spouse_receipts_eur spouse_business_expenses_eur joint_deductions_eur special_10c_eur insurance_eur citizen_crypto_taxable_eur spouse_crypto_taxable_eur",
         "citizen_profit_eur citizen_income_eur spouse_profit_eur spouse_income_eur special_allowed_eur deductions_eur joint_zve_eur",
         estg(2, 4, "9a", "10c", 18, 19, 23, "26b"),
         "Sum wages less greater of actual expenses and capped employee allowance plus freelance profits, subtract joint deductions."),
    rule("DE26-SPLITTING", de_tariff.splitting, "de_filing joint_zve_eur service_eur minijob_eur craft_eur", "half_zve_eur tariff_eur household_credit_eur ordinary_tax_eur",
         estg("32a", "35a"), "Apply the tariff per assessment unit, then subtract 20% of eligible household costs within each statutory cap.",
         "Floor income and tariff per unit to whole EUR before multiplying by units"),
    rule("DE26-CAPITAL-SOURCES", de_capital.capital_sources,
         spouses("bank_eur abroad_eur stock_gains_eur stock_losses_eur stock_taxable_eur fund_eur fund_sale_eur"),
         spouses("capital_eur foreign_report_eur"), estg(20, "32d"),
         "Combine German certificate and foreign investment amounts per person."),
    rule("DE26-CAPITAL", de_capital.capital, "de_filing citizen_bank_eur spouse_bank_eur citizen_capital_eur spouse_capital_eur citizen_saver_used_eur spouse_saver_used_eur",
         "capital_base_eur capital_citizen_base_eur capital_spouse_base_eur capital_before_credit_eur", estg(20, "32d"),
         "Apply 25% above the EUR 1,000 per person saver allowance."),
    rule("TREATY26-RESIDENCE", treaty.residence,
         "treaty_items treaty_eligible us_source_investment_usd us_source_qualified_usd dividends_usd interest_usd citizen_abroad_eur capital_before_credit_eur",
         "treaty_detail treaty_gross_usd source_floor_usd residence_credit_eur residence_credit_usd "
         "precredit_usd reserved_tax_usd capital_exact_eur",
         TREATY | estg("32d") | irc(986),
         "US source, DE residence. Limit nonrefundable US tax per item in EUR to the treaty rate. "
         "Reduce capital tax by allowable German credit and reserve the USD residual for resourcing.",
         "Round source cap per item to cents, half up"),
    rule("DE26-ASSESSED-CAPITAL", de_capital.assessed_capital,
         "capital_exact_eur assessment_reference assessed_capital_eur", "capital_tax_eur de_settlement_status",
         estg("32d", 36), "Preserve exact net §32d tax. Resolve fractional cents only against assessment evidence."),
    rule("DE26-SOLI", de_settlement.assessment, "de_filing ordinary_tax_eur capital_tax_eur",
         "soli_eur joint_tax_with_soli_eur",
         {f"SolzG § {s}": f"https://www.gesetze-im-internet.de/solzg_1995/__{s}.html" for s in (3, 4)},
         "Add lesser of 5.5% ordinary tax and 11.9% of excess over EUR 20,350 per unit plus 5.5% of capital tax.",
         "Drop fractional cents of surcharge"),
    rule("DE26-SETTLEMENT", de_settlement.settlement,
         "joint_tax_with_soli_eur citizen_wage_tax_eur spouse_wage_tax_eur citizen_bank_tax_eur spouse_bank_tax_eur "
         "citizen_wage_soli_eur spouse_wage_soli_eur citizen_bank_soli_eur spouse_bank_soli_eur de_prepayments_eur", "de_paid_eur de_due_eur de_refund_eur",
         estg(36) | {"SolzG §1": "https://www.gesetze-im-internet.de/solzg_1995/__1.html"},
         "Offset joint tax and surcharge with German withholding and advance payments.",
         "Round each aggregate withholding tax up to whole EUR"),
    rule("US26-BUSINESS", us_income.business,
         "us_filing receipts_usd expenses_usd social_security_system coverage_evidence "
         "social_security_wages_usd medicare_wages_usd",
         "coverage_position profit_usd se_earnings_usd se_social_usd se_hospital_usd se_tax_usd se_deduction_usd "
         "wage_medicare_extra_usd se_medicare_extra_usd",
         irc(61, 162, 1401, 1402, 164, 3101) | {
             "US–Germany Social Security Agreement Art. 6": "https://www.ssa.gov/international/Agreement_Texts/germ_agt.html",
             "Schedule SE instructions": "https://www.irs.gov/instructions/i1040sse"},
         "DE services, US citizen. Net receipts less costs. Apply confirmed coverage, US wage base, "
         "SE Medicare and the applicable additional Medicare threshold after wages.", CENTS),
    rule("US26-GAINS", portfolio.us_gains,
         "us_filing us_short_sales_usd us_long_sales_usd short_carry_in_usd long_carry_in_usd "
         "contracts_gain_usd contracts_loss_usd gain_distributions_usd",
         "short_loss_entry_usd long_loss_entry_usd contract_net_usd contract_short_usd contract_long_usd short_gain_usd long_gain_usd "
         "unlimited_gain_usd net_gains_usd preferred_gain_usd", irc(1, 1211, 1222, 1256),
         "Split net contracts by term, offset losses and cap the capital loss deduction.", CENTS),
    rule("US26-INCOME", us_income.income,
         "us_filing age_blind_count eligible_gifts_usd w2_wages_usd foreign_wages_usd profit_usd se_deduction_usd interest_usd dividends_usd qualified_usd net_gains_usd preferred_gain_usd",
         "standard_usd charity_usd wages_usd investment_usd preferential_usd total_income_usd agi_usd deduction_usd taxable_usd",
         irc(1, 61, 63, 170, 164, "199A", 6013) | RP,
         "Wages plus business profit and investments less deductible SE tax, status and age/blind standard deduction and capped eligible gifts."),
    rule("US26-LOSS-CARRY", portfolio.carry,
         "short_gain_usd long_gain_usd net_gains_usd agi_usd deduction_usd",
         "short_forward_usd long_forward_usd", irc(1211, 1212),
         "Use the loss absorbed by taxable income against net short losses first."),
    rule("US26-RATES", us_rates.regular, "us_filing taxable_usd preferential_usd", "ordinary_base_usd regular_tax_usd "
         "rate_adjustment zero_gain_usd middle_gain_usd high_gain_usd",
         irc(1, 3) | RP | {"IRS Publication 1040 (2026)": "https://www.irs.gov/pub/irs-pdf/p1040.pdf"},
         "Lesser of filing-status table or worksheet and ordinary tax plus stacked 0%, 15%, 20% gains.",
         "Whole-dollar table below USD 100,000, then cents half up"),
    rule("US26-NIIT", us_rates.niit, "us_filing agi_usd investment_usd", "niit_usd", irc(1411),
         "3.8% of lesser of investment income or positive AGI excess above the filing threshold.", CENTS),
    rule("US26-ADJUSTMENTS", us_amt.adjustments, "amt_adjustments", " ".join(us_amt.AMT_ADJUSTMENTS),
         irc(55, 56, 57, 59) | {"Form 6251": "https://www.irs.gov/pub/irs-pdf/f6251.pdf"},
         "Sum documented ordinary AMT adjustments by category and effect on adjusted gross income."),
    rule("US26-AMT", us_amt.amt,
         "us_filing charity_usd agi_usd deduction_usd amt_additions_usd amt_subtractions_usd preferential_usd ordinary_base_usd",
         "amt_initial_usd amt_mfs_addition_usd amti_usd amt_exemption_usd amt_base_usd amt_ordinary_usd "
         "amt_rate_adjustment amt_zero_gain_usd amt_middle_gain_usd amt_high_gain_usd amt_before_credit_usd",
         irc(55, 56, 59) | RP | {"Form 6251": "https://www.irs.gov/pub/irs-pdf/f6251.pdf"},
         "Add preferences and MFS high-income adjustment. Phase out exemption at 50%. "
         "Take the lower of the 26%/28% schedule and the Part III preferential computation.", CENTS),
    rule("US26-TAX-EVENTS", us_foreign_tax_credit.tax_events, "foreign_tax_events ftc_method",
         "ordinary_eligible_joint_tax_usd capital_eligible_joint_tax_usd tax_event_detail",
         irc(901, 905, 986) | FTC,
         "Translate documented eligible German ordinary and capital taxes at each applicable USD/EUR rate.", CENTS),
    rule("US26-ALLOCATION", us_foreign_tax_credit.allocation,
         "us_filing ordinary_citizen_base_eur ordinary_spouse_base_eur ordinary_eligible_joint_tax_usd "
         "capital_citizen_base_eur capital_spouse_base_eur capital_eligible_joint_tax_usd "
         "citizen_income_eur spouse_income_eur joint_zve_eur citizen_profit_eur citizen_crypto_taxable_eur "
         "business_basket branch_deductions_eur private_sale_deductions_eur reserved_tax_usd",
         "ordinary_citizen_tax_usd capital_citizen_tax_usd general_base_eur branch_base_eur private_sale_base_eur "
         "general_creditable_usd branch_creditable_usd passive_creditable_usd", irc(901, 904) | {
             "26 CFR §1.861-20(e),(f)": "https://www.ecfr.gov/current/title-26/section-1.861-20",
             "26 CFR §1.904-6": "https://www.ecfr.gov/current/title-26/section-1.904-6",
             "26 CFR §1.901-2(f)(3)": "https://www.govinfo.gov/content/pkg/CFR-2025-title26-vol11/pdf/CFR-2025-title26-vol11-sec1-901-2.pdf"},
         "Allocate each eligible combined German tax by citizen share of that German base, then by net category. Reserve treaty tax separately.", CENTS),
    rule("US26-OPENING-CREDITS", us_foreign_tax_credit.opening_credits, "credit_history", " ".join(us_foreign_tax_credit.CARRY),
         irc(59, 904) | SCHEDULE_B, "Sum adjusted prior-year balances by category and tax system."),
    rule("US26-FOREIGN-BASES", us_foreign_tax_credit.foreign_bases,
         "us_filing standard_usd charity_usd business_basket amtftc_method net_gains_usd positive_sales_usd unlimited_gain_usd contract_net_usd gain_distributions_usd "
         "us_source_investment_usd us_source_qualified_usd interest_usd dividends_usd qualified_usd preferred_gain_usd gain_source "
         "treaty_gross_usd taxable_usd amti_usd wages_usd receipts_usd profit_usd se_deduction_usd deduction_usd "
         "ordinary_base_usd amt_ordinary_usd adjustment_exception amt_general_delta_usd amt_branch_delta_usd amt_passive_delta_usd "
         "rate_adjustment zero_gain_usd middle_gain_usd high_gain_usd "
         "amt_rate_adjustment amt_zero_gain_usd amt_middle_gain_usd amt_high_gain_usd "
         "ordinary_citizen_tax_usd capital_citizen_tax_usd " + " ".join(us_foreign_tax_credit.CARRY),
         " ".join(us_foreign_tax_credit.LIMIT_INPUTS + us_foreign_tax_credit.WORKSHEET + us_foreign_tax_credit.SHARES + us_foreign_tax_credit.DOMESTIC),
         irc(59, 861, 862, 865, 901, 904, 905) | FTC | {
             "26 CFR §1.904(g)-1": "https://www.ecfr.gov/current/title-26/section-1.904(g)-1",
             "26 CFR §1.861-8(e)(12)": "https://www.ecfr.gov/current/title-26/section-1.861-8",
             "26 CFR §1.904(b)-1": "https://www.ecfr.gov/current/title-26/section-1.904(b)-1",
             "Form 1116 lines 1a, 3 and 18": "https://www.irs.gov/instructions/i1116",
             "Form 6251 line 8 steps 2–4": "https://www.irs.gov/instructions/i6251"},
         "Prorate the standard deduction on gross amounts. Allocate domestic gift losses proportionally. Reduce net preferential income by the rate differential "
         "in each tax system. Simplified AMTFTC reuses regular line 17.", CENTS),
    rule("TREATY26-RESOURCING", treaty.resourcing,
         "treaty_gross_usd source_floor_usd residence_credit_usd precredit_usd regular_tax_usd amt_before_credit_usd "
         "agi_usd amt_agi_delta_usd",
         "amt_agi_usd protected_usd residual_usd attributable_usd treaty_limit_usd worksheet_credit_usd "
         "amt_attributable_usd amt_treaty_limit_usd amt_worksheet_credit_usd",
         irc(59, 901, 904) | TREATY | FTC | {"IRS Pub. 514 additional credit worksheet": "https://www.irs.gov/publications/p514"},
         "US source, DE residence, USD. Protect the larger of source tax floor and residence credit. "
         "Limit additional credit to attributable US tax above that amount and German residual.", CENTS),
    rule("TREATY26-DISCLOSURE", treaty.disclosure, "treaty_detail", "resourcing_disclosure",
         irc(6114, 904) | TREATY | {"26 CFR §301.6114-1(c)(1)(v)": "https://www.ecfr.gov/current/title-26/section-301.6114-1",
                                  "Form 8833": "https://www.irs.gov/pub/irs-pdf/f8833.pdf"},
         "US source, DE residence. Determine Form 8833 line 5 treatment for individual USD resourcing only."),
    rule("US26-FTC", us_foreign_tax_credit.credit,
         "regular_tax_usd amt_before_credit_usd ordinary_citizen_tax_usd capital_citizen_tax_usd reserved_tax_usd worksheet_credit_usd amt_worksheet_credit_usd "
         + " ".join(us_foreign_tax_credit.CARRY + us_foreign_tax_credit.LIMIT_INPUTS) + " " + " ".join(k + "_creditable_usd" for k in us_foreign_tax_credit.BASKETS),
         "ftc_applicable " + " ".join(prefix + k for prefix in ("", "amt_") for k in
                  (*(b + suffix + "_usd" for b in us_foreign_tax_credit.BASKETS for suffix in
                     ("_current", "_pool", "_available", "_limit", "_allowed", "_unused")), "basket_credit_usd", "combined_credit_usd", "ftc_usd")),
         irc(59, 901, 904, 905) | FTC,
         "Add reviewed §904(c) carry amounts to each category, subtract treaty reductions, then limit each regular and AMT basket to tax times foreign over worldwide taxable income.", CENTS),
    rule("US26-CLOSING-CREDITS", us_foreign_tax_credit.closing_credits,
         "credit_history " + " ".join(k + suffix + "_usd" for k in us_foreign_tax_credit.POOLS for suffix in ("_limit", "_available", "_carry")),
         "credit_ledger " + " ".join(f"{k}_sb_{line}_usd" for k in us_foreign_tax_credit.POOLS for line in "345678"),
         irc(59, 904) | SCHEDULE_B,
         "Use oldest credits first. Expire unused 2016 tax. Subtract the reviewed 2025 carryback from new excess."),
    rule("US26-SETTLEMENT", us_settlement.settlement,
         "regular_tax_usd ftc_usd amt_before_credit_usd amt_ftc_usd niit_usd se_tax_usd wage_medicare_extra_usd "
         "se_medicare_extra_usd w2_withheld_usd broker_withheld_usd other_withheld_usd estimated_usd",
         "regular_net_usd tentative_usd amt_due_usd income_tax_usd net_income_tax_usd other_tax_usd total_tax_usd "
         "withheld_usd paid_usd us_due_usd us_refund_usd", irc(27, 31, 55, 59, 1411, 6402),
         "Add excess tentative minimum tax over regular net tax and other taxes, then settle against payments."),
    rule("US26-ACCOUNTS", us_settlement.accounts, "us_filing assets_end_usd assets_max_usd foreign_accounts_max_usd foreign_account_countries foreign_trust_event",
         "foreign_account_present fbar_required fbar_countries form8938_required", irc("6038D", 6048) | {
             "Schedule B Part III": "https://www.irs.gov/pub/irs-pdf/f1040sb.pdf",
             "31 CFR §1010.350": "https://www.irs.gov/businesses/comparison-of-form-8938-and-fbar-requirements"},
         "Compare separate foreign account and financial asset totals with abroad reporting thresholds."),
    rule("BRIDGE26-ENTRIES", filing.project, " ".join(filing.REFS),
         " ".join("entry." + k for k in filing.REFS), estg(25, "26b", 46) | irc(6011, 6012),
         "Transfer each final value to its declared form destinations without altering the amount."),
)


def assess(facts):
    with localcontext(Context(prec=38, rounding=ROUND_HALF_UP)):
        return execute_rule_graph(facts, RULES)
