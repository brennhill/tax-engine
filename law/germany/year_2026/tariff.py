"""2026 German tariff.
audit_hash: sha256:220e52863ddb744be7ca028cd7c3e05357f21f2fa8053fe38a4a2968870b5db0
"""
from decimal import Decimal as D
from pathlib import Path
from types import MappingProxyType

from law._utils.constants import load_constants

_CONSTANTS = MappingProxyType(load_constants(Path(__file__).with_suffix(".toml")))


def units(f):
    # EStG §§26a,26b,32a(5). Absent spouses have no allowance.
    status = f.get("de_filing", "married_joint")
    if status not in ("married_joint", "single", "married_separate"):
        raise ValueError("Check German assessment election")
    return 2 if status == "married_joint" else 1

def splitting(f):
    # EStG § 32a(1), (5), VZ 2026. Floor before applying the tariff
    # and again before doubling the tax.
    x = f["joint_zve_eur"] // units(f)
    if x <= _CONSTANTS["GROUND"]:
        tax = D(0)
    elif x <= _CONSTANTS["ZONE_ONE"]:
        y = (x - _CONSTANTS["GROUND"]) / 10000
        tax = (_CONSTANTS["Y_FACTOR"] * y + _CONSTANTS["Y_LINEAR"]) * y
    elif x <= _CONSTANTS["ZONE_TWO"]:
        z = (x - _CONSTANTS["ZONE_ONE"]) / 10000
        tax = (_CONSTANTS["Z_FACTOR"] * z + _CONSTANTS["Z_LINEAR"]) * z + _CONSTANTS["Z_OFFSET"]
    elif x <= _CONSTANTS["TOP_BOUND"]:
        tax = _CONSTANTS["HIGH_RATE"] * x - _CONSTANTS["HIGH_OFFSET"]
    else:
        tax = _CONSTANTS["TOP_RATE"] * x - _CONSTANTS["TOP_OFFSET"]
    tariff = (tax // 1) * units(f)
    # EStG §35a(1)–(5). Eligible, documented expenses after exclusions.
    # §26a(2), §35a(5) one shared household, ordinary half caps on
    # separate assessments. Alternative agreed splits require review.
    divisor = 2 if f.get("de_filing", "married_joint") == "married_separate" else 1
    caps = {"service_eur": _CONSTANTS["SERVICE_CAP"], "craft_eur": _CONSTANTS["CRAFT_CAP"],
            "minijob_eur": _CONSTANTS["MINIJOB_CAP"]}
    relief = sum((min(cap / divisor, f.get(key, D(0)) * _CONSTANTS["SERVICE_RATE"])
                 for key, cap in caps.items()), D(0))
    applied = min(tariff, relief.quantize(D("0.01")))
    return {"half_zve_eur": x, "tariff_eur": tariff, "household_credit_eur": applied,
            "ordinary_tax_eur": tariff - applied}
