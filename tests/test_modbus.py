from types import SimpleNamespace

import pytest

import spirala.modbus
from spirala.modbus import Modbus


def _ok(regs):
    return SimpleNamespace(registers=regs, isError=lambda: False)


def _err():
    return SimpleNamespace(registers=[], isError=lambda: True)


def test_fetch_holding_retries_and_skips_last_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr(spirala.modbus.time, "sleep", sleeps.append)
    responses = iter([_err(), None, _err()])
    client = SimpleNamespace(read_holding_registers=lambda **kw: next(responses))
    m = Modbus(client, unit=60, retries=3)
    with pytest.raises(OSError):
        m.fetch_holding_registers_data(0, 1)
    assert sleeps == [0.1, 0.2]


def test_fetch_holding_recovers_on_retry(monkeypatch):
    monkeypatch.setattr(spirala.modbus.time, "sleep", lambda _: None)
    responses = iter([_err(), _ok([123])])
    client = SimpleNamespace(read_holding_registers=lambda **kw: next(responses))
    assert Modbus(client, unit=60, retries=3).fetch_holding_registers_data(10, 1) == [123]


def test_fetch_input_registers_checks_error(monkeypatch):
    monkeypatch.setattr(spirala.modbus.time, "sleep", lambda _: None)
    client = SimpleNamespace(read_input_registers=lambda **kw: _err())
    with pytest.raises(OSError):
        Modbus(client, unit=60, retries=2).fetch_input_registers_data(0, 1)


@pytest.mark.parametrize("resp", [_err(), None])
def test_write_register_raises_on_error_response(resp):
    client = SimpleNamespace(write_register=lambda **kw: resp)
    with pytest.raises(OSError):
        Modbus(client, unit=60).write_register(18, 7680)


def test_write_register_returns_ok_response():
    ok = _ok([7680])
    client = SimpleNamespace(write_register=lambda **kw: ok)
    assert Modbus(client, unit=60).write_register(18, 7680) is ok
