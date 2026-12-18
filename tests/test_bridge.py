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
    assert len(published) == 1 + 28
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
    assert len(published) == 1 + 10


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


def test_handle_set_rejects_invalid_bool_and_non_integer_u8_without_eeprom_wear(bridge, fake_client):
    fake_client.regs.update({40: 1, 43: 35})
    assert bridge.handle_set("40", "2") is False
    assert bridge.handle_set("43", "35.4") is False
    assert fake_client.writes == [] and bridge.eeprom_writes_today() == 0
    # stejná kanonická bool hodnota nezapisuje
    assert bridge.handle_set("40", "1") is True
    assert fake_client.writes == [] and bridge.eeprom_writes_today() == 0


def test_write_sleeps_outside_executor_and_reads_single_register(fake_client, published):
    in_executor = False
    sleep_inside_executor = []
    read_counts = []
    orig_read = fake_client.read_holding_registers

    def tracked_read(address, count, slave=0):
        read_counts.append((address, count))
        return orig_read(address, count, slave=slave)

    fake_client.read_holding_registers = tracked_read

    def executor(fn, prio):
        nonlocal in_executor
        in_executor = True
        try:
            return fn(fake_client)
        finally:
            in_executor = False

    b = SpiralaBridge(
        executor,
        lambda t, p, r: published.append((t, p, r)),
        verify_sleep=lambda _s: sleep_inside_executor.append(in_executor),
    )
    assert b.write(43, 36) is True
    assert sleep_inside_executor == [False]
    assert read_counts == [(43, 1), (43, 1)]


def test_poll_marks_offline_after_consecutive_failures_and_recovers(fake_client, published):
    fail = True

    def executor(fn, prio):
        if fail:
            raise ConnectionError("gw")
        return fn(fake_client)

    b = SpiralaBridge(executor, lambda t, p, r: published.append((t, p, r)), offline_after_failures=2)
    assert b.poll() is None and published == []
    assert b.poll() is None and published == [("spirala/status", "offline", True)]
    assert b.poll() is None and len(published) == 1  # neposílá offline opakovaně
    fail = False
    assert b.poll() is not None
    assert ("spirala/status", "online", True) in published
    assert published[-1][0] == "spirala"


def test_poll_full_failed_restore_backs_off_and_caps_eeprom_writes(bridge, fake_client, monkeypatch):
    now = [0.0]
    monkeypatch.setattr("spirala.bridge.time.monotonic", lambda: now[0])
    fake_client.regs.update({21: 0, 133: 43})
    fake_client.accept_writes = False

    # 10 plných výpisů po 120 s (20 minut): max 2 pokusy o obnovu, poté 6h pauza
    for _ in range(10):
        bridge.poll_full()
        now[0] += 120.0
    # 2 pokusy obnovy × 2 WRITE_ATTEMPTS = 4 zápisy (ne 18 zápisů za 20 minut)
    assert len(fake_client.writes) == 4

    # další hodinu stále nic (běží 6h cooldown)
    for _ in range(5):
        now[0] += 600.0
        bridge.poll_full()
    assert len(fake_client.writes) == 4


def test_poll_full_retries_restore_after_backoff_and_succeeds(bridge, fake_client, monkeypatch):
    now = [0.0]
    monkeypatch.setattr("spirala.bridge.time.monotonic", lambda: now[0])
    fake_client.regs.update({21: 0, 133: 43})
    fake_client.accept_writes = False

    bridge.poll_full()  # t=0: první nula
    now[0] = 120.0
    bridge.poll_full()  # t=120: pokus 1 selže → 10 min backoff
    assert len(fake_client.writes) == 2

    now[0] = 240.0
    bridge.poll_full()  # t=240: ještě v backoffu, žádné zápisy
    assert len(fake_client.writes) == 2

    fake_client.accept_writes = True
    now[0] = 720.0
    bridge.poll_full()  # t=720 (po 10 min): pokus 2 uspěje
    assert fake_client.regs[21] == 5504


def test_eeprom_verify_bus_outage_does_not_blind_retry(bridge, fake_client):
    orig_write = fake_client.write_register

    def write_then_freeze(address, value, slave=0):
        resp = orig_write(address, value, slave=slave)
        fake_client.fail_reads = 100  # brána EW11 zamrzne hned po zápisu
        return resp

    fake_client.write_register = write_then_freeze
    assert bridge.write(43, 36) is False
    assert fake_client.writes == [(43, 36)]
    assert bridge.eeprom_writes_today() == 1


def test_eeprom_verify_freeze_mid_settling_does_not_blind_retry(bridge, fake_client):
    fake_client.accept_writes = False  # 1. ověřovací čtení ještě vidí starou hodnotu
    orig_read = fake_client.read_holding_registers
    reads = [0]

    def read_then_freeze(address, count, slave=0):
        reads[0] += 1
        if reads[0] >= 3:  # 1=pre-read, 2=první verify read, od 3. brána zamrzne
            raise ConnectionError("EW11 frozen")
        return orig_read(address, count, slave=slave)

    fake_client.read_holding_registers = read_then_freeze
    assert bridge.write(43, 36) is False
    assert fake_client.writes == [(43, 36)]
    assert bridge.eeprom_writes_today() == 1


def test_on_connect_preserves_offline_state_when_modbus_is_down(fake_client, published):
    fail = True

    def executor(fn, prio):
        if fail:
            raise ConnectionError("gw")
        return fn(fake_client)

    b = SpiralaBridge(executor, lambda t, p, r: published.append((t, p, r)), offline_after_failures=2)
    b.poll()
    b.poll()
    assert published == [("spirala/status", "offline", True)]

    published.clear()
    b.on_connect()
    assert published[0] == ("spirala/status", "offline", True)

    fail = False
    published.clear()
    assert b.poll() is not None
    assert published[0] == ("spirala/status", "online", True)


def test_availability_publishes_are_serialized_under_poll_lock(fake_client):
    fail = True
    locked_states = []
    bridge_ref = []

    def publish(topic, payload, retain):
        if topic == "spirala/status":
            locked_states.append((payload, bridge_ref[0]._poll_lock.locked()))

    def executor(fn, prio):
        if fail:
            raise ConnectionError("gw")
        return fn(fake_client)

    b = SpiralaBridge(executor, publish, offline_after_failures=1)
    bridge_ref.append(b)
    b.on_connect()
    b.poll()
    fail = False
    b.poll()
    assert locked_states == [("online", True), ("offline", True), ("online", True)]


class _SlowApplyClient:
    """Zápis se v registru projeví až po `delay_reads` čteních (stroj db 8 aplikuje se zpožděním)."""

    def __init__(self, inner, delay_reads):
        self.inner, self.delay_reads, self.pending = inner, delay_reads, None

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def write_register(self, address, value, slave=0):
        self.inner.writes.append((address, value))
        self.pending = [address, value, self.delay_reads]
        return _Ok([value])

    def read_holding_registers(self, address, count, slave=0):
        if self.pending:
            if self.pending[2] <= 0:
                self.inner.regs[self.pending[0]] = self.pending[1]
                self.pending = None
            else:
                self.pending[2] -= 1
        return self.inner.read_holding_registers(address, count, slave)


def test_variable_write_waits_for_slow_apply_without_rewrite(fake_client, published):
    fake_client.regs[8] = 64 * 256  # 64 %
    slow = _SlowApplyClient(fake_client, delay_reads=2)  # 2 ověřovací čtení ještě vidí starou hodnotu
    b = SpiralaBridge(lambda fn, prio: fn(slow), lambda *a: None, verify_sleep=lambda s: None)
    assert b.write(8, 50.0) is True
    assert fake_client.writes == [(8, 50 * 256)]  # bez zbytečného druhého zápisu


def test_variable_write_still_retries_when_never_applied(bridge, fake_client):
    fake_client.accept_writes = False
    assert bridge.write(8, 50.0) is False
    assert len(fake_client.writes) == 2


class _Ok:
    def __init__(self, registers):
        self.registers = registers

    def isError(self):
        return False
