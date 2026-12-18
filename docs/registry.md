# Mapa registrů Spirály

Vlastní popis registrů stroje (holding registry 0–199, Modbus funkce 03 čtení a 06 zápis jednoho
registru, adresa stroje z výroby 60). Vychází z veřejného protokolu výrobce a z ověření na běžícím
stroji. Není to oficiální dokumentace; před zápisem čehokoli si ověřte význam registru v návodu stroje.

## Rychlost linky

Z výroby 19200 Bd, 8 datových bitů, sudá parita, 1 stop bit. Aktuální rychlost ukazuje spodní řádek
displeje vnitřní jednotky „In“ po zapnutí napájení; za klidu stroje ji ukáže i snímek motohodin po
podržení levé šipky asi 10 s.

Rychlost se mění zápisem kódu do **db 150**: 1 = 1200, 2 = 2400, 3 = 4800, 4 = 9600, 5 = 19200 Bd.
Stroj odpoví už novou rychlostí, takže potvrzení zápisu nepřijde a převodník je potřeba hned
přenastavit. Knihovna db 150 záměrně nezapisuje (`spirala set 150` skončí odmítnutím).

## Čtení

- Najednou se dá číst nejvýš 125 registrů; knihovna čte 0–124 a 125–199 a pak pracuje se snímkem.
- **Proměnné (db 0–39)** jsou fixed-point: `int16 / 256` (např. 7552 = 29,5 °C).
  Hodnoty 52480, 52224 a 51968 znamenají odpojené, zkratované nebo neznámé čidlo → `None`.
- **Konstanty (db 40–199)** jsou nastavení stroje uložená v EEPROM. Každá má vlastní kódování:

| kódování | význam | příklad |
|---|---|---|
| `u8` | celé číslo 0–255 | db 43 = 35 → 35 °C |
| `u16` | celé číslo 0–65535 | |
| `i8` | celé číslo se znaménkem (bajt) | 246 → −10 |
| `s2` | registr / 2, krok 0,5 | strmost: 9 → 4,5 |
| `s2i` | bajt se znaménkem / 2, krok 0,5 | posun křivky: 254 → −1,0 |
| `s10` | registr / 10, krok 0,1 | |
| `fp` | jako proměnné (`int16 / 256`) | |
| `bool` | 0 / 1 | |

## Ověřená zjištění

- **Posun křivky (db 135, 138) je se znaménkem**: −1,0 je v registru 254 (bajt 0xFE), −3,0 je 250.
- **Výpadek napájení stroje** vynuluje proměnné db 18, 20 a 21 (žádané teploty); konstanty zůstanou.
  V ekvitermním režimu pak stroj s db 21 = 0 netopí. Služba `spirala mqtt` je obnoví z db 133 a db 51.
- **Zápis se projeví zpožděně**: běžný registr za 0,8–1,3 s, v provozu (12/2026) u db 8 často až za 2–3 s;
  registr v EEPROM i za víc než 1,5 s.
  Knihovna proto po zápisu čte opakovaně, než zápis zopakuje.
- **Stroj desetinné hodnoty kvantuje** (49,90 se přečte jako 49,887); ověření zápisu má toleranci 1/32.
- **db 14 (teplota výstupu kompresoru)** je v registru poloviční; knihovna ji násobí dvěma.
- **Čítače startů a hodin (db 36–39)** vrací na některých firmwarech výplň 0x3333 → `None`.
- **Test námrazy** (proplach výparníku) běží po každém zastavení kompresoru; stav „Test námrazy“
  v důvodu nezapnutí tedy není příčinou zastavení.
- **Strmost křivky** (db 134, 137) má rozsah 2,5–30; stroj ji násobí převýšením nad žádanou teplotou
  prostoru, takže v mrazu přidá víc než v teple. **Posun** se podle jednoho pozorování projevil
  silněji, než kolik °C bylo zadáno (−1,0 snížil žádanou teplotu vody asi o 1,5 °C).
- **Korekce venkovní (db 42)** nemění zobrazenou venkovní teplotu (db 3 ani displej), ani po restartu
  stroje. Vliv na křivku se ověřit nepodařilo: po restartu s korekcí 3 klesla žádaná teplota vody o 0,47 °C,
  po vrácení na 0 a dalším restartu stoupla jen o 0,14 °C. Restart sám zřejmě mění vstup křivky (např. tlumenou
  venkovní teplotu). Opravit chybně měřící venkovní čidlo se jí nedá.

## Stav stroje (db 27–31)

| db | význam | kódování |
|---|---|---|
| 27 | kód chyby | 0 = bez chyby, 1–5 vadné vnitřní čidlo, další kódy viz `spirala.status.CHYBA` |
| 28 | důvod nezapnutí | bit 7 = příznak, dolních 7 bitů = kód (`spirala.status.DUVOD_NEZAPINANI`) |
| 29 | vstupy | bitové pole: HDO, presostaty, řízení 1/2, stykač, ventil |
| 30 | relé | bitové pole; relé poruchy (bit 5) je sepnuté, když je vše v pořádku |
| 31 | aktivní okruh | ASCII číslice: `0` nic, `1` okruh 1, `2` okruh 2, `3` TUV |

## Proměnné (db 0–39)

| db | název | jednotka | popis |
|---|---|---|---|
| 0 | `teplota_1` | °C | Teplota akumulační nádrže okruh 1 |
| 1 | `teplota_2` | °C | Teplota akumulační nádrže okruh 2 |
| 2 | `teplota_tuv` | °C | Teplota zásobníku TUV |
| 3 | `teplota_venkovni` | °C | Teplota venkovní |
| 4 | `teplota_prostoru_1` | °C | Teplota prostoru 1 |
| 5 | `teplota_prostoru_2` | °C | Teplota prostoru 2 |
| 6 | `zadany_vykon_fve` | % | Zadání z FVE nebo hladina studny |
| 7 | `skutecny_vykon` | % | Skutečný výkon stroje |
| 8 | `zadane_omezeni_vykonu` | % | Žádané omezení výkonu stroje |
| 10 | `teplota_vystupni_topne_vody` | °C | Teplota výstupní topné vody |
| 11 | `teplota_vstupni_topne_vody_zpatecka` | °C | Teplota vstupní topné vody, zpátečka |
| 12 | `teplota_vstupni_vody_primaru` | °C | Teplota vstupní vody primáru |
| 13 | `teplota_vystupni_vody_primaru` | °C | Teplota výstupní vody primáru |
| 14 | `teplota_vystupu_kompresoru` | °C | Teplota výstupu kompresoru |
| 15 | `teplota_cidla_sv` | °C | Teplota čidla Sv |
| 17 | `zadany_vykon_pasivniho_chlazeni` | % | Žádaný výkon pasivního chlazení |
| 18 | `zadana_teplota_okruhu_1` | °C | Žádaná teplota okruhu 1 |
| 19 | `zadana_teplota_okruhu_2` | °C | Žádaná teplota okruhu 2 |
| 20 | `zadana_teplota_TUV` | °C | Žádaná teplota TUV |
| 21 | `zadana_teplota_prostoru_1` | °C | Žádaná teplota prostoru 1 |
| 22 | `zadana_teplota_prostoru_2` | °C | Žádaná teplota prostoru 2 |
| 23 | `otevreni_vstrikovaciho_ventilu` | % | Otevření vstřikovacího ventilu |
| 27 | `chyba` |  | Chyba (surová hodnota) |
| 28 | `duvody_nezapinani` |  | Důvod nezapínání (surová hodnota) |
| 29 | `stav_vstupu_a_vystupu` |  | Stav vstupů a výstupů (surová hodnota) |
| 30 | `stav_rele` |  | Stav relé (surová hodnota) |
| 31 | `aktivni_okruh` |  | Aktivní okruh (surová hodnota) |
| 32 | `vykon_studene_obehovky` | % | Výkon studené oběhovky (surová hodnota) |
| 33 | `vykon_teple_obehovky` | % | Výkon teplé oběhovky (surová hodnota) |
| 34 | `vykon_rizeneho_kompresoru` | % | Výkon řízeného kompresoru (surová hodnota) |
| 36 | `pocet_startu` |  | Počet startů (surová hodnota) |
| 38 | `celkova_doba_chodu_stroje` | h | Celková doba chodu stroje (surová hodnota) |

## Konstanty (db 40–199)

Zápis do konstant mění EEPROM stroje, která má omezený počet přepisů. Zapisujte jen výjimečně.

| db | název | jednotka | kódování | rozsah | popis |
|---|---|---|---|---|---|
| 40 | `ohrev_tuv_povolen` |  | bool |  | Ohřev TUV povolen |
| 41 | `termostat_okruh_1` |  | u8 | 0–4 | Volba řídícího termostatu pro okruh 1 |
| 42 | `korekce_venkovni` | °C | i8 | -15–15 | Korekce venkovní |
| 43 | `teplota_okruh_1_topna` | °C | u8 | 20–80 | Teplota okruh 1 topná |
| 44 | `diference_okruh_1_topna` | °C | u8 | 1–25 | Diference okruh 1 topná |
| 45 | `omezeni_vykonu` | % | u8 | 20–100 | Omezení výkonu |
| 46 | `vyska_vody_ve_studni` |  | u8 |  | Výška vody ve studni |
| 49 | `p_omezeni_studenou` |  | u8 |  | P omezení studenou |
| 50 | `teplota_zapnuti` | °C | u8 |  | Teplota zapnutí |
| 51 | `zadana_teplota_tuv` | °C | u8 | 20–60 | Žádaná teplota TUV |
| 52 | `diference_tuv` | °C | u8 | 1–25 | Diference TUV |
| 53 | `cas_klidu` | min | u8 | 1–125 | Čas klidu (čtěte návod!) |
| 54 | `cas_chodu` | min | u8 | 2–40 | Čas chodu (čtěte návod!) |
| 55 | `test_smeru_otaceni` |  | bool |  | Test směru otáčení |
| 56 | `zapnout_chlazeni` |  | bool |  | Zapnout chlazení |
| 57 | `otacky_os_chlazeni` | % | u8 | 0–100 | Otáčky Os chlazení |
| 58 | `chladici_voda` | °C | u8 | 10–30 | Chladící voda |
| 59 | `diference_chl_vody` | °C | u8 | 1–15 | Diference chl. vody |
| 60 | `zadana_tep_studene` | °C | s10 | 0–25 | Žádaná teplota studené |
| 61 | `os_dle_otacek_kompresoru` | % | s2 |  | Os dle otáček kompresoru |
| 62 | `os_poc_vykon` | % | u8 |  | Os počáteční výkon |
| 63 | `hla_podlahy_citl` |  | u8 |  | HlaPodlahy citlivost |
| 64 | `hla_podlahy_zpozd` | s | u8 |  | HlaPodlahy zpoždění |
| 65 | `hla_studny_citl` |  | u8 |  | HlaStudny citlivost |
| 66 | `hla_studny_zpozd` | s | u8 |  | HlaStudny zpoždění |
| 67 | `cas_obehu_s_pred` | s | u8 |  | Čas oběhu S před |
| 68 | `cas_obehu_s_po` | s | u8 |  | Čas oběhu S po |
| 69 | `cas_obehu_t_pred` | s | u8 |  | Čas oběhu T před |
| 70 | `cas_obehu_t_po` | s | u8 |  | Čas oběhu T po |
| 71 | `cas_obehu_ar_po` | hod | u8 |  | Čas oběhu AR po |
| 72 | `protoc_cerpadla` | dny | u8 |  | Protočení čerpadla |
| 73 | `cas_protaceni` | s | u8 |  | Čas protáčení |
| 74 | `bivalence_a` |  | bool |  | Bivalence A |
| 75 | `bivalence_a_start` | hod | s10 |  | Bivalence A start |
| 76 | `bivalence_a_stop` | hod | s10 |  | Bivalence A stop |
| 77 | `bivalence_b` |  | bool |  | Bivalence B |
| 78 | `bivalence_b_start` | hod | s10 |  | Bivalence B start |
| 79 | `bivalence_b_stop` | hod | s10 |  | Bivalence B stop |
| 80 | `teplota_okruh_2_topna` | °C | s2 |  | Teplota okruh 2 topná |
| 81 | `diference_okruh_2_topna` | °C | s10 |  | Diference okruh 2 topná |
| 82 | `i_omezeni_studenou` |  | u8 |  | I omezení studenou |
| 83 | `d_omezeni_studenou` |  | u8 |  | D omezení studenou |
| 84 | `cas_1_okruhu` | min | u8 |  | Čas 1. okruhu |
| 85 | `cas_2_okruhu` | min | u8 |  | Čas 2. okruhu |
| 86 | `maximalni_otacky` |  | u16 |  | Maximální otáčky |
| 87 | `tuv_okruh_zrizen` |  | bool |  | TUV okruh zřízen |
| 88 | `chlazeni_zrizeno` |  | bool |  | Chlazení zřízeno |
| 89 | `chlazeni_samostatne` |  | bool |  | Chlazení samostatně |
| 90 | `okruh_2_zrizen` |  | bool |  | 2. okruh zřízen |
| 91 | `zamrznuti_vyp` | °C | s10 |  | Zamrznutí vypnutí |
| 92 | `zamrznuti_zap` | °C | u8 |  | Zamrznutí zapnutí |
| 93 | `nizke_otacky_os` | % | u8 |  | Nízké otáčky Os |
| 94 | `vysoke_otacky_os` | % | u8 |  | Vysoké otáčky Os |
| 95 | `kompresor_max` | °C | u8 |  | Kompresor max |
| 96 | `vystup_max_1` | °C | u8 |  | Výstup max. 1 |
| 97 | `vystup_max_2` | °C | u8 |  | Výstup max. 2 |
| 98 | `vystup_max_tuv` | °C | u8 |  | Výstup max. TUV |
| 99 | `heslo_aktivovat` |  | bool |  | Heslo aktivovat |
| 100 | `zad_t_spad_kond` | °C | s10 |  | Žádaný teplotní spád kondenzátoru |
| 101 | `nizke_otacky_ot` | % | u8 |  | Nízké otáčky Ot |
| 102 | `vysoke_otacky_ot` | % | u8 |  | Vysoké otáčky Ot |
| 103 | `poc_vykon` | % | u8 |  | Počáteční výkon |
| 104 | `vykon_dle_otacek` | % | u8 |  | Výkon dle otáček |
| 107 | `stoupani_otacek` | RPM/s | u8 |  | Stoupání otáček |
| 108 | `klesani_otacek` | RPM/s | u8 |  | Klesání otáček |
| 109 | `prehrati_vyparniku` | °C | s10 |  | Přehřátí výparníku |
| 110 | `vyk_pos_2_ventilu` | krok | u8 |  | Výkonová pozice 2. ventilu |
| 111 | `funkce_odledovani` |  | bool |  | Funkce odledování |
| 112 | `opakuj_netece_primar` |  | bool |  | Opakuj 'neteče primár' |
| 113 | `typ_cidla_tlaku` |  | u16 |  | Typ čidla tlaku |
| 114 | `kod_kompresoru` |  | u8 |  | Kód kompresoru |
| 115 | `fm_studene` |  | bool |  | FM studené ano/ne |
| 116 | `tricestne` |  | bool |  | Třícestné ano/ne |
| 118 | `tep_spad_studene` | °C | u8 |  | Teplotní spád studené |
| 119 | `cas_klidu_t_po` | min | u8 |  | Čas klidu T po |
| 120 | `pmax_vyparnik` |  | u8 |  | Pmax výparník |
| 121 | `i_vyparnik` |  | u8 |  | I výparník |
| 122 | `pmin_vyparnik` |  | u8 |  | Pmin výparník |
| 123 | `p_otacky_fmk` |  | u8 |  | P otáčky FMK |
| 124 | `i_otacky_fmk` |  | u8 |  | I otáčky FMK |
| 125 | `prehrati_kondenz` |  | u8 |  | Přehřátí kondenzátoru |
| 126 | `min_tep_studene` | °C | s10 |  | Min teplota studené |
| 127 | `p_omezeni_oz` |  | u8 |  | P omezení OZ |
| 128 | `i_omezeni_oz` |  | u8 |  | I omezení OZ |
| 129 | `d_omezeni_oz` |  | u8 |  | D omezení OZ |
| 130 | `p_stu_obehovka` |  | u8 |  | P studená oběhovka |
| 131 | `i_stu_obehovka` |  | u8 |  | I studená oběhovka |
| 132 | `d_stu_obehovka` |  | u8 |  | D studená oběhovka |
| 133 | `nastavena_byt_1` | °C | s2 | 10–35 | Nastavená byt 1. |
| 134 | `strmost_krivky_1` |  | s2 | 2.5–30 | Strmost křivky 1 |
| 135 | `posun_krivky_1` | °C | s2i |  | Posun křivky 1. |
| 136 | `nastavena_byt_2` | °C | s2 | 10–35 | Nastavená byt 2. |
| 137 | `strmost_krivky_2` |  | s2 | 2.5–30 | Strmost křivky 2 |
| 138 | `posun_krivky_2` | °C | s2i |  | Posun křivky 2 |
| 139 | `budova_tezka` |  | bool |  | Budova těžká |
| 140 | `nulovat_tlumenou` |  | u8 |  | Nulovat tlumenou |
| 141 | `termostat_okruh_2` |  | u8 | 0–4 | Volba řídícího termostatu pro okruh 2 |
| 143 | `p_tep_obehovka` |  | u8 |  | P teplá oběhovka |
| 144 | `i_tep_obehovka` |  | u8 |  | I teplá oběhovka |
| 145 | `d_tep_obehovka` |  | u8 |  | D teplá oběhovka |
| 146 | `pasmo_proporc_1` |  | s2 |  | Pásmo proporcionality 1 |
| 147 | `pasmo_proporc_2` |  | s2 |  | Pásmo proporcionality 2 |
| 148 | `vystup_max_pro_tuv` | °C | u8 |  | Výstup max. pro TUV |
| 149 | `cizi_ohrev_aku_1` |  | bool |  | Cizí ohřev aku 1 |
| 151 | `odklad_vstupu_r2` | min | u8 |  | Odklad vstupu r2 |
| 156 | `cidlo_zasobnik_1_okr` |  | u8 |  | Čidlo zásobník 1. okruh |
| 157 | `cidlo_zasobnik_2_okr` |  | u8 |  | Čidlo zásobník 2. okruh |
| 158 | `cidlo_boiler` |  | u8 |  | Čidlo boiler |
| 159 | `cidlo_venkovni` |  | u8 |  | Čidlo venkovní |
| 160 | `ovladac_pro_1_ok` |  | u8 |  | Ovladač pro 1. okruh |
| 161 | `ovladac_pro_2_ok` |  | u8 |  | Ovladač pro 2. okruh |
| 162 | `prijimac_externi` |  | bool |  | Přijímač externí |
| 164 | `povolit_rezim_fve` |  | bool |  | Povolit režim FVE |
| 165 | `cidlo_chlazeni` |  | u8 |  | Čidlo chlazení |
| 166 | `stridani_casu_lz` |  | u8 |  | Střídání času LZ |
| 168 | `cizi_ohrev_aku_2` |  | bool |  | Cizí ohřev aku 2 |
