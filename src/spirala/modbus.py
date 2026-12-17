import logging
import time

from pymodbus.client import ModbusBaseClient

logger = logging.getLogger(__name__)


class Modbus:
    """Thin wrapper around an externally-owned ModbusBaseClient.

    The client is NOT closed when the wrapper is destroyed — callers own the
    connection lifecycle (e.g. a long-lived gateway shared across tasks).
    """

    def __init__(self, client: ModbusBaseClient, unit: int = 0, retries: int = 3):
        self.retries = retries
        self.client = client
        self.unit = unit

    def _read_holding(self, address: int, count: int):
        return self.client.read_holding_registers(address=address, count=count, slave=self.unit)

    def _read_input(self, address: int, count: int):
        return self.client.read_input_registers(address=address, count=count, slave=self.unit)

    def fetch_holding_registers_data(self, address: int = 0, count: int = 1) -> list:
        last_err = None
        for attempt in range(1, self.retries + 1):
            try:
                resp = self._read_holding(address, count)
                if resp is None or resp.isError():
                    raise OSError(f"modbus holding read {address}+{count} returned {resp}")
                return list(resp.registers)
            except Exception as e:
                last_err = e
                logger.debug("holding read attempt %d/%d failed: %s", attempt, self.retries, e)
                if attempt < self.retries:
                    time.sleep(0.1 * attempt)
        raise OSError(f"cannot fetch holding registers at {address}+{count}: {last_err}")

    def fetch_input_registers_data(self, address: int = 0, count: int = 1) -> list:
        last_err = None
        for attempt in range(1, self.retries + 1):
            try:
                resp = self._read_input(address, count)
                if resp is None or resp.isError():
                    raise OSError(f"modbus input read {address}+{count} returned {resp}")
                return list(resp.registers)
            except Exception as e:
                last_err = e
                logger.debug("input read attempt %d/%d failed: %s", attempt, self.retries, e)
                if attempt < self.retries:
                    time.sleep(0.1 * attempt)
        raise OSError(f"cannot fetch input registers at {address}+{count}: {last_err}")

    def write_register(self, address, value):
        resp = self.client.write_register(address=address, value=value, slave=self.unit)
        if resp is None or resp.isError():
            raise OSError(f"modbus write {address}={value} returned {resp}")
        return resp
