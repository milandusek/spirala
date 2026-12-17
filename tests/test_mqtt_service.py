from types import SimpleNamespace

import pytest
from pymodbus.client import ModbusSerialClient, ModbusTcpClient

from spirala.connection import LockedExecutor, make_client
from spirala.mqtt_service import TokenBucket, make_callbacks


def test_make_client_host_xor_serial():
    assert isinstance(make_client(host="gw"), ModbusTcpClient)
    assert isinstance(make_client(host=None, serial="COM9"), ModbusSerialClient)
    with pytest.raises(ValueError):
        make_client(host=None)
    with pytest.raises(ValueError):
        make_client(host="gw", serial="COM9")


def test_locked_executor_reconnects_after_error(fake_client):
    ex = LockedExecutor(fake_client)

    def boom(c):
        raise ConnectionError("x")

    with pytest.raises(ConnectionError):
        ex(boom, 0)
    assert fake_client.closes == 1
    assert ex(lambda c: 42, 0) == 42 and fake_client.connects == 2


class _Bridge:
    prefix = "spirala"
    set_topic_filter = "spirala/set/#"

    def __init__(self):
        self.sets, self.connected = [], 0

    def handle_set(self, db, payload):
        self.sets.append((db, payload))
        return True

    def on_connect(self):
        self.connected += 1


def _msg(topic, payload, retain=False):
    return SimpleNamespace(topic=topic, payload=payload, retain=retain)


def test_service_on_message_routes_to_bridge():
    b = _Bridge()
    on_connect, on_message = make_callbacks(b, TokenBucket(0.5, 2), run=lambda f: f())
    client = SimpleNamespace(subscribed=[], subscribe=lambda t, qos=0: client.subscribed.append(t))
    on_connect(client, None, None, 0, None)
    assert client.subscribed == ["spirala/set/#"] and b.connected == 1
    on_message(client, None, _msg("spirala/set/21", b"21.5"))
    on_message(client, None, _msg("spirala/set/21", b"22.0", retain=True))
    on_message(client, None, _msg("other/topic", b"1"))
    assert b.sets == [("21", "21.5")]


@pytest.mark.parametrize("rc", [5, SimpleNamespace(is_failure=True)])
def test_service_on_connect_ignores_failed_reason_code(rc):
    b = _Bridge()
    on_connect, _ = make_callbacks(b, TokenBucket(0.5, 2), run=lambda f: f())
    client = SimpleNamespace(subscribed=[], subscribe=lambda t, qos=0: client.subscribed.append(t))
    on_connect(client, None, None, rc, None)
    assert client.subscribed == [] and b.connected == 0


def test_service_rate_limit():
    b = _Bridge()
    _, on_message = make_callbacks(b, TokenBucket(0.0001, 2), run=lambda f: f())
    for _ in range(3):
        on_message(None, None, _msg("spirala/set/21", b"21.5"))
    assert len(b.sets) == 2


def test_serial_defaults_match_protocol():
    c = make_client(host=None, serial="COM9")
    assert (c.comm_params.baudrate, c.comm_params.parity, c.comm_params.bytesize, c.comm_params.stopbits) == (
        19200,
        "E",
        8,
        1,
    )


class _Mqtt:
    def __init__(self, fail_publish):
        self.fail_publish, self.calls = fail_publish, []

    def publish(self, *a, **kw):
        self.calls.append("publish")
        if self.fail_publish:
            raise RuntimeError("The client is not currently connected")
        return SimpleNamespace(wait_for_publish=lambda timeout=None: None)

    def disconnect(self):
        self.calls.append("disconnect")

    def loop_stop(self):
        self.calls.append("loop_stop")


@pytest.mark.parametrize("fail", [False, True])
def test_shutdown_cleans_up_even_when_broker_unreachable(fail):
    from spirala.mqtt_service import shutdown

    m, closed = _Mqtt(fail), []
    writer = SimpleNamespace(shutdown=lambda wait=True: m.calls.append("writer"))
    thread = SimpleNamespace(join=lambda timeout=None: m.calls.append("join"))
    shutdown(
        m,
        writer,
        SimpleNamespace(close=lambda: closed.append(1)),
        "spirala/status",
        threads=[thread],
    )
    assert m.calls == ["join", "writer", "publish", "disconnect", "loop_stop"] and closed == [1]


def test_wait_for_stop_uses_timeout():
    from spirala.mqtt_service import wait_for_stop

    seen = []

    class _Ev:
        def wait(self, timeout=None):
            seen.append(timeout)
            return len(seen) >= 3

    wait_for_stop(_Ev(), step=1.0)
    assert seen == [1.0, 1.0, 1.0]


def _mqtt_args(*extra):
    from spirala.cli import _parser

    return _parser().parse_args(["--host", "h", "mqtt", *extra])


def test_bridge_kwargs_defaults_keep_safe_policy():
    from spirala.bridge import DEFAULT_ALLOWED_SET
    from spirala.mqtt_service import bridge_kwargs

    kw = bridge_kwargs(_mqtt_args())
    assert kw["allowed_set"] == DEFAULT_ALLOWED_SET
    assert kw["allow_service"] is False and kw["eeprom_override_allowed"] is False


def test_bridge_kwargs_flags_enable_all_service_and_override():
    from spirala.mqtt_service import bridge_kwargs

    kw = bridge_kwargs(_mqtt_args("--allow-all", "--allow-service", "--eeprom-override"))
    assert kw["allowed_set"] == "all"
    assert kw["allow_service"] is True and kw["eeprom_override_allowed"] is True
