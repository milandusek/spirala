# Změny

## 0.1.1 – 2026-12-17

- MQTT most: volitelně zápis všech pojmenovaných parametrů (`allowed_set="all"`, `--allow-all`)
  s mezemi z protokolu výrobce (`spirala.limits`); servisní parametry zvlášť (`allow_service`,
  `--allow-service`). Výchozí chování beze změny.
- Dočasné (1 h) obejití denního limitu EEPROM přes `<prefix>/set/eeprom_override`, jen když ho
  provozovatel povolí (`eeprom_override_allowed`, `--eeprom-override`); stav ve snímku a v HA.
- Nový retained topic `<prefix>/parameters` se všemi parametry, hodnotami a mezemi (pro panely).
- Konstanty v povoleném seznamu mají nově i meze z protokolu výrobce.

## 0.1.0 – 2026-12-16

První vydání.

- Ovladač: snímek proměnných, všechny konstanty včetně kódování (posun křivky se znaménkem `s2i`),
  výklad stavových registrů, zápis s kontrolou rozsahu.
- Příkazový řádek `spirala`: `read`, `dump`, `set`, `mqtt`; Modbus TCP i RTU (19200 Bd, 8E1).
- MQTT most: snímek, dostupnost, Home Assistant discovery (`all`/`status`/`off`), zápis s ověřením,
  denní limit zápisů do EEPROM ukládaný do souboru, obnova po výpadku proudu.
