"""Kódování registrů Spirály.

Proměnné (db 0–39) jsou fixed-point int16 / 256. Konstanty (db 40–199) mají vlastní kódování
podle „decode flagu“ v tabulce `Spirala.DATA_STRUCTURE_CONSTANTS`:

    "u8"    uint8 (celé kladné 0–255)
    "u16"   uint16
    "i8"    int8 se znaménkem
    "s2"    raw / 2 – krok 0,5 (teploty prostoru, strmost křivky)
    "s2i"   int8 / 2 – se znaménkem, krok 0,5 (posun křivky; −1,0 = raw 254)
    "s10"   raw / 10 – krok 0,1
    "fp"    fixed-point int16 / 256
    "bool"  ano/ne (1/0)
"""

from __future__ import annotations

import math

# Hodnoty, které stroj vrací místo teploty u nepřipojeného nebo vadného čidla.
SENTINELS = frozenset({52480, 52224, 51968})
_NONE_RAW = 51968


def _check_finite(value) -> None:
    if isinstance(value, bool):
        return
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"hodnota není konečné číslo: {value!r}")


def unpack_value(raw: int) -> float | None:
    """Fixed-point int16 / 256 → float; sentinel → None."""
    if raw in SENTINELS:
        return None
    if raw > 32767:
        return -(65536 - raw) / 256
    return raw / 256


def pack_value(value) -> int:
    """Inverze `unpack_value` (None → sentinel)."""
    if value is None:
        return _NONE_RAW
    _check_finite(value)
    raw = int(round(value * 256))
    if raw < -32768 or raw > 32767:
        raise ValueError(f"value out of int16 fixed-point range: {value}")
    return 65536 + raw if raw < 0 else raw


def _int8(raw: int) -> int:
    b = raw & 0xFF
    return b - 256 if b >= 128 else b


def decode_constant(raw: int, flag: str):
    """Dekóduje surový registr konstanty podle decode flagu."""
    if flag == "bool":
        return bool(raw & 0xFF)
    if flag == "u8":
        return raw & 0xFF
    if flag == "u16":
        return raw
    if flag == "i8":
        return _int8(raw)
    if flag == "s2":
        return (raw & 0xFF) / 2
    if flag == "s2i":
        return _int8(raw) / 2
    if flag == "s10":
        return (raw & 0xFF) / 10
    if flag == "fp":
        return -(65536 - raw) / 256 if raw > 32767 else raw / 256
    raise ValueError(f"unknown decode flag: {flag!r}")


def encode_constant(value, flag: str) -> int:
    """Inverze `decode_constant`."""
    if flag == "bool":
        if isinstance(value, bool):
            return 1 if value else 0
        if isinstance(value, (int, float)) and math.isfinite(value) and value in (0, 1):
            return int(value)
        raise ValueError(f"{value!r} není platná bool hodnota (očekáváno 0/1)")
    if flag in ("u8", "u16"):
        _check_finite(value)
        raw = int(round(value))
        if raw < 0 or raw > (0xFF if flag == "u8" else 0xFFFF):
            raise ValueError(f"{value} mimo rozsah {flag}")
        return raw
    if flag in ("i8", "s2i"):
        _check_finite(value)
        raw = int(round(value * (2 if flag == "s2i" else 1)))
        if raw < -128 or raw > 127:
            raise ValueError(f"{value} mimo rozsah {flag}")
        return raw & 0xFF
    if flag in ("s2", "s10"):
        _check_finite(value)
        raw = int(round(value * (2 if flag == "s2" else 10)))
        if raw < 0 or raw > 0xFF:
            raise ValueError(f"{value} mimo rozsah {flag}")
        return raw
    if flag == "fp":
        _check_finite(value)
        raw = int(round(value * 256))
        if raw < -32768 or raw > 32767:
            raise ValueError(f"{value} mimo rozsah {flag}")
        return 65536 + raw if raw < 0 else raw
    raise ValueError(f"unknown decode flag: {flag!r}")
