import pytest

from spirala.device import Spirala
from spirala.limits import PDF_RAW_LIMITS, constant_range, relative_range, step_for


def test_scaled_ranges_from_manufacturer_protocol():
    assert constant_range(133) == (10.0, 35.0)  # s2 raw 10–70 → 5–35, knihovna 10–35
    assert constant_range(134) == (2.5, 30.0)  # s2 raw 5–60
    assert constant_range(135) == (-5.0, 5.0)  # s2i raw −10..10
    assert constant_range(60) == (1.0, 12.5)  # s10 raw 10–125, knihovna 0–25
    assert constant_range(75) == (0.1, 12.5)  # s10 hodiny
    assert constant_range(130) == (0, 120)  # PID u8


def test_library_limits_narrow_protocol_limits():
    assert constant_range(51) == (20, 60)  # protokol 20–80, knihovna 20–60
    assert constant_range(42) == (-15, 15)


def test_negative_protocol_bound_with_unsigned_decode_clamps_to_zero():
    assert constant_range(95) == (0, 50)
    assert constant_range(110) == (0, 125)
    assert constant_range(91) == (0.0, 12.5)


def test_bool_without_protocol_entry_is_zero_one():
    assert constant_range(55) == (0, 1)


def test_unknown_numeric_register_has_no_static_range():
    for db in (46, 49, 61, 62, 82, 83, 104, 107, 108, 125, 156):
        assert db not in PDF_RAW_LIMITS
        assert constant_range(db) is None


def test_every_protocol_entry_is_a_named_constant():
    assert set(PDF_RAW_LIMITS) <= set(Spirala._CONSTANTS_BY_ADDRESS)


def test_step_follows_encoding():
    assert step_for(134) == 0.5 and step_for(60) == 0.1 and step_for(130) == 1


@pytest.mark.parametrize(
    "db,current,expected",
    [
        (125, 2, (0, 7)),  # u8: ±max(1, 5 kroků) → 2±5, spodní mez 0
        (107, 40, (20, 60)),  # ±50 %
        (61, 1.0, (0.0, 3.5)),  # s2: ±5 kroků po 0,5
    ],
)
def test_relative_range(db, current, expected):
    assert relative_range(db, current) == expected


def test_pressure_sensor_type_uses_meaning_table_range():
    assert constant_range(113) == (0, 7)  # významy typu čidla 0–7 (stroj má 4)
