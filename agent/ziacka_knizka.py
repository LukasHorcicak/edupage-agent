#!/usr/bin/env python3
"""Žiacka knižka – lokálny archív známok s kontextom (súčasť EduPage agenta).

Každé dieťa má svoju trvalú históriu známok naprieč školskými rokmi, aj keď ich EduPage neskôr skryje
alebo dieťa zmení školu. Ku každej známke sa uloží učivo (domáce úlohy z predmetu za 10 dní pred známkou),
učiteľ, váha a priemer triedy. Opravené a zmazané známky sa zaznamenajú ako zmeny.

Úložisko: SQLite (štandardná knižnica Pythonu), súbor data/ziacka_knizka.sqlite s právami 0600.
Nič neodosiela, iba zapisuje lokálne. Agent volá zapis_ulohy(), zapis_znamky() a suhrn().

CLI (ako používateľ agenta):
  python ziacka_knizka.py vypis  --dieta janka [--predmet mat] [--rok 2025/26]
  python ziacka_knizka.py zmeny  --dieta janka
  python ziacka_knizka.py export --dieta janka > janka.csv
  python ziacka_knizka.py export-json --dieta janka > janka.json
"""
import argparse, csv, datetime, hashlib, json, os, sqlite3, sys
from pathlib import Path

DB = Path(os.environ.get("ZIACKA_KNIZKA_DB", os.path.join(os.environ.get("EDUPAGE_AGENT_BASE", "/var/lib/edupage-agent"), "data/ziacka_knizka.sqlite")))
VERZIA = 1
UCIVO_DNI = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS znamky(
  id TEXT PRIMARY KEY, dieta TEXT NOT NULL, skolsky_rok TEXT, polrok INTEGER, datum TEXT, predmet TEXT,
  znamka TEXT, cislo REAL, za_co TEXT, poznamka TEXT, vaha REAL, priemer_triedy TEXT, slovne INTEGER,
  ucitel TEXT, max_body REAL, percento REAL, ucivo TEXT,
  prve_videnie TEXT, posledne_videnie TEXT, stav TEXT DEFAULT 'aktivna');
CREATE INDEX IF NOT EXISTS ix_znamky ON znamky(dieta, skolsky_rok, predmet);
CREATE TABLE IF NOT EXISTS zmeny(znamka_id TEXT, dieta TEXT, cas TEXT, pole TEXT, stare TEXT, nove TEXT);
CREATE TABLE IF NOT EXISTS ulohy(id TEXT PRIMARY KEY, dieta TEXT, termin TEXT, zadane TEXT, predmet TEXT, text TEXT, prve_videnie TEXT);
CREATE INDEX IF NOT EXISTS ix_ulohy ON ulohy(dieta, predmet, termin);
CREATE TABLE IF NOT EXISTS deti(uid TEXT PRIMARY KEY, nazov_id TEXT, meno TEXT, kluc TEXT, prve_videnie TEXT, posledne_videnie TEXT);
CREATE TABLE IF NOT EXISTS spravy(id TEXT PRIMARY KEY, dieta TEXT, datum TEXT, od TEXT, text TEXT, prilohy TEXT, potvrdit INTEGER,
  zhrnutie TEXT, prve_videnie TEXT);
CREATE INDEX IF NOT EXISTS ix_spravy ON spravy(dieta, datum);
CREATE TABLE IF NOT EXISTS dochadzka(id TEXT PRIMARY KEY, dieta TEXT, den TEXT, hodiny TEXT, ospravedlnene INTEGER,
  prve_videnie TEXT, posledne_videnie TEXT);
CREATE INDEX IF NOT EXISTS ix_dochadzka ON dochadzka(dieta, den);
CREATE TABLE IF NOT EXISTS udalosti(id TEXT PRIMARY KEY, dieta TEXT, datum TEXT, do TEXT, typ TEXT, nazov TEXT, zrusene INTEGER,
  zmenene TEXT, prve_videnie TEXT, posledne_videnie TEXT);
CREATE INDEX IF NOT EXISTS ix_udalosti ON udalosti(dieta, datum);
CREATE TABLE IF NOT EXISTS suplovanie(id TEXT PRIMARY KEY, dieta TEXT, den TEXT, text TEXT, oznamene TEXT, prve_videnie TEXT);
"""


def prirad_dieta(conn, uid, nazov_id, meno, now):
    """Stabilné ID žiaka (z EduPage, nezávislé od mena). Pri prvom priradení presunie staršie záznamy uložené
    pod menným id (verzie do 0.9) na uid. Vracia kľúč pre identifikátory záznamov (pri migrovaných deťoch
    ostáva pôvodný, aby nevznikli duplicity)."""
    r = conn.execute("SELECT kluc FROM deti WHERE uid=?", (uid,)).fetchone()
    if r:
        conn.execute("UPDATE deti SET nazov_id=?, meno=?, posledne_videnie=? WHERE uid=?", (nazov_id, meno, now, uid))
        conn.commit()
        return r[0]
    kluc = uid
    if nazov_id and nazov_id != uid and conn.execute("SELECT 1 FROM znamky WHERE dieta=? UNION SELECT 1 FROM ulohy WHERE dieta=? LIMIT 1",
                                                     (nazov_id, nazov_id)).fetchone():
        for t in ("znamky", "zmeny", "ulohy", "spravy", "dochadzka", "udalosti", "suplovanie"):
            conn.execute(f"UPDATE {t} SET dieta=? WHERE dieta=?", (uid, nazov_id))
        h = meta(conn, f"historia_{nazov_id}")
        if h:
            meta(conn, f"historia_{uid}", h)
            conn.execute("DELETE FROM meta WHERE k=?", (f"historia_{nazov_id}",))
        kluc = nazov_id                                  # pôvodné identifikátory záznamov ostávajú platné
    conn.execute("INSERT INTO deti VALUES(?,?,?,?,?,?)", (uid, nazov_id, meno, kluc, now, now))
    conn.commit()
    return kluc


def najdi_dieta(conn, dieta):
    """uid podľa uid alebo menného id (pre CLI)."""
    r = conn.execute("SELECT uid FROM deti WHERE uid=? OR nazov_id=? ORDER BY posledne_videnie DESC LIMIT 1", (dieta, dieta)).fetchone()
    return r[0] if r else dieta


def otvor(path=DB):
    path.parent.mkdir(parents=True, exist_ok=True)
    nova = not path.exists()
    old = os.umask(0o077)
    try:
        conn = sqlite3.connect(path)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    if "predmety" not in [r[1] for r in conn.execute("PRAGMA table_info(dochadzka)")]:   # 0.9.4: predmety vymeškané v daný deň
        conn.execute("ALTER TABLE dochadzka ADD COLUMN predmety TEXT")
    if "chyba" not in [r[1] for r in conn.execute("PRAGMA table_info(znamky)")]:          # 1.0: počet po sebe idúcich chýbaní
        conn.execute("ALTER TABLE znamky ADD COLUMN chyba INTEGER DEFAULT 0")
    if nova:
        conn.execute("INSERT OR REPLACE INTO meta VALUES('verzia', ?)", (str(VERZIA),))
    return conn


def skolsky_rok(datum):
    d = datetime.date.fromisoformat(datum[:10])
    y = d.year if d.month >= 9 else d.year - 1
    return f"{y}/{str(y + 1)[2:]}", (1 if d.month >= 9 or d.month == 1 else 2)


def _h(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def meta(conn, k, v=None):
    if v is None:
        r = conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None
    conn.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))


def zapis_ulohy(conn, dieta, ulohy, now, kluc=None):
    """Úlohy (predmet, termin, zadane, text) – archív pre kontext známok. Vracia počet nových."""
    n = 0
    for u in ulohy:
        if not u.get("text"):
            continue
        uid = _h(kluc or dieta, u.get("predmet"), u.get("termin"), u.get("zadane"), u.get("text"))
        cur = conn.execute("INSERT OR IGNORE INTO ulohy VALUES(?,?,?,?,?,?,?)",
                           (uid, dieta, u.get("termin"), u.get("zadane"), u.get("predmet"), u["text"][:500], now))
        n += cur.rowcount
    return n


def ucivo(conn, dieta, predmet, datum):
    """Texty úloh z predmetu za UCIVO_DNI pred známkou (vrátane dňa známky)."""
    try:
        d = datetime.date.fromisoformat(datum[:10])
    except (TypeError, ValueError):
        return []
    od = (d - datetime.timedelta(days=UCIVO_DNI)).isoformat()
    rows = conn.execute("""SELECT text FROM ulohy WHERE dieta=? AND predmet=? AND
                           COALESCE(termin, zadane) BETWEEN ? AND ? ORDER BY COALESCE(termin, zadane) DESC LIMIT 5""",
                        (dieta, predmet, od, d.isoformat())).fetchall()
    return [r[0] for r in rows]


SLEDOVANE = ("znamka", "vaha", "za_co", "poznamka")


def zapis_znamky(conn, dieta, znamky, now, oznac_zmazane_rok=None, kluc=None):
    """Upsert známok. znamky = list dict (event_id, subject_id, predmet, datum, znamka, cislo, za_co, poznamka, vaha,
    priemer_triedy, slovne, ucitel, max_body, percento). oznac_zmazane_rok = školský rok, ktorého úplný zoznam
    práve prišiel – známky z neho, ktoré už EduPage nevracia, sa označia ako zmazané.
    Vracia dict(nove, zmenene, zmazane)."""
    stat = {"nove": 0, "zmenene": 0, "zmazane": 0}
    videne, poradie = set(), {}
    for g in znamky:
        if not g.get("datum"):
            continue
        base = (kluc or dieta, g.get("event_id"), g.get("subject_id") or g.get("predmet"), g["datum"][:10], g.get("za_co"))
        poradie[base] = poradie.get(base, 0) + 1          # viac známok z jednej udalosti
        zid = _h(*base, poradie[base])
        videne.add(zid)
        rok, polrok = skolsky_rok(g["datum"])
        row = conn.execute("SELECT * FROM znamky WHERE id=?", (zid,)).fetchone()
        if row is None:
            uc = ucivo(conn, dieta, g.get("predmet"), g["datum"])
            conn.execute("""INSERT INTO znamky(id,dieta,skolsky_rok,polrok,datum,predmet,znamka,cislo,za_co,poznamka,vaha,
                            priemer_triedy,slovne,ucitel,max_body,percento,ucivo,prve_videnie,posledne_videnie,stav)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'aktivna')""",
                         (zid, dieta, rok, polrok, g["datum"][:10], g.get("predmet"), g.get("znamka"), g.get("cislo"),
                          g.get("za_co"), g.get("poznamka"), g.get("vaha"),
                          None if g.get("priemer_triedy") is None else str(g.get("priemer_triedy")),
                          int(bool(g.get("slovne"))), g.get("ucitel"), g.get("max_body"), g.get("percento"),
                          json.dumps(uc, ensure_ascii=False) if uc else None, now, now))
            stat["nove"] += 1
            continue
        zmena = False
        for pole in SLEDOVANE:
            stare, nove = row[pole], g.get(pole)
            if str(stare if stare is not None else "") != str(nove if nove is not None else ""):
                conn.execute("INSERT INTO zmeny VALUES(?,?,?,?,?,?)", (zid, dieta, now, pole, None if stare is None else str(stare),
                                                                         None if nove is None else str(nove)))
                zmena = True
        if row["stav"] != "aktivna":
            conn.execute("INSERT INTO zmeny VALUES(?,?,?,?,?,?)", (zid, dieta, now, "stav", row["stav"], "aktivna"))
            zmena = True
        uc = row["ucivo"]
        if not uc:
            u = ucivo(conn, dieta, g.get("predmet"), g["datum"])
            uc = json.dumps(u, ensure_ascii=False) if u else None
        conn.execute("""UPDATE znamky SET znamka=?, cislo=?, za_co=?, poznamka=?, vaha=?, priemer_triedy=?, ucitel=COALESCE(?, ucitel),
                        ucivo=?, posledne_videnie=?, stav='aktivna' WHERE id=?""",
                     (g.get("znamka"), g.get("cislo"), g.get("za_co"), g.get("poznamka"), g.get("vaha"),
                      None if g.get("priemer_triedy") is None else str(g.get("priemer_triedy")), g.get("ucitel"), uc, now, zid))
        stat["zmenene"] += int(zmena)
    if videne:
        conn.executemany("UPDATE znamky SET chyba=0 WHERE id=?", [(z,) for z in videne])
    if oznac_zmazane_rok and videne:
        aktivne = [(r[0], r[1] or 0) for r in conn.execute("SELECT id, chyba FROM znamky WHERE dieta=? AND skolsky_rok=? AND stav='aktivna'",
                                                           (dieta, oznac_zmazane_rok))]
        chybaju = [(z, n) for z, n in aktivne if z not in videne]
        # ochrana: ak by chýbala viac ako polovica, ide skôr o chybu EduPage (neúplná odpoveď) než o mazanie
        if chybaju and len(chybaju) <= max(3, len(aktivne) // 2):
            for z, n in chybaju:
                if n + 1 >= 2:                                   # chýba v 2 úplných synchronizáciách po sebe
                    conn.execute("UPDATE znamky SET stav='zmazana', chyba=? WHERE id=?", (n + 1, z))
                    conn.execute("INSERT INTO zmeny VALUES(?,?,?,?,?,?)", (z, dieta, now, "stav", "aktivna", "zmazana"))
                    stat["zmazane"] += 1
                else:
                    conn.execute("UPDATE znamky SET chyba=? WHERE id=?", (n + 1, z))
                    stat["chyba_raz"] = stat.get("chyba_raz", 0) + 1
    conn.commit()
    return stat


def _zmena(conn, zid, dieta, now, pole, stare, nove):
    if str(stare if stare is not None else "") != str(nove if nove is not None else ""):
        conn.execute("INSERT INTO zmeny VALUES(?,?,?,?,?,?)", (zid, dieta, now, pole, None if stare is None else str(stare),
                                                                 None if nove is None else str(nove)))
        return True
    return False


def zapis_spravy(conn, dieta, spravy, now, kluc=None):
    """Správy učiteľov (plný text, prílohy, potvrdenie, zhrnutie LLM). Dedup podľa (dátum, autor, text). Vracia počet nových."""
    n = 0
    for s in spravy or []:
        txt = s.get("text") or s.get("nahlad") or ""
        if not txt or not s.get("datum"):
            continue
        sid = _h(kluc or dieta, "sprava", s["datum"][:16], s.get("od"), txt[:500])
        an = (s.get("analyza") or {})
        row = conn.execute("SELECT zhrnutie FROM spravy WHERE id=?", (sid,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO spravy(id, dieta, datum, od, text, prilohy, potvrdit, zhrnutie, prve_videnie) VALUES(?,?,?,?,?,?,?,?,?)",
                         (sid, dieta, s["datum"][:16], s.get("od"), txt, json.dumps(s.get("prilohy_nazvy") or [], ensure_ascii=False),
                          int(bool(s.get("potvrdit"))), json.dumps(an, ensure_ascii=False) if an else None, now))
            n += 1
        elif an and not row[0]:                           # zhrnutie prišlo neskôr (napr. po výpadku Ollamy)
            conn.execute("UPDATE spravy SET zhrnutie=? WHERE id=?", (json.dumps(an, ensure_ascii=False), sid))
    conn.commit()
    return n


def zapis_dochadzku(conn, dieta, absencie, now, kluc=None):
    """Neprítomnosti po dňoch (posledný záznam dňa platí); zmena hodín/ospravedlnenia sa zapíše do zmien."""
    stat = {"nove": 0, "zmenene": 0}
    posledne = {}
    for a in sorted((a for a in absencie or [] if a.get("den")), key=lambda a: a.get("ts") or ""):
        posledne[a["den"]] = a
    for den, a in posledne.items():
        did = _h(kluc or dieta, "dochadzka", den)
        hod, osp = json.dumps(a.get("hodiny") or []), int(bool(a.get("ospravedlnene")))
        row = conn.execute("SELECT hodiny, ospravedlnene FROM dochadzka WHERE id=?", (did,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO dochadzka(id, dieta, den, hodiny, ospravedlnene, prve_videnie, posledne_videnie) VALUES(?,?,?,?,?,?,?)",
                         (did, dieta, den, hod, osp, now, now)); stat["nove"] += 1
        else:
            zm = _zmena(conn, did, dieta, now, "dochadzka.hodiny", row[0], hod) | _zmena(conn, did, dieta, now, "dochadzka.ospravedlnene", row[1], osp)
            conn.execute("UPDATE dochadzka SET hodiny=?, ospravedlnene=?, posledne_videnie=? WHERE id=?", (hod, osp, now, did))
            stat["zmenene"] += int(zm)
    conn.commit()
    return stat


def zapis_udalosti(conn, dieta, akcie, now, kluc=None):
    """Školské akcie a prázdniny; zrušenie a zmena termínu sa zapíšu do zmien. Identita = (názov, typ, pôvodný začiatok)."""
    stat = {"nove": 0, "zmenene": 0}
    for a in akcie or []:
        if not a.get("datum") or not a.get("nazov"):
            continue
        uid = _h(kluc or dieta, "udalost", a.get("typ"), a["nazov"], a["datum"])
        row = conn.execute("SELECT datum, do, zrusene FROM udalosti WHERE id=?", (uid,)).fetchone()
        zr = int(bool(a.get("zrusene")))
        if row is None:
            conn.execute("INSERT INTO udalosti(id, dieta, datum, do, typ, nazov, zrusene, zmenene, prve_videnie, posledne_videnie) VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (uid, dieta, a["datum"], a.get("do"), a.get("typ"), a["nazov"], zr, a.get("zmenene"), now, now)); stat["nove"] += 1
        else:
            zm = _zmena(conn, uid, dieta, now, "udalost.do", row[1], a.get("do")) | _zmena(conn, uid, dieta, now, "udalost.zrusene", row[2], zr)
            conn.execute("UPDATE udalosti SET do=?, zrusene=?, zmenene=?, posledne_videnie=? WHERE id=?", (a.get("do"), zr, a.get("zmenene"), now, uid))
            stat["zmenene"] += int(zm)
    conn.commit()
    return stat


def zapis_suplovanie(conn, dieta, supl, now, kluc=None):
    n = 0
    for s in supl or []:
        for den in s.get("dni") or []:
            cur = conn.execute("INSERT OR IGNORE INTO suplovanie VALUES(?,?,?,?,?,?)",
                               (_h(kluc or dieta, "supl", den, s.get("text")), dieta, den, s.get("text"), s.get("oznamene"), now))
            n += cur.rowcount
    conn.commit()
    return n


def dni_bez_predmetov(conn, dieta, limit=10):
    """Dni neprítomnosti s číslovanými hodinami, ku ktorým ešte nie sú zistené predmety (z rozvrhu daného dňa)."""
    out = []
    for r in conn.execute("SELECT id, den, hodiny FROM dochadzka WHERE dieta=? AND predmety IS NULL ORDER BY den DESC", (dieta,)):
        hod = [h for h in json.loads(r["hodiny"] or "[]") if isinstance(h, int)]
        if hod:
            out.append({"id": r["id"], "den": r["den"], "hodiny": hod})
        else:
            conn.execute("UPDATE dochadzka SET predmety='[]' WHERE id=?", (r["id"],))   # MŠ (časy) – predmety nemá
    conn.commit()
    return out[:limit]


def uloz_predmety_dochadzky(conn, did, predmety):
    conn.execute("UPDATE dochadzka SET predmety=? WHERE id=?", (json.dumps(predmety, ensure_ascii=False), did))
    conn.commit()


def podklady_analytika(conn, dieta):
    """Riadky pre analytik.py: aktívne známky (s učivom), úlohy, dochádzka."""
    zn = []
    for r in conn.execute("SELECT * FROM znamky WHERE dieta=? AND stav='aktivna' ORDER BY datum", (dieta,)):
        d = dict(r)
        d["ucivo"] = json.loads(d["ucivo"]) if d.get("ucivo") else []
        zn.append(d)
    ul = [dict(r) for r in conn.execute("SELECT termin, zadane, predmet, text FROM ulohy WHERE dieta=?", (dieta,))]
    do = [dict(r) for r in conn.execute("SELECT den, hodiny, ospravedlnene, predmety FROM dochadzka WHERE dieta=? ORDER BY den", (dieta,))]
    return zn, ul, do


TABULKY = ("znamky", "ulohy", "spravy", "dochadzka", "udalosti", "suplovanie", "zmeny")


def _avg(v):
    """Nevážený priemer zoznamu (číslo, váha)."""
    return round(sum(x for x, _ in v) / len(v), 2) if v else None


def _wavg(v):
    """Vážený priemer ako v EduPage: chýbajúca váha = 1, váha 0 sa nepočíta; inak nevážený."""
    p = [(x, 1.0 if w is None else float(w)) for x, w in v]
    s = sum(w for _, w in p if w > 0)
    return round(sum(x * w for x, w in p if w > 0) / s, 2) if s > 0 else _avg(v)


def suhrn(conn, dieta, posledne_zmeny=5):
    """Prehľad pre HA a hlas: po školských rokoch priemer a počet (celkovo aj po predmetoch), polroky, zmeny."""
    roky = {}
    for r in conn.execute("""SELECT skolsky_rok, polrok, predmet, cislo, vaha FROM znamky
                             WHERE dieta=? AND stav='aktivna' AND slovne=0 AND cislo IS NOT NULL""", (dieta,)):
        y = roky.setdefault(r["skolsky_rok"], {"vsetky": [], "predmety": {}, "polroky": {1: [], 2: []}})
        x = (r["cislo"], r["vaha"])
        y["vsetky"].append(x); y["predmety"].setdefault(r["predmet"], []).append(x)
        y["polroky"][r["polrok"]].append(x)
    out = {}
    for rok in sorted(roky):
        y = roky[rok]
        out[rok] = {"pocet": len(y["vsetky"]), "priemer": _wavg(y["vsetky"]), "priemer_nevazeny": _avg(y["vsetky"]),
                    "polroky": {str(k): {"pocet": len(v), "priemer": _wavg(v), "priemer_nevazeny": _avg(v)} for k, v in y["polroky"].items() if v},
                    "predmety": {p: {"pocet": len(v), "priemer": _wavg(v), "priemer_nevazeny": _avg(v)} for p, v in sorted(y["predmety"].items())}}
    zm = [dict(r) for r in conn.execute("""SELECT z.cas, z.pole, z.stare, z.nove, k.datum, k.predmet, k.za_co
                                           FROM zmeny z JOIN znamky k ON k.id=z.znamka_id WHERE z.dieta=?
                                           ORDER BY z.cas DESC LIMIT ?""", (dieta, posledne_zmeny))]
    tot = conn.execute("SELECT COUNT(*), MIN(datum), SUM(stav='zmazana') FROM znamky WHERE dieta=?", (dieta,)).fetchone()
    uh = conn.execute("SELECT COUNT(*) FROM ulohy WHERE dieta=?", (dieta,)).fetchone()[0]
    pocty = {tb: conn.execute(f"SELECT COUNT(*) FROM {tb} WHERE dieta=?", (dieta,)).fetchone()[0] for tb in ("spravy", "dochadzka", "udalosti", "suplovanie")}
    return {"pocet_znamok": tot[0], "od": tot[1], "zmazane": tot[2] or 0, "pocet_uloh": uh, "pocty": pocty, "roky": out, "zmeny": zm}


def _cli():
    ap = argparse.ArgumentParser(description="Žiacka knižka – výpis lokálneho archívu známok")
    ap.add_argument("prikaz", choices=["vypis", "zmeny", "export", "export-json", "suhrn"])
    ap.add_argument("--dieta", required=True, help="meno-id dieťaťa (napr. janka) alebo stabilné uid")
    ap.add_argument("--predmet"); ap.add_argument("--rok", help="napr. 2025/26")
    a = ap.parse_args()
    conn = otvor()
    a.dieta = najdi_dieta(conn, a.dieta)
    if a.prikaz == "suhrn":
        print(json.dumps(suhrn(conn, a.dieta), ensure_ascii=False, indent=1)); return
    if a.prikaz == "zmeny":
        for r in conn.execute("""SELECT z.cas, k.datum, k.predmet, z.pole, z.stare, z.nove FROM zmeny z JOIN znamky k ON k.id=z.znamka_id
                                 WHERE z.dieta=? ORDER BY z.cas""", (a.dieta,)):
            print(*[r[i] for i in range(6)], sep=" | ")
        return
    q, p = "SELECT * FROM znamky WHERE dieta=?", [a.dieta]
    if a.predmet:
        q += " AND lower(predmet) LIKE ?"; p.append(a.predmet.lower()[:3] + "%")
    if a.rok:
        q += " AND skolsky_rok=?"; p.append(a.rok)
    rows = conn.execute(q + " ORDER BY datum", p).fetchall()
    if a.prikaz == "export-json":                 # všetky tabuľky dieťaťa (známky podľa filtra)
        out = {"znamky": [{k: (json.loads(r[k]) if k == "ucivo" and r[k] else r[k]) for k in r.keys()} for r in rows]}
        for tb in TABULKY[1:]:
            out[tb] = [dict(r) for r in conn.execute(f"SELECT * FROM {tb} WHERE dieta=?", (a.dieta,))]
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return
    if a.prikaz == "export":
        w = csv.writer(sys.stdout)
        cols = ["skolsky_rok", "polrok", "datum", "predmet", "znamka", "za_co", "poznamka", "vaha", "priemer_triedy", "ucitel", "ucivo", "stav"]
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] for c in cols])
        return
    for r in rows:
        uc = "; ".join(json.loads(r["ucivo"])) if r["ucivo"] else ""
        print(f"{r['skolsky_rok']} {r['datum']} {r['predmet']}: {r['znamka']} ({r['za_co'] or '-'})"
              + (f" [{r['stav']}]" if r["stav"] != "aktivna" else "") + (f"\n     učivo: {uc[:160]}" if uc else ""))


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("DO_NOT_RUN_AS_ROOT")
    _cli()
