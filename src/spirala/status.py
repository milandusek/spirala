"""Výklad stavových registrů Spirály (db 27–31) podle „Významy proměnných“
v protokolu výrobce 1-2021-1.

Kódování (raw hodnoty se čtou bez /256):
  db 31 aktivní okruh     ASCII číslice, ověřeno: 0x30 klid, 0x31 topení okruhu 1, 0x33 TUV
  db 29, db 30            bitová pole; relé poruchy (bit 5) je sepnuté, když je vše v pořádku
                          (inverzní logika) – v seznamu relé se ukáže jen rozepnuté
  db 28 důvod nezapínání  bit 7 = příznak, dolních 7 bitů = kód důvodu; ověřeno 31. 10. 2026:
                          0x80 za chodu, 0x83 start za, 0x84 není žádost o chod,
                          0x88 test námrazy, 0x89 proplach primáru
"""

CHYBA = {
    0: "Bez chyby",
    8: "Chyba pohonu",
    9: "Presostat výparníku",
    10: "Presostat kondenzátoru",
    11: "Dosažena maximální teplota",
    12: "Hrozilo zmrznutí",
    13: "Horký kompresor",
    14: "Vadné externí čidlo TUV",
    15: "Chyba odmrazování",
    16: "Zánik HDO",
    17: "Zánik řízení",
    18: "Dosažena teplota",
    19: "Neteče primár",
    20: "Voda na podlaze",
    21: "Hladina studny",
    23: "Ztráta napětí",
    24: "Asi opačný sled fází",
    26: "Kompresor se zastavil",
    28: "Porucha FM studené oběhovky",
}

DUVOD_NEZAPINANI = {
    0: "",
    1: "Ohřáto",
    2: "Studený vstup",
    3: "Start za",
    4: "Není žádost o chod",
    5: "Drahá sazba, HDO",
    7: "Volejte výrobci!",
    8: "Test námrazy",
    9: "Proplach primáru",
    10: "Voda na podlaze",
    11: "Hladina studny",
    12: "Příprava startu n. chlazení",
    13: "FM nekomunikuje",
    14: "Chyba pohonu",
    15: "Rm se nehlásí",
    16: "Chyba FM studené",
    17: "Chlazení",
    18: "Přehřátý výstup",
    19: "Chybný kód kompresoru",
}

AKTIVNI_OKRUH = {0: "Žádný", 1: "Okruh 1", 2: "Okruh 2", 3: "TUV"}

VSTUPY_BITY = [
    "HDO",
    "Presostat výparníku",
    "Presostat kondenzátoru",
    "Řízení 1",
    "Řízení 2",
    "Stykač",
    "Ventil",
]

RELE_PORUCHY_BIT = 5  # inverzní logika: sepnuto = v pořádku
RELE_BITY = [
    "Oběhovka okruh 2",
    "Oběhovka TUV",
    "Bivalence",
    "Radiátorový okruh",
    "Oběhovka primáru",
    None,
    "Chlazení",
    "Oběhovka okruh 1",
]


def chyba_text(raw: int) -> str:
    if 1 <= raw <= 5:
        return f"Vadné vnitřní čidlo č. {raw}"
    return CHYBA.get(raw, f"Neznámá chyba {raw}")


def duvod_kod(raw: int) -> int:
    return raw & 0x7F


def duvod_text(raw: int) -> str:
    kod = duvod_kod(raw)
    return DUVOD_NEZAPINANI.get(kod, f"Neznámý důvod {kod}")


def aktivni_okruh(raw: int) -> int:
    # Stroj posílá ASCII číslici; holé 0–3 bereme také.
    return raw - 0x30 if raw >= 0x30 else raw


def bity(raw: int, nazvy: list[str | None]) -> list[str]:
    return [n for i, n in enumerate(nazvy) if n and raw & (1 << i)]


def rele(raw: int) -> list[str]:
    sepnuta = bity(raw, RELE_BITY)
    if not raw & (1 << RELE_PORUCHY_BIT):
        sepnuta.append("Relé poruchy rozepnuto (porucha)")
    return sepnuta


def stav(raw_chyba: int, raw_okruh: int) -> str:
    """Jedno slovo pro panel: porucha / tuv / topi / stoji."""
    if raw_chyba:
        return "porucha"
    okruh = aktivni_okruh(raw_okruh)
    if okruh == 3:
        return "tuv"
    if okruh in (1, 2):
        return "topi"
    return "stoji"


def decode(raw_chyba: int, raw_duvod: int, raw_io: int, raw_rele: int, raw_okruh: int) -> dict:
    okruh = aktivni_okruh(raw_okruh)
    st = stav(raw_chyba, raw_okruh)
    if st == "porucha":
        text = "Porucha – " + chyba_text(raw_chyba)
    elif st == "tuv":
        text = "Ohřev TUV"
    elif st == "topi":
        text = "Topí – " + AKTIVNI_OKRUH[okruh].lower()
    else:
        duvod = duvod_text(raw_duvod)
        text = "Stojí" + (" – " + duvod if duvod else "")
    return {
        "state": st,
        "state_text": text,
        "active_circuit": AKTIVNI_OKRUH.get(okruh, f"Neznámý {raw_okruh}"),
        "error_code": raw_chyba,
        "error_text": chyba_text(raw_chyba),
        "stop_reason_code": duvod_kod(raw_duvod),
        "stop_reason_text": duvod_text(raw_duvod),
        "hdo": bool(raw_io & 1),
        "inputs": ", ".join(bity(raw_io, VSTUPY_BITY)),
        "relays": ", ".join(rele(raw_rele)),
        "raw_status": {
            "chyba": raw_chyba,
            "duvod": raw_duvod,
            "io": raw_io,
            "rele": raw_rele,
            "okruh": raw_okruh,
        },
    }
