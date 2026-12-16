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
