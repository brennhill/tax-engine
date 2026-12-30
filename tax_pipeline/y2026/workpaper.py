"""Private workspace adapter. The graph owns all calculations."""
import json
import tomllib

from law import audit
from law.year_2026 import household, review
from tax_pipeline.narrative.render import DEFAULT_TEMPLATE_ROOT, render_narrative_markdown
from tax_pipeline.core.narrative import NarrativeFormLine, NarrativeMathStep, NarrativeValue, RuleNarrative
from tax_pipeline.core.io import atomic_write_text
from tax_pipeline.y2026.filing import artifacts
from law.couple_2026 import RULES, assess
from tax_pipeline.y2026.inputs import parse as parse, template as template, typed, unique
from tax_pipeline.y2026.household import prepare

from tax_pipeline.y2026 import FILENAME, OUTPUT

def signed_sources():
    with audit.REGISTRY_PATH.open("rb") as stream:
        registry = tomllib.load(stream)
    sources = {}
    files = {r.calculate.__module__.replace(".", "/") + ".py" for r in RULES}
    files.update({"law/treaty/dba_usa/art10.toml", "law/filing_2026.py", "law/couple_2026.py"})
    for folder in ("law/year_2026", "law/germany/year_2026", "law/usa/year_2026"):
        files.update(path.relative_to(audit.REPO_ROOT).as_posix()
                     for path in (audit.REPO_ROOT / folder).iterdir()
                     if path.suffix in (".py", ".toml") and path.name != "__init__.py")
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
    hashes = signed_sources()
    if "elections" in data:
        inputs, evidence = prepare(paths, data, persist)
        executions = household.execute(inputs)
        returns = {name: report_for(execution, hashes, {}, name) for name, execution in executions.items()}
        pending = [key for key, row in returns.items() if key.startswith("DE-")
                   and row["outputs"]["de_settlement_status"].startswith("not_applicable")]
        return {"tax_year": 2026, "scope": "TY 2026 German resident household",
                "elections": inputs["elections"], "evidence": evidence, "signed_sources": hashes,
                "returns": returns, "outputs": {"de_settlement_status":
                    "not_applicable: " + ", ".join(pending) if pending else "resolved"}}
    evidence = resolve(paths, data, persist=persist)
    facts = typed(data)
    return report_for(assess(facts), hashes, evidence, "TY 2026 German joint assessment and US separate return")


def report_for(execution, hashes, evidence, scope):
    checks = review.review(execution)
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
        "tax_year": 2026, "scope": scope, "statutory_checks": checks,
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
    for name, row in report.get("returns", {"return": report}).items():
        for key in ("de_due_eur", "de_refund_eur", "us_due_usd", "us_refund_usd"):
            if key in row["outputs"]:
                print(name, key, row["outputs"][key])
    print(paths.analysis_root / OUTPUT)
