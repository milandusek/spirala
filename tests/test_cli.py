import json

import pytest

import spirala.bridge
import spirala.cli
from spirala.cli import main


@pytest.fixture
def cli_fake(monkeypatch, fake_client):
    monkeypatch.setattr(spirala.cli, "make_client", lambda **kw: fake_client)
    monkeypatch.setattr(spirala.bridge, "VERIFY_INTERVAL_S", 0)
    return fake_client


def test_read_json(cli_fake, capsys):
    assert main(["--host", "gw", "read", "--json"]) == 0
    assert "temperature_1" in json.loads(capsys.readouterr().out)


def test_read_human(cli_fake, capsys):
    cli_fake.regs[0] = int(29.0 * 256)
    assert main(["--host", "gw", "read"]) == 0
    assert "29.0" in capsys.readouterr().out


def test_dump_json(cli_fake, capsys):
    cli_fake.regs[135] = 254
    assert main(["--host", "gw", "dump", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["constants"]["posun_krivky_1"] == -1.0


def test_set_eeprom_needs_confirmation(cli_fake, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert main(["--host", "gw", "set", "134", "5.0"]) == 1 and cli_fake.writes == []


def test_set_eeprom_with_yes(cli_fake):
    assert main(["--host", "gw", "set", "134", "5.0", "--yes"]) == 0 and cli_fake.writes == [(134, 10)]


def test_set_plain_variable_no_confirmation(cli_fake, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("no prompt expected"))
    assert main(["--host", "gw", "set", "18", "30"]) == 0 and cli_fake.writes == [(18, 7680)]


def test_set_out_of_range(cli_fake):
    assert main(["--host", "gw", "set", "134", "100", "--yes"]) == 1 and cli_fake.writes == []


def test_host_xor_serial():
    with pytest.raises(SystemExit) as e:
        main(["read"])
    assert e.value.code == 2


def test_cli_passes_serial_settings(monkeypatch, fake_client):
    seen = {}
    monkeypatch.setattr(spirala.cli, "make_client", lambda **kw: seen.update(kw) or fake_client)
    assert main(["--serial", "COM9", "read", "--json"]) == 0
    assert (seen["baud"], seen["parity"]) == (19200, "E")


def test_set_variable_out_of_safe_range_refused(cli_fake):
    assert main(["--host", "gw", "set", "18", "100"]) == 1 and cli_fake.writes == []


def test_set_variable_out_of_safe_range_with_force(cli_fake):
    assert main(["--host", "gw", "set", "18", "60", "--force"]) == 0 and cli_fake.writes == [(18, 15360)]


def test_set_baudrate_register_refused(cli_fake, monkeypatch):
    # změna rychlosti linky (db 150) by přerušila komunikaci – odmítne ještě před EEPROM dotazem
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("no prompt expected"))
    assert main(["--host", "gw", "set", "150", "4"]) == 1 and cli_fake.writes == []


def test_set_service_constant_requires_force(cli_fake, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("no prompt expected"))
    assert main(["--host", "gw", "set", "114", "5", "--yes"]) == 1 and cli_fake.writes == []
    assert main(["--host", "gw", "set", "114", "5", "--yes", "--force"]) == 0
    assert cli_fake.writes == [(114, 5)]


@pytest.mark.parametrize("args", [["43", "inf", "--yes"], ["43", "nan", "--yes"], ["43", "35.4", "--yes"]])
def test_set_rejects_non_finite_and_inexact_u8(cli_fake, args):
    assert main(["--host", "gw", "set", *args]) == 1 and cli_fake.writes == []


@pytest.mark.parametrize("flag", ["--interval", "--full-interval"])
def test_mqtt_rejects_non_positive_interval(flag):
    with pytest.raises(SystemExit) as e:
        main(["--host", "gw", "mqtt", flag, "0"])
    assert e.value.code == 2
