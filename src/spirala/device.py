import logging
import math

from pymodbus.client import ModbusBaseClient

from spirala import codec
from spirala.modbus import Modbus

logger = logging.getLogger(__name__)


class Spirala:
    """Klient pro tepelné čerpadlo Spirála (Modbus RTU přes TCP bridge).

    Protokol: pouze FC 03 (read holding) a FC 06 (write single register).
    Snapshot pattern: `refresh()` vymaže cache → první `get_value()` stáhne 200 registrů
    jedním 125+75 burstem, další čtení jdou z cache (konzistentní snímek).

    Decode flags u konstant (DATA_STRUCTURE_CONSTANTS):
      "u8"    uint8 raw (registry ukládané jako celé kladné 0–255)
      "u16"   uint16 raw (např. maximalni_otacky)
      "i8"    int8 se znaménkem (např. korekce_venkovni ±15)
      "s2"    raw/2 — desetinná hodnota s krokem 0.5 (teploty prostoru, strmost křivky)
      "s2i"   int8/2 — se znaménkem, krok 0.5 (posun křivky; −1,0 = raw 254, ověřeno 16. 12. 2026)
      "s10"   raw/10 — desetinná hodnota s krokem 0.1 (spády, bivalence, chladivo)
      "fp"    fixed-point int16 /256 (používá se u proměnných, u konstant vzácně)
      "bool"  ano/ne (1/0)
    Proměnné (DATA_STRUCTURE_VARIABLES) jsou vždy "fp" — dekóduje unpack_value().
    """

    # ---------- indexy pro DATA_STRUCTURE_VARIABLES (zpětně kompatibilní public API) ----------
    TEPLOTA_1: int = 0
    TEPLOTA_2: int = 1
    TEPLOTA_TUV: int = 2
    TEPLOTA_VENKU: int = 3
    TEPLOTA_PROSTORU_1: int = 4
    TEPLOTA_PROSTORU_2: int = 5
    ZADANY_VYKON_FVE: int = 6
    SKUTECNY_VYKON: int = 7
    ZADANE_OMEZENI_VYKONU: int = 8
    TEPLOTA_VYSTUPNI_TOPNE_VODY: int = 10
    TEPLOTA_VSTUPNI_TOPNE_VODY_ZPATECKA: int = 11
    TEPLOTA_VSTUPNI_VODY_PRIMARU: int = 12
    TEPLOTA_VYSTUPNI_VODY_PRIMARU: int = 13
    TEPLOTA_VYSTUPU_KOMPRESORU: int = 14
    TEPLOTA_CIDLA_SV: int = 15
    ZADANY_VYKON_PASIVNIHO_CHLAZENI: int = 17
    ZADANA_TEPLOTA_OKRUHU_1: int = 18
    ZADANA_TEPLOTA_OKRUHU_2: int = 19
    ZADANA_TEPLOTA_TUV: int = 20
    ZADANA_TEPLOTA_PROSTORU_1: int = 21
    ZADANA_TEPLOTA_PROSTORU_2: int = 22
    OTEVRENI_VSTRIKOVACIHO_VENTILU: int = 23
    CHYBA: int = 27
    DUVODY_NEZAPINANI: int = 28
    STAV_VSTUPU_A_VYSTUPU: int = 29
    STAV_RELE: int = 30
    AKTIVNI_OKRUH: int = 31
    VYKON_STUDENE_OBEHOVKY: int = 32
    VYKON_TEPLE_OBEHOVKY: int = 33
    VYKON_RIZENEHO_KOMPRESORU: int = 34
    POCET_STARTU: int = 36
    CELKOVA_DOBA_CHODU_STROJE: int = 38

    CIRCLE_1 = 18
    CIRCLE_2 = 19
    CIRCLE_TUV = 20

    MAX_TEMPERATURE: int = 55
    MAX_TEPMERATURE: int = MAX_TEMPERATURE  # zpětně kompatibilní překlep

    # Sentinely čidel dle spec: -51 odpojeno, -52 zkrat, -53 neznámá položka.

    def __init__(self, client: ModbusBaseClient, unit: int = 60, retries: int = 10):
        self.modbus: Modbus = Modbus(client=client, unit=unit, retries=retries)
        self.unit = unit
        self.rawdata: list = []
        self.data: list | None = None
        logger.debug("init spirala unit=%d", unit)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    # ---------- cache / snapshot ----------
    def refresh(self):
        """Invaliduje snapshot; další čtení stáhne čerstvá data."""
        self.rawdata = []
        self.data = None

    def readRawData(self) -> list:
        if not self.rawdata:
            # Spec limit: max 125 registrů v jednom dotazu. 200 = 125 + 75.
            block1 = self.modbus.fetch_holding_registers_data(0, 125)
            block2 = self.modbus.fetch_holding_registers_data(125, 75)
            self.rawdata = list(block1) + list(block2)
        return self.rawdata

    def readData(self) -> list:
        rawdata = self.readRawData()
        self.data = [self.unpack_value(v) for v in rawdata]
        return self.data

    # ---------- zápis ----------
    def set_fve_performance(self, percent: int):
        self.set_property(self.ZADANY_VYKON_FVE, percent)

    def set_temperature(self, temperature: float, target: int = 0):
        if target not in (0, 1):
            raise ValueError(f"neplatný okruh target={target!r} (očekáváno 0 nebo 1)")
        if isinstance(temperature, bool) or not math.isfinite(temperature) or temperature < 0:
            raise ValueError(f"neplatná teplota: {temperature!r}")
        temperature = min(temperature, self.MAX_TEMPERATURE)
        self.set_property(18 + target, temperature)

    def set_property(self, property: int, value):
        if property not in self._WRITEABLE_ADDRESSES:
            raise PermissionError(
                f"register db {property} není zapisovatelný (read-only nebo chráněné heslem)"
            )
        self.modbus.write_register(property, value=self.encode_for_address(property, value))
        logger.info("set_property db=%d value=%s", property, value)

    # Konstanty jsou v registru jako celé číslo podle decode flagu (např. db 43 = 0x23 = 35 °C),
    # proměnné jako fixed-point /256. Zápis i zpětné čtení se proto řídí adresou.
    @classmethod
    def _constant_def(cls, address: int) -> dict | None:
        return cls._CONSTANTS_BY_ADDRESS.get(address)

    @classmethod
    def encode_for_address(cls, address: int, value) -> int:
        if not isinstance(value, bool) and (not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError(f"db {address}: neplatná hodnota {value!r}")
        defn = cls._constant_def(address)
        if defn is None:
            return codec.pack_value(value)
        lo, hi = defn.get("min"), defn.get("max")
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise ValueError(f"db {address} {defn['name']}: {value} mimo rozsah {lo}–{hi}")
        return cls.encode_constant(value, defn.get("decode", "u8"))

    @classmethod
    def decode_for_address(cls, address: int, raw: int):
        defn = cls._constant_def(address)
        if defn is None:
            return codec.unpack_value(raw)
        return cls.decode_constant(raw, defn.get("decode", "u8"))

    # ---------- kódování (viz spirala.codec) ----------
    _SENTINELS = codec.SENTINELS

    def unpack_value(self, value: int) -> float | None:
        return codec.unpack_value(value)

    def pack_value(self, unpacked_value) -> int:
        return codec.pack_value(unpacked_value)

    decode_constant = staticmethod(codec.decode_constant)
    encode_constant = staticmethod(codec.encode_constant)

    # ---------- přístup k hodnotám ----------
    def get_value(self, item: int, force_read: bool = False) -> int | float | str | None:
        if force_read:
            self.refresh()
        if self.data is None:
            self.readData()
        defn = self._VARIABLES_BY_ADDRESS.get(item)
        addr = defn["address"] if defn is not None else item
        return self.data[addr]

    def getRawValue(self, address: int):
        return self.readRawData()[address]

    def getItem(self, definition):
        try:
            if "method" in definition:
                return definition["method"](self, definition["address"])
            return self.get_value(definition["address"])
        except (KeyError, IndexError, TypeError) as e:
            logger.warning("getItem decode error for %s: %s", definition.get("name"), e)
            return None

    def read_constant(self, name: str):
        """Načte jednu konstantu podle jména (využije aktuální snapshot rawdata)."""
        defn = self._CONSTANTS_BY_NAME.get(name)
        if defn is None:
            raise KeyError(name)
        raw = self.readRawData()
        addr = defn["address"]
        if addr >= len(raw):
            return None
        return self.decode_constant(raw[addr], defn.get("decode", "u8"))

    def read_all_constants(self) -> dict:
        """Vrací dict {name: decoded_value} pro všechny pojmenované konstanty ve snapshotu."""
        raw = self.readRawData()
        result = {}
        for c in self.DATA_STRUCTURE_CONSTANTS:
            name = c.get("name")
            if name is None:
                continue
            addr = c["address"]
            if addr >= len(raw):
                continue
            try:
                result[name] = self.decode_constant(raw[addr], c.get("decode", "u8"))
            except Exception as e:
                logger.warning("decode const %s @ db %d: %s", name, addr, e)
                result[name] = None
        return result

    # ---------- metadata stroje ----------
    def machine_number(self) -> str:
        regs = self.readRawData()[170:178]
        raw = b"".join(r.to_bytes(2, "big") for r in regs)
        return raw.decode("ascii", errors="replace").rstrip("\x00 ")

    # Spec telegram `60 3 0 36 0 4` → reg 36+37 uint32 startů, reg 38+39 uint32 hodin.
    # Tento firmware v nich vrací výplň 0x3333 (webové rozhraní stroje ukazuje skutečné
    # hodnoty, v mapě 0–199 nejsou) → None místo nesmyslného čísla.
    _COUNTER_FILLER = 0x3333

    def _counter(self, address: int) -> int | None:
        regs = self.readRawData()[address : address + 2]
        if len(regs) < 2 or all(r == self._COUNTER_FILLER for r in regs):
            return None
        return (regs[0] << 16) | regs[1]

    def number_of_starts(self) -> int | None:
        return self._counter(36)

    def runtime_hours(self) -> int | None:
        return self._counter(38)

    def compressor_outlet_temperature(self, _address: int | None = None) -> float | None:
        # db 14 je v registru poloviční (web: 57,5 °C, registr 28,75).
        v = self.get_value(self.TEPLOTA_VYSTUPU_KOMPRESORU)
        return None if v is None else v * 2

    # ---------- datové struktury (public API) ----------
    # Proměnné db 0–39. Všechny pojmenované položky dekóduje unpack_value() jako fixed-point.
    # Položky s "method": getRawValue se čtou raw (stavové/counterové hodnoty bez škálování).
    DATA_STRUCTURE_VARIABLES = [
        {"address": 0, "name": "teplota_1", "unit": "°C", "description": "Teplota akumulační nádrže okruh 1"},
        {"address": 1, "name": "teplota_2", "unit": "°C", "description": "Teplota akumulační nádrže okruh 2"},
        {"address": 2, "name": "teplota_tuv", "unit": "°C", "description": "Teplota zásobníku TUV"},
        {"address": 3, "name": "teplota_venkovni", "unit": "°C", "description": "Teplota venkovní"},
        {"address": 4, "name": "teplota_prostoru_1", "unit": "°C", "description": "Teplota prostoru 1"},
        {"address": 5, "name": "teplota_prostoru_2", "unit": "°C", "description": "Teplota prostoru 2"},
        {
            "address": 6,
            "name": "zadany_vykon_fve",
            "unit": "%",
            "description": "Zadání z FVE nebo hladina studny",
        },
        {"address": 7, "name": "skutecny_vykon", "unit": "%", "description": "Skutečný výkon stroje"},
        {
            "address": 8,
            "name": "zadane_omezeni_vykonu",
            "unit": "%",
            "description": "Žádané omezení výkonu stroje",
        },
        {"address": 9, "name": None, "unit": None, "description": None},
        {
            "address": 10,
            "name": "teplota_vystupni_topne_vody",
            "unit": "°C",
            "description": "Teplota výstupní topné vody",
        },
        {
            "address": 11,
            "name": "teplota_vstupni_topne_vody_zpatecka",
            "unit": "°C",
            "description": "Teplota vstupní topné vody, zpátečka",
        },
        {
            "address": 12,
            "name": "teplota_vstupni_vody_primaru",
            "unit": "°C",
            "description": "Teplota vstupní vody primáru",
        },
        {
            "address": 13,
            "name": "teplota_vystupni_vody_primaru",
            "unit": "°C",
            "description": "Teplota výstupní vody primáru",
        },
        {
            "address": 14,
            "name": "teplota_vystupu_kompresoru",
            "unit": "°C",
            "description": "Teplota výstupu kompresoru",
            "method": compressor_outlet_temperature,
        },
        {"address": 15, "name": "teplota_cidla_sv", "unit": "°C", "description": "Teplota čidla Sv"},
        {"address": 16, "name": None, "unit": None, "description": None},
        {
            "address": 17,
            "name": "zadany_vykon_pasivniho_chlazeni",
            "unit": "%",
            "description": "Žádaný výkon pasivního chlazení",
        },
        {
            "address": 18,
            "name": "zadana_teplota_okruhu_1",
            "unit": "°C",
            "description": "Žádaná teplota okruhu 1",
        },
        {
            "address": 19,
            "name": "zadana_teplota_okruhu_2",
            "unit": "°C",
            "description": "Žádaná teplota okruhu 2",
        },
        {"address": 20, "name": "zadana_teplota_TUV", "unit": "°C", "description": "Žádaná teplota TUV"},
        {
            "address": 21,
            "name": "zadana_teplota_prostoru_1",
            "unit": "°C",
            "description": "Žádaná teplota prostoru 1",
        },
        {
            "address": 22,
            "name": "zadana_teplota_prostoru_2",
            "unit": "°C",
            "description": "Žádaná teplota prostoru 2",
        },
        {
            "address": 23,
            "name": "otevreni_vstrikovaciho_ventilu",
            "unit": "%",
            "description": "Otevření vstřikovacího ventilu",
        },
        {"address": 24, "name": None, "unit": None, "description": None},
        {"address": 25, "name": None, "unit": None, "description": None},
        {"address": 26, "name": None, "unit": None, "description": None},
        {"address": 27, "name": "chyba", "unit": None, "description": "Chyba", "method": getRawValue},
        {
            "address": 28,
            "name": "duvody_nezapinani",
            "unit": None,
            "description": "Důvod nezapínání",
            "method": getRawValue,
        },
        {
            "address": 29,
            "name": "stav_vstupu_a_vystupu",
            "unit": None,
            "description": "Stav vstupů a výstupů",
            "method": getRawValue,
        },
        {"address": 30, "name": "stav_rele", "unit": None, "description": "Stav relé", "method": getRawValue},
        {
            "address": 31,
            "name": "aktivni_okruh",
            "unit": None,
            "description": "Aktivní okruh",
            "method": getRawValue,
        },
        {
            "address": 32,
            "name": "vykon_studene_obehovky",
            "unit": "%",
            "description": "Výkon studené oběhovky",
            "method": getRawValue,
        },
        {
            "address": 33,
            "name": "vykon_teple_obehovky",
            "unit": "%",
            "description": "Výkon teplé oběhovky",
            "method": getRawValue,
        },
        {
            "address": 34,
            "name": "vykon_rizeneho_kompresoru",
            "unit": "%",
            "description": "Výkon řízeného kompresoru",
            "method": getRawValue,
        },
        {"address": 35, "name": None, "unit": None, "description": None},
        {
            "address": 36,
            "name": "pocet_startu",
            "unit": None,
            "description": "Počet startů",
            "method": _counter,
        },
        {"address": 37, "name": None, "unit": None, "description": None},
        {
            "address": 38,
            "name": "celkova_doba_chodu_stroje",
            "unit": "h",
            "description": "Celková doba chodu stroje",
            "method": _counter,
        },
        {"address": 39, "name": None, "unit": None, "description": None},
    ]

    # Konstanty db 40–168 dle tabulky z webu stroje. decode flag řídí čtení přes
    # decode_constant() / read_constant() / read_all_constants().
    DATA_STRUCTURE_CONSTANTS = [
        {
            "address": 40,
            "name": "ohrev_tuv_povolen",
            "unit": None,
            "description": "Ohřev TUV povolen",
            "decode": "bool",
        },
        {
            "address": 41,
            "name": "termostat_okruh_1",
            "unit": None,
            "description": "Volba řídícího termostatu pro okruh 1",
            "decode": "u8",
            "min": 0,
            "max": 4,
        },
        {
            "address": 42,
            "name": "korekce_venkovni",
            "unit": "°C",
            "description": "Korekce venkovní",
            "decode": "i8",
            "min": -15,
            "max": 15,
        },
        {
            "address": 43,
            "name": "teplota_okruh_1_topna",
            "unit": "°C",
            "description": "Teplota okruh 1 topná",
            "decode": "u8",
            "min": 20,
            "max": 80,
        },
        {
            "address": 44,
            "name": "diference_okruh_1_topna",
            "unit": "°C",
            "description": "Diference okruh 1 topná",
            "decode": "u8",
            "min": 1,
            "max": 25,
        },
        {
            "address": 45,
            "name": "omezeni_vykonu",
            "unit": "%",
            "description": "Omezení výkonu",
            "decode": "u8",
            "min": 20,
            "max": 100,
        },
        {
            "address": 46,
            "name": "vyska_vody_ve_studni",
            "unit": None,
            "description": "Výška vody ve studni",
            "decode": "u8",
        },
        {
            "address": 49,
            "name": "p_omezeni_studenou",
            "unit": None,
            "description": "P omezení studenou",
            "decode": "u8",
        },
        {
            "address": 50,
            "name": "teplota_zapnuti",
            "unit": "°C",
            "description": "Teplota zapnutí",
            "decode": "u8",
        },
        {
            "address": 51,
            "name": "zadana_teplota_tuv",
            "unit": "°C",
            "description": "Žádaná teplota TUV",
            "decode": "u8",
            "min": 20,
            "max": 60,
        },
        {
            "address": 52,
            "name": "diference_tuv",
            "unit": "°C",
            "description": "Diference TUV",
            "decode": "u8",
            "min": 1,
            "max": 25,
        },
        {
            "address": 53,
            "name": "cas_klidu",
            "unit": "min",
            "description": "Čas klidu (čtěte návod!)",
            "decode": "u8",
            "min": 1,
            "max": 125,
        },
        {
            "address": 54,
            "name": "cas_chodu",
            "unit": "min",
            "description": "Čas chodu (čtěte návod!)",
            "decode": "u8",
            "min": 2,
            "max": 40,
        },
        {
            "address": 55,
            "name": "test_smeru_otaceni",
            "unit": None,
            "description": "Test směru otáčení",
            "decode": "bool",
        },
        {
            "address": 56,
            "name": "zapnout_chlazeni",
            "unit": None,
            "description": "Zapnout chlazení",
            "decode": "bool",
        },
        {
            "address": 57,
            "name": "otacky_os_chlazeni",
            "unit": "%",
            "description": "Otáčky Os chlazení",
            "decode": "u8",
            "min": 0,
            "max": 100,
        },
        {
            "address": 58,
            "name": "chladici_voda",
            "unit": "°C",
            "description": "Chladící voda",
            "decode": "u8",
            "min": 10,
            "max": 30,
        },
        {
            "address": 59,
            "name": "diference_chl_vody",
            "unit": "°C",
            "description": "Diference chl. vody",
            "decode": "u8",
            "min": 1,
            "max": 15,
        },
        {
            "address": 60,
            "name": "zadana_tep_studene",
            "unit": "°C",
            "description": "Žádaná teplota studené",
            "decode": "s10",
            "min": 0.0,
            "max": 25.0,
        },
        {
            "address": 61,
            "name": "os_dle_otacek_kompresoru",
            "unit": "%",
            "description": "Os dle otáček kompresoru",
            "decode": "s2",
        },
        {
            "address": 62,
            "name": "os_poc_vykon",
            "unit": "%",
            "description": "Os počáteční výkon",
            "decode": "u8",
        },
        {
            "address": 63,
            "name": "hla_podlahy_citl",
            "unit": None,
            "description": "HlaPodlahy citlivost",
            "decode": "u8",
        },
        {
            "address": 64,
            "name": "hla_podlahy_zpozd",
            "unit": "s",
            "description": "HlaPodlahy zpoždění",
            "decode": "u8",
        },
        {
            "address": 65,
            "name": "hla_studny_citl",
            "unit": None,
            "description": "HlaStudny citlivost",
            "decode": "u8",
        },
        {
            "address": 66,
            "name": "hla_studny_zpozd",
            "unit": "s",
            "description": "HlaStudny zpoždění",
            "decode": "u8",
        },
        {
            "address": 67,
            "name": "cas_obehu_s_pred",
            "unit": "s",
            "description": "Čas oběhu S před",
            "decode": "u8",
        },
        {
            "address": 68,
            "name": "cas_obehu_s_po",
            "unit": "s",
            "description": "Čas oběhu S po",
            "decode": "u8",
        },
        {
            "address": 69,
            "name": "cas_obehu_t_pred",
            "unit": "s",
            "description": "Čas oběhu T před",
            "decode": "u8",
        },
        {
            "address": 70,
            "name": "cas_obehu_t_po",
            "unit": "s",
            "description": "Čas oběhu T po",
            "decode": "u8",
        },
        {
            "address": 71,
            "name": "cas_obehu_ar_po",
            "unit": "hod",
            "description": "Čas oběhu AR po",
            "decode": "u8",
        },
        {
            "address": 72,
            "name": "protoc_cerpadla",
            "unit": "dny",
            "description": "Protočení čerpadla",
            "decode": "u8",
        },
        {"address": 73, "name": "cas_protaceni", "unit": "s", "description": "Čas protáčení", "decode": "u8"},
        {"address": 74, "name": "bivalence_a", "unit": None, "description": "Bivalence A", "decode": "bool"},
        {
            "address": 75,
            "name": "bivalence_a_start",
            "unit": "hod",
            "description": "Bivalence A start",
            "decode": "s10",
        },
        {
            "address": 76,
            "name": "bivalence_a_stop",
            "unit": "hod",
            "description": "Bivalence A stop",
            "decode": "s10",
        },
        {"address": 77, "name": "bivalence_b", "unit": None, "description": "Bivalence B", "decode": "bool"},
        {
            "address": 78,
            "name": "bivalence_b_start",
            "unit": "hod",
            "description": "Bivalence B start",
            "decode": "s10",
        },
        {
            "address": 79,
            "name": "bivalence_b_stop",
            "unit": "hod",
            "description": "Bivalence B stop",
            "decode": "s10",
        },
        {
            "address": 80,
            "name": "teplota_okruh_2_topna",
            "unit": "°C",
            "description": "Teplota okruh 2 topná",
            "decode": "s2",
        },
        {
            "address": 81,
            "name": "diference_okruh_2_topna",
            "unit": "°C",
            "description": "Diference okruh 2 topná",
            "decode": "s10",
        },
        {
            "address": 82,
            "name": "i_omezeni_studenou",
            "unit": None,
            "description": "I omezení studenou",
            "decode": "u8",
        },
        {
            "address": 83,
            "name": "d_omezeni_studenou",
            "unit": None,
            "description": "D omezení studenou",
            "decode": "u8",
        },
        {
            "address": 84,
            "name": "cas_1_okruhu",
            "unit": "min",
            "description": "Čas 1. okruhu",
            "decode": "u8",
        },
        {
            "address": 85,
            "name": "cas_2_okruhu",
            "unit": "min",
            "description": "Čas 2. okruhu",
            "decode": "u8",
        },
        {
            "address": 86,
            "name": "maximalni_otacky",
            "unit": None,
            "description": "Maximální otáčky",
            "decode": "u16",
        },
        {
            "address": 87,
            "name": "tuv_okruh_zrizen",
            "unit": None,
            "description": "TUV okruh zřízen",
            "decode": "bool",
        },
        {
            "address": 88,
            "name": "chlazeni_zrizeno",
            "unit": None,
            "description": "Chlazení zřízeno",
            "decode": "bool",
        },
        {
            "address": 89,
            "name": "chlazeni_samostatne",
            "unit": None,
            "description": "Chlazení samostatně",
            "decode": "bool",
        },
        {
            "address": 90,
            "name": "okruh_2_zrizen",
            "unit": None,
            "description": "2. okruh zřízen",
            "decode": "bool",
        },
        {
            "address": 91,
            "name": "zamrznuti_vyp",
            "unit": "°C",
            "description": "Zamrznutí vypnutí",
            "decode": "s10",
        },
        {
            "address": 92,
            "name": "zamrznuti_zap",
            "unit": "°C",
            "description": "Zamrznutí zapnutí",
            "decode": "u8",
        },
        {
            "address": 93,
            "name": "nizke_otacky_os",
            "unit": "%",
            "description": "Nízké otáčky Os",
            "decode": "u8",
        },
        {
            "address": 94,
            "name": "vysoke_otacky_os",
            "unit": "%",
            "description": "Vysoké otáčky Os",
            "decode": "u8",
        },
        {
            "address": 95,
            "name": "kompresor_max",
            "unit": "°C",
            "description": "Kompresor max",
            "decode": "u8",
        },
        {"address": 96, "name": "vystup_max_1", "unit": "°C", "description": "Výstup max. 1", "decode": "u8"},
        {"address": 97, "name": "vystup_max_2", "unit": "°C", "description": "Výstup max. 2", "decode": "u8"},
        {
            "address": 98,
            "name": "vystup_max_tuv",
            "unit": "°C",
            "description": "Výstup max. TUV",
            "decode": "u8",
        },
        {
            "address": 99,
            "name": "heslo_aktivovat",
            "unit": None,
            "description": "Heslo aktivovat",
            "decode": "bool",
        },
        {
            "address": 100,
            "name": "zad_t_spad_kond",
            "unit": "°C",
            "description": "Žádaný teplotní spád kondenzátoru",
            "decode": "s10",
        },
        {
            "address": 101,
            "name": "nizke_otacky_ot",
            "unit": "%",
            "description": "Nízké otáčky Ot",
            "decode": "u8",
        },
        {
            "address": 102,
            "name": "vysoke_otacky_ot",
            "unit": "%",
            "description": "Vysoké otáčky Ot",
            "decode": "u8",
        },
        {"address": 103, "name": "poc_vykon", "unit": "%", "description": "Počáteční výkon", "decode": "u8"},
        {
            "address": 104,
            "name": "vykon_dle_otacek",
            "unit": "%",
            "description": "Výkon dle otáček",
            "decode": "u8",
        },
        {
            "address": 107,
            "name": "stoupani_otacek",
            "unit": "RPM/s",
            "description": "Stoupání otáček",
            "decode": "u8",
        },
        {
            "address": 108,
            "name": "klesani_otacek",
            "unit": "RPM/s",
            "description": "Klesání otáček",
            "decode": "u8",
        },
        {
            "address": 109,
            "name": "prehrati_vyparniku",
            "unit": "°C",
            "description": "Přehřátí výparníku",
            "decode": "s10",
        },
        {
            "address": 110,
            "name": "vyk_pos_2_ventilu",
            "unit": "krok",
            "description": "Výkonová pozice 2. ventilu",
            "decode": "u8",
        },
        {
            "address": 111,
            "name": "funkce_odledovani",
            "unit": None,
            "description": "Funkce odledování",
            "decode": "bool",
        },
        {
            "address": 112,
            "name": "opakuj_netece_primar",
            "unit": None,
            "description": "Opakuj 'neteče primár'",
            "decode": "bool",
        },
        {
            "address": 113,
            "name": "typ_cidla_tlaku",
            "unit": None,
            "description": "Typ čidla tlaku",
            "decode": "u16",
        },
        {
            "address": 114,
            "name": "kod_kompresoru",
            "unit": None,
            "description": "Kód kompresoru",
            "decode": "u8",
        },
        {
            "address": 115,
            "name": "fm_studene",
            "unit": None,
            "description": "FM studené ano/ne",
            "decode": "bool",
        },
        {
            "address": 116,
            "name": "tricestne",
            "unit": None,
            "description": "Třícestné ano/ne",
            "decode": "bool",
        },
        {
            "address": 118,
            "name": "tep_spad_studene",
            "unit": "°C",
            "description": "Teplotní spád studené",
            "decode": "u8",
        },
        {
            "address": 119,
            "name": "cas_klidu_t_po",
            "unit": "min",
            "description": "Čas klidu T po",
            "decode": "u8",
        },
        {
            "address": 120,
            "name": "pmax_vyparnik",
            "unit": None,
            "description": "Pmax výparník",
            "decode": "u8",
        },
        {"address": 121, "name": "i_vyparnik", "unit": None, "description": "I výparník", "decode": "u8"},
        {
            "address": 122,
            "name": "pmin_vyparnik",
            "unit": None,
            "description": "Pmin výparník",
            "decode": "u8",
        },
        {"address": 123, "name": "p_otacky_fmk", "unit": None, "description": "P otáčky FMK", "decode": "u8"},
        {"address": 124, "name": "i_otacky_fmk", "unit": None, "description": "I otáčky FMK", "decode": "u8"},
        {
            "address": 125,
            "name": "prehrati_kondenz",
            "unit": None,
            "description": "Přehřátí kondenzátoru",
            "decode": "u8",
        },
        {
            "address": 126,
            "name": "min_tep_studene",
            "unit": "°C",
            "description": "Min teplota studené",
            "decode": "s10",
        },
        {"address": 127, "name": "p_omezeni_oz", "unit": None, "description": "P omezení OZ", "decode": "u8"},
        {"address": 128, "name": "i_omezeni_oz", "unit": None, "description": "I omezení OZ", "decode": "u8"},
        {"address": 129, "name": "d_omezeni_oz", "unit": None, "description": "D omezení OZ", "decode": "u8"},
        {
            "address": 130,
            "name": "p_stu_obehovka",
            "unit": None,
            "description": "P studená oběhovka",
            "decode": "u8",
        },
        {
            "address": 131,
            "name": "i_stu_obehovka",
            "unit": None,
            "description": "I studená oběhovka",
            "decode": "u8",
        },
        {
            "address": 132,
            "name": "d_stu_obehovka",
            "unit": None,
            "description": "D studená oběhovka",
            "decode": "u8",
        },
        {
            "address": 133,
            "name": "nastavena_byt_1",
            "unit": "°C",
            "description": "Nastavená byt 1.",
            "decode": "s2",
            "min": 10.0,
            "max": 35.0,
        },
        {
            "address": 134,
            "name": "strmost_krivky_1",
            "unit": None,
            "description": "Strmost křivky 1",
            "decode": "s2",
            "min": 2.5,  # protokol: raw 5–60
            "max": 30,
        },
        {
            "address": 135,
            "name": "posun_krivky_1",
            "unit": "°C",
            "description": "Posun křivky 1.",
            "decode": "s2i",
        },
        {
            "address": 136,
            "name": "nastavena_byt_2",
            "unit": "°C",
            "description": "Nastavená byt 2.",
            "decode": "s2",
            "min": 10.0,
            "max": 35.0,
        },
        {
            "address": 137,
            "name": "strmost_krivky_2",
            "unit": None,
            "description": "Strmost křivky 2",
            "decode": "s2",
            "min": 2.5,  # protokol: raw 5–60
            "max": 30,
        },
        {
            "address": 138,
            "name": "posun_krivky_2",
            "unit": "°C",
            "description": "Posun křivky 2",
            "decode": "s2i",
        },
        {
            "address": 139,
            "name": "budova_tezka",
            "unit": None,
            "description": "Budova těžká",
            "decode": "bool",
        },
        {
            "address": 140,
            "name": "nulovat_tlumenou",
            "unit": None,
            "description": "Nulovat tlumenou",
            "decode": "u8",
        },
        {
            "address": 141,
            "name": "termostat_okruh_2",
            "unit": None,
            "description": "Volba řídícího termostatu pro okruh 2",
            "decode": "u8",
            "min": 0,
            "max": 4,
        },
        {
            "address": 143,
            "name": "p_tep_obehovka",
            "unit": None,
            "description": "P teplá oběhovka",
            "decode": "u8",
        },
        {
            "address": 144,
            "name": "i_tep_obehovka",
            "unit": None,
            "description": "I teplá oběhovka",
            "decode": "u8",
        },
        {
            "address": 145,
            "name": "d_tep_obehovka",
            "unit": None,
            "description": "D teplá oběhovka",
            "decode": "u8",
        },
        {
            "address": 146,
            "name": "pasmo_proporc_1",
            "unit": None,
            "description": "Pásmo proporcionality 1",
            "decode": "s2",
        },
        {
            "address": 147,
            "name": "pasmo_proporc_2",
            "unit": None,
            "description": "Pásmo proporcionality 2",
            "decode": "s2",
        },
        {
            "address": 148,
            "name": "vystup_max_pro_tuv",
            "unit": "°C",
            "description": "Výstup max. pro TUV",
            "decode": "u8",
        },
        {
            "address": 149,
            "name": "cizi_ohrev_aku_1",
            "unit": None,
            "description": "Cizí ohřev aku 1",
            "decode": "bool",
        },
        {
            "address": 151,
            "name": "odklad_vstupu_r2",
            "unit": "min",
            "description": "Odklad vstupu r2",
            "decode": "u8",
        },
        {
            "address": 156,
            "name": "cidlo_zasobnik_1_okr",
            "unit": None,
            "description": "Čidlo zásobník 1. okruh",
            "decode": "u8",
        },
        {
            "address": 157,
            "name": "cidlo_zasobnik_2_okr",
            "unit": None,
            "description": "Čidlo zásobník 2. okruh",
            "decode": "u8",
        },
        {"address": 158, "name": "cidlo_boiler", "unit": None, "description": "Čidlo boiler", "decode": "u8"},
        {
            "address": 159,
            "name": "cidlo_venkovni",
            "unit": None,
            "description": "Čidlo venkovní",
            "decode": "u8",
        },
        {
            "address": 160,
            "name": "ovladac_pro_1_ok",
            "unit": None,
            "description": "Ovladač pro 1. okruh",
            "decode": "u8",
        },
        {
            "address": 161,
            "name": "ovladac_pro_2_ok",
            "unit": None,
            "description": "Ovladač pro 2. okruh",
            "decode": "u8",
        },
        {
            "address": 162,
            "name": "prijimac_externi",
            "unit": None,
            "description": "Přijímač externí",
            "decode": "bool",
        },
        {
            "address": 164,
            "name": "povolit_rezim_fve",
            "unit": None,
            "description": "Povolit režim FVE",
            "decode": "bool",
        },
        {
            "address": 165,
            "name": "cidlo_chlazeni",
            "unit": None,
            "description": "Čidlo chlazení",
            "decode": "u8",
        },
        {
            "address": 166,
            "name": "stridani_casu_lz",
            "unit": None,
            "description": "Střídání času LZ",
            "decode": "u8",
        },
        {
            "address": 168,
            "name": "cizi_ohrev_aku_2",
            "unit": None,
            "description": "Cizí ohřev aku 2",
            "decode": "bool",
        },
    ]

    _VARIABLES_BY_ADDRESS = {v["address"]: v for v in DATA_STRUCTURE_VARIABLES}
    _CONSTANTS_BY_ADDRESS = {c["address"]: c for c in DATA_STRUCTURE_CONSTANTS if c.get("name")}
    _CONSTANTS_BY_NAME = {c["name"]: c for c in DATA_STRUCTURE_CONSTANTS if c.get("name")}

    # Whitelist zapisovatelných adres — setpointy ve variables + pojmenované konstanty.
    # Aktuální set_property odmítne zápis kamkoli jinam (PermissionError).
    _WRITEABLE_ADDRESSES = frozenset({6, 8, 17, 18, 19, 20, 21, 22} | set(_CONSTANTS_BY_ADDRESS))

    # Servisní / tovární konstanty (ochrany kompresoru, PID regulátory, konfigurace čidel a HW).
    # CLI `spirala set` u nich bez `--force` odmítne zápis.
    SERVICE_CONSTANTS = frozenset(
        ({55, 86, 91, 92, 95, 96, 97, 98, 99} | set(range(107, 133)) | set(range(156, 169)))
        & set(_CONSTANTS_BY_ADDRESS)
    )

    # Jména proměnných + konstant vhodná pro publikování do MQTT / HA.
    # Aplikace si z tohoto setu vybírá, co skutečně chce poslat na broker.
    MQTT_PUBLISH_VARIABLES = frozenset(
        {
            # teploty
            "teplota_1",
            "teplota_2",
            "teplota_tuv",
            "teplota_venkovni",
            "teplota_prostoru_1",
            "teplota_prostoru_2",
            "teplota_vystupni_topne_vody",
            "teplota_vstupni_topne_vody_zpatecka",
            "teplota_vstupni_vody_primaru",
            "teplota_vystupni_vody_primaru",
            "teplota_vystupu_kompresoru",
            "teplota_cidla_sv",
            # výkony
            "zadany_vykon_fve",
            "skutecny_vykon",
            "zadane_omezeni_vykonu",
            "zadany_vykon_pasivniho_chlazeni",
            "vykon_studene_obehovky",
            "vykon_teple_obehovky",
            "vykon_rizeneho_kompresoru",
            "otevreni_vstrikovaciho_ventilu",
            # setpointy
            "zadana_teplota_okruhu_1",
            "zadana_teplota_okruhu_2",
            "zadana_teplota_TUV",
            "zadana_teplota_prostoru_1",
            "zadana_teplota_prostoru_2",
            # stavy
            "chyba",
            "duvody_nezapinani",
            "aktivni_okruh",
            # countery
            "pocet_startu",
            "celkova_doba_chodu_stroje",
        }
    )

    MQTT_PUBLISH_CONSTANTS = frozenset(
        {
            # TUV
            "ohrev_tuv_povolen",
            "zadana_teplota_tuv",
            "diference_tuv",
            "vystup_max_pro_tuv",
            # okruhy topení
            "termostat_okruh_1",
            "termostat_okruh_2",
            "teplota_okruh_1_topna",
            "diference_okruh_1_topna",
            "teplota_okruh_2_topna",
            "diference_okruh_2_topna",
            "korekce_venkovni",
            "nastavena_byt_1",
            "nastavena_byt_2",
            "strmost_krivky_1",
            "strmost_krivky_2",
            "posun_krivky_1",
            "posun_krivky_2",
            # výkon
            "omezeni_vykonu",
            # provoz
            "cas_klidu",
            "cas_chodu",
            # chlazení
            "zapnout_chlazeni",
            "chladici_voda",
            "diference_chl_vody",
            # bivalence
            "bivalence_a",
            "bivalence_a_start",
            "bivalence_a_stop",
            "bivalence_b",
            "bivalence_b_start",
            "bivalence_b_stop",
            "cizi_ohrev_aku_1",
            "cizi_ohrev_aku_2",
            # FVE
            "povolit_rezim_fve",
        }
    )

    MQTT_PUBLISH_NAMES = MQTT_PUBLISH_VARIABLES | MQTT_PUBLISH_CONSTANTS
