import pytest

from spirala import Spirala


def test_decode_for_address_curve(fake_client):
    s = Spirala(fake_client)
    assert s.decode_for_address(134, 10) == 5.0
    assert s.decode_for_address(135, 254) == -1.0
    assert s.decode_for_address(138, 254) == -1.0


def test_encode_for_address_range_check(fake_client):
    with pytest.raises(ValueError):
        Spirala(fake_client).encode_for_address(134, 100.0)


def test_read_all_constants_from_snapshot(fake_client):
    fake_client.regs.update({134: 9, 135: 254, 133: 43})
    c = Spirala(fake_client).read_all_constants()
    assert (c["strmost_krivky_1"], c["posun_krivky_1"], c["nastavena_byt_1"]) == (4.5, -1.0, 21.5)


def test_get_value_fixed_point(fake_client):
    fake_client.regs[0] = int(29.5 * 256)
    assert Spirala(fake_client).get_value(Spirala.TEPLOTA_1) == 29.5


def test_get_value_force_read_refreshes_cache(fake_client):
    fake_client.regs[0] = int(20.0 * 256)
    s = Spirala(fake_client)
    assert s.get_value(Spirala.TEPLOTA_1) == 20.0
    fake_client.regs[0] = int(25.5 * 256)
    assert s.get_value(Spirala.TEPLOTA_1) == 20.0
    assert s.get_value(Spirala.TEPLOTA_1, force_read=True) == 25.5


def test_set_temperature_validation_and_clamp(fake_client):
    s = Spirala(fake_client)
    s.set_temperature(65, target=1)
    assert fake_client.writes == [(19, int(55 * 256))]
    for bad_target in (-1, 2, Spirala.CIRCLE_2):
        with pytest.raises(ValueError):
            s.set_temperature(30, target=bad_target)
    for bad_temp in (-1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            s.set_temperature(bad_temp, target=0)


def test_set_property_permission_error(fake_client):
    with pytest.raises(PermissionError):
        Spirala(fake_client).set_property(7, 50)


def test_encode_for_address_nan_and_new_bounds():
    with pytest.raises(ValueError):
        Spirala.encode_for_address(134, float("nan"))
    with pytest.raises(ValueError):
        Spirala.encode_for_address(45, 250)
    with pytest.raises(ValueError):
        Spirala.encode_for_address(58, 5)
    assert Spirala.encode_for_address(45, 80) == 80
    assert Spirala.encode_for_address(133, 21.5) == 43


def test_machine_number_and_counters(fake_client):
    raw_sn = b"SP123456\x00\x00      "
    for i in range(8):
        fake_client.regs[170 + i] = int.from_bytes(raw_sn[2 * i : 2 * i + 2], "big")
    fake_client.regs.update({36: 0x0001, 37: 0x0002, 38: 0x3333, 39: 0x3333})
    s = Spirala(fake_client)
    assert s.machine_number() == "SP123456"
    assert s.number_of_starts() == 65538
    assert s.runtime_hours() is None


def test_compressor_outlet_temperature(fake_client):
    fake_client.regs[14] = int(28.75 * 256)
    assert Spirala(fake_client).compressor_outlet_temperature() == 57.5
    fake_client.regs[14] = 52480
    assert Spirala(fake_client).compressor_outlet_temperature() is None
