from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from spirala.eeprom import EEPROM_DBS, EepromBudget, PowerLossRestorer, power_loss_restore

TZ = ZoneInfo("Europe/Prague")


def t(h, m=0, d=31):
    return datetime(2026, 10, d, h, m, tzinfo=TZ)


def full(db21=21.5, db133=21.5, db20=45.0, db51=45):
    return {
        "variables": {
            "zadana_teplota_prostoru_1": {"value": db21, "address": 21},
            "zadana_teplota_TUV": {"value": db20, "address": 20},
        },
        "constants": {"nastavena_byt_1": db133, "zadana_teplota_tuv": db51},
    }


def test_eeprom_dbs():
    assert {20, 21, 22, 41, 134, 199} <= EEPROM_DBS and 18 not in EEPROM_DBS and 8 not in EEPROM_DBS


def test_restore_after_power_loss():
    assert power_loss_restore(full(db21=0.0, db20=0.0)) == [(21, 21.5), (20, 45)]


def test_no_restore_when_values_set():
    assert power_loss_restore(full()) == []


def test_no_restore_with_invalid_constant():
    assert power_loss_restore(full(db21=0.0, db133=0, db20=0.0, db51=None)) == []


def test_no_restore_with_missing_dump():
    assert power_loss_restore({}) == []


def test_restorer_needs_two_consecutive_dumps_and_rate_limits():
    r = PowerLossRestorer(cooldown_s=6 * 3600)
    bad = full(db21=0.0)
    assert r.actions(t(1).timestamp(), bad) == []  # jeden snímek může být chyba čtení
    assert r.actions(t(1, 2).timestamp(), bad) == [(21, 21.5)]
    # i bez mark_result() platí bezpečný plný cooldown
    assert r.actions(t(1, 4).timestamp(), bad) == []  # do 6 h stejný db znovu ne
    assert r.actions(t(7, 5).timestamp(), bad) == [(21, 21.5)]


def test_restorer_failed_writes_backoff_and_cap_at_cooldown():
    r = PowerLossRestorer(cooldown_s=6 * 3600, retry_delay_s=600, max_attempts=2)
    bad = full(db21=0.0)
    assert r.actions(0, bad) == []
    assert r.actions(120, bad) == [(21, 21.5)]
    r.mark_result(21, 120, ok=False)
    # během 10 min backoffu se neopakuje každých 120 s
    assert r.actions(240, bad) == []
    assert r.actions(360, bad) == []
    assert r.actions(600, bad) == []
    # po 10 min jeden povolený druhý pokus
    assert r.actions(720, bad) == [(21, 21.5)]
    r.mark_result(21, 720, ok=False)
    # po vyčerpání max_attempts nastoupí plná 6h pauza
    assert r.actions(1500, bad) == []
    assert r.actions(3600, bad) == []
    assert r.actions(720 + 6 * 3600 - 1, bad) == []
    assert r.actions(720 + 6 * 3600, bad) == [(21, 21.5)]


def test_restorer_retry_success_enters_full_cooldown():
    r = PowerLossRestorer(cooldown_s=6 * 3600, retry_delay_s=600, max_attempts=2)
    bad = full(db21=0.0)
    r.actions(0, bad)
    assert r.actions(120, bad) == [(21, 21.5)]
    r.mark_result(21, 120, ok=False)
    assert r.actions(600, bad) == []
    assert r.actions(720, bad) == [(21, 21.5)]
    r.mark_result(21, 720, ok=True)
    assert r.actions(1500, bad) == []
    assert r.actions(720 + 6 * 3600, bad) == [(21, 21.5)]


def test_restore_tuv_full_db51_range():
    assert power_loss_restore(full(db20=0.0, db51=20)) == [(20, 20)]
    assert power_loss_restore(full(db20=0.0, db51=60)) == [(20, 60)]
    assert power_loss_restore(full(db20=0.0, db51=61)) == []


def test_restorer_resets_when_value_returns():
    r = PowerLossRestorer()
    r.actions(t(1).timestamp(), full(db21=0.0))
    r.actions(t(1, 2).timestamp(), full())
    assert r.actions(t(1, 4).timestamp(), full(db21=0.0)) == []


def test_eeprom_daily_limit():
    b = EepromBudget(max_per_day=6)
    for i in range(6):
        assert b.take(20, t(10, i))
    assert not b.take(20, t(10, 10))
    assert b.take(41, t(10, 11), critical=True)  # návrat na ekviterm projde vždy
    assert b.count_today(t(10, 12)) == 7
    assert b.take(20, t(0, 30).replace(day=1, month=11))  # nový den


def test_eeprom_ignores_plain_variables():
    b = EepromBudget(max_per_day=0)
    assert b.take(18, t(10)) and b.take(8, t(10))
    assert b.count_today(t(10)) == 0


def test_budget_survives_restart(tmp_path):
    p = tmp_path / "s.json"
    now = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
    b = EepromBudget(max_per_day=2, state_path=p)
    assert b.take(134, now) and b.take(135, now)
    b2 = EepromBudget(max_per_day=2, state_path=p)
    assert b2.count_today(now) == 2 and not b2.take(41, now)
    assert b2.take(41, now, critical=True) and b2.count_today(now) == 3


def test_budget_new_day_resets(tmp_path):
    p = tmp_path / "s.json"
    EepromBudget(state_path=p).take(41, datetime(2026, 12, 16, 10, tzinfo=timezone.utc))
    assert EepromBudget(state_path=p).count_today(datetime(2026, 12, 17, 10, tzinfo=timezone.utc)) == 0


def test_budget_day_boundary_is_local_time():
    b = EepromBudget()
    b.take(41, datetime(2026, 12, 16, 22, 30, tzinfo=timezone.utc))  # 23:30 Praha
    assert b.count_today(datetime(2026, 12, 16, 23, 30, tzinfo=timezone.utc)) == 0  # 0:30 Praha = nový den


def test_budget_corrupt_state_file(tmp_path, caplog):
    p = tmp_path / "s.json"
    p.write_text("{nonsense")
    b = EepromBudget(state_path=p)
    assert b.count_today(datetime(2026, 12, 16, 10, tzinfo=timezone.utc)) == 0
    assert "state" in caplog.text.lower()


def test_budget_creates_parent_dir_and_rejects_negative_count(tmp_path):
    p = tmp_path / "nested" / "dir" / "s.json"
    now = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
    assert EepromBudget(state_path=p).take(41, now)
    assert p.exists()
    p.write_text('{"day": "2026-12-16", "count": -5}')
    b = EepromBudget(state_path=p)
    assert b.count_today(now) == 0
