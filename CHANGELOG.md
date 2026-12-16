# Změny

## 0.1.0 – 2026-12-16

První vydání.

- Ovladač: snímek proměnných, všechny konstanty včetně kódování (posun křivky se znaménkem `s2i`),
  výklad stavových registrů, zápis s kontrolou rozsahu.
- Příkazový řádek `spirala`: `read`, `dump`, `set`, `mqtt`; Modbus TCP i RTU (19200 Bd, 8E1).
- MQTT most: snímek, dostupnost, Home Assistant discovery (`all`/`status`/`off`), zápis s ověřením,
  denní limit zápisů do EEPROM ukládaný do souboru, obnova po výpadku proudu.
