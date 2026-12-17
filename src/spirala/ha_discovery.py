"""Home Assistant MQTT discovery pro Spirálu.

Pro každý senzor jedna retained zpráva `<discovery_prefix>/sensor/spirala_heatpump/<klíč>/config`;
Home Assistant z ní sám vytvoří entitu. Formát: https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery
"""

from __future__ import annotations

DEVICE = {
    "identifiers": ["spirala_heatpump"],
    "name": "Spirála tepelné čerpadlo",
    "manufacturer": "Spirála",
    "model": "Spirala",
}

MODES = ("all", "status", "off")

# (klíč ve snímku, název entity, jednotka, device_class, state_class)
SNAPSHOT_SENSORS = [
    ("temperature_1", "Spirála teplota akumulace 1", "°C", "temperature", "measurement"),
    ("temperature_tuv", "Spirála teplota TUV", "°C", "temperature", "measurement"),
    ("temperature_outside", "Spirála teplota venkovní", "°C", "temperature", "measurement"),
    ("input_cold_water", "Spirála vstupní voda primáru", "°C", "temperature", "measurement"),
    ("output_cold_water", "Spirála výstupní voda primáru", "°C", "temperature", "measurement"),
    ("input_hot_water", "Spirála zpátečka topné vody", "°C", "temperature", "measurement"),
    ("output_hot_water", "Spirála výstup topné vody", "°C", "temperature", "measurement"),
    ("compresor_temperature", "Spirála teplota výstupu kompr.", "°C", "temperature", "measurement"),
    ("requested_temperature_1", "Spirála žádaná teplota okruhu 1", "°C", "temperature", "measurement"),
    ("requested_temperature_tuv", "Spirála žádaná teplota TUV", "°C", "temperature", "measurement"),
    (
        "requested_temperature_space_1",
        "Spirála žádaná teplota prostoru 1",
        "°C",
        "temperature",
        "measurement",
    ),
    ("max_performance", "Spirála žádané omezení výkonu", "%", None, "measurement"),
    ("performance", "Spirála skutečný výkon", "%", None, "measurement"),
    ("requested_performance", "Spirála žádaný výkon z FVE", "%", None, "measurement"),
    ("expansion_ventil", "Spirála vstřikovací ventil", "%", None, "measurement"),
    ("circulation_pump_hot_water", "Spirála výkon teplé oběhovky", "%", None, "measurement"),
    ("circulation_pump_cold_water", "Spirála výkon studené oběhovky", "%", None, "measurement"),
    ("state_tuv", "Spirála povolení ohřevu TUV", None, None, None),
]

# Stavové senzory (db 27–31, výklad ve spirala.status) a počet zápisů do EEPROM.
STATUS_SENSORS = [
    ("state", "Spirála stav", None, None, None),
    ("state_text", "Spirála stav text", None, None, None),
    ("active_circuit", "Spirála aktivní okruh", None, None, None),
    ("stop_reason_text", "Spirála důvod nezapínání", None, None, None),
    ("error_code", "Spirála kód chyby", None, None, None),
    ("error_text", "Spirála chyba", None, None, None),
    ("eeprom_writes_today", "Spirála zápisy EEPROM dnes", None, None, "measurement"),
    ("relays", "Spirála sepnutá relé", None, None, None),
    ("inputs", "Spirála aktivní vstupy", None, None, None),
    ("eeprom_override", "Spirála obejití limitu EEPROM", None, None, None),
]


def _config_payload(
    device: dict,
    key: str,
    display_name: str,
    state_topic: str,
    unit: str | None,
    device_class: str | None,
    state_class: str | None,
    availability_topic: str | None = None,
    value_template: str | None = None,
) -> dict:
    identifier = device["identifiers"][0]
    safe_key = _slug(key)
    unique = f"{identifier}_{safe_key}"
    cfg = {
        "name": display_name,
        "unique_id": unique,
        "object_id": unique,
        "state_topic": state_topic,
        "value_template": value_template or f"{{{{ value_json['{key}'] }}}}",
        "device": device,
    }
    if unit:
        cfg["unit_of_measurement"] = unit
    if device_class:
        cfg["device_class"] = device_class
    if state_class:
        cfg["state_class"] = state_class
    if availability_topic:
        cfg["availability_topic"] = availability_topic
        cfg["payload_available"] = "online"
        cfg["payload_not_available"] = "offline"
    return cfg


def _slug(s: str) -> str:
    out = []
    for ch in s:
        if ch.isalnum():
            out.append(ch.lower())
        elif ch in (" ", "_", "-", "/"):
            out.append("_")
    return "".join(out).strip("_")


def discovery_messages(
    state_topic: str,
    availability_topic: str,
    mode: str = "all",
    discovery_prefix: str = "homeassistant",
) -> list[tuple[str, dict]]:
    """Discovery zprávy (topic, config) pro režim `all` (snímek + stav), `status` (jen stav) nebo `off`."""
    if mode not in MODES:
        raise ValueError(f"discovery mode must be one of {MODES}, not {mode!r}")
    sensors = {"all": SNAPSHOT_SENSORS + STATUS_SENSORS, "status": STATUS_SENSORS, "off": []}[mode]
    ident = DEVICE["identifiers"][0]
    return [
        (
            f"{discovery_prefix}/sensor/{ident}/{_slug(key)}/config",
            _config_payload(
                DEVICE, key, name, state_topic, unit, dclass, sclass, availability_topic=availability_topic
            ),
        )
        for key, name, unit, dclass, sclass in sensors
    ]
