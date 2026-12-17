"""Meze zapisovatelných konstant.

Surové meze jsou z tabulky „Datové body – konstanty řada F“ veřejného protokolu výrobce
(Modbus protokol Spirála 1-2021) – jen u registrů, jejichž význam odpovídá jménu v knihovně.
Meze jsou v surových jednotkách registru; `constant_range` je převede podle kódování a zúží
podle `min`/`max` v mapě knihovny.

Registry bez meze v protokolu (nebo s jiným významem než v knihovně) mají jen relativní mez:
změna nejvýš o ±50 % aktuální hodnoty, aspoň o 5 kroků kódování (`relative_range`).
"""

from __future__ import annotations

from spirala.device import Spirala

_U8_120 = (0, 120)

# db → (surová dolní mez, surová horní mez)
PDF_RAW_LIMITS: dict[int, tuple[int, int]] = {
    40: (0, 1), 41: (0, 4), 42: (-15, 15), 43: (20, 80), 44: (1, 25),
    50: (10, 45), 51: (20, 80), 52: (1, 25), 53: (1, 125), 54: (2, 40),
    56: (0, 1), 57: (10, 100), 58: (0, 90), 59: (1, 25), 60: (10, 125),
    63: (0, 110), 64: (0, 10), 65: (0, 110), 66: (0, 10),
    67: (2, 125), 68: (2, 125), 69: (2, 125), 70: (2, 125), 71: (1, 125), 72: (0, 50), 73: (3, 123),
    74: (0, 1), 75: (1, 125), 76: (1, 125), 77: (0, 1), 78: (1, 125), 79: (1, 125),
    80: (10, 125), 81: (1, 125), 84: (0, 80), 85: (0, 80), 86: (17, 120),
    87: (0, 1), 88: (0, 1), 89: (0, 1), 90: (0, 1),
    91: (-125, 125), 92: (-15, 10), 93: (0, 100), 94: (10, 125), 95: (-50, 50),
    96: (20, 70), 97: (20, 70), 98: (20, 70), 99: (0, 1),
    100: (10, 125), 101: (0, 100), 102: (10, 100), 103: (0, 100),
    109: (0, 125), 110: (-99, 125), 111: (0, 1), 112: (0, 1), 113: (0, 7), 114: (0, 125),
    115: (0, 1), 116: (0, 1), 118: (3, 12), 119: (5, 90),
    120: _U8_120, 121: _U8_120, 122: _U8_120, 123: _U8_120, 124: _U8_120,
    126: (10, 125), 127: _U8_120, 128: _U8_120, 129: _U8_120,
    130: _U8_120, 131: _U8_120, 132: _U8_120,
    133: (10, 70), 134: (5, 60), 135: (-10, 10), 136: (10, 70), 137: (5, 60), 138: (-10, 10),
    139: (0, 1), 140: (0, 1), 141: (0, 4),
    143: _U8_120, 144: _U8_120, 145: _U8_120, 146: (5, 30), 147: (5, 30), 148: (20, 80),
    151: (0, 20),
}  # fmt: skip

_SCALE = {"s2": 2, "s2i": 2, "s10": 10}
_SIGNED = frozenset({"i8", "s2i", "fp"})
# rozsah, který kódování vůbec umí (v jednotkách knihovny)
_ENCODABLE = {
    "bool": (0, 1),
    "u8": (0, 255),
    "u16": (0, 65535),
    "i8": (-128, 127),
    "s2": (0, 127.5),
    "s2i": (-64, 63.5),
    "s10": (0, 25.5),
}


def _flag(db: int) -> str | None:
    defn = Spirala._constant_def(db)
    return None if defn is None else defn.get("decode", "u8")


def step_for(db: int) -> float:
    """Nejmenší krok hodnoty podle kódování (1, 0,5 nebo 0,1)."""
    scale = _SCALE.get(_flag(db) or "u8", 1)
    return 1 if scale == 1 else 1 / scale


def _clip(db: int, lo, hi):
    flag = _flag(db) or "u8"
    if flag not in _SIGNED:
        lo = max(lo, 0)
    enc = _ENCODABLE.get(flag)
    if enc is not None:
        lo, hi = max(lo, enc[0]), min(hi, enc[1])
    return lo, hi


def constant_range(db: int) -> tuple[float, float] | None:
    """Pevná mez konstanty v jednotkách knihovny, nebo None, když ji protokol neuvádí."""
    defn = Spirala._constant_def(db)
    if defn is None:
        return None
    flag = defn.get("decode", "u8")
    if db in PDF_RAW_LIMITS:
        raw_lo, raw_hi = PDF_RAW_LIMITS[db]
        scale = _SCALE.get(flag, 1)
        lo, hi = (raw_lo / scale, raw_hi / scale) if scale != 1 else (raw_lo, raw_hi)
    elif flag == "bool":
        lo, hi = 0, 1
    else:
        return None
    if defn.get("min") is not None:
        lo = max(lo, defn["min"])
    if defn.get("max") is not None:
        hi = min(hi, defn["max"])
    return _clip(db, lo, hi)


def relative_range(db: int, current: float) -> tuple[float, float]:
    """Mez pro registr bez pevné meze: aktuální hodnota ±50 %, aspoň ±5 kroků kódování."""
    d = max(abs(current) * 0.5, 5 * step_for(db))
    return _clip(db, current - d, current + d)
