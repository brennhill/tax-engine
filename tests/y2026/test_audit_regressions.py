"""Reproduce the TY 2026 audit findings through the signed graph and private workspace."""
import hashlib
import json
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from law.couple_2026 import assess
from tax_pipeline.paths import YearPaths
from tax_pipeline.validate_workspace import build_validation_report
from tax_pipeline.y2026.workpaper import FILENAME, build, parse, run, verify


def example():
    return json.loads(Path(__file__).with_name(FILENAME).read_text(encoding="utf-8"))


def compute(data):
    return assess(parse(json.dumps(data))).final_facts


class AuditRegressions(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.paths = YearPaths.for_workspace(root, root, 2026)
        self.paths.ensure_directories()
        self.attachments = self.paths.config_root / "attachments"
        self.attachments.mkdir()
        (self.attachments / "sample.txt").write_text("Synthetic evidence", encoding="utf-8")
        self.data = example()

    def save(self):
        (self.paths.config_root / FILENAME).write_text(json.dumps(self.data), encoding="utf-8")

    def test_partial_statement_cannot_hide_dividends(self):
        # IRC §61(a)(4),(7), Form 1040 lines 2b and 3b.
        source = "asset_classes/brokers/1099-2026-example.csv"
        target = self.paths.raw_root / source
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(__file__).with_name(target.name).read_bytes().replace(
            b"ordinary dividends,0", b"ordinary dividends,9000"))
        self.data["interest_usd"] = {"sources": [source]}
        self.data["reviewed_documents"] = {source: {
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "reasons": {"7:form_1099_b_row_count": "Zero gain synthetic transaction"}}}
        self.save()
        self.assertFalse(build_validation_report(self.paths).ready)
        with self.assertRaisesRegex(ValueError, "ordinary_dividends_box_1a_usd"):
            build(self.paths)
        self.data["dividends_usd"] = {"sources": [source]}
        self.save()
        out = build(self.paths)["outputs"]
        self.assertEqual(out["entry.dividends_usd"], 9000)
        self.assertEqual(out["entry.interest_usd"], 4000)
        self.assertEqual(out["agi_usd"], 137000)
        target.write_bytes(target.read_bytes().replace(b"9000", b"9001"))
        with self.assertRaisesRegex(ValueError, "Unreconciled"):
            build(self.paths)

    def test_derived_baskets_and_evidence(self):
        # 26 CFR §§1.901-2(f)(3), 1.861-20(e),(f), 1.904-6. IRC §§905,986.
        out = compute(self.data)
        self.assertEqual(out["ordinary_eligible_joint_tax_usd"], 27000)
        self.assertEqual(out["general_creditable_usd"], 18000)
        self.assertEqual(out["entry.all_gross_usd"], 134000)
        self.assertEqual(out["entry.passive_gross_usd"], 4000)
        self.assertEqual(out["passive_creditable_usd"], 900)
        self.assertEqual(out["us_refund_usd"], D("43.85"))
        with self.assertRaisesRegex(ValueError, "general_creditable"):
            compute(self.data | dict(general_creditable_usd="18900", passive_creditable_usd="0"))
        branch = compute(self.data | dict(business_basket="branch"))
        self.assertEqual(branch["branch_base_eur"], 20000)
        self.assertEqual(branch["branch_creditable_usd"], 4500)
        self.assertEqual(branch["general_creditable_usd"], 13500)
        self.assertEqual(branch["passive_creditable_usd"], 900)
        with self.assertRaisesRegex(ValueError, "deductions"):
            compute(self.data | dict(branch_deductions_eur="1"))
        self.data["foreign_tax_events"][0]["evidence"] = "missing.txt"
        self.save()
        with self.assertRaisesRegex(ValueError, "Missing evidence"):
            build(self.paths)

    def test_foreign_rate_differential(self):
        # IRC §§59,904(b), 26 CFR §1.904(b)-1. Forms 1116 and 6251.
        for change in (dict(dividends_usd="4000", qualified_usd="4000"),
                       dict(gain_distributions_usd="4000", gain_source="foreign")):
            data = self.data | dict(interest_usd="0") | change
            out = compute(data)
            # 4000 × .5946 regular and × .4643 AMT. Gross share unchanged.
            self.assertEqual(out["passive_standard_share_usd"], D("480.60"))
            self.assertEqual(out["worldwide_usd"], D("109521.60"))
            self.assertEqual(out["passive_foreign_usd"], 1141)
            self.assertEqual(out["amt_worldwide_usd"], D("126142.80"))
            self.assertEqual(out["amt_passive_foreign_usd"], D("2142.80"))
            self.assertEqual(compute(data | {"adjustment_exception": True})["worldwide_usd"], 111900)
            with self.assertRaisesRegex(ValueError, "reviewed_worldwide_usd"):
                compute(data | dict(reviewed_worldwide_usd="1"))
        with self.assertRaisesRegex(ValueError, "adjustment exception"):
            compute(self.data | dict(qualified_usd="20000", dividends_usd="20000", adjustment_exception=True))

    def test_fund_reporting_and_fractional_cent(self):
        # InvStG §§16,18,20, Anlage KAP-INV lines 4–13 and 45. EStG §§32d,36.
        lot = {"id": "E", "owner": "spouse", "class": "equity", "us_status": "nra",
               "opening_2025_eur": "10000", "closing_2025_eur": "11000",
               "distributed_2025_eur": "0", "distributed_2026_eur": "0", "months_2025": 12}
        self.data["fund_lots"] = [lot]
        self.save()
        out = build(self.paths)["outputs"]
        self.assertEqual(out["spouse_fund_eur"], D("123.97"))
        self.assertEqual(out["entry.spouse_kap_inv_equity_advance_eur"], D("177.10"))
        self.assertEqual(out["capital_exact_eur"], D("1030.9925"))
        self.assertEqual(out["de_refund_eur"], "not_applicable")
        self.assertFalse(build_validation_report(self.paths).ready)
        self.data.update(assessed_capital_eur="1030.99", assessment_reference="sample.txt")
        self.save()
        self.assertTrue(build_validation_report(self.paths).ready)
        self.assertEqual(build(self.paths)["outputs"]["de_refund_eur"], D("446.31"))
        with self.assertRaisesRegex(ValueError, "reconcile"):
            compute(self.data | dict(assessed_capital_eur="1"))
        self.data.update(assessed_capital_eur="0", assessment_reference="")
        lot.update(opening_2025_eur="40000", closing_2025_eur="44000")
        self.data["fund_lots"].append(lot | {"owner": "citizen", "id": "C", "class": "mixed",
                                            "us_status": "non_pfic", "months_2025": 0, "distributed_2026_eur": "100"})
        self.save()
        report = build(self.paths)
        self.assertEqual(report["outputs"]["spouse_fund_eur"], D("495.88"))
        self.assertEqual(report["outputs"]["citizen_fund_eur"], 85)
        entries = {(e["form"], e["line"]): e["value"] for e in report["entries"]}
        self.assertEqual(entries["DE Anlage KAP-INV spouse", "9"], D("708.40"))
        self.assertEqual(entries["DE Anlage KAP-INV citizen", "5"], 100)
        self.assertEqual(entries["DE Anlage KAP-INV spouse", "5"], 0)
        run(self.paths)
        verify(self.paths)
        schedule = self.paths.germany_forms_root / "kap-inv.md"
        self.assertIn("Zeile 45 · 708.40", schedule.read_text(encoding="utf-8"))
        schedule.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "kap-inv.md differs"):
            verify(self.paths)

    def test_loss_ownership_survives_export(self):
        # EStG §20(6), joint offset before loss determination.
        for owner in ("citizen", "spouse"):
            self.data = example() | {owner + "_stock_loss_brought_eur": "9000"}
            self.save()
            run(self.paths)
            verify(self.paths)
            carry = json.loads((self.paths.analysis_root / "carryforward-review.json").read_text(encoding="utf-8"))
            self.assertEqual(D(carry["stock_loss_remaining_eur"]), 9000)
            for person in ("citizen", "spouse"):
                self.assertEqual(D(carry[person + "_stock_loss_remaining_eur"]), 9000 if owner == person else 0)
        self.data["sales"] = [dict(id="Stock", kind="stock", owner="citizen", acquired="2024-01-01",
                                  sold="2026-03-01", proceeds_eur="5000", basis_eur="1000", fees_eur="0",
                                  box="D", proceeds_usd="5000", basis_usd="5000", adjustment_usd="0", adjustment_code="")]
        self.assertEqual(compute(self.data)["spouse_stock_loss_remaining_eur"], 5000)

    def test_schedule_b_disclosures(self):
        # Schedule B Part III, 31 CFR §1010.350, IRC §6048.
        for amount in (0, 5000, 10000, 10001):
            out = compute(self.data | dict(foreign_account_countries=["Germany"],
                                           foreign_accounts_max_usd=str(amount)))
            self.assertTrue(out["entry.foreign_account_present"])
            self.assertEqual(out["entry.fbar_required"], amount > 10000)
            self.assertEqual(out["entry.fbar_countries"], "Germany" if amount > 10000 else "not_applicable")
            self.assertFalse(out["entry.foreign_trust_event"])
        with self.assertRaisesRegex(ValueError, "countries"):
            compute(self.data | dict(foreign_accounts_max_usd="5000"))

    def test_treaty_with_amt_adjustments(self):
        # DBA-USA Arts 10,23(5). IRC §§55,59,904. Pub 514 lines 9–21.
        # 26 CFR §301.6114-1(c)(1)(v), Form 8833 line 5.
        self.data.update(interest_usd="3000", dividends_usd="1000", us_source_investment_usd="1000",
                         treaty_eligible=True, treaty_items=[dict(id="D", payer="Inc.", kind="portfolio_dividend",
                         gross_usd="1000", gross_eur="900", nonrefundable_us_tax_eur="180",
                         german_precredit_usd="250", usd_per_eur="1.11111111")],
                         amt_adjustments=[dict(id="ISO", source="general", amount_usd="20000",
                                               affects_agi=True, line="2i", evidence="sample.txt")])
        self.save()
        out = build(self.paths)["outputs"]
        self.assertEqual(out["entry.amt_line_2i_usd"], 20000)
        self.assertEqual(out["amt_general_foreign_usd"], 144000)
        self.assertEqual(out["entry.amt_agi_usd"], 148000)
        self.assertEqual(out["amt_attributable_usd"], D("136.85"))
        self.assertEqual(out["amt_worksheet_credit_usd"], 0)
        self.assertEqual(out["worksheet_credit_usd"], D("1.98"))
        self.assertEqual(out["amt_due_usd"], D("850.32"))
        self.assertIn("301.6114-1(c)(1)(v)", out["resourcing_disclosure"])
        run(self.paths)
        verify(self.paths)
        self.assertIn("Reporting waived", (self.paths.usa_forms_root / "treaty-disclosure.md").read_text(encoding="utf-8"))
