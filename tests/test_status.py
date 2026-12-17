from spirala.status import decode


def test_decode_running_circuit_1():
    d = decode(0, 0x80, 1, 184, 0x31)
    assert d["state"] == "topi"
    assert d["state_text"] == "Topí – okruh 1"
    assert d["stop_reason_code"] == 0
    assert d["hdo"] is True
    assert "HDO" in d["inputs"]
    assert "Relé poruchy" not in d["relays"]
    assert d["error_text"] == "Bez chyby"


def test_decode_tuv_and_circuit_2():
    assert decode(0, 0x80, 0, 1 << 5, 0x33)["state"] == "tuv"
    assert decode(0, 0x80, 0, 1 << 5, 0x33)["state_text"] == "Ohřev TUV"
    c2 = decode(0, 0x80, 0, 1 << 5, 2)
    assert c2["state"] == "topi" and c2["state_text"] == "Topí – okruh 2"


def test_decode_stopped_reasons():
    d = decode(0, 0x84, 0, 1 << 5, 0x30)
    assert d["state"] == "stoji"
    assert d["state_text"] == "Stojí – Není žádost o chod"
    assert d["stop_reason_code"] == 4
    assert decode(0, 0x80, 0, 1 << 5, 0x30)["state_text"] == "Stojí"
    assert decode(0, 0xFF, 0, 1 << 5, 0x30)["stop_reason_text"] == "Neznámý důvod 127"


def test_decode_faults_and_inverse_fault_relay():
    d_sensor = decode(3, 0, 0, 0, 0x30)
    assert d_sensor["state"] == "porucha"
    assert d_sensor["state_text"] == "Porucha – Vadné vnitřní čidlo č. 3"
    assert "Relé poruchy rozepnuto (porucha)" in d_sensor["relays"]

    d_known = decode(19, 0, 0, 1 << 5, 0x30)
    assert d_known["error_text"] == "Neteče primár"

    d_unknown = decode(99, 0, 0, 1 << 5, 0x39)
    assert d_unknown["error_text"] == "Neznámá chyba 99"
    assert d_unknown["active_circuit"] == "Neznámý 57"
