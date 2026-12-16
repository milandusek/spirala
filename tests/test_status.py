from spirala.status import decode


def test_decode_running_circuit_1():
    d = decode(0, 0x80, 1, 184, 0x31)
    assert d["state_text"] == "Topí – okruh 1"
    assert d["stop_reason_code"] == 0
    assert "HDO" in d["inputs"]
    assert d["error_text"] == "Bez chyby"
