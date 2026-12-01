#!/usr/bin/env python3
"""EduPage agent – lokálna záloha a obnova (bez tajomstiev, bez siete).

  zaloha.py [vytvor]            záloha data/ a config/ do data/zalohy/edupage-RRRRMMDD-HHMMSS.tar.gz (0600) + rotácia
  zaloha.py over <archív>       kontrola archívu: manifest, kontrolné súčty, integrita databáz
  zaloha.py obnov <archív> --ciel <adresár>
                                rozbalí overený archív do cieľa (data/ a config/); cieľ nesmie obsahovať tieto súbory,
                                ak nie je zadané --prepisat (produkčnú obnovu rob podľa BACKUP_RESTORE.md)
  zaloha.py zoznam              zoznam záloh

Databázy SQLite sa kopírujú cez Backup API (konzistentná kópia aj počas zápisu) a kontrolujú `PRAGMA integrity_check`.
Nikdy sa nezálohuje secrets/ (heslá, token HA) – po obnove na nový stroj ich treba zadať znova.
Rotácia: najnovšia záloha z každého z posledných 7 dní a z každého z posledných 4 týždňov, ostatné sa zmažú.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

from nastavenia import BASE

VERZIA_ZALOHY = 1
DNI, TYZDNE = 7, 4
VZOR = re.compile(r"^edupage-(\d{8})-(\d{6})\.tar\.gz$")
DB_PRIPONY = (".sqlite", ".sqlite3", ".db")
VYNECHAT = re.compile(r"(^\.|\.lock$|\.before-|\.tmp$|^zalohy$)")


def adresar_zaloh(base=None):
    return Path(base or BASE) / "data/zalohy"


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for kus in iter(lambda: f.read(65536), b""):
            h.update(kus)
    return h.hexdigest()


def _integrita(db):
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return c.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        c.close()


def _subory(base):
    """(zdroj, cesta v archíve) – data/ a config/, bez tajomstiev, zámkov, starých kópií a samotných záloh."""
    out = []
    for adr in ("data", "config"):
        d = base / adr
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.is_file() and not p.is_symlink() and not VYNECHAT.search(p.name):
                out.append((p, f"{adr}/{p.name}"))
    return out


def vytvor(base=None, teraz=None):
    """Vytvorí zálohu. Vráti cestu k archívu; pri chybe databázy vyhodí výnimku a nič nenechá."""
    base = Path(base or BASE)
    teraz = teraz or datetime.datetime.now().astimezone()      # čas s pásmom (server môže bežať v UTC)
    ciel_adr = adresar_zaloh(base)
    ciel_adr.mkdir(parents=True, exist_ok=True)
    os.chmod(ciel_adr, 0o700)
    meno = f"edupage-{teraz:%Y%m%d-%H%M%S}.tar.gz"
    manifest = {"verzia": VERZIA_ZALOHY, "vytvorene": teraz.isoformat(timespec="seconds"), "subory": {}}
    with tempfile.TemporaryDirectory(dir=ciel_adr, prefix=".tmp-") as tmp:
        tmp = Path(tmp)
        for zdroj, nazov in _subory(base):
            if "secrets" in Path(nazov).parts:          # poistka: tajomstvá nikdy
                continue
            kopia = tmp / nazov
            kopia.parent.mkdir(parents=True, exist_ok=True)
            if zdroj.suffix in DB_PRIPONY:
                src = sqlite3.connect(f"file:{zdroj}?mode=ro", uri=True)
                dst = sqlite3.connect(kopia)
                try:
                    src.backup(dst)
                finally:
                    dst.close(); src.close()
                stav = _integrita(kopia)
                if stav != "ok":
                    raise RuntimeError(f"DB_INTEGRITY:{nazov}:{stav[:60]}")
            else:
                shutil.copy2(zdroj, kopia)
            manifest["subory"][nazov] = {"sha256": _sha(kopia), "velkost": kopia.stat().st_size}
        docasny = ciel_adr / (".tmp-" + meno)
        fd = os.open(docasny, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f, tarfile.open(fileobj=f, mode="w:gz") as tar:
            data = json.dumps(manifest, ensure_ascii=False, indent=1).encode()
            info = tarfile.TarInfo("manifest.json"); info.size = len(data); info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))
            for nazov in manifest["subory"]:
                tar.add(tmp / nazov, arcname=nazov, recursive=False)
        os.replace(docasny, ciel_adr / meno)
    stav_zaloh(base, posledna=meno, velkost=(ciel_adr / meno).stat().st_size, pocet=len(manifest["subory"]), teraz=teraz)
    return ciel_adr / meno


def stav_zaloh(base, teraz, **kw):
    """data/zaloha-stav.json – čas a výsledok poslednej zálohy (pre senzor zdravia)."""
    p = Path(base) / "data/zaloha-stav.json"
    st = {"cas": teraz.isoformat(timespec="seconds"), **kw}
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def _bezpecny_clen(m):
    n = Path(m.name)
    return m.isfile() and not n.is_absolute() and ".." not in n.parts and (m.name == "manifest.json" or n.parts[0] in ("data", "config"))


def over(archiv):
    """Skontroluje archív. Vráti manifest; pri chybe vyhodí výnimku."""
    with tarfile.open(archiv, "r:gz") as tar:
        clenovia = tar.getmembers()
        if not all(_bezpecny_clen(m) for m in clenovia):
            raise RuntimeError("ARCHIV_NEBEZPECNA_CESTA")
        manifest = json.load(tar.extractfile("manifest.json"))
        mena = {m.name for m in clenovia} - {"manifest.json"}
        if mena != set(manifest["subory"]):
            raise RuntimeError("ARCHIV_NESEDI_MANIFEST")
        with tempfile.TemporaryDirectory() as tmp:
            for m in clenovia:
                if m.name == "manifest.json":
                    continue
                cesta = Path(tmp) / m.name
                cesta.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as src, open(cesta, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if _sha(cesta) != manifest["subory"][m.name]["sha256"]:
                    raise RuntimeError(f"ARCHIV_ZLY_SUCET:{m.name}")
                if cesta.suffix in DB_PRIPONY and _integrita(cesta) != "ok":
                    raise RuntimeError(f"DB_INTEGRITY:{m.name}")
    return manifest


def obnov(archiv, ciel, prepisat=False):
    """Rozbalí overený archív do cieľa (ciel/data, ciel/config) s právami 0600/0700. Vráti zoznam obnovených súborov."""
    manifest = over(archiv)
    ciel = Path(ciel)
    if not prepisat:
        existuju = [n for n in manifest["subory"] if (ciel / n).exists()]
        if existuju:
            raise RuntimeError(f"CIEL_NIE_JE_PRAZDNY:{existuju[0]}")
    with tarfile.open(archiv, "r:gz") as tar:
        for nazov in manifest["subory"]:
            cesta = ciel / nazov
            cesta.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(cesta.parent, 0o700)
            docasny = cesta.with_name(".tmp-" + cesta.name)
            fd = os.open(docasny, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with tar.extractfile(nazov) as src, os.fdopen(fd, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.replace(docasny, cesta)
    return sorted(manifest["subory"])


def _datum(p):
    m = VZOR.match(p.name)
    return datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S") if m else None


def rotuj(base=None, dnes=None):
    """Ponechá najnovšiu zálohu z každého z posledných DNI dní a z každého z posledných TYZDNE týždňov. Vráti zmazané."""
    adr = adresar_zaloh(base)
    dnes = dnes or datetime.date.today()
    zalohy = sorted((p for p in adr.glob("edupage-*.tar.gz") if _datum(p)), key=_datum, reverse=True)
    ponechat = set()
    dni, tyzdne = set(), set()
    for p in zalohy:
        d = _datum(p).date()
        if (dnes - d).days < DNI and d not in dni:
            dni.add(d); ponechat.add(p)
        t = d.isocalendar()[:2]
        if (dnes - d).days < TYZDNE * 7 and t not in tyzdne:
            tyzdne.add(t); ponechat.add(p)
    if zalohy:
        ponechat.add(zalohy[0])                          # najnovšia vždy ostáva
    zmazane = [p for p in zalohy if p not in ponechat]
    for p in zmazane:
        p.unlink()
    return zmazane


def main(argv=None):
    ap = argparse.ArgumentParser(description="Záloha a obnova EduPage agenta (bez tajomstiev).")
    sub = ap.add_subparsers(dest="prikaz")
    sub.add_parser("vytvor"); sub.add_parser("zoznam")
    o = sub.add_parser("over"); o.add_argument("archiv")
    b = sub.add_parser("obnov"); b.add_argument("archiv"); b.add_argument("--ciel", required=True); b.add_argument("--prepisat", action="store_true")
    a = ap.parse_args(argv)
    if os.geteuid() == 0:
        raise SystemExit("DO_NOT_RUN_AS_ROOT – spúšťaj pod používateľom agenta")
    if a.prikaz in (None, "vytvor"):
        p = vytvor()
        man = over(p)
        zm = rotuj()
        print(f"ZALOHA_OK: {p.name} suborov={len(man['subory'])} velkost={p.stat().st_size} zmazane_stare={len(zm)}")
    elif a.prikaz == "over":
        man = over(a.archiv)
        print(f"ZALOHA_OVERENA: suborov={len(man['subory'])} vytvorene={man['vytvorene']}")
    elif a.prikaz == "obnov":
        n = obnov(a.archiv, a.ciel, a.prepisat)
        print(f"OBNOVA_OK: {len(n)} súborov do {a.ciel}")
    elif a.prikaz == "zoznam":
        for p in sorted(adresar_zaloh().glob("edupage-*.tar.gz")):
            print(p.name, p.stat().st_size)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        kod = str(e)[:120] if re.match(r"^[A-Z_]+(:|$)", str(e)) else type(e).__name__
        print("ZALOHA_CHYBA:", kod)
        if len(sys.argv) < 2 or sys.argv[1] == "vytvor":
            try:
                stav_zaloh(BASE, teraz=datetime.datetime.now().astimezone(), chyba=kod)
            except Exception:
                pass
        raise SystemExit(1)
