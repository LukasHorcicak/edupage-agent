#!/usr/bin/env python3
"""EduPage agent – odhlásenie / prihlásenie obeda (jediná zapisovacia operácia agenta).
Použitie (ako používateľ agenta):  obed_odhlas.py DIETA_ID RRRR-MM-DD [--vykonat] [--prihlasit]
Predvolene iba KONTROLA (nič nemení). --vykonat odhlási obed (AX), s --prihlasit ho prihlási späť (menu A).
Kontroluje: rozsah dátumu (dnes až +14 dní), dieťa a jeho jedáleň, deň s varením, termín odhlásenia/prihlásenia,
aktuálny stav; po zmene stav overí. Výstup: jeden riadok JSON.
"""
import datetime, json, os, re, stat, sys
from pathlib import Path

try:
    from nastavenia import BASE
except ImportError:
    BASE = Path(os.environ.get("EDUPAGE_AGENT_BASE", "/var/lib/edupage-agent"))
MAX_DNI = 14


def private_json(p):
    st = p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o600:
        raise RuntimeError(f"UNSAFE_FILE:{p.name}")
    return json.loads(p.read_text(encoding="utf-8"))


def kid_id(name):
    import unicodedata
    s = unicodedata.normalize("NFD", name.lower())
    return re.sub(r"[^a-z0-9]+", "_", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip("_")


def read_day(c, dom, d):
    html = c.session.get(f"https://{dom}.edupage.org/menu/?date={d:%Y%m%d}", timeout=25).content.decode("utf-8", "ignore")
    if "edupageData: " not in html or "novyListok" not in html:
        return "BEZ_JEDALNE", None
    data = json.loads(html.split("edupageData: ")[1].split(",\r\n")[0])
    nl = next(v for v in data.values() if isinstance(v, dict) and "novyListok" in v)["novyListok"]
    meal = (nl.get(d.isoformat()) or {}).get("2")
    sid = ((nl.get("addInfo") or {}).get("stravnikid"))
    return meal, sid


def stav(meal):
    ev = (meal or {}).get("evidencia") or {}
    s = ev.get("stav")
    return s, (s is not None and not str(s).endswith("X"))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    vykonat, prihlasit = "--vykonat" in sys.argv, "--prihlasit" in sys.argv
    kid, d = args[0], datetime.date.fromisoformat(args[1])
    out = {"dieta": kid, "datum": d.isoformat(), "akcia": "prihlasit" if prihlasit else "odhlasit", "vykonat": vykonat}
    dnes = datetime.date.today()
    if not (dnes <= d <= dnes + datetime.timedelta(days=MAX_DNI)):
        out.update(ok=False, dovod="DATUM_MIMO_ROZSAHU"); print(json.dumps(out, ensure_ascii=False)); return
    from edupage_agent import cfg_dietata, meno_z_edupage, prihlas, deti_uctu, kod_chyby
    names_p = BASE / "config/children.json"
    names = private_json(names_p) if names_p.exists() else {}
    accounts = sorted(private_json(BASE / "secrets/accounts.json").items())
    from edupage_api import Edupage
    c = dom = None
    try:
        # nájdi účet a dieťa podľa mena (rovnaké pravidlá ako agent: children.json, inak meno z EduPage)
        for i, (dm, prof) in enumerate(accounts, 1):
            cc = prihlas(Edupage, dm, prof)
            ids = deti_uctu(cc)
            for j, st in enumerate(ids, 1):
                lbl = f"school_{i}" if len(ids) == 1 else f"school_{i}_{j}"
                meno = cfg_dietata(names, i, j, len(ids)).get("meno") or meno_z_edupage(cc, st) or lbl
                if kid_id(meno) == kid:
                    c, dom = cc, dm
                    cc.switch_to_child(int(st))
                    break
            if c:
                break
            try: cc.logout()
            except Exception: pass
        if not c:
            out.update(ok=False, dovod="NEZNAME_DIETA"); return
        meal, sid = read_day(c, dom, d)
        if meal == "BEZ_JEDALNE":
            out.update(ok=False, dovod="JEDALEN_NIE_JE_V_EDUPAGE"); return
        if not meal or meal.get("isCooking") is False:
            out.update(ok=False, dovod="V_TEN_DEN_SA_NEVARI"); return
        s, objednany = stav(meal)
        limit = meal.get("prihlas_do" if prihlasit else "odhlas_do")
        out.update(stav_pred=s, objednany=objednany, termin=limit, jedlo=[r.get("nazov") for r in meal.get("rows") or [] if r][:3])
        if limit and datetime.datetime.now() > datetime.datetime.strptime(limit, "%Y-%m-%d %H:%M"):
            out.update(ok=False, dovod="TERMIN_UPLYNUL"); return
        if prihlasit and objednany:
            out.update(ok=False, dovod="UZ_JE_PRIHLASENY"); return
        if not prihlasit and not objednany:
            out.update(ok=False, dovod="UZ_JE_ODHLASENY"); return
        if not sid:
            out.update(ok=False, dovod="CHYBA_ID_STRAVNIKA"); return
        if not vykonat:
            out.update(ok=True, dovod="KONTROLA_OK"); return
        body = {"stravnikid": sid, "mysqlDate": d.isoformat(), "jids": {"2": "A" if prihlasit else "AX"}, "view": "pc_listok", "pravo": "Student"}
        resp = c.session.post(f"https://{dom}.edupage.org/menu/", timeout=25,
                              data={"akcia": "ulozJedlaStravnika", "jedlaStravnika": json.dumps(body)}).json()
        if resp.get("error"):
            out.update(ok=False, dovod="EDUPAGE_CHYBA", chyba=str(resp.get("error"))[:120]); return
        meal2, _ = read_day(c, dom, d)
        s2, obj2 = stav(meal2)
        out.update(stav_po=s2, ok=(obj2 if prihlasit else not obj2), dovod="VYKONANE" if (obj2 if prihlasit else not obj2) else "NEOVERENE")
    except Exception as e:
        out.update(ok=False, dovod="CHYBA", typ=kod_chyby(e))
    finally:
        try:
            if c: c.logout()
        except Exception: pass
        print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise SystemExit("DO_NOT_RUN_AS_ROOT")
    main()

