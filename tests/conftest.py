"""Falešná Modbus sběrnice pro testy bez hardwaru."""

from __future__ import annotations

import pytest


class _Resp:
    def __init__(self, registers):
        self.registers = registers

    def isError(self):
        return False


class FakeModbusClient:
    """Holding registry v dict; chybějící adresy čtou 0.

    accept_writes=False: zápis se jen zaznamená do `writes`, hodnota se nezmění (stroj zápis nepřijal).
    fail_reads=N: dalších N čtení vyhodí ConnectionError.
    """

    def __init__(self, regs: dict[int, int] | None = None, accept_writes: bool = True):
        self.regs: dict[int, int] = dict(regs or {})
        self.accept_writes = accept_writes
        self.writes: list[tuple[int, int]] = []
        self.fail_reads = 0
        self.connected = False
        self.connects = 0
        self.closes = 0

    def connect(self):
        self.connected = True
        self.connects += 1
        return True

    def close(self):
        self.connected = False
        self.closes += 1

    def read_holding_registers(self, address, count, slave=0):
        if self.fail_reads > 0:
            self.fail_reads -= 1
            raise ConnectionError("fake bus down")
        return _Resp([self.regs.get(a, 0) for a in range(address, address + count)])

    def read_input_registers(self, address, count, slave=0):
        return self.read_holding_registers(address, count, slave)

    def write_register(self, address, value, slave=0):
        self.writes.append((address, value))
        if self.accept_writes:
            self.regs[address] = value
        return _Resp([value])


@pytest.fixture
def fake_client():
    return FakeModbusClient()
