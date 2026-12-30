"""Render only graph-owned values. Build all artifacts before publication."""
from collections import defaultdict
import json

from tax_pipeline.core.io import AuditEncoder
from tax_pipeline.y2026 import OUTPUT


def serialize(report):
    return json.dumps(report, cls=AuditEncoder, sort_keys=True, indent=2) + "\n"


def guide(report, country):
    outputs = report["outputs"]
    groups = defaultdict(list)
    for row in report["entries"]:
        if row["form"].startswith(country + " "):
            groups[row["form"]].append(row)
    if country == "DE":
        status = {"married_joint": "Zusammenveranlagung", "married_separate": "Einzelveranlagung",
                  "single": "Einzelveranlagung (ledig)"}[outputs["de_filing"]]
        lines = [f"# Einkommensteuer 2026 · {status} · {report['scope']}", "",
                 f"Status · {outputs['de_settlement_status']}",
                 f"Steuer einschließlich Solidaritätszuschlag (EUR) **{outputs['joint_tax_with_soli_eur']}**",
                 f"Nachzahlung (EUR) **{outputs['de_due_eur']}** · Erstattung (EUR) **{outputs['de_refund_eur']}**",
                 "", "Lohnsteuerbescheinigungen mit den eDaten abgleichen. Je Person die passenden Anlagen "
                 "auswählen. Die EÜR separat elektronisch übermitteln. Ausgaben einzeln nachweisen.",
                 "Bankbescheinigungen, bereits genutzte Freibeträge und anrechenbare Steuern abgleichen.",
                 "Sonderausgaben und Vorsorgeaufwendungen anhand der Belege aufteilen. "
                 "Die Berechnungssumme ist kein einzelnes Eingabefeld.", ""]
    else:
        status = {"mfs_nra_spouse": "Married filing separately", "mfs": "Married filing separately",
                  "mfj": "Married filing jointly", "single": "Single"}[outputs["us_filing"]]
        lines = [f"# 2026 US federal return · {status} · {report['scope']}", "",
                 f"Federal tax (USD) **{outputs['total_tax_usd']}**",
                 f"Amount owed (USD) **{outputs['us_due_usd']}** · Overpayment (USD) **{outputs['us_refund_usd']}**",
                 "", "Confirm filing status, identification and applicable elections. "
                 "Supply payer, expense and transaction details from supporting schedules. "
                 "Reconcile withholding by document and choose how to apply any overpayment.",
                 "Use Schedule B for account disclosures and review any separate FBAR and Form 8938 obligation. "
                 "These entries cover computation and review. File only applicable schedules.", ""]
        if outputs["entry.foreign_trust_event"]:
            lines.append("Review Form 3520 for the reported foreign trust event before filing.")
        if outputs["coverage_position"] == "DE":
            lines.append("Attach the German coverage certificate and show the Schedule 2 self-employment exemption.")
        if outputs["treaty_detail"]:
            lines.append("Include the treaty worksheet and review [Form 8833](https://www.irs.gov/pub/irs-pdf/f8833.pdf) "
                         "for each position under IRC §6114 and Treas. Reg. §301.6114-1.")
        if outputs.get("niit_joint_elected"):
            lines.append("Check the joint election on Form 8960 and retain the election statement.")
        if outputs.get("owner_business"):
            lines.append("Use owner-schedules.json for separate business, SE and FBAR figures by individual.")
    for form, entries in groups.items():
        if form.startswith("US Schedule SE ") and outputs["owner_business"][form.split()[-1]]["coverage_position"] != "US":
            continue
        if "Form 1116" in form and not outputs["ftc_applicable"]:
            continue
        if "Publication 514" in form and not outputs["treaty_detail"]:
            continue
        if form == "US Schedule SE" and outputs["coverage_position"] != "US":
            continue
        lines += ["", f"## [{form}]({entries[0]['url']})", "",
                  "| Field | Amount or entry | Audit key |", "| --- | ---: | --- |"]
        for row in entries:
            lines.append(f"| {row['line']} | {row['value']} | `{row['key']}` |")
    return "\n".join(lines) + "\n"


def household_artifacts(paths, report):
    files = {}
    for key, row in report["returns"].items():
        country, owner = key.split("-")
        root = (paths.germany_forms_root if country == "DE" else paths.usa_forms_root) / owner
        audit = paths.analysis_root / key
        out = row["outputs"]
        files[audit / "statutory-checks.json"] = serialize(row["statutory_checks"])
        files[audit / "rule-narratives.md"] = row["audit_markdown"]
        files[audit / "legal-execution-graph.json"] = serialize(row["graph"])
        files[audit / "legal-execution-graph.mmd"] = row["mermaid"]
        files[audit / "carryforward-review.json"] = serialize(carryforward(out))
        files[root / "entries.json"] = serialize(row["entries"])
        if country == "DE":
            files[root / "elster-entry-sheet.md"] = guide(row, country)
            files[root / "kap-inv.md"] = fund_schedule(out)
            files[root / "investment-schedules.json"] = serialize({"sales": out["sales_detail"], "funds": out["fund_detail"]})
        else:
            intro = []
            if report["elections"]["spouse_status"] == "nra_election":
                intro.append("Attach the signed §6013(g) election statement and confirm both taxpayer identifiers.")
            files[root / "federal-entry-sheet.md"] = "\n".join([guide(row, country), *intro])
            files[root / "dispositions.md"] = disposition_schedule(out)
            files[root / "dispositions.json"] = serialize(out["sales_detail"])
            files[root / "form-1116-taxes.json"] = serialize(out["tax_event_detail"])
            files[root / "form-1116-schedule-b.json"] = serialize(out["credit_ledger"])
            files[root / "owner-schedules.json"] = serialize({k: out[k] for k in (
                "owner_accounts", "owner_business", "owner_allocation")})
            files[root / "treaty-disclosure.md"] = treaty_attachment(out)
            files[root / "treaty-worksheet.json"] = serialize(out["treaty_detail"])
    files[paths.analysis_root / OUTPUT] = serialize(report)
    return files


def carryforward(out):
    return {key: value for key, value in out.items()
            if key.endswith(("_sb_8_usd", "_domestic_loss_usd", "_stock_loss_remaining_eur", "_crypto_loss_eur"))
            or key in ("long_forward_usd", "short_forward_usd", "stock_loss_remaining_eur")}


def artifacts(paths, report):
    if "returns" in report:
        return household_artifacts(paths, report)
    graph = report["graph"]
    out = report["outputs"]
    files = {
        paths.usa_forms_root / "form-1116-taxes.json": serialize(out["tax_event_detail"]),
        paths.usa_forms_root / "form-1116-schedule-b.json": serialize(out["credit_ledger"]),
        paths.usa_forms_root / "treaty-disclosure.md": treaty_attachment(out),
        paths.usa_forms_root / "dispositions.md": disposition_schedule(out),
        paths.usa_forms_root / "dispositions.json": serialize({
            key: row for key, row in out["sales_detail"].items() if row["owner"] == "citizen"}),
        paths.germany_forms_root / "kap-inv.md": fund_schedule(out),
        paths.germany_forms_root / "investment-schedules.json": serialize({
            "sales": out["sales_detail"], "funds": out["fund_detail"]}),
        paths.analysis_root / "carryforward-review.json": serialize(carryforward(out)),
        paths.analysis_root / "statutory-checks.json": serialize(report["statutory_checks"]),
        paths.analysis_root / "legal-execution-graph.json": serialize(graph),
        paths.analysis_root / "legal-execution-graph.mmd": report["mermaid"],
        paths.analysis_root / "rule-narratives.md": report["audit_markdown"],
        paths.germany_forms_root / "elster-entry-sheet.md": guide(report, "DE"),
        paths.usa_forms_root / "federal-entry-sheet.md": guide(report, "US"),
        paths.usa_forms_root / "treaty-worksheet.json": serialize(
            [node for node in graph["nodes"] if node["rule_id"].startswith("TREATY26-")]),
        paths.derivation_root / "derived-facts.json": serialize(report["evidence"]),
    }
    for country, root in (("DE", paths.germany_legal_audit_root), ("US", paths.usa_legal_audit_root)):
        files[root / "audit.json"] = serialize({
            "tax_year": report["tax_year"], "signed_sources": report["signed_sources"],
            "entries": [r for r in report["entries"] if r["form"].startswith(country + " ")],
            "nodes": [n for n in graph["nodes"] if n["country_or_scope"] in (country, "TREATY", "BRIDGE")],
        })
    # Write the canonical result last. Replay compares the entire set.
    files[paths.analysis_root / OUTPUT] = serialize(report)
    return files


def treaty_attachment(outputs):
    """Provide §6114 disclosure support from the signed item ledger."""
    lines = ["# 2026 treaty position · Form 8833 review", "",
             "[IRS disclosure form](https://www.irs.gov/pub/irs-pdf/f8833.pdf) · "
             "[Convention as amended](https://www.irs.gov/pub/irs-trty/germanprot06.pdf)", ""]
    if not outputs["treaty_detail"]:
        return "\n".join(lines + ["No portfolio treaty items reported.", ""])
    lines += ["1a. Germany", "1b. Articles 1(4), 4, 10(2)(b) or 11(1), and 23(5)(a)–(c)",
              "2. IRC §§861 and 904. Income is treated as German source only to relieve double taxation.",
              "4. Article 28(2)(a), an individual resident of Germany.",
              f"5. {outputs['resourcing_disclosure']}. Review any other treaty positions separately.",
              "6. US citizen resident in Germany. Germany allows a limited credit for US source tax. "
              "Additional credit is limited by the attached passive income worksheet.", ""]
    for key, item in outputs["treaty_detail"].items():
        lines += [f"## {key}", f"3. Payer information: {item['payer']}",
                  f"6. {item['kind']} · USD {item['gross_usd']} · EUR {item['gross_eur']}",
                  f"German residence credit EUR {item['allowed_eur']} · USD {item['allowed_usd']}", ""]
    return "\n".join(lines)

def disposition_schedule(outputs):
    """Project federal transactions in Form 8949 column order."""
    lines = ["# TY 2026 · Form 8949 supporting schedule (USD)", "",
             "Check each box against the broker statement and transfer to the applicable "
             "[Schedule D](https://www.irs.gov/pub/irs-pdf/f1040sd.pdf) group. "
             "Use the final IRS edition when filing.", ""]
    groups = defaultdict(list)
    for lot in outputs["sales_detail"].values():
        if "gain_usd" in lot:
            groups[lot["box"]].append(lot)
    for box, lots in sorted(groups.items()):
        lines += [f"## Box {box}", "",
                  "| Description | Acquired | Sold | Proceeds | Basis | Code | Adjustment | Gain or loss |",
                  "| --- | --- | --- | ---: | ---: | --- | ---: | ---: |"]
        for lot in lots:
            fields = ("id", "acquired", "sold", "proceeds_usd", "basis_usd", "adjustment_code",
                      "adjustment_usd", "gain_usd")
            lines.append("| " + " | ".join(str(lot[k]) for k in fields) + " |")
        lines.append("")
    return "\n".join(lines)

def fund_schedule(outputs):
    """ELSTER per-lot supporting data, including pre-exemption line 45."""
    # ELSTER-VERIFIED 2026-12-30 · Anlage KAP-INV, Ermittlung der Vorabpauschalen
    # https://www.elster.de/eportal/helpGlobal?themaGlobal=help_est_ufa_10_2026
    lines = ["# Anlage KAP-INV 2026 · Zeilen 30–45 · EUR", ""]
    for owner in ("citizen", "spouse"):
        for lot in outputs["fund_detail"].values():
            if lot["owner"] != owner:
                continue
            lines += [f"## {owner} · {lot['id']} · {lot['class']}", "",
                      f"- Anfangswert 2025 · {lot['opening_2025_eur']}",
                      f"- Endwert 2025 · {lot['closing_2025_eur']}",
                      f"- Ausschüttungen 2025 · {lot['distributed_2025_eur']}",
                      f"- Basisertrag nach Begrenzung · {lot['base_return_eur']}",
                      f"- Monate 2025 · {lot['months_2025']}",
                      # ELSTER-VERIFIED 2026-12-30 · KAP-INV, Summe je Fondsart
                      f"- Zeile 45 · {lot['advance_eur']}",
                      f"- Ausschüttungen 2026 · {lot['distributed_2026_eur']}",
                      f"- Steuerpflichtiger Betrag nach Teilfreistellung · {lot['taxable_eur']}", ""]
    return "\n".join(lines)
