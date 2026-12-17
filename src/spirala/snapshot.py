"""Snímek stavu stroje (pro MQTT / Home Assistant) a plný výpis registrů."""

from __future__ import annotations

from datetime import datetime, timezone

from spirala import status
from spirala.device import Spirala


def _iso(now: datetime | None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_snapshot(spirala: Spirala, now: datetime | None = None) -> dict:
    """Aktuální hodnoty: teploty, výkon, žádané hodnoty, režim a stav (db 27–31)."""
    s = spirala
    return {
        "timestamp": _iso(now),
        "temperature_1": s.get_value(s.TEPLOTA_1),
        "temperature_tuv": s.get_value(s.TEPLOTA_TUV),
        "state_tuv": s.getRawValue(40),
        "temperature_outside": s.get_value(s.TEPLOTA_VENKU),
        "input_cold_water": s.get_value(12),
        "output_cold_water": s.get_value(13),
        "input_hot_water": s.get_value(11),
        "output_hot_water": s.get_value(10),
        "circulation_pump_hot_water": s.getRawValue(s.VYKON_TEPLE_OBEHOVKY),
        "circulation_pump_cold_water": s.getRawValue(s.VYKON_STUDENE_OBEHOVKY),
        "performance": s.get_value(7),
        "requested_performance": s.get_value(6),
        "max_performance": s.get_value(8),
        "requested_temperature_1": s.get_value(18),
        "compresor_temperature": s.compressor_outlet_temperature(),
        "requested_temperature_tuv": s.get_value(20),
        "requested_temperature_space_1": s.get_value(21),
        "expansion_ventil": s.get_value(23),
        "diff_circuit_1": s.decode_for_address(44, s.getRawValue(44)),
        "control_mode": s.decode_for_address(41, s.getRawValue(41)),  # 2 ekviterm, 4 dálkové řízení
        **status.decode(
            s.getRawValue(s.CHYBA),
            s.getRawValue(s.DUVODY_NEZAPINANI),
            s.getRawValue(s.STAV_VSTUPU_A_VYSTUPU),
            s.getRawValue(s.STAV_RELE),
            s.getRawValue(s.AKTIVNI_OKRUH),
        ),
    }


def build_full(spirala: Spirala, now: datetime | None = None) -> dict:
    """Plný výpis: pojmenované proměnné, všechny konstanty a surové registry 0–199."""
    spirala.readData()
    variables = {}
    for defn in spirala.DATA_STRUCTURE_VARIABLES:
        name = defn.get("name")
        if name is None:
            continue
        variables[name] = {
            "value": spirala.getItem(defn),
            "unit": defn.get("unit"),
            "description": defn.get("description"),
            "address": defn["address"],
        }
    return {
        "timestamp": _iso(now),
        "variables": variables,
        "constants": spirala.read_all_constants(),
        "raw_data": spirala.readRawData(),
    }
