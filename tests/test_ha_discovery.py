import json
from pathlib import Path

import pytest

from spirala.ha_discovery import STATUS_SENSORS, discovery_messages

DATA = Path(__file__).parent / "data"


def test_matches_reference_byte_for_byte():
    gold = json.loads((DATA / "discovery_reference.json").read_text(encoding="utf-8"))
    got = discovery_messages("energy/heating/spirala", "energy/heating/spirala/status", mode="all")
    assert [[t, c] for t, c in got] == gold


def test_status_mode_only_status_sensors():
    got = discovery_messages("spirala", "spirala/status", mode="status")
    assert len(got) == len(STATUS_SENSORS)
    assert all(c["state_topic"] == "spirala" for _, c in got)


def test_off_mode_empty_and_bad_mode():
    assert discovery_messages("s", "s/status", mode="off") == []
    with pytest.raises(ValueError):
        discovery_messages("s", "s/status", mode="x")


def test_custom_discovery_prefix():
    t, _ = discovery_messages("s", "s/status", mode="status", discovery_prefix="ha")[0]
    assert t.startswith("ha/sensor/spirala_heatpump/")
