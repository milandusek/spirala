# MQTT most

`spirala mqtt` pravidelně čte stroj, posílá snímek na MQTT broker, zaregistruje entity
v Home Assistantu a přijímá zápisy. Všechny topiky začínají prefixem (`--prefix`, výchozí `spirala`).

## Topiky

| topic | směr | obsah |
|---|---|---|
| `<prefix>` | ven, retained | snímek (JSON), každých `--interval` s (výchozí 10) |
| `<prefix>/status` | ven, retained | `online` / `offline` (LWT i po 3 po sobě jdoucích výpadcích Modbusu) |
| `<prefix>/set/<db>` | dovnitř | nová hodnota registru jako text, např. `21.5` |
| `<prefix>/set/eeprom_override` | dovnitř | `1` / `0`: dočasné obejití denního limitu EEPROM (jen s `--eeprom-override`) |
| `<prefix>/parameters` | ven, retained | všechny parametry s hodnotou a mezemi, po každém plném výpisu |
| `homeassistant/sensor/spirala_heatpump/<klíč>/config` | ven, retained | HA discovery |

## Snímek

| klíč | význam |
|---|---|
| `timestamp` | čas čtení (UTC, ISO 8601) |
| `temperature_1`, `temperature_tuv`, `temperature_outside` | akumulace okruhu 1, TUV, venku (°C) |
| `output_hot_water`, `input_hot_water` | výstup a zpátečka topné vody (°C) |
| `input_cold_water`, `output_cold_water` | vstup a výstup primáru (°C) |
| `compresor_temperature` | teplota výstupu kompresoru (°C) |
| `requested_temperature_1`, `requested_temperature_tuv`, `requested_temperature_space_1` | žádané teploty (db 18, 20, 21) |
| `performance`, `requested_performance`, `max_performance` | výkon kompresoru, žádaný výkon z FVE, omezení výkonu (%) |
| `expansion_ventil`, `circulation_pump_hot_water`, `circulation_pump_cold_water` | ventil a oběhová čerpadla (%) |
| `state_tuv`, `diff_circuit_1`, `control_mode` | povolení TUV, diference okruhu 1, režim řízení (db 41: 2 ekviterm, 4 dálkové) |
| `state`, `state_text`, `active_circuit` | stav (`topi`/`tuv`/`stoji`/`porucha`), text, aktivní okruh |
| `error_code`, `error_text`, `stop_reason_code`, `stop_reason_text` | chyba a důvod nezapnutí |
| `hdo`, `inputs`, `relays`, `raw_status` | vstupy, sepnutá relé, surové stavové registry |
| `eeprom_writes_today` | kolik zápisů do EEPROM dnes proběhlo |
| `eeprom_override`, `eeprom_override_until` | zda platí obejití limitu EEPROM a do kdy (UTC) |

## Zápis (`<prefix>/set/<db>`)

- Povolené registry: 8, 18–22, 40–45, 51, 52, 56–60. S `--allow-all` všechny pojmenované parametry
  (db 40–168) kromě servisních (PID, ochrany, kompresor, konfigurace čidel); ty povolí až
  `--allow-service`. Zapnout servisní parametry má smysl jen tomu, kdo ví, co mění.
- Rozsahy: db 8 20–100 %, db 18/19 10–55 °C, db 20 20–55 °C, db 21/22 10–35 °C. Konstanty mají meze
  z tabulky „konstanty řada F“ protokolu výrobce, zúžené mapou knihovny (`spirala.limits`). Kde protokol
  mez neuvádí, smí se hodnota změnit nejvýš o ±50 % proti poslednímu plnému výpisu (aspoň o 5 kroků);
  dokud výpis není, zápis se odmítne.
- Když registr hodnotu už má, nic se nezapisuje. Jinak zápis, ověření zpětným čtením (běžný registr až 4,5 s, EEPROM až 9 s)
  a při neshodě ještě jeden pokus. Po úspěchu se hned pošle nový snímek.
- Nejvýš 2 zprávy naráz a pak 1 za 2 s; další se zahodí. Retained zprávy na `<prefix>/set/#` se ignorují.

## EEPROM

Registry db 20–22 a všechny konstanty (db 40+) se ukládají do EEPROM stroje s omezeným počtem
přepisů. Most proto počítá zápisy za den (místní čas, `--tz`) a nad limit (`--eeprom-max`, výchozí 6)
další odmítne. Počet se ukládá do `--state-file`, takže přežije restart. Návrat na ekvitermní
řízení (db 41 = 2) a obnova po výpadku proudu projdou vždy, ale počítají se.

S `--eeprom-override` jde limit dočasně obejít zprávou `1` na `<prefix>/set/eeprom_override`: na
1 hodinu projdou všechny zápisy, dál se počítají a logují. Zpráva `0` obejití hned vypne. Bez
přepínače se zpráva odmítne, takže limit nejde vypnout jen přes MQTT.

## Parametry pro panel

Po každém plném výpisu most pošle retained `<prefix>/parameters`: seznam
`{db, name, description, unit, value, min, max, step, bool, service, writable}` pro všech 116
pojmenovaných parametrů. `writable` odpovídá nastavení mostu (`--allow-all`, `--allow-service`).

## Obnova po výpadku proudu

Po výpadku napájení má stroj db 20 a 21 = 0 a v ekvitermním režimu netopí. Most každých
`--full-interval` s (výchozí 120) přečte všechny registry; když je nula ve dvou výpisech po sobě,
zapíše db 21 := db 133 (nastavená teplota bytu) a db 20 := db 51 (žádaná TUV), nejvýš jednou za 6 h.

## Home Assistant

`--discovery all` (výchozí) zaregistruje všechny senzory snímku i stavu, `status` jen stavové
senzory (když máte ostatní senzory v YAML), `off` nic.

## Vložení do vlastní aplikace

Jádro mostu `SpiralaBridge` nevlastní Modbus spojení ani MQTT klienta. Když už máte aplikaci, která
na stejnou linku RS485 mluví s dalšími zařízeními, předejte mu svou frontu, ať je na lince jediný klient:

```python
from spirala.bridge import PRIO_CRITICAL, SpiralaBridge

bridge = SpiralaBridge(
    executor=lambda fn, prio: my_bus.submit(prio, fn),  # fn(modbus_client) na vaší sběrnici
    publish=lambda topic, payload, retain: my_mqtt.publish(topic, payload, retain),
    prefix="energy/heating/spirala",
    discovery="status",
    state_path="data/spirala-state.json",
)
bridge.on_connect()  # po připojení k brokeru
bridge.poll()  # pravidelně
bridge.poll_full()  # občas (obnova po výpadku)
bridge.handle_set("21", "21.5")  # zpráva z <prefix>/set/21
bridge.write(41, 2, critical=True)  # vlastní zápis mimo MQTT (např. watchdog)
```
