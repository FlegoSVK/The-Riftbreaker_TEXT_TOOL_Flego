#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The Riftbreaker - Slovensky lokalizacny nastroj (TEXT TOOL).

Dvojfazovy system v priecinku hry (bez externych zavislosti, cisty Python 3.14):
  [1. SPUSTENIE] Ak chyba ORIGINAL.TXT alebo PREKLAD.TXT:
    - Dynamicky vyhlada vsetky aktivne startup .zip archivy (zakladna hra + vsetky DLC)
      s respektovanim valid_package_list.txt a skontroluje integritu .crc.
    - Zalohuje povodne startup .zip + .crc subory do PREKLAD_DATA/backup_packs/.
    - Skontroluje SDF fonty v 00_win_startup.zip na podporu 40 SK+CZ znakov.
    - Extrahuje vsetky prelozitelne anglicke texty zo vsetkych *localizations.csv,
      zjednoti a deduplikuje duplicity napriec zakladnou hrou aj DLC do
      ORIGINAL.TXT a PREKLAD.TXT (UTF-8 bez BOM, 1 zaznam na riadok).

  [2.+ SPUSTENIE] Ak existuju ORIGINAL.TXT aj PREKLAD.TXT:
    - Overi zhodu poctu riadkov a spusti QA kontrolu tagov (<style>, <img>, ${...})
      a ochrany CSV oddelovaca ';'.
    - Prida novy jazykovy stlpec SLOVAK ("Slovenčina") do vsetkych *localizations.csv,
      namapuje orbitron-medium_sdf -> Exo2_Bold_sdf v gui/font_localizations.csv
      a doplni SLOVAK { sk } do gui/locale.kvp.
    - Prebali zasiahnute startup .zip archivy a prepocita prislusne .crc subory.
    - Nastavi set languages "SLOVAK" v Documents\\The Riftbreaker\\user_config\\user.cfg.
    - Vytvori dva komunitne balicky v DIST/:
        1. DIST/TheRiftbreaker_SK_Preklad.zip (instalator s patch_riftbreaker_sk.ps1)
        2. DIST/TheRiftbreaker_SK_Preklad_MOD.zip (mod balicek pre priecinok mods/)

  [AKTUALIZACIA / NOVE DLC] (--update):
    - Znova preskenuje packs/ (vratane novych patchov a buducich DLC),
      zachova vsetky existujuce preklady v PREKLAD.TXT, doplni nove texty
      na koniec ORIGINAL.TXT + PREKLAD.TXT a zapise NOVE_TEXTY.TXT.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Konstanty
# ---------------------------------------------------------------------------

SK_CHARS = "áäčďéíĺľňóôŕšťúýžÁÄČĎÉÍĹĽŇÓÔŔŠŤÚÝŽ"
CZ_CHARS = "ěĚřŘůŮ"
ALL_SK_CZ_CHARS = SK_CHARS + CZ_CHARS  # 40 znakov
SLOVAK_TYPO_CHARS = "„“”‚‘’–—…°€"

DEFAULT_LANG_COL = "SLOVAK"
DEFAULT_LANG_DISPLAY = "Slovenčina"
DEFAULT_LANG_LOCALE = "sk"

SYSTEM_CSV_FILES = frozenset({
    "gui/font_localizations.csv",
    "gui/version_localizations.csv",
    "gui/variables_localizations.csv",
})

LANG_NAME_KEY = "gui/menu/settings/language_name"

AUDIT_SDF_FONTS = (
    "fonts/Exo2_Bold_sdf.fnt",
    "fonts/NotoSans-Bold_sdf.fnt",
    "fonts/DejaVuSans_sdf.fnt",
    "fonts/orbitron-medium_sdf.fnt",
)

STYLE_OPEN_RE = re.compile(r'<style="[^"]*">')
STYLE_CLOSE_RE = re.compile(r"</style>")
IMG_TAG_RE = re.compile(r'<img="[^"]*">')
USER_CFG_LANG_RE = re.compile(r'^\s*set\s+languages\s+.*$', re.IGNORECASE | re.MULTILINE)


# ---------------------------------------------------------------------------
# Pomocne funkcie
# ---------------------------------------------------------------------------

def get_app_dir() -> pathlib.Path:
    """Vrati priecinok, v ktorom sa nachadza .exe (PyInstaller) alebo .py skript."""
    if getattr(sys, "frozen", False):
        return pathlib.Path(sys.executable).resolve().parent
    return pathlib.Path(__file__).resolve().parent


def setup_windows_console() -> None:
    """Nastavi UTF-8 konzolu a titulok okna vo Windows."""
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            k32.SetConsoleOutputCP(65001)
            k32.SetConsoleCP(65001)
            k32.SetConsoleTitleW("The Riftbreaker - TEXT TOOL | Autor: Flego")
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def maybe_pause(no_pause: bool = False) -> None:
    """Pozastavi okno po dokonceni pri spusteni samostatneho .exe dvojklikom."""
    if getattr(sys, "frozen", False) and not no_pause:
        try:
            if sys.stdin is not None and sys.stdin.isatty():
                print("\nStlacte Enter pre ukoncenie...", flush=True)
                input()
        except (EOFError, KeyboardInterrupt):
            pass


def write_atomic_bytes(dst: pathlib.Path, data: bytes) -> None:
    """Atomicky zapise bajty do cieloveho suboru cez docasny subor v rovnakom priecinku."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    tmp_path = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, dst)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def get_default_user_cfg_path() -> pathlib.Path:
    """Zisti cestu k Documents\\The Riftbreaker\\user_config\\user.cfg vo Windows."""
    docs_dir: Optional[pathlib.Path] = None
    if os.name == "nt":
        try:
            buf = ctypes.create_unicode_buffer(32768)
            # CSIDL_PERSONAL = 5 (Documents)
            if ctypes.windll.shell32.SHGetFolderPathW(0, 5, 0, 0, buf) == 0 and buf.value:
                docs_dir = pathlib.Path(buf.value)
        except Exception:
            docs_dir = None
    if docs_dir is None:
        docs_dir = pathlib.Path.home() / "Documents"
    return docs_dir / "The Riftbreaker" / "user_config" / "user.cfg"


def crc32_hex(data: bytes) -> str:
    return f"{zlib.crc32(data) & 0xFFFFFFFF:08x}"


def extract_dollar_vars(text: str) -> List[str]:
    """Extrahuje vsetky ${...} premenne vratane 1-urovnoveho vnorenia."""
    tokens: List[str] = []
    i = 0
    n = len(text)
    while i < n - 1:
        if text[i] == "$" and text[i + 1] == "{":
            depth = 1
            j = i + 2
            while j < n and depth > 0:
                if j + 1 < n and text[j] == "$" and text[j + 1] == "{":
                    depth += 1
                    j += 2
                    continue
                if text[j] == "}":
                    depth -= 1
                j += 1
            if depth == 0:
                tokens.append(text[i:j])
                i = j
                continue
        i += 1
    return tokens


def strip_technical_tokens(text: str) -> str:
    """Odstrani ${...}, <style=...> a <img=...> znacky na overenie ludsky citatelneho textu."""
    cur = text
    for _ in range(4):
        vars_found = extract_dollar_vars(cur)
        if not vars_found:
            break
        for tok in vars_found:
            cur = cur.replace(tok, " ")
    cur = STYLE_OPEN_RE.sub(" ", cur)
    cur = STYLE_CLOSE_RE.sub(" ", cur)
    cur = IMG_TAG_RE.sub(" ", cur)
    return cur


def is_translatable(text: str) -> bool:
    """Vrati True, ak retazec obsahuje ludsky citatelny text mimo tagov a premennych."""
    if not text or not text.strip():
        return False
    stripped = strip_technical_tokens(text)
    return any(ch.isalpha() for ch in stripped)


def encode_line(text: str) -> str:
    """Normalizuje pripadne surove CR/LF na literal '\\n' pre 1-riadkovy TXT format."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def load_custom_tags_json(paths: Sequence[pathlib.Path]) -> Tuple[List[str], List[pathlib.Path]]:
    """Nacita povolene 'exact' technicke znacky z volitelnych JSON suborov."""
    patterns: List[str] = []
    seen: set[str] = set()
    loaded_files: List[pathlib.Path] = []
    for p in paths:
        if not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if not isinstance(raw, list):
            continue
        loaded_files.append(p)
        for item in raw:
            if not isinstance(item, dict):
                continue
            if not item.get("enabled", True):
                continue
            if item.get("mode", "exact") != "exact":
                continue
            pat = item.get("pattern")
            if isinstance(pat, str) and pat and pat not in seen:
                seen.add(pat)
                patterns.append(pat)
    return patterns, loaded_files


# ---------------------------------------------------------------------------
# Datove struktury a objavovanie packov / DLC
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StartupPack:
    group: str          # "base" alebo nazov DLC (napr. "dlc_1", "dlc_4")
    rel_zip: str        # relativna cesta s "/", napr. "packs/startup/00_win_startup.zip"
    rel_crc: str        # relativna cesta k .crc suboru
    abs_zip: pathlib.Path
    abs_crc: pathlib.Path
    crc_valid: Optional[bool]
    crc_note: str


@dataclass
class ParsedCsv:
    vfs_path: str
    eol: str
    has_trailing_nl: bool
    header: List[str]
    rows: List[List[str]]
    corrupted_en_header: bool = False


def _read_valid_package_set(pkg_list_path: pathlib.Path) -> Optional[set[str]]:
    if not pkg_list_path.is_file():
        return None
    items: set[str] = set()
    for line in pkg_list_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        s = line.strip().replace("\\", "/")
        if s:
            items.add(s.lower())
    return items if items else None


def verify_pack_crc(zip_path: pathlib.Path, crc_path: pathlib.Path) -> Tuple[Optional[bool], str]:
    """Overi CRC32 archivu proti .crc suboru."""
    if not crc_path.is_file():
        return None, "chyba .crc"
    try:
        lines = [
            l.strip()
            for l in crc_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if l.strip()
        ]
        if len(lines) < 2:
            return False, "neplatny format .crc"
        expected_zip_crc = lines[1].split(None, 1)[0].lower()
        actual_zip_crc = crc32_hex(zip_path.read_bytes())
        if actual_zip_crc != expected_zip_crc:
            return False, f"CRC nezhoda ({actual_zip_crc} != {expected_zip_crc})"
        return True, "OK"
    except Exception as exc:
        return False, f"chyba citania .crc: {exc}"


def discover_startup_packs(game_dir: pathlib.Path) -> List[StartupPack]:
    """Dynamicky vyhlada vsetky platne startup .zip archivy (zakladna hra + DLC)."""
    packs_dir = game_dir / "packs"
    if not packs_dir.is_dir():
        raise FileNotFoundError(
            f"Priecinok packs/ nebol najdeny v: {game_dir}\n"
            "Spustite nastroj priamo v korenovom priecinku hry The Riftbreaker alebo pouzite --game-dir."
        )

    discovered: List[StartupPack] = []

    def scan_group(group: str, startup_dir: pathlib.Path, valid_list_file: pathlib.Path) -> None:
        if not startup_dir.is_dir():
            return
        valid_set = _read_valid_package_set(valid_list_file)
        for zp in sorted(startup_dir.glob("*.zip"), key=lambda p: p.name.lower()):
            if "startup" not in zp.name.lower():
                continue
            rel_zip = zp.relative_to(game_dir).as_posix()
            if valid_set is not None and rel_zip.lower() not in valid_set:
                continue
            crc_path = zp.with_suffix(".crc")
            rel_crc = crc_path.relative_to(game_dir).as_posix()
            crc_ok, crc_note = verify_pack_crc(zp, crc_path)
            discovered.append(
                StartupPack(
                    group=group,
                    rel_zip=rel_zip,
                    rel_crc=rel_crc,
                    abs_zip=zp,
                    abs_crc=crc_path,
                    crc_valid=crc_ok,
                    crc_note=crc_note,
                )
            )

    # 1. Zakladna hra
    scan_group("base", packs_dir / "startup", packs_dir / "valid_package_list.txt")

    # 2. Vsetky existujuce aj buduce DLC priecinky (dlc_1, dlc_2, dlc_3, dlc_4, ...)
    for child in sorted(packs_dir.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        if child.name.lower() in ("startup", "engine"):
            continue
        scan_group(child.name, child / "startup", child / "valid_package_list.txt")

    if not discovered:
        raise FileNotFoundError(f"V {packs_dir} sa nenasli ziadne platne startup .zip archivy.")
    return discovered


def get_pack_source_path(game_dir: pathlib.Path, out_dir: pathlib.Path, rel_zip: str) -> pathlib.Path:
    """Preferuje cistu zalohu v PREKLAD_DATA/backup_packs/, inak zivy archiv v hre."""
    bak = out_dir / "PREKLAD_DATA" / "backup_packs" / pathlib.PurePosixPath(rel_zip)
    if bak.is_file():
        return bak
    return game_dir / pathlib.PurePosixPath(rel_zip)


def get_crc_source_path(game_dir: pathlib.Path, out_dir: pathlib.Path, rel_crc: str) -> pathlib.Path:
    bak = out_dir / "PREKLAD_DATA" / "backup_packs" / pathlib.PurePosixPath(rel_crc)
    if bak.is_file():
        return bak
    return game_dir / pathlib.PurePosixPath(rel_crc)


def build_vfs_ownership(
    packs: Sequence[StartupPack],
    game_dir: pathlib.Path,
    out_dir: pathlib.Path,
    prefer_backup: bool = True,
) -> Tuple[Dict[str, StartupPack], Optional[StartupPack]]:
    """Vysklada VFS poradie: kazdy *localizations.csv a gui/locale.kvp patri najnovsiemu packu."""
    csv_owners: Dict[str, StartupPack] = {}
    locale_owner: Optional[StartupPack] = None
    for pack in packs:
        src_zip = get_pack_source_path(game_dir, out_dir, pack.rel_zip) if prefer_backup else pack.abs_zip
        with zipfile.ZipFile(src_zip, "r") as zf:
            for name in zf.namelist():
                low = name.lower()
                if low.endswith("localizations.csv"):
                    csv_owners[name] = pack
                elif low == "gui/locale.kvp":
                    locale_owner = pack
    return csv_owners, locale_owner


# ---------------------------------------------------------------------------
# Zaloha a obnova
# ---------------------------------------------------------------------------

def ensure_backups(
    packs: Sequence[StartupPack],
    game_dir: pathlib.Path,
    out_dir: pathlib.Path,
) -> pathlib.Path:
    """Bezpecne zalohuje povodne startup .zip a .crc subory (existujuce zalohy neprepise)."""
    backup_root = out_dir / "PREKLAD_DATA" / "backup_packs"
    copied = 0
    for pack in packs:
        dst_zip = backup_root / pathlib.PurePosixPath(pack.rel_zip)
        if not dst_zip.exists():
            dst_zip.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pack.abs_zip, dst_zip)
            copied += 1
        dst_crc = backup_root / pathlib.PurePosixPath(pack.rel_crc)
        if pack.abs_crc.is_file() and not dst_crc.exists():
            dst_crc.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pack.abs_crc, dst_crc)
    if copied > 0:
        print(f"[OK]    Zalohovanych {copied} startup archivov do {backup_root}")
    else:
        print(f"[INFO]  Zaloha v {backup_root} je uz kompletna.")
    return backup_root


def restore_originals(
    game_dir: pathlib.Path,
    out_dir: pathlib.Path,
    user_cfg_path: Optional[pathlib.Path] = None,
) -> None:
    """Obnovi povodne startup archivy zo zalohy PREKLAD_DATA/backup_packs/ a user.cfg."""
    backup_root = out_dir / "PREKLAD_DATA" / "backup_packs"
    if not backup_root.is_dir():
        raise FileNotFoundError(f"Zaloha nebola najdena: {backup_root}")

    restored = 0
    for src in sorted(backup_root.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(backup_root)
        dst = game_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        restored += 1

    print(f"[OK]    Obnovenych {restored} zalohovanych suborov spat do {game_dir}")

    if user_cfg_path is not None:
        bak_cfg = user_cfg_path.with_name(user_cfg_path.name + ".bak_sk")
        if bak_cfg.is_file():
            shutil.copy2(bak_cfg, user_cfg_path)
            print(f"[OK]    Obnoveny povodny user.cfg z {bak_cfg}")


# ---------------------------------------------------------------------------
# Kontrola SDF fontov
# ---------------------------------------------------------------------------

def parse_fnt_codepoints(fnt_bytes: bytes) -> set[int]:
    ids: set[int] = set()
    for line in fnt_bytes.decode("utf-8", errors="replace").splitlines():
        if line.startswith("char id="):
            for part in line.split():
                if part.startswith("id="):
                    try:
                        ids.add(int(part[3:]))
                    except ValueError:
                        pass
                    break
    return ids


def audit_fonts(
    packs: Sequence[StartupPack],
    game_dir: pathlib.Path,
    out_dir: pathlib.Path,
) -> None:
    """Skontroluje pokrytie 40 SK+CZ znakov a typografie v SDF fontoch hry."""
    print("\n=== KONTROLA SDF FONTOV (SK + CZ + TYPOGRAFIA) ===")
    target_zip: Optional[pathlib.Path] = None
    for pack in packs:
        src_zip = get_pack_source_path(game_dir, out_dir, pack.rel_zip)
        with zipfile.ZipFile(src_zip, "r") as zf:
            if "fonts/Exo2_Bold_sdf.fnt" in zf.namelist():
                target_zip = src_zip
                break

    if target_zip is None:
        print("[UPOZORNENIE] Nenajdeny archiv s SDF fontami (fonts/Exo2_Bold_sdf.fnt).")
        return

    with zipfile.ZipFile(target_zip, "r") as zf:
        names = set(zf.namelist())
        for font_name in AUDIT_SDF_FONTS:
            if font_name not in names:
                print(f"  [CHYBA] {font_name} sa v archive nenachadza")
                continue
            ids = parse_fnt_codepoints(zf.read(font_name))
            miss_skcz = "".join(c for c in ALL_SK_CZ_CHARS if ord(c) not in ids)
            miss_typo = "".join(c for c in SLOVAK_TYPO_CHARS if ord(c) not in ids)
            status = "PLNA PODPORA" if not miss_skcz else f"chyba {len(miss_skcz)} znakov ({miss_skcz})"
            typo_note = "OK" if not miss_typo else f"chyba: {miss_typo}"
            print(f"  {font_name:32s} | glyfov: {len(ids):5d} | SK+CZ: {status} | Typografia: {typo_note}")

    print("  [INFO]  orbitron-medium_sdf nema slovenske znaky -> pri importe sa automaticky")
    print("          namapuje na Exo2_Bold_sdf (40/40 SK+CZ) v gui/font_localizations.csv.")


# ---------------------------------------------------------------------------
# EXOR CSV parser / serializator a QA sanitizer
# ---------------------------------------------------------------------------

def parse_exor_csv(raw_bytes: bytes, vfs_path: str) -> ParsedCsv:
    """Parsuje cisty riadkovy CSV format oddeleny ';' bez RFC-4180 escapovania uvodzoviek."""
    crlf_count = raw_bytes.count(b"\r\n")
    lf_count = raw_bytes.count(b"\n")
    eol = "\r\n" if (crlf_count > 0 and crlf_count >= lf_count // 2) else "\n"
    has_trailing_nl = raw_bytes.endswith(b"\n")

    text = raw_bytes.decode("utf-8-sig")
    lines = text.splitlines()
    if not lines:
        return ParsedCsv(vfs_path=vfs_path, eol=eol, has_trailing_nl=has_trailing_nl, header=[], rows=[])

    header = lines[0].split(";")
    corrupted_en = len(header) > 1 and header[1].strip().upper() != "ENGLISH"
    rows = [line.split(";") for line in lines[1:]]
    return ParsedCsv(
        vfs_path=vfs_path,
        eol=eol,
        has_trailing_nl=has_trailing_nl,
        header=header,
        rows=rows,
        corrupted_en_header=corrupted_en,
    )


def serialize_exor_csv(parsed: ParsedCsv) -> bytes:
    """Serializuje CSV naspat do UTF-8 bez BOM s povodnym koncom riadkov."""
    out_lines = [";".join(parsed.header)]
    for row in parsed.rows:
        out_lines.append(";".join(row))
    joined = parsed.eol.join(out_lines)
    if parsed.has_trailing_nl:
        joined += parsed.eol
    return joined.encode("utf-8")


def sanitize_translation(
    orig_line: str,
    trans_line: str,
    extra_exact_tags: Sequence[str] = (),
) -> Tuple[str, List[str], bool]:
    """Ochrani CSV oddelovac ';', premenne ${...} a GUI znacky <style>, <img>.

    Vrati (bezpecny_preklad, zoznam_oprav, ci_sa_vratil_original).
    """
    if not trans_line.strip():
        return orig_line, ["prazdny preklad -> vrateny original"], True
    if trans_line == orig_line:
        return trans_line, [], False

    cur = trans_line
    notes: List[str] = []

    # 1. Ochrana CSV struktury pred surovym ';' a surovym CR/LF
    if ";" in cur:
        cur = cur.replace(";", ",")
        notes.append("nahradeny bodkociarkovy znak ';' -> ','")
    if "\r" in cur or "\n" in cur:
        cur = encode_line(cur)
        notes.append("normalizovane konce riadkov na literal '\\n'")

    # 2. Pokus o bezpecnu opravu chybajuceho koncoveho </style>
    orig_open_styles = STYLE_OPEN_RE.findall(orig_line)
    orig_close_styles = STYLE_CLOSE_RE.findall(orig_line)
    cur_open_styles = STYLE_OPEN_RE.findall(cur)
    cur_close_styles = STYLE_CLOSE_RE.findall(cur)
    if (
        len(cur_open_styles) == len(orig_open_styles)
        and len(cur_close_styles) + 1 == len(orig_close_styles)
        and orig_line.endswith("</style>")
        and not cur.endswith("</style>")
    ):
        cur = cur + "</style>"
        cur_close_styles = STYLE_CLOSE_RE.findall(cur)
        notes.append("doplneny chybajuci koncovy tag </style>")

    # 3. Kontrola multisetov ${...}, <img=...>, <style=...>, </style> a extra tagov
    if Counter(extract_dollar_vars(cur)) != Counter(extract_dollar_vars(orig_line)):
        return orig_line, notes + ["nesedia premenne ${...} -> bezpecny fallback na original"], True

    if Counter(IMG_TAG_RE.findall(cur)) != Counter(IMG_TAG_RE.findall(orig_line)):
        return orig_line, notes + ["nesedia znacky <img=...> -> bezpecny fallback na original"], True

    if Counter(cur_open_styles) != Counter(orig_open_styles) or len(cur_close_styles) != len(orig_close_styles):
        return orig_line, notes + ["nesedia znacky <style=...>/</style> -> bezpecny fallback na original"], True

    for pat in extra_exact_tags:
        if cur.count(pat) != orig_line.count(pat):
            return orig_line, notes + [f"nesedi znacka {pat!r} -> bezpecny fallback na original"], True

    return cur, notes, False


# ---------------------------------------------------------------------------
# Faza 1: Extrakcia + Deduplikacia + Zjednotenie
# ---------------------------------------------------------------------------

def _collect_unique_strings(
    packs: Sequence[StartupPack],
    game_dir: pathlib.Path,
    out_dir: pathlib.Path,
    prefer_backup: bool,
) -> Tuple[List[str], Dict[str, dict], int, List[str]]:
    """Extrahuje unikatne prelozitelne anglicke retazce zo vsetkych VFS *localizations.csv."""
    csv_owners, _ = build_vfs_ownership(packs, game_dir, out_dir, prefer_backup=prefer_backup)

    unique_strings: List[str] = []
    seen_strings: set[str] = set()
    files_meta: Dict[str, dict] = {}
    total_entries = 0
    warnings: List[str] = []

    for vfs_path in sorted(csv_owners):
        pack = csv_owners[vfs_path]
        src_zip = get_pack_source_path(game_dir, out_dir, pack.rel_zip) if prefer_backup else pack.abs_zip
        with zipfile.ZipFile(src_zip, "r") as zf:
            parsed = parse_exor_csv(zf.read(vfs_path), vfs_path)

        if parsed.corrupted_en_header:
            warnings.append(f"{vfs_path} ({pack.rel_zip}): hlavicka ma '{parsed.header[1]}' namiesto 'ENGLISH'")

        if vfs_path in SYSTEM_CSV_FILES:
            files_meta[vfs_path] = {
                "owner_pack": pack.rel_zip,
                "group": pack.group,
                "system": True,
                "rows": len(parsed.rows),
                "entries": 0,
            }
            continue

        file_entries = 0
        key_map: Dict[str, str] = {}
        for row in parsed.rows:
            if len(row) < 2:
                continue
            key = row[0].strip()
            if not key or key == LANG_NAME_KEY:
                continue
            val = row[1]
            if not is_translatable(val):
                continue
            line_val = encode_line(val)
            file_entries += 1
            total_entries += 1
            key_map[key] = line_val
            if line_val not in seen_strings:
                seen_strings.add(line_val)
                unique_strings.append(line_val)

        files_meta[vfs_path] = {
            "owner_pack": pack.rel_zip,
            "group": pack.group,
            "system": False,
            "rows": len(parsed.rows),
            "entries": file_entries,
            "keys": key_map,
        }

    return unique_strings, files_meta, total_entries, warnings


def _print_pack_summary(packs: Sequence[StartupPack]) -> None:
    groups = Counter(p.group for p in packs)
    dlcs = [g for g in groups if g != "base"]
    print(f"[INFO]  Najdenych startup archivov: {len(packs)} (zakladna hra: {groups['base']}, DLC: {len(dlcs)} -> {', '.join(dlcs) if dlcs else 'ziadne'})")
    bad_crc = [p for p in packs if p.crc_valid is False]
    if bad_crc:
        print("[UPOZORNENIE] Nasledujuce archivy maju v povodnej instalacii upraveny .crc (pravdepodobne starsi preklad):")
        for p in bad_crc:
            print(f"              - {p.rel_zip}: {p.crc_note}")


def run_extract(game_dir: pathlib.Path, out_dir: pathlib.Path) -> None:
    t0 = time.perf_counter()
    packs = discover_startup_packs(game_dir)
    _print_pack_summary(packs)

    ensure_backups(packs, game_dir, out_dir)
    audit_fonts(packs, game_dir, out_dir)

    unique_strings, files_meta, total_entries, warnings = _collect_unique_strings(
        packs, game_dir, out_dir, prefer_backup=True
    )

    if warnings:
        print("[UPOZORNENIE] Zistene odchylky v CSV hlavickach (pri importe sa opravia na ENGLISH):")
        for w in warnings:
            print(f"              - {w}")

    txt_payload = ("\n".join(unique_strings) + ("\n" if unique_strings else "")).encode("utf-8")
    orig_path = out_dir / "ORIGINAL.TXT"
    trans_path = out_dir / "PREKLAD.TXT"
    write_atomic_bytes(orig_path, txt_payload)
    write_atomic_bytes(trans_path, txt_payload)

    map_path = out_dir / "PREKLAD_DATA" / "extraction_map.json"
    map_data = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "game_dir": str(game_dir),
        "total_entries": total_entries,
        "unique_strings": len(unique_strings),
        "duplicates_saved": total_entries - len(unique_strings),
        "packs": [p.rel_zip for p in packs],
        "files": files_meta,
    }
    write_atomic_bytes(map_path, json.dumps(map_data, ensure_ascii=False, indent=2).encode("utf-8"))

    dt = time.perf_counter() - t0
    print(f"\n[OK] Extrakcia dokoncena za {dt:.2f} s.")
    print(f"     Spracovanych CSV suborov: {len(files_meta)} (z toho {sum(1 for m in files_meta.values() if not m['system'])} prelozitelnych)")
    print(f"     Celkovy pocet zaznamov:   {total_entries}")
    print(f"     Unikatnych riadkov:       {len(unique_strings)}")
    print(f"     Deduplikaciou usetrenych: {total_entries - len(unique_strings)} duplicit")
    print(f"     Vystupne subory:          {orig_path}")
    print(f"                               {trans_path}")
    print("\nDalsi krok: Prelozte subor PREKLAD.TXT (zachovajte pocet riadkov, ${...} a <...> znacky)")
    print("            a nasledne spustite nastroj znova pre import a tvorbu balickov.")


# ---------------------------------------------------------------------------
# Aktualizacia pre buduce patche a nove DLC (--update)
# ---------------------------------------------------------------------------

def run_update(game_dir: pathlib.Path, out_dir: pathlib.Path) -> None:
    """Vyhlada nove texty z novych patchov/DLC, zachova existujuce preklady a zapise NOVE_TEXTY.TXT."""
    t0 = time.perf_counter()
    orig_path = out_dir / "ORIGINAL.TXT"
    trans_path = out_dir / "PREKLAD.TXT"
    if not orig_path.is_file() or not trans_path.is_file():
        raise FileNotFoundError(
            "Pre rezim --update musia existovat ORIGINAL.TXT aj PREKLAD.TXT. Najprv spustite extrakciu."
        )

    old_orig = orig_path.read_text(encoding="utf-8-sig").splitlines()
    old_trans = trans_path.read_text(encoding="utf-8-sig").splitlines()
    if len(old_orig) != len(old_trans):
        raise ValueError(
            f"Pocet riadkov v ORIGINAL.TXT ({len(old_orig)}) nesedi s PREKLAD.TXT ({len(old_trans)})!"
        )

    packs = discover_startup_packs(game_dir)
    _print_pack_summary(packs)
    ensure_backups(packs, game_dir, out_dir)

    # Aktualny stav vsetkych prelozitelnych retazcov (stlpec 1 je vzdy cisty zdrojovy text)
    live_unique, files_meta, total_entries, _ = _collect_unique_strings(
        packs, game_dir, out_dir, prefer_backup=False
    )

    old_orig_set = set(old_orig)
    new_strings = [s for s in live_unique if s not in old_orig_set]

    if not new_strings:
        print("\n[OK] Ziadne nove texty neboli najdene. Vase ORIGINAL.TXT a PREKLAD.TXT su aktualne.")
        return

    updated_orig = old_orig + new_strings
    updated_trans = old_trans + new_strings

    write_atomic_bytes(orig_path, ("\n".join(updated_orig) + "\n").encode("utf-8"))
    write_atomic_bytes(trans_path, ("\n".join(updated_trans) + "\n").encode("utf-8"))

    start_line = len(old_orig) + 1
    new_report_lines = [f"{start_line + idx}\t{txt}" for idx, txt in enumerate(new_strings)]
    new_texts_path = out_dir / "NOVE_TEXTY.TXT"
    write_atomic_bytes(new_texts_path, ("\n".join(new_report_lines) + "\n").encode("utf-8"))

    map_path = out_dir / "PREKLAD_DATA" / "extraction_map.json"
    map_data = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "game_dir": str(game_dir),
        "total_entries": total_entries,
        "unique_strings": len(updated_orig),
        "duplicates_saved": total_entries - len(live_unique),
        "packs": [p.rel_zip for p in packs],
        "files": files_meta,
    }
    write_atomic_bytes(map_path, json.dumps(map_data, ensure_ascii=False, indent=2).encode("utf-8"))

    dt = time.perf_counter() - t0
    print(f"\n[OK] Aktualizacia dokoncena za {dt:.2f} s.")
    print(f"     Zachovanych existujucich riadkov: {len(old_orig)}")
    print(f"     Pridanych novych textov:          {len(new_strings)}")
    print(f"     Zoznam novych textov:             {new_texts_path}")


# ---------------------------------------------------------------------------
# Upravovanie locale.kvp, user.cfg a .crc suborov
# ---------------------------------------------------------------------------

def update_locale_kvp(raw_bytes: bytes, lang_col: str, lang_locale: str) -> bytes:
    """Prida blok pre novy jazyk (napr. SLOVAK { sk }) do gui/locale.kvp ak chyba."""
    crlf_count = raw_bytes.count(b"\r\n")
    lf_count = raw_bytes.count(b"\n")
    eol = "\r\n" if crlf_count >= lf_count // 2 else "\n"

    text = raw_bytes.decode("utf-8-sig")
    if re.search(rf"^\s*{re.escape(lang_col)}\b", text, re.MULTILINE | re.IGNORECASE):
        return raw_bytes

    stripped = text.rstrip("\r\n")
    addition = f"{eol}{lang_col}{eol}{{{eol}\t{lang_locale}{eol}}}{eol}"
    return (stripped + addition).encode("utf-8")


def build_crc_content(
    rel_zip: str,
    new_zip_bytes: bytes,
    orig_crc_bytes: Optional[bytes] = None,
) -> bytes:
    """Vygeneruje presny obsah .crc suboru so zachovanim hlavicky EC00."""
    header_line = "EC00 58439"
    eol = "\r\n"
    if orig_crc_bytes:
        eol = "\r\n" if b"\r\n" in orig_crc_bytes else "\n"
        first = orig_crc_bytes.decode("utf-8", errors="replace").splitlines()[0].strip()
        if first.startswith("EC00"):
            header_line = first

    lines = [
        header_line,
        f"{crc32_hex(new_zip_bytes)} {rel_zip}",
    ]
    # Citaj CRC clenov priamo z vytvoreneho zipu
    import io
    with zipfile.ZipFile(io.BytesIO(new_zip_bytes), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            lines.append(f"{info.CRC:08x} {info.filename}")
    return (eol.join(lines) + eol).encode("utf-8")


def repack_zip_with_replacements(
    src_zip: pathlib.Path,
    dst_zip: pathlib.Path,
    replacements: Dict[str, bytes],
) -> bytes:
    """Prepise cielovy .zip so zachovanim povodnych poloziek, kompresie a atributov."""
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(src_zip, "r") as src_zf, zipfile.ZipFile(buf, "w", allowZip64=True) as dst_zf:
        for info in src_zf.infolist():
            new_info = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            new_info.create_system = info.create_system
            if info.filename in replacements:
                dst_zf.writestr(new_info, replacements[info.filename])
            else:
                dst_zf.writestr(new_info, src_zf.read(info.filename))
    new_bytes = buf.getvalue()
    write_atomic_bytes(dst_zip, new_bytes)
    return new_bytes


def update_user_cfg(user_cfg_path: pathlib.Path, lang_col: str) -> str:
    """Vynuti nacitanie noveho jazyka v user.cfg (so zalohou user.cfg.bak_sk)."""
    if not user_cfg_path.is_file():
        user_cfg_path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic_bytes(user_cfg_path, f'set languages "{lang_col}"\r\n'.encode("utf-8"))
        return f"vytvoreny novy {user_cfg_path} s set languages \"{lang_col}\""

    bak_path = user_cfg_path.with_name(user_cfg_path.name + ".bak_sk")
    if not bak_path.exists():
        shutil.copy2(user_cfg_path, bak_path)

    raw = user_cfg_path.read_bytes()
    eol = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8-sig", errors="replace")
    target_line = f'set languages "{lang_col}"'

    if USER_CFG_LANG_RE.search(text):
        new_text = USER_CFG_LANG_RE.sub(target_line, text)
    else:
        stripped = text.rstrip("\r\n")
        new_text = (stripped + eol + target_line + eol) if stripped else (target_line + eol)

    write_atomic_bytes(user_cfg_path, new_text.encode("utf-8"))
    return f"aktualizovany {user_cfg_path} -> {target_line}"


# ---------------------------------------------------------------------------
# Generovanie komunitnych balickov v DIST/
# ---------------------------------------------------------------------------

def _build_community_ps1(lang_col: str) -> str:
    """Vygeneruje cisty PowerShell 5.1 skript na instalaciu/odinstalaciu SK balicka."""
    return r'''param(
    [Parameter(Mandatory=$true)][string]$GameDir,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Get-Crc32Hex([byte[]]$Bytes) {
    if (-not ([System.Management.Automation.PSTypeName]'FlegoCrc32').Type) {
        Add-Type -TypeDefinition @"
using System;
public static class FlegoCrc32 {
    private static readonly uint[] Table = BuildTable();
    private static uint[] BuildTable() {
        var t = new uint[256];
        for (uint i = 0; i < 256; i++) {
            uint c = i;
            for (int k = 0; k < 8; k++) {
                c = ((c & 1) != 0) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
            }
            t[i] = c;
        }
        return t;
    }
    public static string ComputeHex(byte[] data) {
        uint crc = 0xFFFFFFFFu;
        for (int i = 0; i < data.Length; i++) {
            crc = Table[(crc ^ data[i]) & 0xFF] ^ (crc >> 8);
        }
        return (crc ^ 0xFFFFFFFFu).ToString("x8");
    }
}
"@
    }
    return [FlegoCrc32]::ComputeHex($Bytes)
}

function Get-UserCfgPath {
    $docs = [Environment]::GetFolderPath("MyDocuments")
    return Join-Path $docs "The Riftbreaker\user_config\user.cfg"
}

function Set-UserCfgLanguage([string]$LangName) {
    $cfgPath = Get-UserCfgPath
    $cfgDir = Split-Path -Parent $cfgPath
    if (-not (Test-Path $cfgDir)) {
        New-Item -ItemType Directory -Path $cfgDir -Force | Out-Null
    }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    if (Test-Path $cfgPath) {
        $bak = "$cfgPath.bak_sk"
        if (-not (Test-Path $bak)) {
            Copy-Item -LiteralPath $cfgPath -Destination $bak -Force
        }
        $content = [System.IO.File]::ReadAllText($cfgPath, [System.Text.Encoding]::UTF8)
        $line = 'set languages "' + $LangName + '"'
        if ($content -match '(?im)^\s*set\s+languages\s+.*$') {
            $newContent = [System.Text.RegularExpressions.Regex]::Replace($content, '(?im)^\s*set\s+languages\s+.*$', $line)
        } else {
            $eol = "`r`n"
            $trimmed = $content.TrimEnd("`r", "`n")
            if ($trimmed.Length -gt 0) {
                $newContent = $trimmed + $eol + $line + $eol
            } else {
                $newContent = $line + $eol
            }
        }
        [System.IO.File]::WriteAllText($cfgPath, $newContent, $utf8NoBom)
    } else {
        [System.IO.File]::WriteAllText($cfgPath, ('set languages "' + $LangName + '"' + "`r`n"), $utf8NoBom)
    }
}

$GameRoot = (Resolve-Path -LiteralPath $GameDir).Path
$DataDir = Join-Path $PSScriptRoot "gui"
$BackupDir = Join-Path $GameRoot "PREKLAD_SK_BACKUP"
$PacksDir = Join-Path $GameRoot "packs"

if (-not (Test-Path $PacksDir)) {
    throw "V priecinku '$GameRoot' sa nenachadza podpriecinok 'packs'. Nakopirujte instalator priamo do korena hry The Riftbreaker."
}

if ($Uninstall) {
    if (-not (Test-Path $BackupDir)) {
        throw "Zaloha '$BackupDir' neexistuje. Nie je co odinstalovat."
    }
    $restored = 0
    Get-ChildItem -Path $BackupDir -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($BackupDir.Length).TrimStart('\', '/')
        $dst = Join-Path $GameRoot $rel
        $dstParent = Split-Path -Parent $dst
        if (-not (Test-Path $dstParent)) {
            New-Item -ItemType Directory -Path $dstParent -Force | Out-Null
        }
        Copy-Item -LiteralPath $_.FullName -Destination $dst -Force
        $restored++
    }
    $cfgPath = Get-UserCfgPath
    $cfgBak = "$cfgPath.bak_sk"
    if (Test-Path $cfgBak) {
        Copy-Item -LiteralPath $cfgBak -Destination $cfgPath -Force
    }
    Write-Host "[OK] Obnovenych $restored povodnych suborov a nastavenie user.cfg."
    exit 0
}

# Zbierka vsetkych lokalizacnych suborov z balicka (relativne VFS cesty s '/')
$PayloadMap = @{}
Get-ChildItem -Path $DataDir -Recurse -File | ForEach-Object {
    $rel = $_.FullName.Substring($PSScriptRoot.Length).TrimStart('\', '/').Replace('\', '/')
    $PayloadMap[$rel] = [System.IO.File]::ReadAllBytes($_.FullName)
}

# Najdi vsetky platne startup .zip archivy (respektuje valid_package_list.txt)
function Get-ValidSet([string]$ListPath) {
    if (-not (Test-Path $ListPath)) { return $null }
    $set = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    Get-Content -LiteralPath $ListPath | ForEach-Object {
        $s = $_.Trim().Replace('\', '/')
        if ($s) { [void]$set.Add($s) }
    }
    return $set
}

$StartupZips = @()
$baseValid = Get-ValidSet (Join-Path $PacksDir "valid_package_list.txt")
$baseStartup = Join-Path $PacksDir "startup"
if (Test-Path $baseStartup) {
    Get-ChildItem -Path $baseStartup -Filter "*startup*.zip" | Sort-Object Name | ForEach-Object {
        $rel = $_.FullName.Substring($GameRoot.Length).TrimStart('\', '/').Replace('\', '/')
        if (($null -eq $baseValid) -or $baseValid.Contains($rel)) {
            $StartupZips += $_
        }
    }
}

Get-ChildItem -Path $PacksDir -Directory | Sort-Object Name | ForEach-Object {
    if ($_.Name -ieq "startup" -or $_.Name -ieq "engine") { return }
    $dlcValid = Get-ValidSet (Join-Path $_.FullName "valid_package_list.txt")
    $dlcStartup = Join-Path $_.FullName "startup"
    if (Test-Path $dlcStartup) {
        Get-ChildItem -Path $dlcStartup -Filter "*startup*.zip" | Sort-Object Name | ForEach-Object {
            $rel = $_.FullName.Substring($GameRoot.Length).TrimStart('\', '/').Replace('\', '/')
            if (($null -eq $dlcValid) -or $dlcValid.Contains($rel)) {
                $StartupZips += $_
            }
        }
    }
}

$patchedCount = 0
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

foreach ($zipFile in $StartupZips) {
    $relZip = $zipFile.FullName.Substring($GameRoot.Length).TrimStart('\', '/').Replace('\', '/')
    $crcPath = [System.IO.Path]::ChangeExtension($zipFile.FullName, ".crc")
    $relCrc = [System.IO.Path]::ChangeExtension($relZip, ".crc")

    # Zisti, ci tento zip obsahuje niektoru z aktualizovanych poloziek
    $needsPatch = $false
    $srcArchive = [System.IO.Compression.ZipFile]::OpenRead($zipFile.FullName)
    try {
        foreach ($entry in $srcArchive.Entries) {
            if ($PayloadMap.ContainsKey($entry.FullName)) {
                $needsPatch = $true
                break
            }
        }
    } finally {
        $srcArchive.Dispose()
    }
    if (-not $needsPatch) { continue }

    # Zalohuj povodne .zip + .crc (raz)
    $bakZip = Join-Path $BackupDir ($relZip.Replace('/', '\'))
    if (-not (Test-Path $bakZip)) {
        $bakParent = Split-Path -Parent $bakZip
        if (-not (Test-Path $bakParent)) { New-Item -ItemType Directory -Path $bakParent -Force | Out-Null }
        Copy-Item -LiteralPath $zipFile.FullName -Destination $bakZip -Force
    }
    $bakCrc = Join-Path $BackupDir ($relCrc.Replace('/', '\'))
    if ((Test-Path $crcPath) -and (-not (Test-Path $bakCrc))) {
        $bakParent = Split-Path -Parent $bakCrc
        if (-not (Test-Path $bakParent)) { New-Item -ItemType Directory -Path $bakParent -Force | Out-Null }
        Copy-Item -LiteralPath $crcPath -Destination $bakCrc -Force
    }

    # Citaj vzdy z cistej zalohy ak existuje
    $readZipPath = if (Test-Path $bakZip) { $bakZip } else { $zipFile.FullName }
    $tmpZip = "$($zipFile.FullName).tmp"
    if (Test-Path $tmpZip) { Remove-Item -LiteralPath $tmpZip -Force }

    $memberCrcs = New-Object 'System.Collections.Generic.List[string]'
    $inZip = [System.IO.Compression.ZipFile]::OpenRead($readZipPath)
    $outZip = [System.IO.Compression.ZipFile]::Open($tmpZip, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($entry in $inZip.Entries) {
            $newEntry = $outZip.CreateEntry($entry.FullName, [System.IO.Compression.CompressionLevel]::Optimal)
            $newEntry.LastWriteTime = $entry.LastWriteTime
            if ($entry.FullName.EndsWith("/")) {
                continue
            }
            if ($PayloadMap.ContainsKey($entry.FullName)) {
                $bytes = $PayloadMap[$entry.FullName]
            } else {
                $ms = New-Object System.IO.MemoryStream
                $es = $entry.Open()
                try { $es.CopyTo($ms) } finally { $es.Dispose() }
                $bytes = $ms.ToArray()
                $ms.Dispose()
            }
            $ws = $newEntry.Open()
            try { $ws.Write($bytes, 0, $bytes.Length) } finally { $ws.Dispose() }
            $mcrc = Get-Crc32Hex $bytes
            $memberCrcs.Add("$mcrc $($entry.FullName)")
        }
    } finally {
        $outZip.Dispose()
        $inZip.Dispose()
    }

    Move-Item -LiteralPath $tmpZip -Destination $zipFile.FullName -Force

    # Aktualizuj .crc subor
    $zipBytes = [System.IO.File]::ReadAllBytes($zipFile.FullName)
    $zipCrc = Get-Crc32Hex $zipBytes
    $ecHeader = "EC00 58439"
    $srcCrcForHeader = if (Test-Path $bakCrc) { $bakCrc } elseif (Test-Path $crcPath) { $crcPath } else { $null }
    if ($srcCrcForHeader) {
        $firstLine = (Get-Content -LiteralPath $srcCrcForHeader -TotalCount 1).Trim()
        if ($firstLine -match '^EC00\s+') { $ecHeader = $firstLine }
    }
    $crcLines = New-Object 'System.Collections.Generic.List[string]'
    $crcLines.Add($ecHeader)
    $crcLines.Add("$zipCrc $relZip")
    foreach ($mc in $memberCrcs) { $crcLines.Add($mc) }
    [System.IO.File]::WriteAllText($crcPath, (($crcLines -join "`r`n") + "`r`n"), $utf8NoBom)

    Write-Host "[OK] Patchnuty archiv: $relZip"
    $patchedCount++
}

Set-UserCfgLanguage -LangName "__LANG_COL__"
Write-Host ""
Write-Host "[HOTOVO] Slovencina uspesne nainstalovana (upravenych archivov: $patchedCount)."
Write-Host "         V user.cfg bolo nastavene: set languages `"__LANG_COL__`""
'''.replace("__LANG_COL__", lang_col)


def _build_community_texts(
    lang_col: str,
    lang_display: str,
    total_unique: int,
    translated_count: int,
    patched_packs_count: int,
) -> Tuple[str, str, str, str, str]:
    install_bat = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'title The Riftbreaker - Instalacia slovenciny (Flego)\r\n'
        'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0PREKLAD_SK_DATA\\patch_riftbreaker_sk.ps1" -GameDir "%~dp0."\r\n'
        "echo.\r\n"
        "pause\r\n"
    )
    uninstall_bat = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'title The Riftbreaker - Odinstalacia slovenciny (Flego)\r\n'
        'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0PREKLAD_SK_DATA\\patch_riftbreaker_sk.ps1" -GameDir "%~dp0." -Uninstall\r\n'
        "echo.\r\n"
        "pause\r\n"
    )
    mod_cfg_bat = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f'title Nastavenie jazyka {lang_display} ({lang_col}) - The Riftbreaker\r\n'
        'powershell -NoProfile -ExecutionPolicy Bypass -Command "'
        "$p = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'The Riftbreaker\\user_config\\user.cfg'; "
        "$d = Split-Path -Parent $p; "
        "if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }; "
        "$u = New-Object System.Text.UTF8Encoding($false); "
        f"$line = 'set languages \"{lang_col}\"'; "
        "if (Test-Path $p) { "
        "$b = $p + '.bak_sk'; if (-not (Test-Path $b)) { Copy-Item -LiteralPath $p -Destination $b -Force }; "
        "$c = [IO.File]::ReadAllText($p, [Text.Encoding]::UTF8); "
        "if ($c -match '(?im)^\\s*set\\s+languages\\s+.*$') { $nc = [regex]::Replace($c, '(?im)^\\s*set\\s+languages\\s+.*$', $line) } "
        "else { $nc = $c.TrimEnd(\"`r\",\"`n\") + \"`r`n\" + $line + \"`r`n\" }; "
        "[IO.File]::WriteAllText($p, $nc, $u) "
        "} else { [IO.File]::WriteAllText($p, ($line + \"`r`n\"), $u) }; "
        f"Write-Host '[OK] V user.cfg nastaveny jazyk: {lang_col}'; "
        '"\r\n'
        "pause\r\n"
    )
    readme_main = f"""====================================================================
The Riftbreaker - Slovenska lokalizacia ({lang_display})
Autor nastroja: Flego
====================================================================
Prelozenych unikatnych retazcov: {translated_count} / {total_unique}
Pripravenych startup archivov:    {patched_packs_count}
Novy jazykovy stlpec v hre:       {lang_col} ({lang_display})

INSTALACIA (1 klik):
1. Rozbalte cely obsah tohto ZIP archivu priamo do priecinka hry
   (tam, kde sa nachadza priecinok 'packs' a 'bin').
2. Spustite subor INSTALACIA_SK.bat.
   - Automaticky zalohuje povodne startup archivy do PREKLAD_SK_BACKUP\\
   - Doplni slovensky stlpec do lokalizacnych suborov a prepocita .crc
   - Nastavi set languages "{lang_col}" v Documents\\The Riftbreaker\\user_config\\user.cfg

ODINSTALACIA:
- Spustite subor ODINSTALACIA_SK.bat (obnovi zalohu aj user.cfg).
"""
    readme_mod = f"""====================================================================
The Riftbreaker - Slovenska lokalizacia (MOD balicek)
Autor nastroja: Flego
====================================================================
Prelozenych unikatnych retazcov: {translated_count} / {total_unique}
Novy jazykovy stlpec v hre:       {lang_col} ({lang_display})

POUZITIE V PRIECINKU mods\\:
1. Vytvorte priecinok <Priecinok hry>\\mods\\ (ak neexistuje).
2. Nerozbaleny subor TheRiftbreaker_SK_Preklad.zip nakopirujte do mods\\.
3. Spustite NASTAV_JAZYK_SK.bat (alebo v Documents\\The Riftbreaker\\user_config\\user.cfg
   nastavte riadok: set languages "{lang_col}").
"""
    return install_bat, uninstall_bat, mod_cfg_bat, readme_main, readme_mod


# ---------------------------------------------------------------------------
# Faza 2: Import prekladu, QA, prebalenie packov, user.cfg a DIST balicky
# ---------------------------------------------------------------------------

def run_import(
    game_dir: pathlib.Path,
    out_dir: pathlib.Path,
    user_cfg_path: Optional[pathlib.Path],
    lang_col: str = DEFAULT_LANG_COL,
    lang_display: str = DEFAULT_LANG_DISPLAY,
    lang_locale: str = DEFAULT_LANG_LOCALE,
    autofix_tags: bool = True,
    tags_json_paths: Sequence[pathlib.Path] = (),
) -> None:
    t0 = time.perf_counter()
    orig_path = out_dir / "ORIGINAL.TXT"
    trans_path = out_dir / "PREKLAD.TXT"
    if not orig_path.is_file() or not trans_path.is_file():
        raise FileNotFoundError("Chyba ORIGINAL.TXT alebo PREKLAD.TXT. Najprv spustite extrakciu.")

    orig_lines = orig_path.read_text(encoding="utf-8-sig").splitlines()
    trans_lines = trans_path.read_text(encoding="utf-8-sig").splitlines()
    if len(orig_lines) != len(trans_lines):
        raise ValueError(
            f"Pocet riadkov nesedi! ORIGINAL.TXT={len(orig_lines)}, PREKLAD.TXT={len(trans_lines)}.\n"
            "Opravte pocet riadkov v PREKLAD.TXT tak, aby presne sedel s ORIGINAL.TXT."
        )

    packs = discover_startup_packs(game_dir)
    _print_pack_summary(packs)
    ensure_backups(packs, game_dir, out_dir)

    extra_tags, loaded_tag_files = load_custom_tags_json(tags_json_paths)
    if loaded_tag_files:
        print(f"[INFO]  Nacitanych {len(extra_tags)} extra znaciek z: {', '.join(str(p) for p in loaded_tag_files)}")

    # 1. QA a zostavenie mapy original -> preklad
    orig_to_trans: Dict[str, str] = {}
    translated_count = 0
    qa_fixes = 0
    qa_fallbacks = 0
    qa_report_lines: List[str] = []

    for idx, (orig, trans) in enumerate(zip(orig_lines, trans_lines), 1):
        if trans != orig:
            translated_count += 1
        if autofix_tags:
            safe, notes, is_fallback = sanitize_translation(orig, trans, extra_exact_tags=extra_tags)
            if notes:
                if is_fallback:
                    qa_fallbacks += 1
                    qa_report_lines.append(f"[FALLBACK] Riadok {idx}: {'; '.join(notes)}\n  ORIG:  {orig}\n  TRANS: {trans}")
                else:
                    qa_fixes += 1
                    qa_report_lines.append(f"[OPRAVA]   Riadok {idx}: {'; '.join(notes)}\n  ORIG:  {orig}\n  NEW:   {safe}")
            orig_to_trans[orig] = safe
        else:
            orig_to_trans[orig] = trans if trans.strip() else orig

    if qa_report_lines:
        qa_path = out_dir / "PREKLAD_DATA" / "qa_report.txt"
        write_atomic_bytes(qa_path, ("\n".join(qa_report_lines) + "\n").encode("utf-8"))
        print(f"[QA]    Automaticke opravy: {qa_fixes}, bezpecny fallback: {qa_fallbacks} -> {qa_path}")
    else:
        print("[QA]    Vsetky prelozene znacky (${...}, <style>, <img>) a oddelovace su v poriadku.")

    # 2. Uprava VFS *localizations.csv a gui/locale.kvp zo zalohovanych cistych packov
    csv_owners, locale_owner = build_vfs_ownership(packs, game_dir, out_dir, prefer_backup=True)

    # Zoskupime upravy podla cieloveho startup packu
    pack_replacements: Dict[str, Dict[str, bytes]] = {}
    all_patched_vfs: Dict[str, bytes] = {}
    written_rows_translated = 0

    for vfs_path, pack in sorted(csv_owners.items()):
        src_zip = get_pack_source_path(game_dir, out_dir, pack.rel_zip)
        with zipfile.ZipFile(src_zip, "r") as zf:
            parsed = parse_exor_csv(zf.read(vfs_path), vfs_path)

        if not parsed.header:
            continue

        # Oprava pripadnej poskodenej hlavicky col 1
        if parsed.corrupted_en_header and len(parsed.header) > 1:
            parsed.header[1] = "ENGLISH"

        # Pridaj alebo najdi stlpec SLOVAK
        upper_cols = [c.strip().upper() for c in parsed.header]
        if lang_col.upper() in upper_cols:
            sk_col_idx = upper_cols.index(lang_col.upper())
            parsed.header[sk_col_idx] = lang_col
        else:
            parsed.header.append(lang_col)
            sk_col_idx = len(parsed.header) - 1

        target_width = len(parsed.header)
        new_rows: List[List[str]] = []

        for row in parsed.rows:
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            r = list(row)
            while len(r) < target_width:
                r.append("")

            key = r[0].strip()
            src_val = r[1] if len(r) > 1 else ""

            if vfs_path == "gui/font_localizations.csv":
                if key == "orbitron-medium_sdf":
                    r[sk_col_idx] = "Exo2_Bold_sdf"
                elif key == "Exo2_Bold_sdf":
                    r[sk_col_idx] = ""
                else:
                    r[sk_col_idx] = ""
            elif vfs_path == "gui/version_localizations.csv":
                r[sk_col_idx] = ""
            elif vfs_path == "gui/variables_localizations.csv":
                r[sk_col_idx] = src_val
            elif key == LANG_NAME_KEY:
                r[sk_col_idx] = lang_display
            elif key and is_translatable(src_val):
                enc = encode_line(src_val)
                tr = orig_to_trans.get(enc, enc)
                r[sk_col_idx] = tr
                if tr != enc:
                    written_rows_translated += 1
            else:
                r[sk_col_idx] = ""

            new_rows.append(r)

        parsed.rows = new_rows
        blob = serialize_exor_csv(parsed)
        pack_replacements.setdefault(pack.rel_zip, {})[vfs_path] = blob
        all_patched_vfs[vfs_path] = blob

    # gui/locale.kvp
    if locale_owner is not None:
        src_zip = get_pack_source_path(game_dir, out_dir, locale_owner.rel_zip)
        with zipfile.ZipFile(src_zip, "r") as zf:
            orig_kvp = zf.read("gui/locale.kvp")
        new_kvp = update_locale_kvp(orig_kvp, lang_col, lang_locale)
        pack_replacements.setdefault(locale_owner.rel_zip, {})["gui/locale.kvp"] = new_kvp
        all_patched_vfs["gui/locale.kvp"] = new_kvp

    # 3. Prebalenie zasiahnutych startup archivov + prepocet .crc
    pack_by_rel = {p.rel_zip: p for p in packs}
    patched_packs_count = 0
    for rel_zip, repl_map in sorted(pack_replacements.items()):
        pack = pack_by_rel[rel_zip]
        src_zip = get_pack_source_path(game_dir, out_dir, rel_zip)
        src_crc = get_crc_source_path(game_dir, out_dir, pack.rel_crc)
        orig_crc_bytes = src_crc.read_bytes() if src_crc.is_file() else None

        new_zip_bytes = repack_zip_with_replacements(src_zip, pack.abs_zip, repl_map)
        new_crc_bytes = build_crc_content(rel_zip, new_zip_bytes, orig_crc_bytes)
        write_atomic_bytes(pack.abs_crc, new_crc_bytes)
        patched_packs_count += 1
        print(f"[OK]    Prebaleny {rel_zip} ({len(repl_map)} suborov, CRC={crc32_hex(new_zip_bytes)})")

    # 4. Aktualizacia user.cfg
    cfg_status = "preskocene (--no-user-cfg)"
    if user_cfg_path is not None:
        cfg_status = update_user_cfg(user_cfg_path, lang_col)
        print(f"[OK]    {cfg_status}")

    # 5. Komunitne balicky v DIST/
    dist_dir = out_dir / "DIST"
    dist_dir.mkdir(parents=True, exist_ok=True)
    install_bat, uninstall_bat, mod_cfg_bat, readme_main, readme_mod = _build_community_texts(
        lang_col=lang_col,
        lang_display=lang_display,
        total_unique=len(orig_lines),
        translated_count=translated_count,
        patched_packs_count=patched_packs_count,
    )

    main_zip_path = dist_dir / "TheRiftbreaker_SK_Preklad.zip"
    ps1_content = _build_community_ps1(lang_col).replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")
    manifest = {
        "name": f"The Riftbreaker - {lang_display}",
        "language_column": lang_col,
        "language_display": lang_display,
        "locale_code": lang_locale,
        "unique_strings": len(orig_lines),
        "translated_strings": translated_count,
        "files": sorted(all_patched_vfs.keys()),
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    with zipfile.ZipFile(main_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as dzf:
        for vfs_path, blob in sorted(all_patched_vfs.items()):
            dzf.writestr(f"PREKLAD_SK_DATA/{vfs_path}", blob)
        dzf.writestr("PREKLAD_SK_DATA/patch_riftbreaker_sk.ps1", ps1_content)
        dzf.writestr("PREKLAD_SK_DATA/manifest_sk.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        dzf.writestr("INSTALACIA_SK.bat", install_bat.encode("utf-8"))
        dzf.writestr("ODINSTALACIA_SK.bat", uninstall_bat.encode("utf-8"))
        dzf.writestr("PRECITAJ_MA_SK.txt", readme_main.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))

    # Mod .zip pre mods/
    import io
    inner_mod_buf = io.BytesIO()
    with zipfile.ZipFile(inner_mod_buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as izf:
        for vfs_path, blob in sorted(all_patched_vfs.items()):
            izf.writestr(vfs_path, blob)

    mod_zip_path = dist_dir / "TheRiftbreaker_SK_Preklad_MOD.zip"
    with zipfile.ZipFile(mod_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as mzf:
        mzf.writestr("TheRiftbreaker_SK_Preklad.zip", inner_mod_buf.getvalue())
        mzf.writestr("NASTAV_JAZYK_SK.bat", mod_cfg_bat.encode("utf-8"))
        mzf.writestr("PRECITAJ_MA_MOD_SK.txt", readme_mod.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))

    dt = time.perf_counter() - t0
    print(f"\n[OK] Import a tvorba balickov dokoncena za {dt:.2f} s.")
    print(f"     Prelozenych unikatov:    {translated_count} / {len(orig_lines)}")
    print(f"     Zapisanych prekladov:    {written_rows_translated} vyskytov (po deduplikacii)")
    print(f"     Upravenych packov:       {patched_packs_count}")
    print(f"     user.cfg:                {cfg_status}")
    print(f"     Balicek (INSTALATOR):    {main_zip_path} ({main_zip_path.stat().st_size / (1024 * 1024):.2f} MB)")
    print(f"     Balicek (MODS):          {mod_zip_path} ({mod_zip_path.stat().st_size / (1024 * 1024):.2f} MB)")


# ---------------------------------------------------------------------------
# Nedestruktivny Self-Test
# ---------------------------------------------------------------------------

def run_self_test(game_dir: pathlib.Path) -> None:
    print("\n=== SELF-TEST FORMATOV, FONTOV A SANITIZERA ===")
    packs = discover_startup_packs(game_dir)
    _print_pack_summary(packs)

    # 1. Overenie fontov
    has_exo2 = False
    for p in packs:
        with zipfile.ZipFile(p.abs_zip, "r") as zf:
            if "fonts/Exo2_Bold_sdf.fnt" in zf.namelist():
                ids = parse_fnt_codepoints(zf.read("fonts/Exo2_Bold_sdf.fnt"))
                miss = [c for c in ALL_SK_CZ_CHARS if ord(c) not in ids]
                assert not miss, f"Exo2_Bold_sdf chyba: {miss}"
                has_exo2 = True
                break
    assert has_exo2, "Exo2_Bold_sdf.fnt nebol najdeny v packs/"
    print("[PASS] Exo2_Bold_sdf.fnt obsahuje 40/40 SK+CZ znakov")

    # 2. Exact round-trip na vsetkych VFS *localizations.csv
    csv_owners, locale_owner = build_vfs_ownership(packs, game_dir, game_dir, prefer_backup=False)
    assert len(csv_owners) >= 20, f"Prilis malo najdenych CSV: {len(csv_owners)}"
    for vfs_path, pack in sorted(csv_owners.items()):
        with zipfile.ZipFile(pack.abs_zip, "r") as zf:
            raw = zf.read(vfs_path)
        parsed = parse_exor_csv(raw, vfs_path)
        rebuilt = serialize_exor_csv(parsed)
        if raw.startswith(b"\xef\xbb\xbf"):
            raw_nobom = raw[3:]
        else:
            raw_nobom = raw
        assert rebuilt == raw_nobom, f"CSV round-trip zlyhal pre {vfs_path}"
    print(f"[PASS] {len(csv_owners)}/{len(csv_owners)} VFS *localizations.csv presny byte-for-byte round-trip")

    # 3. Overenie locale.kvp update
    assert locale_owner is not None, "gui/locale.kvp nebol najdeny"
    with zipfile.ZipFile(locale_owner.abs_zip, "r") as zf:
        kvp_raw = zf.read("gui/locale.kvp")
    kvp_new = update_locale_kvp(kvp_raw, DEFAULT_LANG_COL, DEFAULT_LANG_LOCALE)
    assert b"SLOVAK" in kvp_new and b"\tsk" in kvp_new, "locale.kvp update zlyhal"
    assert update_locale_kvp(kvp_new, DEFAULT_LANG_COL, DEFAULT_LANG_LOCALE) == kvp_new, "locale.kvp nie je idempotentny"
    print("[PASS] gui/locale.kvp doplnenie SLOVAK { sk } + idempotencia")

    # 4. Sanitizer testy
    s1, n1, f1 = sanitize_translation("Cost: 10; 20", "Cena: 10; 20")
    assert not f1 and s1 == "Cena: 10, 20" and n1, f"Semicolon fix failed: {s1!r}"

    s2, _, f2 = sanitize_translation('<style="header_35">Title</style>', '<style="header_35">Názov')
    assert not f2 and s2 == '<style="header_35">Názov</style>', f"Style fix failed: {s2!r}"

    s3, _, f3 = sanitize_translation("Press <img=\"${interact}\">", "Stlačte <img=\"${INTERAKT}\">")
    assert f3 and s3 == "Press <img=\"${interact}\">", f"Broken var fallback failed: {s3!r}"

    s4, _, f4 = sanitize_translation("Hello <sigh> world", "Ahoj <povzdech> svet")
    assert not f4 and s4 == "Ahoj <povzdech> svet", f"Narrative tag freedom failed: {s4!r}"

    s5, _, f5 = sanitize_translation("${gui/menu/${sub}} ok", "${gui/menu/${sub}} v poriadku")
    assert not f5 and s5 == "${gui/menu/${sub}} v poriadku", f"Nested var failed: {s5!r}"
    print("[PASS] Sanitizer (CSV ';', ${...}, <style>, <img>, narativne tagy)")

    print("\n[OK] Vsetky self-testy presli na 100%.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    setup_windows_console()

    default_dir = get_app_dir()
    parser = argparse.ArgumentParser(
        description="The Riftbreaker - Slovensky lokalizacny nastroj | Autor: Flego"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--extract", action="store_true", help="Vynutit extrakciu ORIGINAL.TXT a PREKLAD.TXT")
    mode.add_argument("--import", dest="do_import", action="store_true", help="Vynutit import PREKLAD.TXT a tvorbu balickov")
    mode.add_argument("--update", action="store_true", help="Vyhladat nove texty z patchov/DLC a doplnit do PREKLAD.TXT + NOVE_TEXTY.TXT")
    mode.add_argument("--check-fonts", action="store_true", help="Skontrolovat podporu slovenskych znakov v SDF fontoch hry")
    mode.add_argument("--restore", action="store_true", help="Obnovit povodne subory hry zo zalohy")
    mode.add_argument("--self-test", action="store_true", help="Spustit nedestruktivny test formatov, fontov a sanitizera")
    parser.add_argument("--game-dir", type=pathlib.Path, default=default_dir, help="Priecinok hry The Riftbreaker")
    parser.add_argument("--out-dir", type=pathlib.Path, default=None, help="Pracovny/vystupny priecinok (predvolene priecinok hry)")
    parser.add_argument("--user-cfg", type=pathlib.Path, default=None, help="Vlastna cesta k user.cfg (predvolene Documents\\The Riftbreaker\\user_config\\user.cfg)")
    parser.add_argument("--no-user-cfg", action="store_true", help="Neupravovat user.cfg pri importe")
    parser.add_argument("--lang-col", default=DEFAULT_LANG_COL, help=f"Nazov noveho jazykoveho stlpca (predvolene {DEFAULT_LANG_COL})")
    parser.add_argument("--lang-display", default=DEFAULT_LANG_DISPLAY, help=f"Nazov jazyka v menu hry (predvolene {DEFAULT_LANG_DISPLAY})")
    parser.add_argument("--lang-locale", default=DEFAULT_LANG_LOCALE, help=f"Kod locale v gui/locale.kvp (predvolene {DEFAULT_LANG_LOCALE})")
    parser.add_argument("--tags-json", type=pathlib.Path, action="append", default=[], help="Volitelny JSON zoznam technickych znaciek")
    parser.add_argument("--no-autofix", action="store_true", help="Vypnut automaticku opravu a ochranu znaciek pri importe")
    parser.add_argument("--no-pause", action="store_true", help="Nepozastavovat konzolove okno po dokonceni")
    args = parser.parse_args()

    game_dir = args.game_dir.resolve()
    out_dir = (args.out_dir or game_dir).resolve()
    user_cfg_path: Optional[pathlib.Path] = None if args.no_user_cfg else (args.user_cfg.resolve() if args.user_cfg else get_default_user_cfg_path())

    print("=================================================================")
    print("  The Riftbreaker - Slovensky lokalizacny nastroj (TEXT TOOL)")
    print("  Autor nastroja: Flego")
    print("=================================================================")
    print(f"Priecinok hry:      {game_dir}")
    if out_dir != game_dir:
        print(f"Vystupny priecinok: {out_dir}")

    if args.self_test:
        run_self_test(game_dir)
        return 0

    if args.restore:
        restore_originals(game_dir, out_dir, user_cfg_path=user_cfg_path)
        return 0

    if args.check_fonts:
        packs = discover_startup_packs(game_dir)
        _print_pack_summary(packs)
        audit_fonts(packs, game_dir, out_dir)
        return 0

    if args.update:
        run_update(game_dir, out_dir)
        return 0

    if args.extract:
        run_extract(game_dir, out_dir)
        return 0

    if args.do_import:
        run_import(
            game_dir=game_dir,
            out_dir=out_dir,
            user_cfg_path=user_cfg_path,
            lang_col=args.lang_col,
            lang_display=args.lang_display,
            lang_locale=args.lang_locale,
            autofix_tags=not args.no_autofix,
            tags_json_paths=args.tags_json,
        )
        return 0

    # Automaticky dvojfazovy rezim:
    orig_exists = (out_dir / "ORIGINAL.TXT").exists()
    trans_exists = (out_dir / "PREKLAD.TXT").exists()
    if orig_exists and trans_exists:
        print("[REZIM 2] Najdene ORIGINAL.TXT aj PREKLAD.TXT -> Import prekladu a tvorba balickov...")
        run_import(
            game_dir=game_dir,
            out_dir=out_dir,
            user_cfg_path=user_cfg_path,
            lang_col=args.lang_col,
            lang_display=args.lang_display,
            lang_locale=args.lang_locale,
            autofix_tags=not args.no_autofix,
            tags_json_paths=args.tags_json,
        )
    else:
        print("[REZIM 1] ORIGINAL.TXT alebo PREKLAD.TXT chyba -> Prve spustenie (Zaloha, kontrola fontov, extrakcia)...")
        run_extract(game_dir, out_dir)
    return 0


if __name__ == "__main__":
    _no_pause = "--no-pause" in sys.argv
    try:
        _rc = main()
        maybe_pause(_no_pause)
        sys.exit(_rc)
    except Exception as exc:
        msg = str(exc) or type(exc).__name__
        print(f"\n[CHYBA] {msg}", file=sys.stderr)
        maybe_pause(_no_pause)
        sys.exit(1)
