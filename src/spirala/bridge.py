"""Jádro MQTT mostu Spirály – bez vlastního Modbus spojení a bez MQTT klienta.

Most dostane dvě funkce:

- ``executor(fn, priority)`` – provede ``fn(modbus_client)`` na sběrnici a vrátí výsledek
  (samostatná služba: vlastní spojení se zámkem; aplikace se sdílenou sběrnicí: svou frontu),
- ``publish(topic, payload, retain)`` – odešle zprávu (payload je dict nebo text).
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from spirala.device import Spirala
from spirala.eeprom import EEPROM_DBS, EepromBudget, PowerLossRestorer
from spirala.ha_discovery import discovery_messages
from spirala.snapshot import build_full, build_snapshot

logger = logging.getLogger(__name__)

PRIO_CRITICAL, PRIO_HIGH, PRIO_LOW = 0, 10, 30

Executor = Callable[[Callable[[Any], Any], int], Any]
Publish = Callable[[str, Any, bool], None]

ONLINE, OFFLINE = "online", "offline"

DEFAULT_ALLOWED_SET = frozenset({8, 18, 19, 20, 21, 22, 40, 41, 42, 43, 44, 45, 51, 52, 56, 57, 58, 59, 60})
DEFAULT_SET_LIMITS = {
    8: (20.0, 100.0),  # omezení výkonu kompresoru %
    18: (10.0, 55.0),  # žádaná teplota okruhu 1
    19: (10.0, 55.0),  # žádaná teplota okruhu 2
    20: (20.0, 55.0),  # žádaná teplota TUV
    21: (10.0, 35.0),  # žádaná teplota prostoru 1
    22: (10.0, 35.0),  # žádaná teplota prostoru 2
}

# Stroj desetinné hodnoty kvantuje (49,90 → 49,887 %).
VERIFY_TOLERANCE = 1 / 32
VERIFY_INTERVAL_S = 1.5
VERIFY_POLLS_EEPROM = 6  # zápis EEPROM registru se promítne za > 1,5 s
WRITE_ATTEMPTS = 2


class SpiralaBridge:
    def __init__(
        self,
        executor: Executor,
        publish: Publish,
        *,
        unit: int = 60,
        prefix: str = "spirala",
        allowed_set=DEFAULT_ALLOWED_SET,
        set_limits=DEFAULT_SET_LIMITS,
        eeprom_max_per_day: int = 6,
        tz: str = "Europe/Prague",
        state_path=None,
        discovery: str = "all",
        discovery_prefix: str = "homeassistant",
        verify_sleep: Callable[[float], None] = time.sleep,
    ):
        self.executor = executor
        self.publish = publish
        self.unit = unit
        self.prefix = prefix.rstrip("/")
        self.allowed_set = frozenset(allowed_set)
        self.set_limits = dict(set_limits)
        self.discovery = discovery
        self.discovery_prefix = discovery_prefix
        self.verify_sleep = verify_sleep
        self.availability_topic = f"{self.prefix}/status"
        self.set_topic_filter = f"{self.prefix}/set/#"
        self.last_snapshot: dict | None = None
        self.last_full: dict | None = None
        self._budget = EepromBudget(max_per_day=eeprom_max_per_day, tz=tz, state_path=state_path)
        self._budget_lock = threading.Lock()
        self._restorer = PowerLossRestorer()
        discovery_messages("x", "x", mode=discovery)  # chybný režim → ValueError hned při startu

    # ---------- EEPROM ----------
    def eeprom_writes_today(self) -> int:
        with self._budget_lock:
            return self._budget.count_today(datetime.now(timezone.utc))

    def _eeprom_take(self, db: int, value, critical: bool) -> bool:
        if db not in EEPROM_DBS:
            return True
        with self._budget_lock:
            now = datetime.now(timezone.utc)
            ok = self._budget.take(db, now, critical=critical)
            count = self._budget.count_today(now)
        if ok:
            logger.warning("EEPROM write db=%d value=%s critical=%s (today %d)", db, value, critical, count)
        else:
            logger.error("EEPROM budget exhausted (%d/day) – refused db=%d value=%s", count, db, value)
        return ok

    # ---------- MQTT ----------
    def on_connect(self) -> None:
        self.publish(self.availability_topic, ONLINE, True)
        for topic, cfg in discovery_messages(
            self.prefix, self.availability_topic, mode=self.discovery, discovery_prefix=self.discovery_prefix
        ):
            self.publish(topic, cfg, True)

    def poll(self) -> dict | None:
        try:
            snap = self.executor(lambda c: build_snapshot(Spirala(c, unit=self.unit, retries=3)), PRIO_HIGH)
        except Exception:
            logger.exception("Spirala snapshot read failed")
            return None
        snap["eeprom_writes_today"] = self.eeprom_writes_today()
        self.last_snapshot = snap
        self.publish(self.prefix, snap, True)
        return snap

    def poll_full(self) -> dict | None:
        try:
            full = self.executor(lambda c: build_full(Spirala(c, unit=self.unit, retries=3)), PRIO_LOW)
        except Exception:
            logger.exception("Spirala full dump failed")
            return None
        self.last_full = full
        for db, value in self._restorer.actions(time.time(), full):
            logger.warning("[power-loss] db %d = 0 after Spirala restart → restoring %s", db, value)
            self.write(db, value, critical=True)
        return full

    def handle_set(self, db: int | str, payload: str) -> bool:
        """Zápis z MQTT `<prefix>/set/<db>`: kontrola povolení a rozsahu, zápis, ověření, nový snímek."""
        try:
            db = int(db)
        except (TypeError, ValueError):
            logger.warning("[set] non-numeric register %r", db)
            return False
        if db not in self.allowed_set:
            logger.warning("[set] register %d is not allowed", db)
            return False
        try:
            value = float(str(payload).strip())
        except ValueError:
            logger.warning("[set] non-numeric payload %r for db %d", payload, db)
            return False
        lo, hi = self.set_limits.get(db, (-math.inf, math.inf))
        if not math.isfinite(value) or not lo <= value <= hi:
            logger.warning("[set] rejected db %d = %r (allowed %s–%s)", db, payload, lo, hi)
            return False
        try:
            Spirala.__new__(Spirala).encode_for_address(db, value)
        except ValueError as e:
            logger.warning("[set] rejected db %d = %r: %s", db, payload, e)
            return False
        # návrat na ekviterm stroje (vypnutí dálkového řízení) projde i přes vyčerpaný rozpočet
        ok = self.write(db, value, critical=(db == 41 and value == 2))
        if ok:
            self.poll()
        return ok

    # ---------- zápis s ověřením ----------
    def write(self, db: int, value: float, critical: bool = False) -> bool:
        """Zapíše registr a ověří zpětným čtením (bez kontroly allowed_set / set_limits).

        Když registr hodnotu už má, nezapisuje se. Každý pokus o zápis do EEPROM registru se počítá.
        """
        try:
            return bool(self.executor(lambda c: self._set_and_verify(c, db, value, critical), PRIO_CRITICAL))
        except Exception:
            logger.exception("write db %d = %s failed", db, value)
            return False

    def _matches(self, spirala: Spirala, db: int, value) -> tuple[bool, Any]:
        actual = spirala.decode_for_address(db, spirala.getRawValue(db))
        return actual is not None and abs(float(actual) - float(value)) <= VERIFY_TOLERANCE, actual

    def _set_and_verify(self, client, db: int, value, critical: bool) -> bool:
        spirala = Spirala(client, unit=self.unit, retries=3)
        if db not in spirala._WRITEABLE_ADDRESSES:
            logger.warning("write db=%d rejected: register is not writable", db)
            return False
        try:
            spirala.encode_for_address(db, value)
        except ValueError as e:
            logger.warning("write db=%d rejected: %s", db, e)
            return False
        spirala.refresh()
        try:
            same, _ = self._matches(spirala, db, value)
        except Exception as e:
            if db in EEPROM_DBS:
                logger.warning("pre-read failed db=%d: %s – no blind EEPROM write", db, e)
                return False
            logger.warning("pre-read failed db=%d: %s", db, e)
            same = False
        if same:
            return True
        actual = None
        for attempt in range(1, WRITE_ATTEMPTS + 1):
            if not self._eeprom_take(db, value, critical):
                return False
            try:
                spirala.set_property(db, value)
            except (PermissionError, ValueError) as e:
                logger.warning("write db=%d rejected: %s", db, e)
                return False
            for _ in range(VERIFY_POLLS_EEPROM if db in EEPROM_DBS else 1):
                self.verify_sleep(VERIFY_INTERVAL_S)
                spirala.refresh()
                same, actual = self._matches(spirala, db, value)
                if same:
                    return True
            logger.warning(
                "verify mismatch db=%d attempt=%d expected=%s actual=%s", db, attempt, value, actual
            )
        return False
