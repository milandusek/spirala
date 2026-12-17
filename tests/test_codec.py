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
    assert pack_value(21.1) == 5402  # zaokrouhlení, ne ořez (5401.6 → 5402)


def test_unknown_flag_raises():
    with pytest.raises(ValueError):
        decode_constant(1, "xx")


def test_encode_overflow_rejected():
    for v, flag in ((200, "s2"), (-1, "s2"), (7000, "s10"), (200, "fp")):
        with pytest.raises(ValueError):
            encode_constant(v, flag)


def test_bool_strict_encoding():
    assert encode_constant(True, "bool") == 1
    assert encode_constant(False, "bool") == 0
    assert encode_constant(1, "bool") == 1
    assert encode_constant(0.0, "bool") == 0
    for bad in (2, -1, 0.5, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            encode_constant(bad, "bool")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_rejected_as_value_error(bad):
    with pytest.raises(ValueError):
        pack_value(bad)
    for flag in ("u8", "u16", "i8", "s2", "s2i", "s10", "fp", "bool"):
        with pytest.raises(ValueError):
            encode_constant(bad, flag)


def test_s2_and_s10_mask_high_byte():
    assert decode_constant(0x010A, "s2") == 5.0
    assert decode_constant(0x0219, "s10") == 2.5
