"""Offline 2026 complexity gate and deterministic generated-law checks."""

import sys
import unittest
from decimal import Decimal
from pathlib import Path

from hypothesis import example, given, settings, strategies as st
from radon.complexity import cc_visit

from law.germany.year_2026.tariff import splitting
from law.usa.year_2026.rates import rates
from law.usa.year_2026.foreign_tax_credit import BASKETS, domestic_loss_allocation


def check_complexity(paths):
    errors = []
    for path in paths:
        for file in sorted(path.rglob("*.py")) if path.is_dir() else [path]:
            for block in cc_visit(file.read_text(encoding="utf-8")):
                if block.complexity > 20:
                    errors.append(f"{file}:{block.lineno} {block.name} complexity {block.complexity} exceeds 20")
    if errors:
        raise SystemExit("\n".join(errors))


cases = settings(max_examples=200, derandomize=True, database=None, deadline=None)


class StatutoryProperties(unittest.TestCase):
    @cases
    @given(st.integers(0, 200_000_000))
    @example(1_234_800)
    @example(6_987_899)
    def test_splitting(self, cents):
        # EStG §32a(1),(5). Floor tax before doubling.
        def tax(amount, status):
            return splitting(dict(joint_zve_eur=amount, de_filing=status, service_eur=Decimal(0),
                                  craft_eur=Decimal(0), minijob_eur=Decimal(0)))["ordinary_tax_eur"]

        base = Decimal(cents) / 100
        self.assertEqual(tax(base * 2, "married_joint"), 2 * tax(base, "single"))
        self.assertEqual(tax(Decimal(120000), "married_joint"), 28466)

    @cases
    @given(st.integers(0, 2_000_000))
    @example(384350)
    def test_married_rate_schedules(self, amount):
        # IRC §1(j), Rev. Proc. 2025-32 §4.01 Tables 1 and 4.
        self.assertEqual(rates(Decimal(amount * 2), "mfj"), 2 * rates(Decimal(amount), "mfs"))
        self.assertEqual(rates(Decimal(768700), "mfj"), Decimal("206583.50"))

    @cases
    @given(st.lists(st.integers(0, 500000), min_size=3, max_size=3), st.integers(0, 100000))
    def test_domestic_loss_conservation(self, amounts, gift):
        # IRC §904(g), Form 1116 lines 15–17. Allocate each cent once.
        loss = Decimal(min(gift, sum(amounts))) / 100
        total = Decimal(sum(amounts)) / 100
        bases = {}
        for prefix in ("", "amt_"):
            bases[prefix + "worldwide_usd"] = total - loss
            for key, amount in zip(BASKETS, amounts, strict=True):
                bases[prefix + key + "_foreign_usd"] = Decimal(amount) / 100
        original = bases.copy()
        result = domestic_loss_allocation({"amtftc_method": "standard", "charity_usd": loss}, bases)
        self.assertEqual(bases, original)
        for prefix in ("", "amt_"):
            remaining = [result[prefix + key + "_foreign_usd"] for key in BASKETS]
            self.assertGreaterEqual(min(remaining), 0)
            self.assertEqual(sum(remaining) + loss - total, 0)


if __name__ == "__main__":
    check_complexity(map(Path, sys.argv[1:]))
    unittest.main(argv=sys.argv[:1])
