import pytest

from spirala.codec import decode_constant, encode_constant, pack_value, unpack_value


def test_s2i_posun_krivky():
    assert decode_constant(254, "s2i") == -1.0  # ověřeno na stroji 16. 12. 2026
    assert decode_constant(250, "s2i") == -3.0
    assert encode_constant(-1.0, "s2i") == 254
    for v in (-3.0, -0.5, 0.0, 2.5):
        assert decode_constant(encode_constant(v, "s2i"), "s2i") == v


def test_s2_i8_s10_bool_u16():
    assert decode_constant(9, "s2") == 4.5
    assert decode_constant(0xF6, "i8") == -10
    assert decode_constant(25, "s10") == 2.5
    assert decode_constant(1, "bool") is True
    assert decode_constant(40000, "u16") == 40000


def test_fp_roundtrip_and_sentinel():
    assert unpack_value(pack_value(-3.5)) == -3.5
    assert unpack_value(52480) is None


def test_unknown_flag_raises():
    with pytest.raises(ValueError):
        decode_constant(1, "xx")


def test_encode_overflow_rejected():
    for v, flag in ((200, "s2"), (-1, "s2"), (7000, "s10"), (200, "fp")):
        with pytest.raises(ValueError):
            encode_constant(v, flag)
