"""Private workspace adapter. The graph owns all calculations."""
import json
import re
import tomllib
from datetime import date
from decimal import Decimal

from law import audit
from tax_pipeline.narrative.render import DEFAULT_TEMPLATE_ROOT, render_narrative_markdown
from tax_pipeline.core.narrative import NarrativeFormLine, NarrativeMathStep, NarrativeValue, RuleNarrative
from tax_pipeline.core.io import atomic_write_text
from tax_pipeline.y2026.filing import artifacts
from law.usa.year_2026.separate import POOLS
from law.couple_2026 import POSTURE, RULES, assess

from tax_pipeline.y2026 import FILENAME, OUTPUT

PRODUCED = {k for rule in RULES for k in rule.stage.output_keys}
INPUTS = tuple(dict.fromkeys(k for r in RULES for k in r.stage.input_fact_keys if k not in PRODUCED))


def template():
    return {key: None for key in INPUTS} | POSTURE | {
        "credit_history": {k: {"adjusted": {}, "carryback": None} for k in POOLS},
        "scope_reviewed": False, "coverage_evidence": "", "assessment_reference": "", "assessed_capital_eur": "0",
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
    for key in INPUTS:
        if key in ("foreign_tax_events", "amt_adjustments"):
            supporting_rows(key, facts[key])
        elif key == "credit_history":
            history = facts[key]
            if not isinstance(history, dict) or set(history) != set(POOLS):
                raise ValueError("Confirm regular and AMT credit histories")
            for pool, row in history.items():
                if (not isinstance(row, dict) or set(row) != {"adjusted", "carryback"}
                        or not isinstance(row["adjusted"], dict)
                        or set(row["adjusted"]) - {str(y) for y in range(2016, 2026)}):
                    raise ValueError(f"Expected adjusted 2016–2025 credits and carryback for {pool}")
                row["adjusted"] = {y: money(pool, v) for y, v in row["adjusted"].items()}
                row["carryback"] = money(pool, row["carryback"])
        elif key == "foreign_account_countries":
            countries = facts[key]
            if (not isinstance(countries, list)
                    or any(not isinstance(c, str) or not c.strip() or any(ch in c for ch in "|\r\n") for c in countries)
                    or len(countries) != len(set(countries))):
                raise ValueError("List unique foreign account countries")
        elif key in ("foreign_trust_event", "adjustment_exception"):
            if type(facts[key]) is not bool:
                raise ValueError(f"Confirm {key} as a boolean")
        elif key.endswith(("_eur", "_usd")):
            facts[key] = money(key, facts[key])
        elif key.endswith(("_sick_pay", "_subsidized", "_own_car")):
            if type(facts[key]) is not bool:
                raise ValueError(f"{key} must be a boolean")
        elif key.endswith(("_days", "_km")):
            if type(facts[key]) is not int or not 0 <= facts[key] <= 9999:
                raise ValueError(f"{key} must be a nonnegative whole number up to 9999")
        elif key not in POSTURE and key not in ("treaty_items", "treaty_eligible", "fund_lots", "sales"):
            if not isinstance(facts[key], str) or any(c in facts[key] for c in "\n\r|"):
                raise ValueError(f"{key} requires single-line text")
    if not facts["spouse_name"].strip() or not re.fullmatch(r"NRA|[0-9]{9}|[0-9]{3}-[0-9]{2}-[0-9]{4}", facts["spouse_identifier"]):
        raise ValueError("Enter spouse name and identifier, or NRA where eligible")
    if not isinstance(facts["treaty_items"], list) or type(facts["treaty_eligible"]) is not bool:
        raise ValueError("Review treaty eligibility and items")
    amounts = ("gross_eur", "gross_usd", "nonrefundable_us_tax_eur", "german_precredit_usd")
    ids = set()
    for item in facts["treaty_items"]:
        if (not isinstance(item, dict) or set(item) != {"id", "kind", "payer", "usd_per_eur", *amounts}
                or not isinstance(item["id"], str) or not item["id"].strip() or item["id"] in ids):
            raise ValueError("Each treaty item needs a unique ID, kind and all amounts")
        ids.add(item["id"])
        if not isinstance(item["payer"], str) or not item["payer"].strip():
            raise ValueError("Treaty item needs payer details")
        item["usd_per_eur"] = exchange_rate(item["usd_per_eur"])
        for key in amounts:
            item[key] = money(key, item[key])
    for group in ("sales", "fund_lots"):
        if not isinstance(facts[group], list):
            raise ValueError(f"{group} must be a list")
        ids = set()
        for row in facts[group]:
            if not isinstance(row, dict):
                raise ValueError(f"Expected object in {group}")
            if group == "sales":
                fields = {"id", "owner", "kind", "acquired", "sold", "proceeds_eur", "basis_eur", "fees_eur"}
                if row.get("owner") == "citizen":
                    fields.update({"box", "proceeds_usd", "basis_usd", "adjustment_usd", "adjustment_code"})
            else:
                fields = {"id", "owner", "class", "us_status", "opening_2025_eur", "closing_2025_eur",
                          "distributed_2025_eur", "distributed_2026_eur", "months_2025"}
                months = row.get("months_2025")
                if type(months) is not int or not 0 <= months <= 12:
                    raise ValueError("Confirm advance holding months from 0 to 12")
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
    return facts


def signed_sources():
    with audit.REGISTRY_PATH.open("rb") as stream:
        registry = tomllib.load(stream)
    sources = {}
    files = {r.calculate.__module__.replace(".", "/") + ".py" for r in RULES}
    files.update({"law/year_2026/portfolio.toml", "law/germany/year_2026/joint.toml", "law/usa/year_2026/separate.toml",
                  "law/treaty/dba_usa/art10.toml"})
    for path in sorted(files):
        digest = "sha256:" + audit.compute_hash(audit.REPO_ROOT / path)
        if registry.get(path, {}).get("hash") != digest:
            raise ValueError(f"Unsigned or changed law module {path}")
        sources[path] = digest
    return sources


def narrative(stage, result):
    def values(items):
        return tuple(NarrativeValue(k, str(v) or "(empty)", k) for k, v in items.items())

    return RuleNarrative(
        rule_id=stage.stage_id, country=stage.country_or_scope, language="en",
        template_id=stage.narrative_templates["en"], title=stage.stage_id,
        legal_refs=stage.legal_refs, authority_urls=stage.authority_urls,
        inputs=values(result.input_values), outputs=values(result.outputs),
        form_lines=tuple(NarrativeFormLine(ref.form, ref.line, str(result.outputs[decl.key]), url=ref.url)
                         for decl in stage.outputs for ref in decl.form_line_refs),
        math_steps=(NarrativeMathStep(stage.law_order_note, stage.legal_formula,
                                      result.fingerprint, stage.rounding_policy),),
    )


def build(paths, *, persist=False):
    if paths.year != 2026:
        raise ValueError("Expected TY 2026")
    if paths.profile_path.exists():
        profile = json.loads(paths.profile_path.read_text(encoding="utf-8"))
        if not isinstance(profile, dict) or profile.get("tax_year") != paths.year:
            raise ValueError("Conflicting profile tax year")
    from tax_pipeline.y2026.evidence import resolve
    data = json.loads((paths.config_root / FILENAME).read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Expected return JSON object")
    evidence = resolve(paths, data, persist=persist)
    facts = typed(data)
    hashes = signed_sources()
    execution = assess(facts)
    graph = execution.to_graph_dict()
    narratives = []
    for node, rule, result in zip(graph["nodes"], execution.rules, execution.stage_results, strict=True):
        narratives.append(narrative(rule.stage, result))
        node.update(outputs=result.outputs, formula=rule.stage.legal_formula,
                    stage_fingerprint=rule.stage.fingerprint)
    entries = []
    for rule, result in zip(execution.rules, execution.stage_results, strict=True):
        for decl in rule.stage.outputs:
            for ref in decl.form_line_refs:
                entries.append({"form": ref.form, "line": ref.line, "url": ref.url, "key": decl.key,
                                "value": result.outputs[decl.key], "fingerprint": result.output_fingerprints[decl.key]})
    return {
        "tax_year": paths.year, "scope": "TY 2026 German joint assessment and US separate return",
        "evidence": evidence, "entries": entries, "mermaid": execution.to_mermaid(),
        "audit_markdown": render_narrative_markdown(narratives, template_root=DEFAULT_TEMPLATE_ROOT / "2026", title="2026 tax audit"),
        "signed_sources": hashes, "graph": graph,
        "outputs": {k: execution.final_facts[k] for k in execution.validation.output_keys},
    }


def verify(paths):
    for path, content in artifacts(paths, build(paths)).items():
        if path.read_bytes() != content.encode("utf-8"):
            raise ValueError(f"{path.name} differs from current inputs, rules or audit narrative")


def run(paths):
    report = build(paths, persist=True)
    for path, content in artifacts(paths, report).items():
        atomic_write_text(path, content)
    print(report["scope"])
    for key in ("de_due_eur", "de_refund_eur", "us_due_usd", "us_refund_usd"):
        print(key, report["outputs"][key])
    print(paths.analysis_root / OUTPUT)
