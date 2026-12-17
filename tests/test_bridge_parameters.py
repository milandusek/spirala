"""Zápis všech parametrů, servisní registry, relativní meze a dočasné obejití limitu EEPROM."""

import pytest

from spirala.bridge import SpiralaBridge


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _make(fake_client, published, **kw):
    return SpiralaBridge(
        lambda fn, prio: fn(fake_client),
        lambda t, p, r: published.append((t, p, r)),
        verify_sleep=lambda s: None,
        **kw,
    )


@pytest.fixture
def published():
    return []


def test_default_policy_still_rejects_curve_slope(fake_client, published):
    b = _make(fake_client, published)
    assert b.handle_set("134", "5.5") is False and fake_client.writes == []


def test_all_mode_writes_curve_slope_within_protocol_range(fake_client, published):
    b = _make(fake_client, published, allowed_set="all")
    assert b.handle_set("134", "5.5") is True
    assert fake_client.writes == [(134, 11)]


@pytest.mark.parametrize("payload", ["31", "2", "-1"])
def test_all_mode_rejects_out_of_protocol_range(fake_client, published, payload):
    b = _make(fake_client, published, allowed_set="all")
    assert b.handle_set("134", payload) is False and fake_client.writes == []


def test_service_register_needs_allow_service(fake_client, published):
    b = _make(fake_client, published, allowed_set="all")
    assert b.handle_set("130", "3") is False and fake_client.writes == []
    b2 = _make(fake_client, published, allowed_set="all", allow_service=True)
    assert b2.handle_set("130", "3") is True and fake_client.writes == [(130, 3)]


def test_service_range_still_applies_with_allow_service(fake_client, published):
    b = _make(fake_client, published, allowed_set="all", allow_service=True)
    assert b.handle_set("130", "121") is False and fake_client.writes == []


def test_unknown_range_register_needs_full_dump(fake_client, published):
    b = _make(fake_client, published, allowed_set="all")
    assert b.handle_set("61", "1.5") is False and fake_client.writes == []


def test_unknown_range_register_limited_relative_to_current(fake_client, published):
    fake_client.regs[61] = 2  # s2 → 1,0
    b = _make(fake_client, published, allowed_set="all")
    b.poll_full()
    assert b.handle_set("61", "4") is False  # mez 0–3,5
    assert b.handle_set("61", "3.5") is True and fake_client.writes == [(61, 7)]


def test_explicit_set_limits_take_precedence(fake_client, published):
    b = _make(fake_client, published, allowed_set="all", set_limits={134: (4.0, 6.0)})
    assert b.handle_set("134", "7") is False


def test_override_refused_unless_allowed(fake_client, published):
    b = _make(fake_client, published)
    assert b.handle_set("eeprom_override", "1") is False
    assert b.poll()["eeprom_override"] is False


def test_override_lets_writes_past_budget_and_expires_after_hour(fake_client, published):
    clock = Clock()
    b = _make(fake_client, published, eeprom_max_per_day=1, eeprom_override_allowed=True, clock=clock)
    assert b.handle_set("51", "45") is True  # 1/1
    assert b.handle_set("51", "46") is False  # limit vyčerpán
    assert b.handle_set("eeprom_override", "ON") is True
    snap = b.poll()
    assert snap["eeprom_override"] is True and snap["eeprom_override_until"].endswith("Z")
    assert b.handle_set("51", "46") is True
    assert b.eeprom_writes_today() == 2  # i při obejití se počítá
    clock.t += 3600
    assert b.handle_set("51", "47") is False
    snap = b.poll()
    assert snap["eeprom_override"] is False and snap["eeprom_override_until"] is None


def test_override_can_be_switched_off(fake_client, published):
    b = _make(fake_client, published, eeprom_override_allowed=True)
    assert b.handle_set("eeprom_override", "1") is True
    assert b.handle_set("eeprom_override", "0") is True
    assert b.poll()["eeprom_override"] is False


def test_override_rejects_garbage_payload(fake_client, published):
    b = _make(fake_client, published, eeprom_override_allowed=True)
    assert b.handle_set("eeprom_override", "maybe") is False
    assert b.poll()["eeprom_override"] is False


def _params(published):
    return [p for t, p, r in published if t == "spirala/parameters"][-1]


def test_poll_full_publishes_parameter_list_for_panel(fake_client, published):
    fake_client.regs[134] = 10
    b = _make(fake_client, published)
    b.poll_full()
    params = {p["db"]: p for p in _params(published)}
    assert len(params) == 116
    slope = params[134]
    assert slope["name"] == "strmost_krivky_1" and slope["value"] == 5.0
    assert (slope["min"], slope["max"], slope["step"]) == (2.5, 30, 0.5)
    assert slope["writable"] is False and slope["service"] is False
    assert params[51]["writable"] is True
    assert [r for t, p, r in published if t == "spirala/parameters"] == [True]


def test_parameter_list_follows_policy(fake_client, published):
    b = _make(fake_client, published, allowed_set="all")
    b.poll_full()
    params = {p["db"]: p for p in _params(published)}
    assert params[134]["writable"] is True
    assert params[130]["writable"] is False and params[130]["service"] is True
    assert (params[61]["min"], params[61]["max"]) == (0, 2.5)  # relativní mez od 0


def test_all_mode_and_service_enable_service_entries(fake_client, published):
    b = _make(fake_client, published, allowed_set="all", allow_service=True)
    b.poll_full()
    assert {p["db"]: p for p in _params(published)}[130]["writable"] is True
