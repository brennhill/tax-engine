"""TY 2026 statutory values, country elections and evidence regressions."""
from copy import deepcopy
from decimal import Decimal as D
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from law.year_2026.household import execute
from law.year_2026.review import review
from tax_pipeline.paths import YearPaths
from tax_pipeline.y2026.household import household_template, typed_household
from tax_pipeline.y2026.workpaper import FILENAME, build, run, verify
from tests.y2026.test_audit_regressions import compute, example


def scenario(de="single", us="single", spouse="none"):
    data = household_template(de, us, spouse)
    sample = example()
    data["elections"].update(scope_reviewed=True, foreign_custody_confirmed=True, full_year_abroad=True, niit_joint_election=False)
    for owner, member in data["members"].items():
        member["de"] = {k: sample[owner + "_" + k] for k in member["de"]}
        if "us" in member:
            member["us"] = {k: sample[k] for k in member["us"]}
    for key, fields in data["de_returns"].items():
        record = {field: sample[field] for field in fields}
        if key != "joint":
            record["foreign_tax_events"] = []
        data["de_returns"][key] = record
    for key, fields in data["us_returns"].items():
        record = {field: sample[field] for field in fields}
        if "spouse_identifier" in record and spouse != "nra":
            record["spouse_identifier"] = "123456789"
        data["us_returns"][key] = record
    return data


class Household(unittest.TestCase):
    def test_return_matrix(self):
        # EStG §§26a,26b,32a, SolzG §§3,4. IRC §§1,63,6013(g),1411.
        for de in ("married_joint", "married_separate"):
            for us in ("mfj", "mfs"):
                for spouse in ("us", "continuing_election", "nra_election" if us == "mfj" else "nra"):
                    with self.subTest(de=de, us=us, spouse=spouse):
                        data = typed_household(scenario(de, us, spouse))
                        before = deepcopy(data)
                        graphs = execute(data)
                        self.assertEqual(before, data)
                        for graph in graphs.values():
                            self.assertTrue(review(graph))
                        expected_de = ({"DE-joint": 29521} if de == "married_joint" else
                                       {"DE-citizen": D("23429.60"), "DE-spouse": D("6476.75")})
                        expected_us = {"US-joint": 256000} if us == "mfj" else {"US-citizen": 128000}
                        if us == "mfs" and spouse != "nra":
                            expected_us["US-spouse"] = 128000
                        self.assertEqual(set(graphs), expected_de.keys() | expected_us.keys())
                        for key, amount in expected_de.items():
                            self.assertEqual(graphs[key].final_facts["joint_tax_with_soli_eur"], amount)
                        for key, amount in expected_us.items():
                            out = graphs[key].final_facts
                            self.assertEqual(out["agi_usd"], amount)
                            self.assertEqual(out["regular_tax_usd"], 38908 if us == "mfj" else 19454)
                        if de == "married_joint" and us == "mfs" and spouse == "us":
                            self.assertEqual(graphs["US-spouse"].final_facts["ordinary_citizen_tax_usd"], 9000)

    def test_single_and_elections(self):
        # EStG §32a(1), IRC §§1,55,63,6013(g),1411. Form 8960.
        graphs = execute(typed_household(scenario()))
        federal = graphs["US-citizen"].final_facts
        self.assertEqual(federal["amt_exemption_usd"], 90100)
        self.assertEqual(federal["total_tax_usd"], 19454)
        self.assertEqual(graphs["DE-citizen"].final_facts["special_allowed_eur"], 36)
        data = scenario("married_separate", "mfj", "nra_election")
        for election, expected in ((False, 114), (True, 228)):
            data["elections"]["niit_joint_election"] = election
            out = execute(typed_household(data))["US-joint"].final_facts
            self.assertEqual(out["niit_usd"], expected)
            self.assertEqual(out["entry.niit_agi_usd"], 256000 if election else 128000)
        for args in (("single", "mfs", "us"), ("married_joint", "mfj", "nra"),
                     ("married_separate", "mfs", "nra_election")):
            with self.assertRaises(ValueError):
                household_template(*args)

    def test_independent_owners_and_caps(self):
        # IRC §§61,1401,1402,3101,6038D and Form 8959.
        data = scenario("married_separate", "mfj", "us")
        for member in data["members"].values():
            member["us"].update(receipts_usd="200000", expenses_usd="0", coverage_evidence="",
                                social_security_system="US", foreign_wages_usd="0")
        data["us_returns"]["joint"].update(assets_max_usd="600000", assets_end_usd="400000")
        out = execute(typed_household(data))["US-joint"].final_facts
        self.assertEqual(out["se_social_usd"], 45756)
        self.assertEqual(out["se_medicare_extra_usd"], D("1074.60"))
        self.assertFalse(out["form8938_required"])
        data = scenario("married_joint", "mfs", "us")
        data["members"]["spouse"]["us"]["foreign_wages_usd"] = "150000"
        out = execute(typed_household(data))
        self.assertEqual(out["US-citizen"].final_facts["agi_usd"], 128000)
        self.assertEqual(out["US-spouse"].final_facts["agi_usd"], 178000)

    def test_audit_findings(self):
        # IRC §§901,905,986, DBA-USA Arts 10,11,23(5), EStG §§20(9),32d(5).
        data = example()
        events = data["foreign_tax_events"]
        for change in (dict(foreign_tax_events=events + [events[0] | {"id": "copy"}]),
                       dict(us_source_investment_usd="4000"), dict(citizen_saver_used_eur="2000")):
            with self.assertRaises(ValueError):
                compute(data | change)
        item = dict(id="I", kind="ordinary_interest", payer="Bank", gross_usd="4000", gross_eur="4000",
                    usd_per_eur="1", nonrefundable_us_tax_eur="0", german_precredit_usd="750")
        data.update(us_source_investment_usd="4000", treaty_eligible=True, treaty_items=[item])
        self.assertEqual(compute(data)["us_refund_usd"], D("39.94"))
        item["gross_eur"] = "1"
        with self.assertRaisesRegex(ValueError, "USD per EUR"):
            compute(data)

    def test_gifts_and_household(self):
        # IRC §§63(f),170(p),56, EStG §35a(1)–(5).
        data = example() | dict(eligible_gifts_usd="1500", foreign_tax_events=[], service_eur="1000")
        out = compute(data)
        self.assertEqual(out["taxable_usd"], 110900)
        self.assertEqual(out["regular_tax_usd"], 19214)
        self.assertEqual(out["amti_usd"], 127000)
        self.assertEqual(out["household_credit_eur"], 200)
        self.assertEqual(out["joint_tax_with_soli_eur"], 29321)
        out = compute(data | dict(age_blind_count=1, service_eur="50000", minijob_eur="3000", craft_eur="7000"))
        # IRC §904(g), Form 1116 lines 15–17. Domestic contributions.
        gifts = compute(example() | dict(eligible_gifts_usd="1000"))
        self.assertEqual(gifts["entry.general_domestic_loss_usd"], D("-968.55"))
        self.assertEqual(gifts["entry.passive_domestic_loss_usd"], D("-31.45"))
        self.assertEqual(gifts["total_tax_usd"], D("723.69"))
        self.assertEqual(out["standard_usd"], 17750)
        self.assertEqual(out["household_credit_eur"], 5710)

    def test_disposals(self):
        # InvStG §§19,20, EStG §23(3), IRC §§1001,1222.
        lot = dict(id="A", owner="spouse", kind="fund", acquired="2022-01-01", sold="2026-02-01",
                   proceeds_eur="4200", basis_eur="1000", fees_eur="200", advances_eur="500",
                   us_status="nra") | {"class": "equity"}
        data = example() | dict(sales=[lot])
        out = compute(data)
        self.assertEqual(out["entry.spouse_kap_inv_equity_sale_eur"], 2500)
        self.assertEqual(out["spouse_fund_sale_eur"], 1750)
        data.update(spouse_crypto_loss_brought_eur="1200", ordinary_spouse_base_eur="41800",
                    sales=[{k: lot[k] for k in ("id", "owner", "sold", "proceeds_eur", "basis_eur", "fees_eur")}
                           | dict(acquired="2025-03-01", kind="crypto")])
        self.assertEqual(compute(data)["spouse_crypto_taxable_eur"], 1800)

    def test_evidence_and_scope(self):
        # IRC §§901,905. Copies with a new filename and ID remain one payment.
        with TemporaryDirectory() as temp:
            root = Path(temp)
            paths = YearPaths.for_workspace(root, root, 2026)
            paths.ensure_directories()
            folder = paths.config_root / "attachments"
            folder.mkdir(parents=True)
            data = example()
            for filename in ("sample.txt", "copy.txt"):
                (folder / filename).write_text("same receipt", encoding="utf-8")
            path = paths.config_root / FILENAME
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(build(paths)["outputs"]["ordinary_citizen_tax_usd"], 18000)
            rows = data["foreign_tax_events"]
            rows.append(rows[0] | dict(id="other", evidence="copy.txt", eligible_eur="22500.00"))
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                build(paths)
        # EStG §§26a,35a shared home, §32d foreign custody.
        data = scenario("married_separate", "mfs", "us")
        for record in data["de_returns"].values():
            record["service_eur"] = "50000"
        graphs = execute(typed_household(data))
        for name in ("DE-citizen", "DE-spouse"):
            self.assertEqual(graphs[name].final_facts["household_credit_eur"], 2000)
        data["elections"]["foreign_custody_confirmed"] = False
        with self.assertRaisesRegex(ValueError, "custody"):
            typed_household(data)

    def test_replay(self):
        # EStG §§26a,26b,32a and IRC §§1,6013,901,904.
        for args in ((), ("married_joint", "mfs", "us"), ("married_separate", "mfj", "nra_election")):
            with self.subTest(args=args), TemporaryDirectory() as temp:
                root = Path(temp)
                paths = YearPaths.for_workspace(root, root, 2026)
                paths.ensure_directories()
                folder = paths.config_root / "attachments"
                folder.mkdir(parents=True)
                (folder / "sample.txt").write_text("Example", encoding="utf-8")
                (paths.config_root / FILENAME).write_text(json.dumps(scenario(*args)), encoding="utf-8")
                run(paths)
                verify(paths)
                report = build(paths)
                key = "US-joint" if "US-joint" in report["returns"] else "US-citizen"
                row = report["returns"][key]
                self.assertEqual(row["outputs"]["regular_tax_usd"], 38908 if key == "US-joint" else 19454)
                audit = paths.analysis_root / key / "statutory-checks.json"
                audit.write_text("changed", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "differs"):
                    verify(paths)
