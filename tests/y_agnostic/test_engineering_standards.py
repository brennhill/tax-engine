"""Offline standards gate. See docs/engineering-standards.md for the scope."""
from __future__ import annotations

import ast
from pathlib import Path
import re
import unittest

from tax_pipeline.core.stage_id import StageId

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = Path("tax_pipeline/narrative/templates")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
TEST_HOOKS = {"setUp", "tearDown", "setUpClass", "tearDownClass", "asyncSetUp", "asyncTearDown"}
LAW_TOOLS = {"law/audit.py", "law/_utils/constants.py"}
EFFECT_MODULES = {"os", "sys", "subprocess", "socket", "requests", "urllib", "http", "random", "time"}
EFFECT_CALLS = {"open", "print", "input", "read_text", "read_bytes", "write_text", "write_bytes",
                "now", "today", "utcnow", "getenv", "unlink", "mkdir", "rmdir", "touch"}
MUTATORS = {"update", "setdefault", "pop", "popitem", "append", "extend", "clear", "remove",
            "sort", "reverse", "insert", "add", "discard"}


def layout_errors(path: Path):
    root, *folders = path.parent.parts
    if not all(re.fullmatch(r"[a-z_][a-z0-9_]*", part) for part in (*folders, path.stem)):
        yield "use snake_case for packages, modules and law data files"
    if root == "law":
        if not folders and path.name not in {"__init__.py", "audit.py", "couple_2026.py", "filing_2026.py"}:
            yield "put shared tax rules under law/year_YYYY/ or their jurisdiction"
        if folders and not re.fullmatch(r"germany|usa|treaty|_utils|year_20\d\d", folders[0]):
            yield "unknown law folder, use a jurisdiction or year_YYYY"
        if folders and folders[0] in {"germany", "usa"} and path.name != "__init__.py":
            if len(folders) < 2 or not re.fullmatch(r"year_20\d\d", folders[1]):
                yield "put domestic law in law/<jurisdiction>/year_YYYY/"
    if root == "tests":
        if not folders and path.name not in {"__init__.py", "_germany_derived_facts.py", "generated_demo.py"}:
            yield "put tests in tests/yYYYY/ or tests/y_agnostic/"
        if folders and not re.fullmatch(r"y(?:20\d\d|_agnostic)", folders[0]):
            yield "use yYYYY or y_agnostic for test folders"
        if folders and not path.stem.startswith(("test_", "_")):
            yield "use test_*.py for discovery or _*.py for helpers"
    if root == "tax_pipeline":
        for folder in folders:
            if re.fullmatch(r"(?:y(?:ear)?_?)?\d{2,4}", folder) and not re.fullmatch(r"y20\d\d", folder):
                yield "use yYYYY for pipeline year folders"


def template_errors(path: Path):
    if path == Path("SUMMARY-BILINGUAL.jinja"):
        return
    try:
        stage = StageId.parse(path.stem)
    except ValueError:
        yield "use the rule StageId as the template name"
        return
    expected = Path() if stage.year_short == "25" else Path("20" + stage.year_short)
    if path.parent != expected:
        yield f"place the template in {TEMPLATES / expected}"


def function_name_ok(path: Path, name: str) -> bool:
    if re.fullmatch(r"[a-z0-9_]+", name):
        return True
    if name in TEST_HOOKS or re.fullmatch(r"visit_[A-Z][A-Za-z0-9_]*", name):
        return True
    if path.as_posix() == "tax_pipeline/intake/server.py" and name in {"do_GET", "do_POST"}:
        return True
    return (path.as_posix() == "tests/y_agnostic/test_legal_value_envelope.py"
            and name == "test_no_format_currency_inside_FormEntry_arg")


def mutation_errors(node: ast.FunctionDef | ast.AsyncFunctionDef):
    params = {a.arg for a in (*node.args.args, *node.args.kwonlyargs, *node.args.posonlyargs)}
    for expr in ast.walk(node):
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr in MUTATORS:
            target = expr.func.value
        elif isinstance(expr, (ast.Attribute, ast.Subscript)) and isinstance(expr.ctx, (ast.Store, ast.Del)):
            target = expr.value
        else:
            continue
        while isinstance(target, (ast.Attribute, ast.Subscript)):
            target = target.value
        if isinstance(target, ast.Name) and target.id in params:
            yield expr.lineno, f"do not mutate law input {target.id}"


def law_errors(node: ast.AST, path: Path):
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        yield "pass state as data and return a new result"
    if isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
        yield "use Decimal from a string or integer for law calculations"
    if isinstance(node, ast.Call):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        if name == "float":
            yield "avoid float conversion in law calculations"
        if name in EFFECT_CALLS:
            yield f"move {name} to the workspace adapter"
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                   else [f"{node.module}.{alias.name}" for alias in node.names])
        for module in modules:
            if module.split(".")[0] in EFFECT_MODULES:
                yield f"move {module} to the workspace adapter"
            legacy = ("year_2025" in path.parts or path.as_posix() in {
                "law/_utils/money.py", "law/treaty/dba_usa/pub_514_average_tax.py"})
            if module.startswith("tax_pipeline.") and not module.startswith("tax_pipeline.core."):
                if not (legacy and module.startswith(("tax_pipeline.y2025.germany_law", "tax_pipeline.y2025.us_law"))):
                    yield f"law may depend on tax_pipeline.core only, found {module}"
            year = re.search(r"(?:year_|_)(20\d\d)\b", path.as_posix())
            if year and any(y != year[1] for y in re.findall(r"\byear_(20\d\d)\b", module)):
                yield f"cross-year import of {module}, extract a shared helper instead"


def source_errors(path: Path, source: str):
    tree = ast.parse(source, filename=str(path))
    test = path.parts[0] == "tests" or path.name.endswith("_test.py")
    rule = path.parts[0] == "law" and path.as_posix() not in LAW_TOOLS and not test
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef)):
            names = set()
            for item in node.body:
                if isinstance(item, (*FUNCTIONS, ast.ClassDef)):
                    if item.name in names:
                        yield item.lineno, f"duplicate definition of {item.name}"
                    names.add(item.name)
        if isinstance(node, ast.ClassDef):
            pattern = r"_?[A-Z][A-Za-z0-9_]*" if test else r"_?[A-Z][A-Za-z0-9]*"
            if not re.fullmatch(pattern, node.name):
                yield node.lineno, f"use CapWords for class {node.name}"
        if isinstance(node, FUNCTIONS):
            if not function_name_ok(path, node.name):
                yield node.lineno, f"use snake_case for function {node.name}"
            for arg in node.args.defaults + node.args.kw_defaults:
                if isinstance(arg, (ast.List, ast.Dict, ast.Set)) or (
                    isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name)
                    and arg.func.id in {"list", "dict", "set", "bytearray"}
                ):
                    yield arg.lineno, "create mutable defaults inside the function"
            if rule:
                yield from mutation_errors(node)
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            yield node.lineno, "catch a named exception"
        if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
            yield node.lineno, "import explicit names"
        if rule:
            for error in law_errors(node, path):
                yield node.lineno, error


class EngineeringStandardsTest(unittest.TestCase):
    def test_repository(self):
        issues = []
        for folder in ("law", "tax_pipeline", "tests"):
            for file in sorted((ROOT / folder).rglob("*")):
                if not file.is_file() or file.suffix not in (".py", ".toml", ".jinja"):
                    continue
                path = file.relative_to(ROOT)
                if path.is_relative_to(TEMPLATES) and path.suffix == ".jinja":
                    issues.extend(f"{path}: {msg}" for msg in template_errors(path.relative_to(TEMPLATES)))
                if path.suffix == ".py" or (folder == "law" and path.suffix == ".toml"):
                    issues.extend(f"{path}: {msg}" for msg in layout_errors(path))
                if path.suffix == ".py":
                    if not (file.parent / "__init__.py").is_file():
                        issues.append(f"{path}: add a package __init__.py to {path.parent}")
                    issues.extend(f"{path}:{line}: {msg}" for line, msg in
                                  source_errors(path, file.read_text(encoding="utf-8")))
        if issues:
            self.fail("\n" + "\n".join(issues))

    def test_rejects_misplaced_or_misnamed_files(self):
        for path in ("law/usa/y2026/rates.py", "law/tax.py", "tests/y2026/rates_test.py",
                     "tests/test_rule.py", "tax_pipeline/year_2026/form.py", "tax_pipeline/y2026/BadName.py"):
            with self.subTest(path=path):
                self.assertTrue(list(layout_errors(Path(path))))
        for path in ("2026/DE25-TARIFF.jinja", "2026/not-a-stage.jinja"):
            self.assertTrue(list(template_errors(Path(path))))

    def test_rejects_unsafe_python(self):
        path = Path("law/usa/year_2026/rates.py")
        for text in ("def badName(): pass", "class bad_name: pass", "def add(a=[]): pass",
                     "def test_a(): pass\ndef test_a(): pass", "try: pass\nexcept: pass",
                     "from law import *", "import tax_pipeline.y2026.filing", "import os as system",
                     "from law.year_2025 import rates", "def f(facts): facts['tax'] = 1",
                     "def f(facts): facts['lots'].pop()", "def f(rows): rows[0]['amount'] = 0",
                     "def f(): global value", "path.read_text()", "x = 0.1", "float(amount)"):
            with self.subTest(source=text):
                self.assertTrue(list(source_errors(path, text)))

    def test_accepts_pure_helpers(self):
        path = Path("law/year_2026/portfolio.py")
        source = "from decimal import Decimal\ndef net(facts): return facts['a'] - Decimal('1.01')"
        self.assertEqual(list(layout_errors(path)), [])
        self.assertEqual(list(source_errors(path, source)), [])
        self.assertEqual(list(template_errors(Path("2026/DE26-INCOME.jinja"))), [])
