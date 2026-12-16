# spirala

Neoficiální knihovna a nástroj pro tepelná čerpadla **Spirála** přes Modbus (linka RS485 na modulu
„Rm“). Umí:

- číst stav stroje: teploty, výkon, žádané hodnoty, chyby a důvod nezapnutí,
- číst všechna nastavení (konstanty) včetně ekvitermní křivky,
- zapisovat registry s kontrolou rozsahu a ověřením,
- běžet jako **MQTT most** pro Home Assistant (automatická registrace entit, ochrana EEPROM,
  obnova po výpadku proudu).

Projekt nemá žádnou vazbu na výrobce. Používáte ho na vlastní odpovědnost: zápis do nevhodného
registru může změnit chování stroje.

## Zapojení

Linka RS485 pro uživatele je na modulu „Rm“ ve spodní řadě svorek, zleva: **GND** (připojení
nepovinné), **B**, **A**. Linka je galvanicky oddělená.

Stroj komunikuje Modbus RTU: adresa **60**, **19200 Bd, 8 datových bitů, sudá parita, 1 stop bit**.
Rychlost jde změnit (viz [mapa registrů](docs/registry.md#rychlost-linky)); nastavenou rychlost ukáže
displej vnitřní jednotky „In“ po zapnutí. Připojit se dá:

- **převodníkem RS485 ↔ Modbus TCP** (např. Elfin EW11, nebo `mbusd` na malém počítači):
  `--host <IP převodníku>`,
- **USB převodníkem RS485** přímo k počítači: `--serial /dev/ttyUSB0` (Windows `COM3`).

Na jedné lince RS485 smí být jen jeden klient, který se ptá. Když už linku používá jiný program,
nespouštějte vedle něj druhý; použijte [vložení mostu do vlastní aplikace](docs/mqtt.md#vložení-do-vlastní-aplikace).

## Instalace

Python 3.10 nebo novější:

```bash
pip install "spirala[mqtt] @ git+https://github.com/milandusek/spirala@v0.1.0"
```

Bez `[mqtt]` se nainstaluje jen ovladač a příkazy `read`, `dump` a `set`.

## Příkazová řádka

```bash
spirala --host 10.0.0.20 read            # aktuální stav
spirala --host 10.0.0.20 read --json
spirala --host 10.0.0.20 dump --json     # všechny proměnné a konstanty
spirala --serial /dev/ttyUSB0 read
spirala --host 10.0.0.20 set 18 30       # žádaná teplota okruhu 1 = 30 °C
spirala --host 10.0.0.20 set 134 5.0     # strmost křivky 1 (EEPROM – zeptá se na potvrzení)
```

`set` zapíše hodnotu, přečte ji zpět a vrátí 0, jen když ji stroj opravdu převzal.
Registry v EEPROM (db 20–22 a všechny konstanty od db 40) mají omezený počet přepisů:
`set` u nich nejdřív varuje a bez `--yes` se zeptá.

Význam registrů a jejich kódování popisuje [mapa registrů](docs/registry.md).

## MQTT most a Home Assistant

```bash
spirala --host 10.0.0.20 mqtt --mqtt-host broker.local --mqtt-user spirala \
    --state-file /var/lib/spirala/state.json
```

Heslo k brokeru předejte přes proměnnou prostředí `SPIRALA_MQTT_PASSWORD`. Snímek chodí na topic
`spirala` (změníte přes `--prefix`), zápisy na `spirala/set/<db>`. Home Assistant entity najde sám
(MQTT discovery). Podrobnosti: [MQTT most](docs/mqtt.md).

### systemd

```ini
# /etc/systemd/system/spirala.service
[Unit]
Description=Spirala MQTT
After=network-online.target

[Service]
Environment=SPIRALA_MQTT_PASSWORD=...
ExecStart=/opt/spirala/venv/bin/spirala --host 10.0.0.20 mqtt --mqtt-host localhost \
    --mqtt-user spirala --state-file /var/lib/spirala/state.json
StateDirectory=spirala
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

### Docker

```bash
docker run -d --name spirala --restart unless-stopped \
  -e SPIRALA_MQTT_PASSWORD=... -v spirala-state:/data python:3.12-slim \
  sh -c 'apt-get update -qq && apt-get install -y -qq git >/dev/null && \
         pip install -q "spirala[mqtt] @ git+https://github.com/milandusek/spirala@v0.1.0" && \
         spirala --host 10.0.0.20 mqtt --mqtt-host broker.local --mqtt-user spirala \
         --state-file /data/state.json'
```

## Použití v Pythonu

```python
from pymodbus.client import ModbusTcpClient
from spirala import Spirala
from spirala.snapshot import build_snapshot

client = ModbusTcpClient("10.0.0.20")
client.connect()
spirala = Spirala(client, unit=60)
print(build_snapshot(spirala)["temperature_outside"])
print(spirala.read_all_constants()["strmost_krivky_1"])
client.close()
```

## Vývoj

```bash
python -m venv .venv && .venv/bin/pip install -e ".[mqtt,dev]"
pytest -q && ruff check . && ruff format --check .
```

Testy běží bez stroje, nad falešnou sběrnicí.

## Licence

[MIT](LICENSE)
