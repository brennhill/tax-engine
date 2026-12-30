"""Normalise source records via the shared provider registry before assessment."""
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tax_pipeline.fact_extraction import extract_all_facts
from tax_pipeline.manifest import write_manifest
from tax_pipeline.paths import YearPaths

# Use the repository's provider keys. Only additive facts may be bound here.
KEYS = {
    "citizen_wages_eur": "gross_wage_eur", "spouse_wages_eur": "gross_wage_eur",
    "citizen_wage_tax_eur": "withheld_wage_tax_eur", "spouse_wage_tax_eur": "withheld_wage_tax_eur",

    "dividends_usd": "ordinary_dividends_box_1a_usd", "qualified_usd": "qualified_dividends_box_1b_usd",
    "gain_distributions_usd": "capital_gain_distributions_box_2a_usd",
    "interest_usd": "interest_income_box_1_usd",
}

for owner in ("citizen_", "spouse_"):
    KEYS.update({owner + key: source for key, source in KEYS.items()
                 if key.endswith("_usd") and not key.startswith(("spouse_", "citizen_"))})
    KEYS.update({owner + field: source for field, source in {
        "wage_soli_eur": "withheld_solidarity_surcharge_eur",
        "own_pension_eur": "employee_pension_contribution_eur",
        "employer_pension_eur": "employer_pension_contribution_eur",
        "health_eur": "employee_health_insurance_eur",
        "nursing_eur": "employee_nursing_care_insurance_eur",
        "other_insurance_eur": "employee_unemployment_insurance_eur",
    }.items()})


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def attachment(paths, name):
    root = (paths.config_root / "attachments").resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing evidence attachment in config/attachments: {name}")
    return digest(path)


def extract_documents(paths, *, persist):
    # Validation and replay use scratch output directories, including the
    # manifest. The same extractor reads the original raw documents.
    with TemporaryDirectory() as tmp:
        target = paths
        if not persist:
            # ensure_directories writes to raw and manual roots. Use a private
            # copy for read-only checks to avoid creating even empty directories.
            from shutil import copytree
            target = YearPaths.for_workspace(paths.project_root, Path(tmp), 2026)
            for original, copy in ((paths.raw_root, target.raw_root),
                                   (paths.manual_facts_root, target.manual_facts_root)):
                if original.exists():
                    copytree(original, copy)
        manifest = write_manifest(target.raw_root, target.manifest_path, year=2026)
        for row in manifest:
            if row["tax_year"] != 2026:
                raise ValueError(f"Wrong document year: {row['relative_path']}")
        try:
            index = extract_all_facts(target)
        except ValueError as exc:
            validation = target.facts_root / "VALIDATION.md"
            if not persist and validation.is_file():
                raise ValueError(validation.read_text(encoding="utf-8")) from exc
            raise
        documents = {}
        for row in index:
            name = row["relative_path"]
            source_path = row["json_path"]
            if not isinstance(name, str) or not isinstance(source_path, str):
                raise ValueError("Invalid source paths in extraction index")
            doc = json.loads((target.year_root / source_path).read_text(encoding="utf-8"))
            if doc["relative_path"] != name or doc["tax_year"] != 2026:
                raise ValueError(f"Ambiguous source facts for {name}")
            documents[name] = {"sha256": digest(target.raw_root / name), "extracted": doc}

    return documents


def resolve(paths, data, *, persist):
    documents = extract_documents(paths, persist=persist)
    references = {}
    seen = set()
    for field, key in KEYS.items():
        spec = data.get(field)
        if not isinstance(spec, dict):
            continue
        names = spec.get("sources")
        if (set(spec) != {"sources"} or not isinstance(names, list) or not names
                or not all(isinstance(n, str) for n in names)):
            raise ValueError(f"Invalid sources for {field}")
        values = []
        for name in names:
            if name not in documents or (documents[name]["sha256"], key) in seen:
                raise ValueError(f"Missing or repeated source {name} for {key}")
            seen.add((documents[name]["sha256"], key))
            doc = documents[name]["extracted"]
            matches = [fact for fact in doc["facts"] if fact["key"] == key]
            if doc["status"] != "ok" or len(matches) != 1:
                raise ValueError(f"Expected one validated {key} in {name}")
            value = Decimal(matches[0]["value"])
            if not value.is_finite() or value < 0:
                raise ValueError(f"Invalid source value for {key}")
            values.append(value)
        data[field] = format(sum(values), "f")
        references[field] = {"sources": names, "key": key}
    reconcile(documents, references, data.pop("reviewed_documents", {}))
    return {"documents": documents, "references": references, "attachments": attachments_for(paths, [data])}


def attachments_for(paths, records):
    """Treat renamed copies as the same evidence, including across returns."""
    attachments = {}
    payments = set()
    for data in records:
        for group in ("foreign_tax_events", "amt_adjustments"):
            rows = data.get(group)
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict) or not isinstance(row.get("evidence"), str):
                        raise ValueError(f"Check evidence for {group}")
                    name = row["evidence"]
                    attachments[name] = attachment(paths, name)
                    if group == "foreign_tax_events":
                        try:
                            key = (attachments[name], row["kind"], date.fromisoformat(row["date"]),
                                   Decimal(str(row["eligible_eur"])))
                            if key in payments:
                                raise ValueError("Duplicate foreign tax payment evidence")
                            payments.add(key)
                        except (KeyError, ArithmeticError, TypeError) as exc:
                            raise ValueError("Check foreign tax event") from exc
        for key in ("coverage_evidence", "assessment_reference"):
            name = data.get(key)
            if name:
                if not isinstance(name, str):
                    raise ValueError(f"Expected filename for {key}")
                attachments[name] = attachment(paths, name)
    return attachments


def reconcile(documents, references, reviewed):
    """Cover every nonzero extracted field, even on partially bound documents."""
    if not isinstance(reviewed, dict) or set(reviewed) - set(documents):
        raise ValueError("Unexpected reviewed_documents entry")
    used = bound_fields(references)
    for name, document in documents.items():
        pending = pending_fields(name, document, used)
        if name not in used and name not in reviewed:
            raise ValueError(f"Reconcile unbound raw file {name} in reviewed_documents: {pending}")
        if not pending and name in used:
            if name in reviewed:
                raise ValueError(f"Stale review for fully bound document {name}")
            continue
        decision = reviewed.get(name)
        required = pending or ["document"]
        if (not isinstance(decision, dict) or set(decision) != {"sha256", "reasons"}
                or decision["sha256"] != document["sha256"]
                or not isinstance(decision["reasons"], dict) or set(decision["reasons"]) != set(required)
                or any(not isinstance(v, str) or not v.strip() for v in decision["reasons"].values())):
            raise ValueError(f"Unreconciled facts in {name} ({document['sha256']}): {required}")
        document["review"] = decision["reasons"]


def pending_fields(name, document, used):
    pending = []
    for index, fact in enumerate(document["extracted"]["facts"]):
        if fact["key"] in used.get(name, set()):
            continue
        try:
            if Decimal(str(fact["value"])).is_zero():
                continue
        except ArithmeticError:
            pass  # Non-numeric facts also require disposition.
        pending.append(f"{index}:{fact['key']}")
    return pending


def bound_fields(references):
    used = {}
    owners = {}
    for field, binding in references.items():
        for name in binding["sources"]:
            used.setdefault(name, set()).add(binding["key"])
            owner = "spouse" if field.startswith("spouse_") else "citizen"
            if owners.setdefault(name, owner) != owner:
                raise ValueError(f"Different taxpayers bound to one source: {name}")
    return used
