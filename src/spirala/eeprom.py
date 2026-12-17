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
    (20, "zadana_teplota_TUV", "zadana_teplota_tuv", (20.0, 60.0)),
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
    """`power_loss_restore` s pojistkami: nula musí být ve dvou výpisech po sobě (chyba čtení),
    stejný db se obnovuje nejvýš jednou za `cooldown_s` a při selhání zápisu nejvýš `max_attempts`
    krát s odstupem `retry_delay_s` (pak následuje plný `cooldown_s`)."""

    def __init__(
        self,
        cooldown_s: float = 6 * 3600,
        retry_delay_s: float = 10 * 60,
        max_attempts: int = 2,
    ):
        self.cooldown_s = cooldown_s
        self.retry_delay_s = retry_delay_s
        self.max_attempts = max(1, max_attempts)
        self.pending: set[int] = set()
        self.next_allowed: dict[int, float] = {}
        self.fail_count: dict[int, int] = {}

    def actions(self, now_ts: float, full: dict) -> list[tuple[int, float]]:
        found = power_loss_restore(full)
        seen = {db for db, _ in found}
        for db in list(self.fail_count):
            if db not in seen:
                del self.fail_count[db]
        out = [
            (db, v)
            for db, v in found
            if db in self.pending and now_ts >= self.next_allowed.get(db, float("-inf"))
        ]
        self.pending = seen
        for db, _ in out:
            # Bezpečný výchozí stav: plný cooldown, pokud volající neoznámí výsledek přes mark_result().
            self.next_allowed[db] = now_ts + self.cooldown_s
        return out

    def mark_result(self, db: int, now_ts: float, ok: bool) -> None:
        """Aktualizuje cooldown podle výsledku zápisu (omezený počet opakování při chybě)."""
        self.pending.discard(db)
        if ok:
            self.fail_count.pop(db, None)
            self.next_allowed[db] = now_ts + self.cooldown_s
            return
        fails = self.fail_count.get(db, 0) + 1
        if fails < self.max_attempts:
            self.fail_count[db] = fails
            self.next_allowed[db] = now_ts + self.retry_delay_s
        else:
            self.fail_count.pop(db, None)
            self.next_allowed[db] = now_ts + self.cooldown_s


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
            day = datetime.strptime(data["day"], "%Y-%m-%d").date()
            count = int(data["count"])
            if count < 0:
                raise ValueError(f"negative count: {count}")
            self.day = day
            self.count = count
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
            parent = os.path.dirname(self.state_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"day": self.day.isoformat(), "count": self.count}, f)
                f.flush()
                os.fsync(f.fileno())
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
