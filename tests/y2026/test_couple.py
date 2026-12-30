"""TY 2026 statutory examples and deterministic workspace replay."""
import hashlib
import json
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from law.couple_2026 import assess
from law.germany.year_2026.joint import assessment, splitting
from law.usa.year_2026.separate import rates, regular, ordinary_tax
from tax_pipeline.paths import YearPaths
from tax_pipeline.run_year import run_year
from tax_pipeline.validate_workspace import build_validation_report
from tax_pipeline.y2026.workpaper import FILENAME, OUTPUT, parse, template, verify

SAMPLE = Path(__file__).with_name(FILENAME).read_text(encoding="utf-8")


class Couple(unittest.TestCase):
    def test_income_and_credit(self):
        facts = parse(SAMPLE)
        graph = assess(facts)
        out = graph.final_facts
        # EStG §§2, 4(3), 9a, 18, 19, 26, 26b, 32a, 20(9), 32d. SolzG §§3-4.
        self.assertEqual(out["citizen_profit_eur"], 20000)
        self.assertEqual(out["joint_zve_eur"], 120000)
        self.assertEqual(out["ordinary_tax_eur"], 28466)
        self.assertEqual(out["capital_tax_eur"], 1000)
        self.assertEqual(out["soli_eur"], 55)
        self.assertEqual(out["joint_tax_with_soli_eur"], 29521)
        # IRC §§61, 63, 162, 199A, 1401(c), 6013, 1, 1411. Rev. Proc. 2025-32 §4.
        self.assertEqual(out["profit_usd"], 24000)
        self.assertEqual(out["agi_usd"], 128000)
        self.assertEqual(out["taxable_usd"], 111900)
        self.assertEqual(out["regular_tax_usd"], 19454)
        self.assertEqual(out["niit_usd"], 114)
        # 26 CFR §1.901-2(f)(3), IRC §§27, 901, 904, Form 1116 Part III.
        self.assertEqual(out["ordinary_citizen_tax_usd"], 18000)
        self.assertEqual(out["capital_citizen_tax_usd"], 900)
        self.assertEqual(out["general_allowed_usd"], 18000)
        self.assertEqual(out["passive_allowed_usd"], D("611.85"))
        self.assertEqual(out["ftc_usd"], D("18611.85"))
        self.assertEqual(out["total_tax_usd"], D("956.15"))
        # IRC §§55, 59, 31, 6402, EStG §36 and SolzG §1.
        self.assertEqual(out["amt_before_credit_usd"], 15054)
        self.assertEqual(out["amt_ftc_usd"], 15054)
        self.assertEqual(out["amt_due_usd"], 0)
        self.assertEqual(out["us_refund_usd"], D("43.85"))
        self.assertEqual(out["de_refund_eur"], 479)
        self.assertEqual(out["passive_foreign_usd"], D("3519.40"))
        self.assertEqual(facts, parse(SAMPLE))
        changed = assess(facts | {"spouse_wages_eur": D(91230), "ordinary_spouse_base_eur": D(80000)})
        self.assertEqual(changed.final_facts["joint_zve_eur"], 160000)
        self.assertEqual(changed.final_facts["agi_usd"], 128000)
        self.assertEqual(changed.legal_outputs["agi_usd"], graph.legal_outputs["agi_usd"])

    def test_separate_credit_carryovers(self):
        # IRC §§59(a), 904(c), Form 1116 lines 9–14 and 24.
        # Schedule B (Form 1116) lines 3–8 including unused 2016 tax.
        data = json.loads(SAMPLE)
        history = data["credit_history"]
        history["general"]["adjusted"] = {"2025": "100"}
        history["amt_passive"]["adjusted"] = {"2016": "19"}
        history["passive"]["carryback"] = "80"
        out = assess(parse(json.dumps(data))).final_facts
        self.assertEqual(out["general_sb_4_usd"], -100)
        self.assertEqual(out["amt_passive_sb_5_usd"], -19)
        self.assertEqual(out["passive_sb_8_usd"], D("208.15"))
        self.assertEqual(out["entry.general_current_usd"], 18000)
        self.assertEqual(out["entry.general_available_usd"], 18100)
        self.assertEqual(out["ftc_usd"], D("18711.85"))
        self.assertEqual(out["entry.amt_passive_available_usd"], 919)
        self.assertEqual(out["passive_unused_usd"], D("288.15"))
        self.assertEqual(out["amt_ftc_usd"], 15054)

    def test_german_boundaries(self):
        # EStG §32a(1),(5) and SolzG §§3-4.
        for joint, tax in [("24697.99", 0), ("35598", 2068), ("120001.99", 28466),
                           ("200000", 61728), ("600000", 231058)]:
            self.assertEqual(splitting({"joint_zve_eur": D(joint)})["ordinary_tax_eur"], tax)
        for tax, soli in [(40700, 0), (41700, 119), (100000, 5500)]:
            self.assertEqual(assessment({"ordinary_tax_eur": D(tax), "capital_tax_eur": D(0)})["soli_eur"], soli)

    def test_mfs_boundaries(self):
        # IRC §1(j),(h), Rev. Proc. 2025-32 §§4.01 Table 4 and 4.03.
        for base, tax in [(12400, 1240), (50400, 5800), (105700, 17966),
                          (201775, 41024), (256225, 58448), (384350, D("103291.75"))]:
            self.assertEqual(rates(D(base)), tax)
        self.assertEqual(regular({"taxable_usd": D(50450), "preferential_usd": D(50450)})["regular_tax_usd"], 150)

    def test_tax_table(self):
        # IRC §3, IRS Publication 1040 (2026), pp. 2–14, MFS column.
        for amount, tax in [(4, 0), (5, 1), (15, 2), (25, 4), (3000, 303),
                            (25300, 2791), (99999, 16707), (100000, 16712)]:
            self.assertEqual(ordinary_tax(D(amount)), tax)

    def test_fail_closed(self):
        # EStG §§26, 26b, IRC §§6013(g), 1401(c), 904.
        for key, value in [("tax_year", 2025), ("resident_election_in_effect", True),
                           ("spouse_is_nonresident_alien", False), ("spouse_residence", "US"),
                           ("scope_reviewed", False), ("coverage_evidence", ""),
                           ("general_creditable_usd", "27000"), ("joint_deductions_eur", None),
                           ("interest_usd", "NaN"), ("spouse_wages_usd", "1000")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                assess(parse(json.dumps(json.loads(SAMPLE) | {key: value})))
        with self.assertRaises(ValueError):
            parse(json.dumps(template()))

    def test_workspace_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = YearPaths.for_workspace(root, root, 2026)
            paths.config_root.mkdir()
            (paths.config_root / FILENAME).write_text(SAMPLE, encoding="utf-8")
            self.assertFalse(build_validation_report(paths).ready)
            (paths.config_root / "attachments").mkdir()
            (paths.config_root / "attachments/sample.txt").write_text("Synthetic example", encoding="utf-8")
            self.assertTrue(build_validation_report(paths).ready)
            run_year(root, 2026, workspace_root=root)
            output = paths.analysis_root / OUTPUT
            first = output.read_bytes()
            run_year(root, 2026, workspace_root=root)
            self.assertEqual(first, output.read_bytes())
            verify(paths)
            output.write_bytes(first + b" ")
            with self.assertRaisesRegex(ValueError, "differs"):
                verify(paths)
            self.assertEqual(output.read_bytes(), first + b" ")
            report = json.loads(first)
            self.assertIn("24c", (paths.usa_forms_root / "federal-entry-sheet.md").read_text(encoding="utf-8"))
            self.assertTrue((paths.germany_forms_root / "elster-entry-sheet.md").exists())
            for entry in report["entries"]:
                self.assertEqual(entry["value"], report["outputs"][entry["key"]])
            for node in report["graph"]["nodes"]:
                self.assertIn(node["legal_refs"][0], report["audit_markdown"])
                self.assertTrue(node["result_fingerprint"])
                self.assertTrue(node["authority_urls"])
                for key, value in node["outputs"].items():
                    self.assertEqual(value, report["outputs"][key])
            with self.assertRaises(ValueError):
                run_year(root, 2025, workspace_root=root)

    def test_amt_mfs(self):
        # IRC §§55, 56, 59, Form 6251 (2026) lines 4–11, Part III.
        from law.usa.year_2026.separate import amt
        facts = dict(agi_usd=D(660200), deduction_usd=D(16100), amt_additions_usd=D(0),
                     amt_subtractions_usd=D(0), preferential_usd=D(0), ordinary_base_usd=D(644100))
        result = amt(facts)
        self.assertEqual(result["amti_usd"], 670200)
        self.assertEqual(result["amt_exemption_usd"], 0)
        self.assertEqual(result["amt_before_credit_usd"], 185211)
        self.assertEqual(amt(facts | {"agi_usd": D(520000)})["amt_exemption_usd"], 60100)
        self.assertEqual(amt(facts | {"agi_usd": D(900000)})["amt_mfs_addition_usd"], 70100)
        gain = amt(facts | {"agi_usd": D(150100), "preferential_usd": D(30000),
                            "ordinary_base_usd": D(104000)})
        self.assertEqual(gain["amt_before_credit_usd"], 17500)

    def test_deduction_floor_and_bases(self):
        # EStG §§10c, 20(9), 32a and 26 CFR §1.901-2(f)(3).
        from law.germany.year_2026.joint import ordinary
        facts = parse(SAMPLE)
        self.assertEqual(ordinary(facts | {"joint_deductions_eur": D(0), "insurance_eur": D(0),
                                           "citizen_crypto_taxable_eur": D(0), "spouse_crypto_taxable_eur": D(0),
                                           "citizen_work_expenses_eur": D(0), "spouse_work_expenses_eur": D(0)})["joint_zve_eur"], 149928)
        with self.assertRaisesRegex(ValueError, "Ordinary allocation"):
            assess(facts | {"ordinary_citizen_base_eur": D(120000), "ordinary_spouse_base_eur": D(0)})
        with self.assertRaisesRegex(ValueError, "reviewed_worldwide"):
            parse(json.dumps(json.loads(SAMPLE) | {"reviewed_worldwide_usd": "1"}))

    def test_treaty_order(self):
        # DBA-USA Arts 10(2)(b), 23(5), 28. EStG §32d(5), IRC §§901/904.
        facts = json.loads(SAMPLE)
        facts.update(interest_usd="3000", dividends_usd="1000", us_source_investment_usd="1000",
                     treaty_eligible=True,
                     treaty_items=[dict(id="D1", payer="Synthetic Inc.", kind="portfolio_dividend", gross_usd="1000",
                                        gross_eur="900", nonrefundable_us_tax_eur="180",
                                        german_precredit_usd="250", usd_per_eur="1.11111111")])
        out = assess(parse(json.dumps(facts))).final_facts
        self.assertEqual(out["residence_credit_eur"], 135)
        self.assertEqual(out["capital_tax_eur"], 865)
        self.assertEqual(out["reserved_tax_usd"], 100)
        self.assertEqual(out["worksheet_credit_usd"], D("1.98"))
        facts["treaty_eligible"] = False
        with self.assertRaisesRegex(ValueError, "treaty residence"):
            assess(parse(json.dumps(facts)))

    def test_coverage_and_accounts(self):
        # IRC §§1401, 1402, 164(f), 3101, 6038D. 31 CFR §1010.350.
        from law.usa.year_2026.separate import business, accounts
        facts = parse(SAMPLE)
        result = business(facts | {"social_security_system": "US", "coverage_evidence": "",
                                   "receipts_usd": D(100000), "expenses_usd": D(0),
                                   "social_security_wages_usd": D(184500), "medicare_wages_usd": D(125000)})
        self.assertEqual(result["se_tax_usd"], D("2678.15"))
        self.assertEqual(result["se_deduction_usd"], D("1339.08"))
        self.assertEqual(result["se_medicare_extra_usd"], D("831.15"))
        for add in (0, 1):
            flags = accounts(dict(assets_end_usd=D(200000), assets_max_usd=D(300000 + add),
                                  foreign_account_countries=["Germany"], foreign_accounts_max_usd=D(10000 + add)))
            self.assertEqual(flags["form8938_required"], bool(add))
            self.assertEqual(flags["fbar_required"], bool(add))

    def test_raw_document_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = YearPaths.for_workspace(root, root, 2026)
            paths.ensure_directories()
            (paths.config_root / "attachments").mkdir()
            (paths.config_root / "attachments/sample.txt").write_text("synthetic example", encoding="utf-8")
            source = "asset_classes/brokers/1099-2026-example.csv"
            target = paths.raw_root / source
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(__file__).with_name(target.name).read_bytes())
            data = json.loads(SAMPLE)
            (paths.config_root / FILENAME).write_text(SAMPLE, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unbound raw"):
                verify(paths)
            data["interest_usd"] = {"sources": [source]}
            data["reviewed_documents"] = {source: {
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "reasons": {"7:form_1099_b_row_count": "Synthetic zero gain row"}}}
            (paths.config_root / FILENAME).write_text(json.dumps(data), encoding="utf-8")
            run_year(root, 2026, workspace_root=root)
            verify(paths)
            output = json.loads((paths.analysis_root / OUTPUT).read_text(encoding="utf-8"))
            self.assertEqual(output["outputs"]["entry.interest_usd"], "4000.00")
            target.write_bytes(target.read_bytes().replace(b"4000", b"4100"))
            with self.assertRaisesRegex(ValueError, "Unreconciled"):
                verify(paths)

    def test_simplified_amt_credit_election(self):
        # IRC §59(a)(3), 2026 Form 6251 line 8, AMT Form 1116 lines 17–21.
        facts = parse(SAMPLE) | dict(foreign_wages_usd=D(150000), receipts_usd=D(0), expenses_usd=D(0),
                                     interest_usd=D(0), social_security_system="none", coverage_evidence="",
                                     foreign_tax_events=[parse(SAMPLE)["foreign_tax_events"][0] | {"eligible_eur": D(37500)}])
        regular = assess(facts).final_facts
        elected = assess(facts | {"amtftc_method": "simplified"}).final_facts
        self.assertEqual(regular["amt_ftc_usd"], 20774)
        self.assertEqual(elected["amt_general_foreign_usd"], 133900)
        self.assertEqual(elected["amt_ftc_usd"], D("18544.26"))
        self.assertEqual(elected["amt_due_usd"], D("2229.74"))

    def test_de_settlement_and_employee_costs(self):
        # EStG §§4(5) no.6c, 9(1), 10(1),(3),(4), 36(3).
        from law.germany.year_2026.joint import insurance, workplace, settlement
        facts = parse(SAMPLE)
        out = settlement(facts | dict(joint_tax_with_soli_eur=D(1000), citizen_wage_tax_eur=D("100.10"),
                                      spouse_wage_tax_eur=D("100.10"), citizen_bank_tax_eur=D("20.10")))
        self.assertEqual(out["de_paid_eur"], 222)
        self.assertEqual(out["de_due_eur"], 778)
        self.assertEqual(insurance(facts)["insurance_eur"], 26560)
        self.assertEqual(insurance(facts | {"citizen_own_pension_eur": D(80000)})["pension_allowed_eur"], 49652)
        costs = workplace(facts | dict(citizen_home_days=220, citizen_commute_days=100, citizen_one_way_km=130))
        self.assertEqual(costs["citizen_work_expenses_eur"], 5760)
        self.assertEqual(costs["citizen_remote_eur"], 1260)

    def test_disposals_and_funds(self):
        # EStG §§20(6),23(3); InvStG §§16,18,20. IRC §§1001,1222,1211,1212,1256.
        from law.year_2026.portfolio import disposals, funds, us_gains, carry
        data = json.loads(SAMPLE)
        data["fund_lots"] = [dict(id="E", owner="spouse", **{"class": "equity"}, us_status="nra",
                                  opening_2025_eur="10000", closing_2025_eur="11000",
                                  distributed_2025_eur="0", distributed_2026_eur="0", months_2025=12)]
        data["sales"] = [dict(id="A", owner="citizen", kind="stock", acquired="2024-01-01",
                              sold="2026-02-01", proceeds_eur="4000", basis_eur="1000", fees_eur="50",
                              proceeds_usd="4500", basis_usd="1500", adjustment_usd="0", adjustment_code="", box="D"),
                         dict(id="B", owner="spouse", kind="stock", acquired="2025-11-01",
                              sold="2026-02-01", proceeds_eur="1000", basis_eur="2000", fees_eur="0"),
                         dict(id="C", owner="spouse", kind="crypto", acquired="2025-11-01",
                              sold="2026-02-01", proceeds_eur="2000", basis_eur="1000", fees_eur="0")]
        facts = parse(json.dumps(data))
        self.assertEqual(funds(facts)["spouse_fund_eur"], D("123.97"))
        sold = disposals(facts)
        # IRC §1001, Schedule D, line 8b (Form 8949 D/J).
        self.assertEqual(sold["schedule_d_8b_d_usd"], 4500)
        self.assertEqual(sold["schedule_d_8b_h_usd"], 3000)
        self.assertEqual(sold["citizen_stock_taxable_eur"], 1950)
        self.assertEqual(sold["spouse_crypto_taxable_eur"], 1000)
        self.assertEqual(sold["us_long_sales_usd"], 3000)
        gains = us_gains(facts | sold | {"short_carry_in_usd": D(8000), "contracts_gain_usd": D(1000)})
        self.assertEqual(gains["contract_short_usd"], 400)
        self.assertEqual(gains["net_gains_usd"], -1500)
        self.assertEqual(carry(gains | dict(agi_usd=D(80000), deduction_usd=D(16100)))["short_forward_usd"], 2500)
