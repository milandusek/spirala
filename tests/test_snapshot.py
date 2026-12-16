from datetime import datetime, timezone

from spirala import Spirala
from spirala.snapshot import build_full, build_snapshot

SNAPSHOT_KEYS = {
    "timestamp", "temperature_1", "temperature_tuv", "state_tuv", "temperature_outside",
    "input_cold_water", "output_cold_water", "input_hot_water", "output_hot_water",
    "circulation_pump_hot_water", "circulation_pump_cold_water", "performance", "requested_performance",
    "max_performance", "requested_temperature_1", "compresor_temperature", "requested_temperature_tuv",
    "requested_temperature_space_1", "expansion_ventil", "diff_circuit_1", "control_mode",
    "state", "state_text", "active_circuit", "stop_reason_code", "stop_reason_text",
    "error_code", "error_text", "hdo", "inputs", "relays", "raw_status",
}  # fmt: skip


def test_snapshot_keys_and_values(fake_client):
    # klíče = referenční MQTT payload bez eeprom_writes_today (ten přidává most)
    fake_client.regs.update({0: int(29.0 * 256), 3: int(3.75 * 256), 14: int(30 * 256), 41: 2})
    s = build_snapshot(Spirala(fake_client), now=datetime(2026, 12, 16, 8, 25, 30, tzinfo=timezone.utc))
    assert set(s) == SNAPSHOT_KEYS
    assert s["timestamp"] == "2026-12-16T08:25:30Z"
    assert (s["temperature_1"], s["temperature_outside"], s["compresor_temperature"], s["control_mode"]) == (
        29.0,
        3.75,
        60.0,
        2,
    )


def test_snapshot_sentinel_is_none(fake_client):
    fake_client.regs[3] = 52480
    assert build_snapshot(Spirala(fake_client))["temperature_outside"] is None


def test_full_has_variables_constants_raw(fake_client):
    fake_client.regs[135] = 254
    f = build_full(Spirala(fake_client))
    assert f["constants"]["posun_krivky_1"] == -1.0
    assert f["variables"]["zadana_teplota_prostoru_1"]["address"] == 21
    assert len(f["raw_data"]) == 200
