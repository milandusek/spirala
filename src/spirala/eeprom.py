"""Ochrana EEPROM stroje a obnova po výpadku proudu.

- Rozpočet zápisů do EEPROM: db 20 ↔ db 51, db 21 ↔ db 133, db 22 a všechny konstanty (db 40+)
  se zapisují do EEPROM s omezeným počtem přepisů. Denní počet se může ukládat do souboru,
  aby přežil restart služby.
- Obnova po výpadku proudu: proměnné db 20 (žádaná TUV) a db 21 (žádaná teplota prostoru)
  jsou po startu stroje 0; v ekvitermním režimu pak stroj netopí. Hodnoty se vrátí z konstant
  db 51 / db 133, které výpadek přežijí.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

# (proměnná db, jméno proměnné v plném výpisu, jméno konstanty, rozsah platné konstanty)
_RESTORE = (
    (21, "zadana_teplota_prostoru_1", "nastavena_byt_1", (10.0, 35.0)),
    (20, "zadana_teplota_TUV", "zadana_teplota_tuv", (30.0, 55.0)),
)

EEPROM_DBS = frozenset({20, 21, 22}) | frozenset(range(40, 200))


def power_loss_restore(full: dict) -> list[tuple[int, float]]:
    """Zápisy, které vrátí vynulované proměnné na hodnotu jejich konstanty."""
    variables, constants = full.get("variables") or {}, full.get("constants") or {}
    out = []
    for db, var, const, (lo, hi) in _RESTORE:
        value = (variables.get(var) or {}).get("value")
        ref = constants.get(const)
        if value is None or value != 0 or ref is None:
            continue
        if lo <= ref <= hi:
            out.append((db, ref))
    return out


class PowerLossRestorer:
    """`power_loss_restore` s pojistkami: nula musí být ve dvou výpisech po sobě (chyba čtení)
    a stejný db se obnovuje nejvýš jednou za `cooldown_s`."""

    def __init__(self, cooldown_s: float = 6 * 3600):
        self.cooldown_s = cooldown_s
        self.pending: set[int] = set()
        self.last: dict[int, float] = {}

    def actions(self, now_ts: float, full: dict) -> list[tuple[int, float]]:
        found = power_loss_restore(full)
        seen = {db for db, _ in found}
        out = [
            (db, v)
            for db, v in found
            if db in self.pending and now_ts - self.last.get(db, float("-inf")) >= self.cooldown_s
        ]
        self.pending = seen
        for db, _ in out:
            self.last[db] = now_ts
        return out


class EepromBudget:
    """Denní počítadlo zápisů do EEPROM (den podle místního času `tz`).

    Nad `max_per_day` se běžné zápisy odmítnou; `critical` (návrat na ekviterm, obnova po výpadku)
    projde vždy, ale počítá se. Se `state_path` se stav ukládá do JSON souboru a přežije restart.
    """

    def __init__(
        self,
        max_per_day: int = 6,
        tz: str = "Europe/Prague",
        state_path: str | os.PathLike | None = None,
    ):
        self.max_per_day = max_per_day
        self.tz = ZoneInfo(tz)
        self.state_path = os.fspath(state_path) if state_path is not None else None
        self.day = None
        self.count = 0
        self._load()

    def _load(self) -> None:
        if not self.state_path or not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, encoding="utf-8") as f:
                data = json.load(f)
            self.day = datetime.strptime(data["day"], "%Y-%m-%d").date()
            self.count = int(data["count"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning(
                "EEPROM budget: cannot read state file %s (%s) – starting from 0", self.state_path, e
            )
            self.day, self.count = None, 0

    def _save(self) -> None:
        if not self.state_path:
            return
        tmp = self.state_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"day": self.day.isoformat(), "count": self.count}, f)
            os.replace(tmp, self.state_path)
        except OSError as e:
            logger.error("EEPROM budget: cannot write state file %s: %s", self.state_path, e)

    def _roll(self, now: datetime) -> None:
        day = now.astimezone(self.tz).date()
        if day != self.day:
            self.day, self.count = day, 0

    def take(self, db: int, now: datetime, critical: bool = False) -> bool:
        if db not in EEPROM_DBS:
            return True
        self._roll(now)
        if not critical and self.count >= self.max_per_day:
            return False
        self.count += 1
        self._save()
        return True

    def count_today(self, now: datetime) -> int:
        self._roll(now)
        return self.count
