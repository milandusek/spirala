"""Vlastní Modbus spojení pro samostatné použití (CLI, služba `spirala mqtt`)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from pymodbus.client import ModbusSerialClient, ModbusTcpClient

logger = logging.getLogger(__name__)


def make_client(
    host: str | None = None,
    port: int = 502,
    serial: str | None = None,
    baud: int = 19200,
    timeout: float = 3.0,
    parity: str = "E",
):
    """Modbus TCP (brána RS485, např. EW11 nebo mbusd) nebo přímo Modbus RTU po sériové lince.

    Linka stroje je z výroby 19200 Bd, 8 datových bitů, sudá parita, 1 stop bit (rychlost jde
    na stroji změnit).
    """
    if bool(host) == bool(serial):
        raise ValueError("zadejte právě jedno z: host (Modbus TCP) nebo serial (Modbus RTU)")
    if host:
        return ModbusTcpClient(host, port=port, timeout=timeout)
    return ModbusSerialClient(serial, baudrate=baud, bytesize=8, parity=parity, stopbits=1, timeout=timeout)


class LockedExecutor:
    """`executor(fn, priority)` nad jedním spojením: zámek, připojení podle potřeby.

    Po chybě spojení zavře (příští volání se připojí znovu) a výjimku propustí. Priorita se
    nepoužívá – jedno spojení, volání se řadí podle zámku.
    """

    def __init__(self, client):
        self.client = client
        self._lock = threading.Lock()
        self._connected = False

    def __call__(self, fn: Callable[[Any], Any], priority: int = 0) -> Any:
        with self._lock:
            if not self._connected:
                if not self.client.connect():
                    raise ConnectionError("Modbus connect failed")
                self._connected = True
            try:
                return fn(self.client)
            except Exception:
                self._connected = False
                try:
                    self.client.close()
                except Exception:
                    logger.debug("close after error failed", exc_info=True)
                raise

    def close(self) -> None:
        with self._lock:
            self._connected = False
            self.client.close()
