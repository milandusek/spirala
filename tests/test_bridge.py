import pytest

from spirala.bridge import PRIO_CRITICAL, PRIO_HIGH, PRIO_LOW, SpiralaBridge

UNNAMED_EEPROM_DB = 47  # v rozsahu EEPROM, ale bez definice → nezapisovatelný


@pytest.fixture
def published():
    return []


def _make(fake_client, published, **kw):
    calls = []

    def executor(fn, prio):
        calls.append(prio)
        return fn(fake_client)

    b = SpiralaBridge(
        executor, lambda t, p, r: published.append((t, p, r)), verify_sleep=lambda s: None, **kw
    )
    b.prio_calls = calls
    return b


@pytest.fixture
def bridge(fake_client, published):
    return _make(fake_client, published)


@pytest.fixture
def bridge_max1(fake_client, published):
    return _make(fake_client, published, eeprom_max_per_day=1)


def test_priorities_match_reference_dispatcher():
    assert (PRIO_CRITICAL, PRIO_HIGH, PRIO_LOW) == (0, 10, 30)


def test_poll_publishes_retained_snapshot_with_eeprom_count(bridge, published):
    snap = bridge.poll()
    topic, payload, retain = published[-1]
    assert (topic, retain) == ("spirala", True)
    assert payload is snap and payload["eeprom_writes_today"] == 0
    assert bridge.last_snapshot is snap and bridge.prio_calls == [PRIO_HIGH]


def test_on_connect_online_and_discovery(bridge, published):
    bridge.on_connect()
    assert published[0] == ("spirala/status", "online", True)
    assert len(published) == 1 + 27
    assert all(r for _, _, r in published)
    assert bridge.availability_topic == "spirala/status" and bridge.set_topic_filter == "spirala/set/#"


def test_handle_set_writes_verifies_and_polls(bridge, fake_client, published):
    assert bridge.handle_set("21", "21.5") is True
    assert fake_client.writes == [(21, 5504)]
    assert published[-1][0] == "spirala"
    assert bridge.eeprom_writes_today() == 1  # db 21 je v EEPROM


def test_handle_set_same_value_no_write(bridge, fake_client):
    fake_client.regs[21] = 5504
    assert bridge.handle_set(21, "21.5") is True
    assert fake_client.writes == [] and bridge.eeprom_writes_today() == 0


@pytest.mark.parametrize(
    "db,payload",
    [
        ("21", "abc"),
        ("21", "nan"),
        ("21", "inf"),
        ("21", ""),
        ("21", "99"),
        ("7", "1"),
        ("x", "1"),
        ("134", "5.0"),
        ("43", "1000"),
    ],
)
def test_handle_set_rejects_garbage(bridge, fake_client, db, payload):
    assert bridge.handle_set(db, payload) is False
    assert fake_client.writes == [] and bridge.eeprom_writes_today() == 0


def test_handle_set_eeprom_budget_exhausted(bridge_max1, fake_client):
    assert bridge_max1.handle_set("43", "36") is True
    assert bridge_max1.handle_set("43", "37") is False
    assert fake_client.writes == [(43, 36)]


def test_db41_return_to_equitherm_is_critical(bridge_max1, fake_client):
    fake_client.regs[41] = 4
    assert bridge_max1.handle_set("43", "36") is True
    assert bridge_max1.handle_set("41", "2") is True
    assert fake_client.writes[-1] == (41, 2) and bridge_max1.eeprom_writes_today() == 2


def test_handle_set_verify_mismatch_gives_up(bridge, fake_client):
    fake_client.accept_writes = False
    assert bridge.handle_set("43", "36") is False
    assert len(fake_client.writes) == 2 and bridge.eeprom_writes_today() == 2


def test_write_uses_critical_priority_and_skips_allowlist(bridge, fake_client):
    assert bridge.write(134, 5.0) is True  # db 134 není v allowed_set; write() ho neřeší
    assert fake_client.writes == [(134, 10)]
    assert bridge.prio_calls[0] == PRIO_CRITICAL


def test_write_not_writable_register_returns_false(bridge, fake_client):
    assert bridge.write(7, 50.0) is False  # skutečný výkon je jen pro čtení
    assert fake_client.writes == []


def test_poll_executor_error_returns_none(published):
    def boom(fn, prio):
        raise ConnectionError("gw")

    b = SpiralaBridge(boom, lambda *a: published.append(a))
    assert b.poll() is None and b.poll_full() is None and published == []
    assert b.handle_set("21", "21.5") is False


def test_poll_full_restores_after_power_loss(bridge_max1, fake_client):
    fake_client.regs.update({21: 0, 133: 43})
    assert bridge_max1.handle_set("43", "36") is True  # rozpočet vyčerpán
    assert bridge_max1.poll_full() is not None and (21, 5504) not in fake_client.writes
    bridge_max1.poll_full()
    assert (21, 5504) in fake_client.writes  # critical projde i přes vyčerpaný rozpočet
    assert bridge_max1.last_full["constants"]["nastavena_byt_1"] == 21.5


def test_budget_persists_via_state_path(tmp_path, fake_client, published):
    p = tmp_path / "s.json"
    assert _make(fake_client, published, state_path=p).handle_set("43", "36") is True
    assert _make(fake_client, published, state_path=p).eeprom_writes_today() == 1


def test_custom_prefix_and_discovery_status(fake_client, published):
    b = _make(fake_client, published, prefix="energy/heating/spirala", discovery="status")
    b.on_connect()
    assert published[0] == ("energy/heating/spirala/status", "online", True)
    assert len(published) == 1 + 9


def test_write_unwritable_eeprom_register_keeps_budget(bridge, fake_client):
    assert bridge.write(UNNAMED_EEPROM_DB, 1.0) is False
    assert fake_client.writes == [] and bridge.eeprom_writes_today() == 0


def test_failed_preread_no_blind_eeprom_write(bridge, fake_client):
    fake_client.fail_reads = 3  # všechny pokusy kontrolního čtení selžou
    assert bridge.handle_set("43", "35") is False
    assert fake_client.writes == [] and bridge.eeprom_writes_today() == 0


def test_failed_preread_plain_variable_still_writes(bridge, fake_client):
    fake_client.fail_reads = 3
    assert bridge.write(8, 60.0) is True
    assert fake_client.writes == [(8, 15360)]
