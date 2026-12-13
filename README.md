# The Riftbreaker — TEXT TOOL (SK Lokalizačný nástroj)

![Platform](https://img.shields.io/badge/Platform-Windows%20x64-0078D6)
![Python](https://img.shields.io/badge/Python-3.14%2B%20(stdlib%20only)-3776AB)
![Standalone EXE](https://img.shields.io/badge/Build-Standalone%20.EXE-2EA44F)
![Diacritics](https://img.shields.io/badge/SK%20%2B%20CZ%20Fonty-40%2F40%20OK-brightgreen)
![Language](https://img.shields.io/badge/Jazyk-Nov%C3%BD%20st%C4%BApec%20SLOVAK%20(Sloven%C4%8Dina)-blue)
![Author](https://img.shields.io/badge/Autor-Flego-orange)

Samostatný lokalizačný nástroj pre hru **The Riftbreaker** (`The Riftbreaker_TEXT_TOOL_Flego.exe` / `riftbreaker_text_tool.py`) určený na extrakciu anglických textov, deduplikáciu a zjednotenie naprieč základnou hrou aj všetkými DLC, spätný import do nového jazykového stĺpca **`SLOVAK` (`Slovenčina`)**, prepočet `.crc` podpisov a tvorbu hotových komunitných balíčkov na zdieľanie.

Nástroj pracuje **100 % natívne** bez akýchkoľvek externých runtime knižníc — priamo číta aj prebaľuje startup `.zip` archívy, EXOR `;`-oddelené `*localizations.csv` tabuľky, `.crc` kontrolné súčty, mapovanie fontov `gui/font_localizations.csv`, definície `gui/locale.kvp` aj konfiguráciu `Documents\The Riftbreaker\user_config\user.cfg`.

---

## Hlavné funkcie

Nástroj funguje v **dvojfázovom automatickom režime** a navyše obsahuje režim `--update` na vyhľadávanie budúcich patchov a nových DLC:

### 1. spustenie — Extrakcia, deduplikácia a audit fontov
*(spustí sa automaticky, ak v priečinku chýba `ORIGINAL.TXT` alebo `PREKLAD.TXT`)*
1. **Dynamické vyhľadanie herných dát:** Preskenuje všetky aktívne startup `.zip` archívy v `packs\startup\` aj v každom DLC priečinku `packs\<dlc>\startup\` s rešpektovaním `valid_package_list.txt` a skontroluje integritu `.crc`.
2. **Bezpečná záloha originálov:** Skopíruje pôvodné startup `.zip` a `.crc` súbory do `PREKLAD_DATA\backup_packs\` (existujúca záloha sa nikdy neprepíše).
3. **Audit SDF fontov:** Skontroluje herné `.fnt` fonty v `00_win_startup.zip` na podporu všetkých 40 slovenských a českých znakov aj typografických symbolov.
4. **Extrakcia, zjednotenie a deduplikácia:** Načíta aktívne anglické texty (stĺpec 1) zo všetkých VFS `*localizations.csv`, zjednotí a deduplikuje opakujúce sa reťazce naprieč základnou hrou aj DLC do `ORIGINAL.TXT` a `PREKLAD.TXT` (UTF-8 bez BOM, 1 záznam na riadok). Na čistej inštalácii s DLC 3 spracuje **23** CSV súborov (**20** preložiteľných) s **6 418** záznamami a uloží **5 790** unikátnych riadkov (**628** ušetrených duplicít). Mapovanie sa uloží do `PREKLAD_DATA\extraction_map.json`.

### 2.+ spustenie — Import nového jazyka (`SLOVAK` / `Slovenčina`) a komunitné balíčky
*(spustí sa automaticky, keď existujú oba súbory `ORIGINAL.TXT` aj `PREKLAD.TXT`)*
1. **Validácia a QA ochrana:** Overí presnú zhodu počtu riadkov medzi `ORIGINAL.TXT` a `PREKLAD.TXT`. Spustí QA sanitizer, ktorý automaticky nahradí nepovolenú bodkočiarku `;` za `,` (ochrana stĺpcov CSV), opraví zrejmé chýbajúce koncové `</style>`, skontroluje premenné `${...}` (vrátane vnorených) a tagy `<style="...">`, `</style>`, `<img="...">` (prípadne vlastné značky cez `--tags-json`). Naratívne výrazy v špicatých zátvorkách (napr. `<sigh>`, `<Interference>`) necháva prekladateľovi voľné. Prípadné úpravy alebo fallbacky zapíše do `PREKLAD_DATA\qa_report.txt`.
2. **Pridanie nového jazykového stĺpca `SLOVAK` (bez prepísania angličtiny):**
   - Do všetkých aktívnych VFS `*localizations.csv` pridá (alebo aktualizuje) stĺpec `SLOVAK` s rovnakou šírkou riadkov.
   - `gui/0_ui_1_localizations.csv`: kľúču `gui/menu/settings/language_name` nastaví zobrazovaný názov **`Slovenčina`**.
   - `gui/font_localizations.csv`: namapuje `orbitron-medium_sdf` → `Exo2_Bold_sdf`.
   - `gui/locale.kvp`: doplní blok `SLOVAK { sk }`.
   - `gui/variables_localizations.csv` a `gui/version_localizations.csv`: korektne rozšíri o stĺpec `SLOVAK`.
3. **Prebalenie archívov a `.crc` podpisov:** Prebalí zasiahnuté startup `.zip` archívy (so zachovaním pôvodnej kompresie a bez vytvárania nadbytočných adresárových položiek) a presne prepočíta príslušné `.crc` súbory.
4. **Automatická aktivácia jazyka v `user.cfg`:** Vytvorí zálohu `user.cfg.bak_sk` a v `Documents\The Riftbreaker\user_config\user.cfg` nastaví riadok `set languages "SLOVAK"`.
5. **Tvorba komunitných balíčkov:** V priečinku `DIST\` vygeneruje dva hotové ZIP balíčky pripravené na zdieľanie.

### Budúce patche a nové DLC (`--update`)
*(vyhľadanie nových textov bez straty hotového prekladu)*
- Znova preskenuje `packs\` vrátane nových patchov (`06+`) a budúcich DLC priečinkov (`dlc_4+`), zachová všetky existujúce preklady v `PREKLAD.TXT`, na koniec `ORIGINAL.TXT` aj `PREKLAD.TXT` doplní iba novo pridané texty a zapíše ich prehľad s číslami riadkov do `NOVE_TEXTY.TXT`.

---

## Kontrola SDF fontov a podpora diakritiky (40/40 SK + CZ)

Pokrytie všetkých 40 znakov (`áäčďéíĺľňóôŕšťúýž ÁÄČĎÉÍĹĽŇÓÔŔŠŤÚÝŽ` + `ěĚřŘůŮ`) a slovenskej typografie (`„“”‚‘’–—…°€`) v `00_win_startup.zip`:

| Font v `00_win_startup.zip` | Počet glyfov | Pokrytie SK + CZ | Typografia | Spracovanie nástrojom |
| :--- | :---: | :---: | :---: | :--- |
| `fonts/Exo2_Bold_sdf.fnt` | `455` | **40/40 (PLNE OK)** | OK | Hlavný font + náhrada za `orbitron-medium_sdf` |
| `fonts/NotoSans-Bold_sdf.fnt` | `2 299` | **40/40 (PLNE OK)** | OK | Plná natívna podpora |
| `fonts/DejaVuSans_sdf.fnt` | `5 370` | **40/40 (PLNE OK)** | OK | Plná natívna podpora |
| `fonts/orbitron-medium_sdf.fnt` | `226` | Chýba 20 znakov (`čďĺľňŕťČĎĹĽŇŔŤěĚřŘůŮ`) | Chýba `‚` | Automaticky namapovaný na `Exo2_Bold_sdf` v `gui/font_localizations.csv` |

---

## Rýchly návod na použitie

1. Skopírujte `The Riftbreaker_TEXT_TOOL_Flego.exe` (prípadne `riftbreaker_text_tool.py`) do hlavného priečinka hry **The Riftbreaker** (vedľa priečinkov `bin\`, `conf\` a `packs\`).
2. **1. spustenie:** Spustite `The Riftbreaker_TEXT_TOOL_Flego.exe` dvojklikom. Vytvorí sa záloha v `PREKLAD_DATA\backup_packs\` a súbory `ORIGINAL.TXT` a `PREKLAD.TXT`.
3. **Preklad:** Preložte súbor `PREKLAD.TXT` v editore s podporou UTF-8 (napr. Notepad++, VS Code).

> [!IMPORTANT]
> **Pravidlá pri preklade `PREKLAD.TXT`:**
> - Súbor ukladajte v kódovaní **UTF-8 (bez BOM)**.
> - **Nemažte ani nepridávajte riadky** — počet riadkov v `PREKLAD.TXT` musí presne sedieť s `ORIGINAL.TXT`.
> - Viacriadkové texty oddeľujte znakom `\n`.
> - Neprekladajte a nemeňte technické premenné a formátovacie tagy (`${...}`, `<style="...">`, `</style>`, `<img="...">`).
> - Nepoužívajte v texte bodkočiarku `;` (oddeľovač CSV stĺpcov) — nástroj ju pri importe prípadne automaticky nahradí za čiarku `,`.

4. **2.+ spustenie:** Keď existujú oba súbory `ORIGINAL.TXT` aj `PREKLAD.TXT`, spustite nástroj znova. Preklad sa zapíše do stĺpca `SLOVAK` v startup archívoch, prepočítajú sa `.crc` súbory, v `user.cfg` sa nastaví `set languages "SLOVAK"` a v `DIST\` vzniknú komunitné balíčky.
5. **Obnova originálu:** Kedykoľvek môžete vrátiť pôvodné archívy aj `user.cfg` spustením `The Riftbreaker_TEXT_TOOL_Flego.exe --restore`.

---

## Komunitné balíčky (`DIST/`)

| Balíček | Cieľové použitie | Obsah |
| :--- | :--- | :--- |
| `DIST\TheRiftbreaker_SK_Preklad.zip` | Priama inštalácia do `packs\` (hráči nepotrebujú Python ani EXE; podporuje Steam, Epic, GOG a ľubovoľnú kombináciu DLC) | `PREKLAD_SK_DATA\gui\*.csv`, `PREKLAD_SK_DATA\gui\locale.kvp`, `PREKLAD_SK_DATA\manifest_sk.json`, `PREKLAD_SK_DATA\patch_riftbreaker_sk.ps1` (záloha do `PREKLAD_SK_BACKUP\`, prepočet `.crc`, úprava `user.cfg`), `INSTALACIA_SK.bat`, `ODINSTALACIA_SK.bat`, `PRECITAJ_MA_SK.txt` |
| `DIST\TheRiftbreaker_SK_Preklad_MOD.zip` | Mod verzia do priečinka `<Hra>\mods\` | `TheRiftbreaker_SK_Preklad.zip` (čistý VFS archív s `gui\*.csv` a `gui\locale.kvp`), `NASTAV_JAZYK_SK.bat` (nastaví `set languages "SLOVAK"` v `user.cfg`), `PRECITAJ_MA_MOD_SK.txt` |

---

## Parametre príkazového riadka (CLI)

Všetky prepínače fungujú rovnako pre `The Riftbreaker_TEXT_TOOL_Flego.exe` aj pre `riftbreaker_text_tool.py`:

| Prepínač | Popis |
| :--- | :--- |
| `--extract` | Vynúti fázu 1 (záloha, kontrola fontov, extrakcia `ORIGINAL.TXT` a `PREKLAD.TXT`) |
| `--import` | Vynúti fázu 2 (QA kontrola, import `PREKLAD.TXT`, úprava `.zip`/`.crc`, `user.cfg` a tvorba `DIST/` balíčkov) |
| `--update` | Vyhľadá nové texty z nových patchov alebo DLC, zachová existujúci preklad a zapíše `NOVE_TEXTY.TXT` |
| `--check-fonts` | Skontroluje podporu SK+CZ znakov v SDF fontoch hry |
| `--restore` | Obnoví pôvodné startup `.zip`/`.crc` archívy z `PREKLAD_DATA\backup_packs\` a pôvodný `user.cfg` z `user.cfg.bak_sk` |
| `--self-test` | Spustí nedeštruktívny test formátov (`Exo2_Bold_sdf`, round-trip všetkých VFS CSV, `gui/locale.kvp`, sanitizer) |
| `--game-dir CESTA` | Cesta ku koreňovému priečinku hry The Riftbreaker |
| `--out-dir CESTA` | Alternatívny pracovný/výstupný priečinok (vhodné na testovanie bez zápisu do priečinka hry) |
| `--user-cfg CESTA` | Vlastná cesta k `user.cfg` (predvolene `Documents\The Riftbreaker\user_config\user.cfg`) |
| `--no-user-cfg` | Pri importe neupravuje súbor `user.cfg` |
| `--lang-col NAZOV` | Názov nového jazykového stĺpca v CSV a `locale.kvp` (predvolene `SLOVAK`) |
| `--lang-display TEXT` | Zobrazovaný názov jazyka v menu hry (predvolene `Slovenčina`) |
| `--lang-locale KOD` | Kód locale zapisovaný do `gui/locale.kvp` (predvolene `sk`) |
| `--tags-json CESTA` | Načíta dodatočný JSON zoznam presných technických značiek |
| `--no-autofix` | Vypne automatickú opravu a ochranu značiek pri importe |
| `--no-pause` | Nepozastaví konzolové okno po dokončení (pre `.bat` skripty a automatizáciu) |

Príklady v PowerShell:

```powershell
# Nedeštruktívna kontrola CSV formátov, fontov a sanitizera
& ".\The Riftbreaker_TEXT_TOOL_Flego.exe" --self-test --no-pause

# Vyhľadanie nových textov po aktualizácii hry alebo pridaní nového DLC
& ".\The Riftbreaker_TEXT_TOOL_Flego.exe" --update --no-pause

# Izolovaná extrakcia bez vytvorenia súborov priamo v priečinku hry
& ".\The Riftbreaker_TEXT_TOOL_Flego.exe" --extract --out-dir ".\TEST_OUT" --no-pause
```

---

## Zostavenie `.exe` zo zdrojového kódu

### Požiadavky
- **Python 3.10+** (odporúčané **Python 3.14+**; skript nepoužíva žiadne externé runtime balíky, iba štandardnú knižnicu)
- Na kompiláciu do jediného `.exe`:

```powershell
pip install pyinstaller
```

### Kompilácia samostatného `.exe` (PowerShell)

```powershell
python -m PyInstaller --onefile --console --clean `
  --name "The Riftbreaker_TEXT_TOOL_Flego" `
  ".\riftbreaker_text_tool.py"
```

### Odporúčanie pre GitHub repozitár
- Do samotného Git repozitára nahrajte zdrojové súbory (`riftbreaker_text_tool.py`, `README.md`).
- Skompilovaný `The Riftbreaker_TEXT_TOOL_Flego.exe` (a prípadne hotové prekladové ZIP balíčky z `DIST\`) publikujte v sekcii **GitHub Releases**.
- Odporúčaný `.gitignore`:

```gitignore
*.exe
*.zip
*.crc
ORIGINAL.TXT
PREKLAD.TXT
NOVE_TEXTY.TXT
PREKLAD_DATA/
DIST/
__pycache__/
build/
*.spec
```

---

## Štruktúra súborov v priečinku hry

```text
The Riftbreaker\
├── The Riftbreaker_TEXT_TOOL_Flego.exe   # Samostatný nástroj (nevyžaduje Python)
├── riftbreaker_text_tool.py              # Zdrojový kód nástroja v Pythone
├── README.md                             # Dokumentácia pre GitHub
├── ORIGINAL.TXT                          # Extrahované anglické texty (1 záznam/riadok)
├── PREKLAD.TXT                           # Pracovný súbor na preklad
├── NOVE_TEXTY.TXT                        # Voliteľný zoznam nových textov po --update
├── PREKLAD_DATA\
│   ├── backup_packs\                     # Záloha originálnych startup .zip a .crc
│   ├── extraction_map.json               # Mapovanie súborov, kľúčov a štatistika deduplikácie
│   └── qa_report.txt                     # Záznam automatických opráv / fallbackov pri importe
└── DIST\
    ├── TheRiftbreaker_SK_Preklad.zip     # Komunitný balíček (inštalátor pre packs\)
    └── TheRiftbreaker_SK_Preklad_MOD.zip # Komunitný balíček (mod do mods\)
```

> [!WARNING]
> **Aktualizácie hry a pridanie nového DLC (Steam / Epic / GOG):**
> Po aktualizácii hry alebo dokúpení nového DLC (napr. `dlc_4`) prepíše klient súbory v `packs\`. Spustite `The Riftbreaker_TEXT_TOOL_Flego.exe --update` — nástroj automaticky zálohuje nové archívy, zachová všetky existujúce preklady v `PREKLAD.TXT` a nové riadky vypíše do `NOVE_TEXTY.TXT`. Po ich preložení stačí spustiť nástroj znova pre import a vytvorenie aktualizovaných balíčkov v `DIST\`.

---

**Autor nástroja:** Flego
