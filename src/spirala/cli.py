"""Příkazový řádek `spirala`: read, dump, set, mqtt."""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys

from spirala import __version__
from spirala.bridge import DEFAULT_SET_LIMITS, SpiralaBridge, _canonical_value
from spirala.connection import LockedExecutor, make_client
from spirala.device import Spirala
from spirala.eeprom import EEPROM_DBS
from spirala.snapshot import build_full, build_snapshot

_READ_ROWS = (
    ("temperature_1", "Teplota akumulace 1", "°C"),
    ("temperature_tuv", "Teplota TUV", "°C"),
    ("temperature_outside", "Teplota venkovní", "°C"),
    ("output_hot_water", "Výstup topné vody", "°C"),
    ("input_hot_water", "Zpátečka topné vody", "°C"),
    ("input_cold_water", "Vstup primáru", "°C"),
    ("output_cold_water", "Výstup primáru", "°C"),
    ("requested_temperature_1", "Žádaná teplota okruhu 1", "°C"),
    ("requested_temperature_tuv", "Žádaná teplota TUV", "°C"),
    ("performance", "Výkon kompresoru", "%"),
    ("max_performance", "Omezení výkonu", "%"),
    ("control_mode", "Režim řízení (db 41)", ""),
    ("state_text", "Stav", ""),
    ("error_text", "Chyba", ""),
)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="spirala", description="Neoficiální nástroj pro tepelná čerpadla Spirála"
    )
    p.add_argument("--version", action="version", version=f"spirala {__version__}")
    p.add_argument("--host", help="Modbus TCP brána (např. převodník RS485)")
    p.add_argument("--port", type=int, default=502)
    p.add_argument("--serial", help="sériový port pro Modbus RTU (např. /dev/ttyUSB0, COM3)")
    p.add_argument("--baud", type=int, default=19200)
    p.add_argument("--parity", choices=("E", "N", "O"), default="E")
    p.add_argument("--unit", type=int, default=60, help="Modbus adresa stroje (výchozí 60)")
    p.add_argument("--timeout", type=float, default=3.0)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("read", help="aktuální snímek")
    r.add_argument("--json", action="store_true")
    d = sub.add_parser("dump", help="všechny proměnné a konstanty")
    d.add_argument("--json", action="store_true")
    s = sub.add_parser("set", help="zapsat registr (s ověřením)")
    s.add_argument("db", type=int)
    s.add_argument("value", type=float)
    s.add_argument("--yes", action="store_true", help="nepotvrzovat zápis do EEPROM")
    s.add_argument(
        "--force", action="store_true", help="povolit hodnotu mimo bezpečný rozsah žádaných hodnot"
    )

    m = sub.add_parser("mqtt", help="MQTT most (vyžaduje spirala[mqtt])")
    m.add_argument("--mqtt-host", default="localhost")
    m.add_argument("--mqtt-port", type=int, default=1883)
    m.add_argument("--mqtt-user")
    m.add_argument("--mqtt-password", help="nebo proměnná prostředí SPIRALA_MQTT_PASSWORD")
    m.add_argument("--mqtt-tls", action="store_true", help="použít TLS pro připojení k MQTT brokeru")
    m.add_argument("--mqtt-ca-certs", help="cesta k CA certifikátu pro MQTT TLS")
    m.add_argument("--mqtt-client-id", default="spirala")
    m.add_argument("--prefix", default="spirala")
    m.add_argument("--discovery", choices=("all", "status", "off"), default="all")
    m.add_argument("--state-file", default="./spirala-state.json")
    m.add_argument("--eeprom-max", type=int, default=6, help="max. zápisů do EEPROM za den")
    m.add_argument(
        "--allow-all", action="store_true", help="povolit zápis všech pojmenovaných parametrů (s mezemi)"
    )
    m.add_argument(
        "--allow-service", action="store_true", help="povolit i servisní parametry (PID, ochrany, kompresor)"
    )
    m.add_argument(
        "--eeprom-override",
        action="store_true",
        help="povolit dočasné (1 h) obejití denního limitu EEPROM přes <prefix>/set/eeprom_override",
    )
    m.add_argument("--tz", default="Europe/Prague")
    m.add_argument("--interval", type=float, default=10.0, help="snímek každých N s")
    m.add_argument("--full-interval", type=float, default=120.0, help="plný výpis každých N s")
    return p


def _fmt(v) -> str:
    return "–" if v is None else str(v)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if bool(args.host) == bool(args.serial):
        parser.error("zadejte právě jedno z --host nebo --serial")
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )

    if args.command == "mqtt":
        if not math.isfinite(args.interval) or args.interval <= 0:
            parser.error("--interval musí být kladné číslo")
        if not math.isfinite(args.full_interval) or args.full_interval <= 0:
            parser.error("--full-interval musí být kladné číslo")
        from spirala.mqtt_service import run_service

        return run_service(args)

    if args.command == "set":
        if not math.isfinite(args.value):
            print(f"db {args.db}: neplatná hodnota {args.value}", file=sys.stderr)
            return 1
        if args.db not in Spirala._WRITEABLE_ADDRESSES:
            print(f"db {args.db} není zapisovatelný registr", file=sys.stderr)
            return 1
        if args.db in Spirala.SERVICE_CONSTANTS and not args.force:
            print(
                f"db {args.db} je servisní/tovární registr (--force zápis povolí)",
                file=sys.stderr,
            )
            return 1
        lo, hi = DEFAULT_SET_LIMITS.get(args.db, (float("-inf"), float("inf")))
        if not lo <= args.value <= hi and not args.force:
            print(
                f"db {args.db}: {args.value} je mimo bezpečný rozsah {lo}–{hi} (--force zápis povolí)",
                file=sys.stderr,
            )
            return 1
        try:
            _canonical_value(args.db, args.value)
        except ValueError as e:
            print(f"db {args.db}: {e}", file=sys.stderr)
            return 1
        if args.db in EEPROM_DBS and not args.yes:
            print(f"db {args.db} je uložen v EEPROM stroje (omezený počet přepisů).", file=sys.stderr)
            if input("Opravdu zapsat? [y/N] ").strip().lower() not in ("y", "a", "ano", "yes"):
                return 1

    client = make_client(
        host=args.host,
        port=args.port,
        serial=args.serial,
        baud=args.baud,
        timeout=args.timeout,
        parity=args.parity,
    )
    executor = LockedExecutor(client)
    try:
        if args.command == "read":
            snap = executor(lambda c: build_snapshot(Spirala(c, unit=args.unit, retries=3)))
            if args.json:
                print(json.dumps(snap, ensure_ascii=False, indent=2))
            else:
                for key, label, unit in _READ_ROWS:
                    print(f"{label:28} {_fmt(snap.get(key))} {unit}".rstrip())
            return 0
        if args.command == "dump":
            full = executor(lambda c: build_full(Spirala(c, unit=args.unit, retries=3)))
            if args.json:
                print(json.dumps(full, ensure_ascii=False, indent=2))
            else:
                for name, item in full["variables"].items():
                    print(f"db {item['address']:3}  {name:40} {_fmt(item['value'])}")
                for name, value in full["constants"].items():
                    print(f"konst.  {name:40} {_fmt(value)}")
            return 0
        if args.command == "set":
            bridge = SpiralaBridge(executor, lambda *a: None, unit=args.unit)
            ok = bridge.write(args.db, args.value)
            print("zapsáno a ověřeno" if ok else "zápis se nepodařil nebo neověřil", file=sys.stderr)
            return 0 if ok else 1
    finally:
        try:
            executor.close()
        except Exception:
            pass
    return 2


if __name__ == "__main__":
    sys.exit(main())
