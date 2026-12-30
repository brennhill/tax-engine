# Engineering standards

Run `make check-standards` while editing. Run `make check` before delivery. The
[standards tests](../tests/y_agnostic/test_engineering_standards.py) participate
in both the invariant gate and ordinary test discovery. They inspect source
files on disk, including untracked files, without installing a linter or using
the network. A failure identifies the path, the line for Python violations and
the repair to make.

## Ownership and layout

| Responsibility | Location | Boundary |
| --- | --- | --- |
| Domestic calculation and annual constants | `law/germany/year_YYYY/`, `law/usa/year_YYYY/` | Keep related pure rules together. Keep cited amounts and rates in TOML beside their owner. |
| Treaty eligibility, ordering and relief | `law/treaty/` | Record the article, source and residence roles, domestic authority, currency and affected form field. |
| Shared annual calculations and orchestration | `law/year_YYYY/` | Reuse the domestic and treaty owners. Keep input parsing and file access in adapters. |
| Rule graph contracts | `tax_pipeline/core/` | Own stage identifiers, declarations, validation, fingerprints and trace types once. |
| Workspace, evidence, filing and replay | `tax_pipeline/yYYYY/` | Validate input types, load evidence, execute the graph and project declared values. |
| Rule explanations | `tax_pipeline/narrative/templates/YYYY/<StageId>.jinja` | Show cited facts, formula, rounding and output. Leave legal arithmetic to the rule. |
| Year-specific and shared tests | `tests/yYYYY/`, `tests/y_agnostic/` | Exercise numeric results and error cases separately from general architecture. |
| Synthetic cases | Beside the relevant test or in `tests/fixtures/` | Keep real taxpayer documents and outputs in private workspaces. |

Preserve existing imports, rule IDs and replayable fixtures when improving an
owner. The existing top-level 2026 law entry points, 2025 shadow tests and
templates, treaty data folders and shared test helpers retain their locations.
Use a new owner only when the responsibility cannot fit an existing one.
Describe that boundary in the change and extend the layout check with a
positive and a negative case when introducing a new convention.

## Automated checks

- Use lowercase `snake_case` for Python modules, packages, functions and law
  TOML filenames. Use `CapWords` for classes. Test classes can include
  underscores to preserve statute numbers. Preserve framework callback names.
- Use `test_*.py` for discoverable test modules and `_*.py` for test helpers.
  Include `__init__.py` in Python packages. Use `year_2026` in domestic law,
  `y2026` in pipeline code and tests, and `2026` for narrative templates.
  The existing [StageId parser](../tax_pipeline/core/stage_id.py) validates
  template stems such as `DE26-INCOME` against their year directory.
- Avoid duplicate function or class definitions in the same module or class,
  wildcard imports, bare exception handlers and shared mutable default arguments.
- In calculation modules, use integers or `Decimal` constructed from decimal
  strings. The gate rejects floating-point literals and direct `float()` calls.
  It also checks for global or nonlocal declarations, direct parameter writes,
  common I/O and clock calls, and imports of common effectful modules.
- Annual law code must not import another year's rules. Dependencies on the
  pipeline are limited to core contracts. The 2025 compatibility references
  and audit and constant-loading tools have narrow exceptions.

The gate checks Python under `law/`, `tax_pipeline/` and `tests/`, law TOML
paths and narrative templates. It is a static check. Review indirect mutation,
aliases and effects through helper functions as part of code review.

## Review and verification

1. **Name the facts.** Prefer precise domain terms. Include the taxpayer role
   where amounts belong to different people. End amounts with `_eur` or
   `_usd`, name exchange rates by direction such as `usd_per_eur`, and
   distinguish gross, taxable, credited and paid amounts. Use upper snake case
   for constants.
2. **Make rules reproducible.** Treat inputs as immutable. Obtain all case
   facts from declared inputs, return fresh values, and apply explicit
   rounding at the statutory step. Missing inputs or unsupported positions
   must raise a specific error or return a documented `not_applicable`.
3. **Prove the calculation.** Cite the controlling authority beside the code
   and test. Include an official URL in rule metadata or the law specification.
   Use independent numeric expectations, boundary cases and tests for invalid
   facts. For changes affecting filing, exercise the saved return and replay.
   Check who owns each spouse's inputs and outputs, especially across elections.
4. **Review the evidence.** Follow the [signing and form reference
   procedures](../CONTRIBUTING.md) for changed law files. Inspect the diff
   before signing. Run `make check-urls` when rechecking source availability.
   A matching digest verifies file integrity. Authoritative text and
   independently calculated cases establish whether a rule is correct.

## Local analysis tools

Run `make quality-install` once to create an isolated Python 3.14 environment
from the pinned development tool list. Run `make quality` alongside `make check`.
It checks repository-wide Python errors, deeper lint and type analysis for
2026, security warnings and signed law drift. Use `make quality-report` for
complexity and the unfiltered medium/high security report. The blocking
security scan excludes the frozen 2025 bilingual Markdown generator, which
Bandit flags for disabled HTML escaping. Keep generated Markdown private and
sanitize it before any HTML rendering. The complete scan reports that warning.

The 2026 input schema belongs in `tax_pipeline/y2026/inputs.py`. Household
and workspace adapters both consume that module. Keep orchestration imports
out of input conversion. The workspace module preserves its public entry points.

## 2026 calculation ownership

| Responsibility | Module under `law/` |
| --- | --- |
| German earnings, insurance and work expenses | `germany/year_2026/income.py` |
| Assessment units, tariff and household reductions | `germany/year_2026/tariff.py` |
| German investment income and assessment | `germany/year_2026/capital.py` |
| German surcharge and payment reconciliation | `germany/year_2026/settlement.py` |
| US business, Medicare and taxable income | `usa/year_2026/income.py` |
| US filing schedules, ordinary and preferential rates, NIIT | `usa/year_2026/rates.py` |
| US minimum tax and adjustments | `usa/year_2026/amt.py` |
| Foreign tax events, ownership, limitations and carryovers | `usa/year_2026/foreign_tax_credit.py` |
| US payments and account reporting | `usa/year_2026/settlement.py` |
| Household eligibility and filing groups | `year_2026/elections.py` |
| Country graphs and per-person allocation | `year_2026/household.py` |
| Dual-currency holdings and sales | `year_2026/portfolio.py` |
| Form destinations and per-person schedule routing | `filing_2026.py` |
| Independent numeric checks | `year_2026/review.py` |

Import each calculation from its owner. The former `joint.py` and
`separate.py` modules retain compatibility exports. Keep annual constants
beside their consuming module. When changing rules, sign the changed Python
and TOML files, review the registry diff and run both verification targets.

The graph accepts named facts. Validate external data before graph execution.
Use frozen records for related internal values such as rate schedules and
investment sources. Build fresh result mappings so a repeated run on the same
inputs has the same result. Keep filesystem access in the adapters.

`make quality` enforces a Radon cyclomatic complexity maximum of 20 for 2026
law and adapter functions. Its generated tests use deterministic Hypothesis
cases for German splitting, married US rate schedules and domestic loss
allocation. These complement the statutory examples in `tests/y2026/`.
