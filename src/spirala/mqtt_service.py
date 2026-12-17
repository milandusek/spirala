"""Samostatná služba `spirala mqtt`: vlastní Modbus spojení + paho MQTT + SpiralaBridge."""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from spirala.bridge import DEFAULT_ALLOWED_SET, OFFLINE, SpiralaBridge
from spirala.connection import LockedExecutor, make_client

logger = logging.getLogger(__name__)


class TokenBucket:
    """Rate limit zpráv `set`: `rate` tokenů za sekundu, nejvýš `burst` naráz."""

    def __init__(self, rate: float, burst: int):
        self.rate, self.burst = rate, burst
        self.tokens = float(burst)
        self.ts = time.monotonic()
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            now = time.monotonic()
            self.tokens = min(self.burst, self.tokens + (now - self.ts) * self.rate)
            self.ts = now
            if self.tokens >= 1:
                self.tokens -= 1
                return True
            return False


def make_callbacks(bridge, limiter: TokenBucket, run: Callable[[Callable[[], None]], None]):
    """Callbacky paho (API v2). Zápis běží přes `run` mimo síťové vlákno MQTT (ověření trvá sekundy)."""
    set_prefix = bridge.set_topic_filter[:-1]  # "<prefix>/set/"

    def on_connect(client, userdata, flags, reason_code, properties):
        if getattr(reason_code, "is_failure", reason_code != 0):
            logger.error("MQTT connect failed rc=%s", reason_code)
            return
        logger.info("MQTT connected rc=%s", reason_code)
        client.subscribe(bridge.set_topic_filter, qos=1)
        bridge.on_connect()

    def on_message(client, userdata, msg):
        if not msg.topic.startswith(set_prefix):
            return
        if getattr(msg, "retain", False):
            logger.warning("MQTT ignoring retained set message on %s", msg.topic)
            return
        if not limiter.take():
            logger.warning("MQTT rate-limited %s", msg.topic)
            return
        db = msg.topic[len(set_prefix) :]
        payload = msg.payload.decode("utf-8", "replace")
        run(lambda: bridge.handle_set(db, payload))

    return on_connect, on_message


def _publisher(mqttc):
    def publish(topic, payload, retain):
        data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        mqttc.publish(topic, data, qos=1, retain=retain)

    return publish


def _every(interval: float, fn: Callable[[], object], stop: threading.Event, delay: float = 0.0):
    def loop():
        if stop.wait(delay):
            return
        while not stop.is_set():
            try:
                fn()
            except Exception:
                logger.exception("periodic task failed")
            if stop.wait(interval):
                return

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def bridge_kwargs(args) -> dict:
    """Volby `SpiralaBridge` z argumentů příkazu `spirala mqtt`."""
    return {
        "unit": args.unit,
        "prefix": args.prefix,
        "eeprom_max_per_day": args.eeprom_max,
        "tz": args.tz,
        "state_path": args.state_file,
        "discovery": args.discovery,
        "allowed_set": "all" if args.allow_all else DEFAULT_ALLOWED_SET,
        "allow_service": args.allow_service,
        "eeprom_override_allowed": args.eeprom_override,
    }


def run_service(args) -> int:
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print("Chybí knihovna paho-mqtt – nainstalujte spirala[mqtt]", file=sys.stderr)
        return 1

    if args.interval <= 0 or args.full_interval <= 0:
        raise ValueError("interval a full_interval musí být kladné číslo")

    executor = LockedExecutor(
        make_client(
            host=args.host,
            port=args.port,
            serial=args.serial,
            baud=args.baud,
            timeout=args.timeout,
            parity=args.parity,
        )
    )
    mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=args.mqtt_client_id)
    bridge = SpiralaBridge(executor, _publisher(mqttc), **bridge_kwargs(args))
    password = args.mqtt_password or os.environ.get("SPIRALA_MQTT_PASSWORD")
    if args.mqtt_user:
        mqttc.username_pw_set(args.mqtt_user, password)
    if getattr(args, "mqtt_tls", False) or getattr(args, "mqtt_ca_certs", None):
        mqttc.tls_set(ca_certs=getattr(args, "mqtt_ca_certs", None))
    mqttc.will_set(bridge.availability_topic, OFFLINE, qos=1, retain=True)
    mqttc.reconnect_delay_set(min_delay=1, max_delay=30)

    stop = threading.Event()
    writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="spirala-set")
    mqttc.on_connect, mqttc.on_message = make_callbacks(
        bridge, TokenBucket(0.5, 2), run=lambda f: None if stop.is_set() else writer.submit(f)
    )

    def _stop(signum, frame):
        logger.info("signal %s – stopping", signum)
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)

    mqttc.connect_async(args.mqtt_host, args.mqtt_port, keepalive=60)
    mqttc.loop_start()
    threads = [
        _every(args.interval, bridge.poll, stop, delay=2.0),
        _every(args.full_interval, bridge.poll_full, stop, delay=5.0),
    ]
    logger.info("spirala mqtt running (prefix %s)", bridge.prefix)
    wait_for_stop(stop)
    shutdown(mqttc, writer, executor, bridge.availability_topic, threads=threads)
    return 0


def wait_for_stop(stop, step: float = 1.0) -> None:
    """Čeká po krocích: na Windows se Ctrl+C při čekání bez timeoutu nedoručí."""
    while not stop.wait(step):
        pass


def shutdown(
    mqttc,
    writer,
    executor,
    availability_topic: str,
    threads: Iterable[threading.Thread] = (),
) -> None:
    """Úklid i při nedostupném brokeru: počkat na úlohy → offline → odpojit → zavřít sběrnici."""
    for t in threads:
        t.join(timeout=5)
    try:
        writer.shutdown(wait=True)
        try:
            mqttc.publish(availability_topic, OFFLINE, qos=1, retain=True).wait_for_publish(timeout=5)
        except Exception as e:
            logger.warning("cannot publish offline status: %s", e)
        mqttc.disconnect()
        mqttc.loop_stop()
    finally:
        try:
            executor.close()
        except Exception:
            logger.debug("executor close failed", exc_info=True)
