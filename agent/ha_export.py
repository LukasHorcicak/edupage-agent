#!/usr/bin/env python3
"""EduPage agent – export lokálnych údajov do Home Assistanta (senzory sensor.edupage_* a školský kalendár).
Z EduPage nečíta nič (bez prihlásenia). Do HA zapisuje iba stavy senzorov a udalosti kalendára cez REST API.
Bez notifikácií. Do logu idú iba počty a stavy, nikdy osobný obsah. --dry-run nič neodošle.
"""
import argparse
import json
import os
import re
import socket
import stat
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from nastavenia import BASE, CFG, VERZIA_AGENTA
from organizer import podozrive_pokyny, UPOZORNENIE_POKYNY

DATA = BASE / "data"
TOKEN = BASE / "secrets/ha_token"
HA_URL = CFG["home_assistant_url"]
TZ = ZoneInfo(CFG["timezone"])
KALENDAR = CFG["kalendar"]


def _deti():
    """school_N -> (id, meno) z výstupu agenta (žiadne mená napevno v kóde)."""
    try:
        doc = json.loads((DATA / "agent.json").read_text(encoding="utf-8"))
        return {k["school"]: (k["id"], k["meno"]) for k in doc.get("deti", []) if k.get("school") and k.get("id")}
    except Exception:
        return {}


CHILD = _deti()


def private_text(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise RuntimeError("UNSAFE_TOKEN_FILE")
    return path.read_text(encoding="utf-8").strip()


def load(name):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return None


def meal_state(day):
    if not isinstance(day, dict):
        return "nedostupné", {"foods": []}
    foods = [f.get("name") for f in day.get("foods") or [] if f.get("name")]
    if day.get("status") == "available" and foods:
        state = ", ".join(foods)[:250]
    elif day.get("status") == "error":
        state = "chyba"
    else:
        state = "nedostupné"
    attrs = {"foods": foods, "status": day.get("status"), "stale": bool(day.get("stale")),
             "stale_since": day.get("stale_since"), "prihlaseny": day.get("prihlaseny"), "odhlas_do": day.get("odhlas_do")}
    return state, attrs


def build():
    now = datetime.now(TZ)
    today, tomorrow = now.date().isoformat(), (now.date() + timedelta(days=1)).isoformat()
    out = {}
    meals = load("school-meals.json") or {}
    for s in meals.get("schools", []):
        if s.get("school") not in CHILD:
            continue
        cid, cname = CHILD[s["school"]]
        for label, day in (("dnes", today), ("zajtra", tomorrow)):
            st, at = meal_state((s.get("days") or {}).get(day))
            at.update({"date": day, "friendly_name": f"EduPage {cname} obed {label}", "icon": "mdi:food"})
            out[f"sensor.edupage_{cid}_obed_{label}"] = (st, at)
    sched = load("school-schedule.json") or {}
    for s in sched.get("schools", []):
        if s.get("school") not in CHILD:
            continue
        cid, cname = CHILD[s["school"]]
        lessons = s.get("lessons") or []
        subjects = [f"{l.get('period')}. {l.get('subject')} {str(l.get('start'))[:5]}" for l in lessons]
        out[f"sensor.edupage_{cid}_hodiny_zajtra"] = (
            len(lessons) if s.get("status") == "ok" else "unknown",
            {"date": sched.get("date"), "subjects": subjects, "substitution_status": s.get("substitution_status"),
             "friendly_name": f"EduPage {cname} hodiny (najbližší deň)", "unit_of_measurement": "hodín",
             "icon": "mdi:school"})
    hw = load("homework.json") or {}
    if hw.get("school") in CHILD:
        cid, cname = CHILD[hw["school"]]
        items = sorted(hw.get("homework") or [], key=lambda x: x.get("timestamp") or "", reverse=True)
        week_ago = (now - timedelta(days=7)).isoformat()
        recent = [x for x in items if (x.get("timestamp") or "") >= week_ago[:19]]
        out[f"sensor.edupage_{cid}_ulohy"] = (
            len(recent),
            {"latest": [{"date": (x.get("timestamp") or "")[:10], "text": (x.get("text") or "")[:200]} for x in items[:5]],
             "note": "Dátum zápisu nie je overený termín odovzdania.",
             "friendly_name": f"EduPage {cname} úlohy (7 dní)", "unit_of_measurement": "úloh",
             "icon": "mdi:notebook-edit"})
    build_agent(out, now)
    health(out, now)
    out["sensor.edupage_sync"] = (now.isoformat(timespec="seconds"),
                                  {"friendly_name": "EduPage posledný export", "icon": "mdi:sync"})
    return out


def build_agent(out, now):
    """EduPage agent 2.0 (data/agent.json) -> per-child sensors."""
    doc = load("agent.json") or {}
    today = now.date().isoformat()
    week_ago, two_weeks = (now.date() - timedelta(days=7)).isoformat(), (now.date() - timedelta(days=14)).isoformat()
    for k in doc.get("deti", []):
        if k.get("status") not in ("ok", "stale"):       # stale = posledné platné údaje pri výpadku
            continue
        cid, meno = k["id"], k["meno"]
        p = f"sensor.edupage_{cid}"
        pr = k.get("profil") or {}
        out[f"{p}_profil"] = (pr.get("typ") or "neznámy", {"meno": meno, "id": cid, "stupen": pr.get("stupen"), "zdroj": pr.get("zdroj"),
                              "dovody": pr.get("dovody"), "ma_znamky": pr.get("ma_znamky"), "ma_ulohy": pr.get("ma_ulohy"),
                              "ma_jedalen": pr.get("ma_jedalen"), "trieda": k.get("trieda"), "aktualizovane": k.get("aktualizovane"),
                              "oblasti": k.get("oblasti") or {}, "oblasti_aktualizovane": k.get("oblasti_aktualizovane") or {}, "stale": bool(k.get("stale")),
                              "posledna_chyba": k.get("posledna_chyba"), "friendly_name": f"EduPage {meno} profil", "icon": "mdi:account-school"})
        dni, chyby = {}, []
        for d, lessons in (k.get("rozvrh") or {}).items():
            if isinstance(lessons, list):
                dni[d] = [f"{(str(l['hodina']) + '. ') if l.get('hodina') else ''}{l.get('predmet')}{' – zrušená' if l.get('zrusena') else ''} ({l.get('od')})"
                          for l in lessons if l.get("predmet")]
            else:
                chyby.append(d)                              # rozvrh sa nepodarilo načítať (nie voľný deň)
        out[f"{p}_rozvrh_tyzden"] = (len(dni), {"dni": dni, "chyby": sorted(chyby), "zmeny": k.get("zmeny_rozvrhu") or {},
                                              "friendly_name": f"EduPage {meno} rozvrh na týždeň", "icon": "mdi:calendar-week"})
        z = k.get("znamky") or {}
        posl = z.get("posledne") or []
        out[f"{p}_znamky"] = (sum(1 for g in posl if (g.get("datum") or "") >= two_weeks),
                              {"posledne": [{x: g.get(x) for x in ("datum", "predmet", "znamka", "nazov")} for g in posl[:5]],
                               "priemery": z.get("priemery") or {}, "spolu": z.get("pocet", 0),
                               "oproti_triede": k.get("porovnanie_trieda") or {},
                               "vsetky": [{"datum": g.get("datum"), "predmet": g.get("predmet"), "znamka": g.get("znamka"),
                                           "za_co": (g.get("nazov") or "")[:100], "vaha": g.get("vaha"), "priemer_triedy": g.get("priemer_triedy"),
                                           "ucivo": [u[:150] for u in (g.get("ucivo") or [])[:3]]}
                                          for g in (z.get("vsetky") or posl)[:60]],
                               "friendly_name": f"EduPage {meno} známky (14 dní)", "unit_of_measurement": "známok", "icon": "mdi:numeric"})
        ul = [u for u in (k.get("ulohy") or []) if not u.get("hotovo")]
        upcoming = sorted([u for u in ul if (u.get("termin") or "") >= today], key=lambda u: u.get("termin") or "")
        out[f"{p}_ulohy"] = (len(upcoming), {"najblizsie": [{x: u.get(x) for x in ("termin", "predmet", "text", "etest", "zmenena")} for u in upcoming[:8]],
                                            "zmeny_uloh": (k.get("zmeny_uloh") or [])[:5],
                                            "posledne_zadane": [{x: u.get(x) for x in ("zadane", "predmet", "text")} for u in sorted(ul, key=lambda u: u.get("zadane") or "", reverse=True)[:5]],
                                            "historia": [{"termin": u.get("termin"), "predmet": u.get("predmet"), "hotovo": u.get("hotovo"),
                                                          "text": UPOZORNENIE_POKYNY if podozrive_pokyny(u.get("text")) else (u.get("text") or "")[:150]}
                                                         for u in sorted(k.get("ulohy") or [], key=lambda u: u.get("termin") or u.get("zadane") or "", reverse=True)[:40]],
                                            "note": "Termín je dátum hodiny, ku ktorej úloha patrí. História = úlohy za 3 týždne (aj hotové), podľa nich vidno preberané učivo.",
                                            "friendly_name": f"EduPage {meno} úlohy (nadchádzajúce)", "unit_of_measurement": "úloh", "icon": "mdi:notebook-edit"})
        sp = k.get("spravy") or []
        posl, budget = [], 9000                      # limit veľkosti atribútov v HA
        for s in [s for s in sp if len(s.get("text") or s.get("nahlad") or "") >= 25][:6]:   # bez krátkych odpovedí typu „Ďakujem“
            txt = s.get("text") or s.get("nahlad") or ""
            cut = txt[:min(1500, max(budget, 0))]
            if not cut:
                break
            budget -= len(cut)
            posl.append({"datum": s.get("datum"), "od": s.get("od"), "odpoved": s.get("odpoved"), "prilohy": s.get("prilohy"),
                         "prilohy_nazvy": s.get("prilohy_nazvy") or [], "potvrdit": bool(s.get("potvrdit")),
                         "text": cut, "skratene": len(cut) < len(txt) or bool(s.get("skratene")),
                         "podozriva": podozrive_pokyny(txt),            # pokyny pre asistenta: text sa nedáva LLM nástroju
                         "zhrnutie": (s.get("analyza") or {}).get("zhrnutie")})
        out[f"{p}_spravy"] = (sum(1 for s in sp if (s.get("datum") or "") >= week_ago), {"posledne": posl,
                              "friendly_name": f"EduPage {meno} správy (7 dní)", "unit_of_measurement": "správ", "icon": "mdi:email"})
        pz = k.get("profil_ziaka") or {}
        out[f"{p}_profil_ziaka"] = (pz.get("celkovy_priemer") if pz.get("celkovy_priemer") is not None else (pr.get("typ") or "unknown"),
                                    {**pz, "meno": meno, "typ": pr.get("typ"), "stupen": pr.get("stupen"),
                                     "friendly_name": f"EduPage {meno} profil žiaka", "icon": "mdi:card-account-details"})
        kn = k.get("ziacka_knizka")
        if kn:
            out[f"{p}_ziacka_knizka"] = (kn.get("pocet_znamok", 0), {"od": kn.get("od"), "roky": kn.get("roky") or {}, "zmeny": kn.get("zmeny") or [],
                                         "zmazane": kn.get("zmazane", 0), "pocet_uloh": kn.get("pocet_uloh", 0),
                                         "note": "Žiacka knižka – lokálny archív známok agenta (SQLite na serveri agenta).",
                                         "friendly_name": f"EduPage {meno} žiacka knižka", "unit_of_measurement": "známok", "icon": "mdi:book-education"})
        ak = [a for a in k.get("akcie") or [] if (a.get("do") or a["datum"]) >= today and a.get("typ") not in AKCIE_SKIP]
        zr = [a for a in k.get("akcie_zrusene") or [] if (a.get("do") or a["datum"]) >= today]
        out[f"{p}_akcie"] = (len(ak), {"najblizsie": ak[:10], "zrusene": zr[:5], "friendly_name": f"EduPage {meno} školské akcie", "icon": "mdi:calendar-star"})
        oz = [n for n in k.get("novinky") or [] if n.get("typ") == "NEWS"]
        out[f"{p}_oznamy"] = (sum(1 for n in oz if (n.get("datum") or "") >= week_ago),
                              {"posledne": [{x: n.get(x) for x in ("datum", "titulok", "nahlad")} for n in oz[:5]],
                               "friendly_name": f"EduPage {meno} oznamy školy (7 dní)", "unit_of_measurement": "oznamov", "icon": "mdi:bullhorn"})
        do = k.get("dochadzka") or {}
        out[f"{p}_dochadzka"] = (do.get("nepritomnosti_30d", 0), {"neospravedlnene": do.get("neospravedlnene", 0), "posledne": do.get("posledne") or [],
                                 "friendly_name": f"EduPage {meno} neprítomnosti (30 dní)", "icon": "mdi:account-clock"})
        navrhy = []
        for s in k.get("spravy") or []:
            a = s.get("analyza") or {}
            for u in a.get("udalosti") or []:
                if u.get("datum") and u["datum"] >= today:
                    navrhy.append({"typ": "udalosť", "datum": u["datum"], "co": u.get("co"), "od": s.get("od")})
            for p_ in a.get("peniaze") or []:
                if p_.get("do") and p_["do"] < today:
                    continue
                navrhy.append({"typ": "platba", "datum": p_.get("do"), "co": f"{p_.get('suma')} – {p_.get('naco') or ''}".strip(" –"), "od": s.get("od")})
            for p_ in a.get("priniest") or []:
                if not p_.get("kedy") or p_["kedy"] >= today:
                    navrhy.append({"typ": "priniesť", "datum": p_.get("kedy"), "co": p_.get("co"), "od": s.get("od")})
        DNI = ["pondelok", "utorok", "streda", "štvrtok", "piatok", "sobota", "nedeľa"]
        for n_ in navrhy:
            try:
                n_["den_v_tyzdni"] = DNI[datetime.fromisoformat(n_["datum"]).weekday()] if n_.get("datum") else None
            except ValueError:
                n_["den_v_tyzdni"] = None
        out[f"{p}_zo_sprav"] = (len(navrhy), {"navrhy": navrhy[:10],
                                "zhrnutia": [{"datum": (s.get("datum") or "")[:10], "od": s.get("od"), "zhrnutie": (s.get("analyza") or {}).get("zhrnutie")}
                                             for s in (k.get("spravy") or [])[:5] if s.get("analyza")],
                                "note": "Vytiahnuté lokálnym modelom zo správ učiteľov a automaticky zapísané do kalendára Škola; nepotvrdený dátum má v názve „(over dátum)“.",
                                "friendly_name": f"EduPage {meno} zo správ (návrhy)", "icon": "mdi:email-search"})
        pp = k.get("priprava") or {}
        out[f"{p}_priprava"] = (pp.get("den") or "unknown", {"predmety": pp.get("predmety") or [], "ulohy": pp.get("ulohy") or [],
                                "zbalit": pp.get("zbalit") or [], "precvicit": pp.get("precvicit") or [],
                                "friendly_name": f"EduPage {meno} príprava na najbližší deň", "icon": "mdi:bag-personal"})
        an = k.get("analyza") or {}
        if an:
            out[f"{p}_analyza"] = (len(an.get("zhorsenie") or []), {**an,
                                   "note": "Výpočty v Pythone z histórie Žiackej knižky (bez LLM). Trend = posledných 30 dní oproti predchádzajúcim 30; pri menej ako 2 známkach v období „málo údajov“.",
                                   "friendly_name": f"EduPage {meno} analýza prospechu", "icon": "mdi:chart-line"})
        og = k.get("organizer") or {}
        if og:
            out[f"{p}_organizer"] = (og.get("pozornost", 0), {**{x: og.get(x) for x in og if x != "pozornost"},
                                     "note": "Deterministický prehľad z údajov EduPage (bez LLM). Položky zo správ majú istotu; „na overenie“ = dátum alebo suma nie sú v texte správy.",
                                     "friendly_name": f"EduPage {meno} organizér", "icon": "mdi:calendar-check"})
        su = k.get("suplovanie") or []
        out[f"{p}_suplovanie"] = (sum(1 for s in su if any(d >= today for d in s.get("dni") or [])), {"oznamenia": su[:3],
                                  "friendly_name": f"EduPage {meno} suplovanie", "icon": "mdi:swap-horizontal"})
        # texty hlasových odpovedí z rovnakých senzorov (namiesto šablón Jinja v HA)
        try:
            from odpovede import odpovede
            senz = {e[len(p) + 1:]: v for e, v in out.items() if e.startswith(p + "_")}
            odp = odpovede(senz, meno, now.date())
            out[f"{p}_odpovede"] = (len(odp), {**odp, "meno": meno, "friendly_name": f"EduPage {meno} hlasové odpovede", "icon": "mdi:account-voice"})
        except Exception as e:
            print("ODPOVEDE_ERROR:", cid, type(e).__name__, str(e)[:80])


# ---- zdravie agenta (sensor.edupage_zdravie) ----
PLAN_PRACOVNE = (8, 9, 10, 11, 12, 13, 14, 15, 20, 22)   # zhodné s edupage-agent-sync.timer (Europe/Bratislava)
PLAN_NEDELA = (18,)
REZERVA_MIN = 30            # plánovaný beh sa hodnotí až 30 minút po termíne (beh trvá 1–3 minúty)
OFFLINE_BEHOV = 3           # 3 a viac vynechaných plánovaných behov za sebou = agent nefunguje
ZALOHA_MAX_HODIN = 50       # denná záloha + rezerva
DNI_SK = ["v pondelok", "v utorok", "v stredu", "vo štvrtok", "v piatok", "v sobotu", "v nedeľu"]


def posledny_planovany(now):
    """Posledný termín plánovanej synchronizácie, ktorý už mal dobehnúť (now - REZERVA_MIN)."""
    t = (now - timedelta(minutes=REZERVA_MIN)).replace(minute=0, second=0, microsecond=0)
    for _ in range(24 * 8):
        if (t.weekday() < 5 and t.hour in PLAN_PRACOVNE) or (t.weekday() == 6 and t.hour in PLAN_NEDELA):
            return t
        t -= timedelta(hours=1)
    return None


def vynechane_behy(gen, now):
    """Plánované termíny po poslednom zbere (gen), ktoré už mali dobehnúť a nedobehli (od najstaršieho)."""
    out, t = [], posledny_planovany(now)
    while t and (t - gen).total_seconds() > 360 and len(out) < 50:      # beh o t zapíše zber ~t+5 s
        out.append(t)
        t = posledny_planovany(t + timedelta(minutes=REZERVA_MIN) - timedelta(hours=1))
    return out[::-1]


def _kedy(t, now):
    """'dnes o 15:00' / 'včera o 22:00' / 'v piatok o 22:00' / '27. 11. o 22:00'"""
    t = t.astimezone(now.tzinfo) if t.tzinfo and now.tzinfo else t
    d = (now.date() - t.date()).days
    cas = f"{t.hour}:{t.minute:02d}"
    return f"dnes o {cas}" if d == 0 else (f"včera o {cas}" if d == 1 else (f"{DNI_SK[t.weekday()]} o {cas}" if d < 7 else f"{t.day}. {t.month}. o {cas}"))


def _cas(s):
    try:
        t = datetime.fromisoformat(str(s))
        return t if t.tzinfo else t.replace(tzinfo=TZ)
    except (TypeError, ValueError):
        return None


def _ollama_ok():
    if not CFG.get("ollama_url"):
        return None
    try:
        with urllib.request.urlopen(CFG["ollama_url"].rstrip("/") + "/api/tags", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _db_ok(path):
    import sqlite3
    if not path.exists():
        return None
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            c.close()
    except Exception:
        return False


NAZVY_OBL = {"predmety": "predmety", "rozvrh": "rozvrh", "znamky": "známky", "notifikacie": "úlohy a správy"}


def vyhodnot_zdravie(doc, now, zaloha=None, ollama=None, db=None, kalendar=None):
    """Čisté vyhodnotenie (testovateľné): vráti (stav, atribúty). stav = HEALTHY / DEGRADED / OFFLINE."""
    kontroly, problemy = {}, []

    def k(meno, stav, detail, veta=None):
        kontroly[meno] = {"stav": stav, "detail": detail}
        if stav != "OK" and veta:
            problemy.append((stav, veta))

    offline = False
    gen = _cas((doc or {}).get("generated_at"))
    slot = posledny_planovany(now)
    if not doc or not gen:
        k("zber", "FAIL", "agent.json chýba alebo je poškodený", "údaje agenta chýbajú")
        offline = True
    else:
        vynechane = vynechane_behy(gen, now)
        if len(vynechane) >= OFFLINE_BEHOV:
            k("zber", "FAIL", f"posledný zber {gen.isoformat()}, vynechaných behov {len(vynechane)}", f"posledný zber bol {_kedy(gen, now)}")
            offline = True
        elif vynechane:
            k("zber", "WARN", f"vynechané behy: {', '.join(t.isoformat() for t in vynechane)}", f"vynechal plánovaný zber {_kedy(vynechane[-1], now)}")
        else:
            k("zber", "OK", gen.isoformat())
    deti, ziadne_ok = {}, True
    for d in (doc or {}).get("deti", []):
        meno, st = d.get("meno") or d.get("id") or "?", d.get("status")
        obl = d.get("oblasti") or {}
        deti[meno] = {"status": st, "oblasti": obl, "chyba": d.get("error_type") or d.get("posledna_chyba"), "aktualizovane": d.get("aktualizovane")}
        if st in ("ok", "stale"):
            ziadne_ok = False
        if st == "stale":
            k(f"dieta_{meno}", "WARN", f"stale od {d.get('aktualizovane')}", f"{meno}: EduPage sa nedá načítať, používam údaje {_kedy(_cas(d.get('aktualizovane')) or now, now)}")
        elif st != "ok":
            k(f"dieta_{meno}", "FAIL", d.get("error_type") or "chyba", f"{meno}: údaje z EduPage nemám")
        else:
            zle = [NAZVY_OBL.get(o, o) for o, s in obl.items() if s != "OK"]
            k(f"dieta_{meno}", "WARN" if zle else "OK", ", ".join(f"{o}={s}" for o, s in obl.items()) or "ok",
              f"{meno}: {' a '.join(zle)} sa nepodarilo načítať" if zle else None)
    if doc and gen and (not deti or ziadne_ok):
        k("deti", "FAIL", "žiadne dieťa s platnými údajmi", "nemám platné údaje o žiadnom dieťati")
        offline = True
    if db is not None:
        k("databaza", "OK" if db else "FAIL", "quick_check ok" if db else "kontrola integrity zlyhala", None if db else "databáza Žiackej knižky je poškodená")
    if ollama is not None:
        k("ollama", "OK" if ollama else "WARN", "dostupná" if ollama else "nedostupná", None if ollama else "lokálny model na zhrnutie správ je nedostupný")
    if kalendar is not None:
        k("kalendar", "OK" if kalendar.get("stav") in ("OK", "VYPNUTY") else "WARN", kalendar.get("detail") or kalendar.get("stav"),
          "kalendár Škola sa nepodarilo aktualizovať")
    zt = _cas((zaloha or {}).get("cas"))
    if not zaloha:
        k("zaloha", "WARN", "zatiaľ žiadna záloha", "záloha zatiaľ nebola vytvorená")
    elif zaloha.get("chyba"):
        k("zaloha", "FAIL", zaloha["chyba"], "posledná záloha zlyhala")
    elif not zt or (now - zt).total_seconds() / 3600 > ZALOHA_MAX_HODIN:
        k("zaloha", "WARN", f"posledná {zaloha.get('cas')}", f"posledná záloha je stará, {_kedy(zt, now) if zt else 'neznámy čas'}")
    else:
        k("zaloha", "OK", f"{zaloha.get('posledna')} ({zaloha.get('cas')})")
    d14 = (now.date() - timedelta(days=14)).isoformat()
    nespr = sum(1 for d in (doc or {}).get("deti", []) for s in d.get("spravy") or []
                if (s.get("datum") or "") >= d14 and not s.get("analyza")) if CFG.get("ollama_url") else 0
    stav = "OFFLINE" if offline else ("DEGRADED" if problemy else "HEALTHY")
    if stav == "HEALTHY":
        veta = (f"EduPage agent funguje. Posledný zber {_kedy(gen, now)}"
                + (f", posledná záloha {_kedy(zt, now)}" if zt else "") + ". Všetko je v poriadku.")
    else:
        veta = ("EduPage agent nefunguje: " if stav == "OFFLINE" else "EduPage agent funguje obmedzene: ") + \
               "; ".join(v for _, v in sorted(problemy, key=lambda p: p[0] != "FAIL")[:3]) + "." + \
               (" Pozri logy služieb agenta na serveri." if stav == "OFFLINE" else "")
    return stav, {"verzia": VERZIA_AGENTA, "veta": veta, "kontroly": kontroly, "deti": deti,
                  "posledny_zber": gen.isoformat() if gen else None, "planovany_zber": slot.isoformat() if slot else None,
                  "posledna_zaloha": (zaloha or {}).get("cas"), "nespracovane_spravy": nespr,
                  "pocet_problemov": len(problemy), "posledny_export": now.isoformat(timespec="seconds"),
                  "friendly_name": "EduPage zdravie agenta", "icon": "mdi:heart-pulse"}


def health(out, now, kalendar=None):
    stav, at = vyhodnot_zdravie(load("agent.json"), now, zaloha=load("zaloha-stav.json"), ollama=_ollama_ok(),
                                db=_db_ok(DATA / "ziacka_knizka.sqlite"), kalendar=kalendar)
    out["sensor.edupage_zdravie"] = (stav, at)
    return stav


# ---- spoľahlivé REST volania (opakovanie s pauzou, timeouty) ----
RETRY_PAUZY = (1, 3)        # pauzy medzi pokusmi v sekundách -> spolu 3 pokusy
_spi = time.sleep           # v testoch nahradené


def _nespojene(exc):
    """Spojenie sa vôbec nenadviazalo (požiadavka do HA neodišla) – bezpečné zopakovať aj neidempotentné volanie."""
    r = getattr(exc, "reason", exc)
    return isinstance(r, (ConnectionRefusedError, socket.gaierror)) or getattr(r, "errno", None) in (101, 111, 113)


def opakuj(fn, idempotentne=True, popis=""):
    """Zavolá fn(); pri dočasnej chybe (výpadok spojenia, timeout, HTTP 5xx/429) zopakuje po RETRY_PAUZY.
    Neidempotentné volanie (vytvorenie udalosti) sa opakuje iba vtedy, keď spojenie vôbec nevzniklo.
    HTTP 4xx (okrem 429) sa neopakuje – zlý token alebo požiadavka sa opakovaním neopraví."""
    for i in range(len(RETRY_PAUZY) + 1):
        try:
            return fn()
        except urllib.error.HTTPError as exc:
            docasna = exc.code >= 500 or exc.code == 429
            if not docasna or not idempotentne or i == len(RETRY_PAUZY):
                raise
        except (urllib.error.URLError, OSError) as exc:
            if (not idempotentne and not _nespojene(exc)) or i == len(RETRY_PAUZY):
                raise
        print(f"HA_RETRY: {popis or 'volanie'} pokus {i + 2}/{len(RETRY_PAUZY) + 1}")
        _spi(RETRY_PAUZY[i])


def _urlopen_json(req, timeout):
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def ha_call(token, path, body, response=False, idempotentne=False):
    url = f"{HA_URL}{path}" + ("?return_response" if response else "")
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return opakuj(lambda: _urlopen_json(req, 15), idempotentne=idempotentne, popis=path)


AKCIE_SKIP = {"ctlesson", "ctevent"}               # triednické hodiny / práce – nie pre rodičov
TAG = re.compile(r"\[edupage:([0-9a-f]{12})\]")


def _norm(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


from organizer import datum_overeny, udalosti_spravy  # noqa: E402  (spoločné overenie dátumu a zlúčenie udalostí zo správ)


def _podobne(a, b):
    import difflib
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio() >= 0.6


def _zid(*parts):
    import hashlib
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def calendar_items(doc, start, end):
    """Položky školského kalendára: (summary, start, end_exclusive, description, zdroj_id).
    zdroj_id je stabilný podľa pôvodu (úloha / akcia / správa) – podľa neho sa udalosť aktualizuje alebo ruší."""
    items = []
    s_iso, e_iso = start.isoformat(), end.isoformat()
    nxt = lambda d: (datetime.fromisoformat(d) + timedelta(days=1)).date().isoformat()
    for k in doc.get("deti", []):
        m, kid = k["meno"], k.get("student_id") or k.get("id") or k["meno"]
        for u in k.get("ulohy") or []:
            t = u.get("termin")
            if u.get("hotovo") or not t or t < s_iso or t > e_iso:
                continue
            nazov = f"{m}: {'e-test' if u.get('etest') else 'úloha'} – {u.get('predmet') or 'predmet?'}"
            items.append((nazov, t, nxt(t), u.get("text") or "", _zid("u", kid, u.get("predmet"), t, (u.get("text") or "")[:80])))
        akcie_k = []
        for a, zrusena in [(a, False) for a in k.get("akcie") or []] + [(a, True) for a in k.get("akcie_zrusene") or []]:
            d, do = a.get("datum"), a.get("do") or a.get("datum")
            if a.get("typ") in AKCIE_SKIP or not d or do < s_iso or d > e_iso:
                continue
            popis = "Školská akcia z EduPage" + (f", od {a['hodina']}. hodiny" if a.get("hodina") and not a.get("cely_den") else "") \
                    + (f", {a['trvanie']} hod." if a.get("trvanie") and not a.get("cely_den") else "") + (". Akcia bola zrušená." if zrusena else "")
            zac = " (začiatok)" if a.get("typ") == "sholiday" and not a.get("do") else ""
            items.append((f"{m}: {'ZRUŠENÉ – ' if zrusena else ''}{a['nazov']}{zac}", d, nxt(do), popis, _zid("a", kid, a.get("typ"), a["nazov"], d)))
            akcie_k.append((d, a["nazov"]))
        for s in k.get("spravy") or []:
            an, txt, sd = s.get("analyza") or {}, s.get("text") or s.get("nahlad") or "", s.get("datum") or ""
            src = f"Zo správy: {s.get('od') or 'škola'}, {sd[:10]}. {an.get('zhrnutie') or ''}".strip()
            cand = [(u.get("datum"), (u.get("co") or "").strip()[:80], "u") for u in udalosti_spravy(an)]
            cand += [(p.get("do"), f"zaplatiť {p.get('suma')}" + (f" – {p['naco']}" if p.get("naco") else ""), "p") for p in an.get("peniaze") or []]
            cand += [(p.get("kedy"), f"priniesť {(p.get('co') or '').strip()[:70]}", "n") for p in an.get("priniest") or []]
            if an.get("reakcia") and an.get("termin_reakcie"):
                cand.append((an["termin_reakcie"], f"rodič: {an['reakcia'][:70]}", "r"))
            sprava = _zid(sd[:16], s.get("od"), txt[:200])         # identita správy (nezávisí od formulácie LLM)
            poradie = {}
            for d, co, druh in cand:
                if not d or not co or d < s_iso or d > e_iso:
                    continue
                if any(ad == d and _podobne(an_, co) for ad, an_ in akcie_k):
                    continue                          # už je v kalendári ako školská akcia
                ok = datum_overeny(d, txt, sd)
                poradie[(druh, d)] = poradie.get((druh, d), 0) + 1
                items.append((f"{m}: {co[0].upper() + co[1:]}" + ("" if ok else " (over dátum)"), d, nxt(d), src,
                              _zid("s", kid, sprava, druh, d, poradie[(druh, d)])))
    uniq, videne = [], set()
    for it in items:
        if it[4] not in videne:
            videne.add(it[4]); uniq.append(it)
    return uniq


class HaWS:
    """Minimálny WebSocket klient pre HA (iba štandardná knižnica) – na úpravu a mazanie udalostí kalendára."""

    def __init__(self, base_url, token, timeout=15):
        import base64, os as _os, socket, ssl
        from urllib.parse import urlparse
        u = urlparse(base_url)
        port = u.port or (443 if u.scheme == "https" else 80)
        s = socket.create_connection((u.hostname, port), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname) if u.scheme == "https" else s
        key = base64.b64encode(_os.urandom(16)).decode()
        self.sock.sendall((f"GET /api/websocket HTTP/1.1\r\nHost: {u.hostname}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            ch = self.sock.recv(1024)
            if not ch:
                raise ConnectionError("WS_HANDSHAKE")
            resp += ch
        if b" 101 " not in resp.split(b"\r\n", 1)[0]:
            raise ConnectionError("WS_HANDSHAKE")
        self._buf, self._id = resp.split(b"\r\n\r\n", 1)[1], 0
        self.recv()                                          # auth_required
        self.send({"type": "auth", "access_token": token})
        if self.recv().get("type") != "auth_ok":
            raise PermissionError("WS_AUTH")

    @staticmethod
    def frame(payload: bytes, mask_key: bytes) -> bytes:
        n = len(payload)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else (bytes([0x80 | 126]) + n.to_bytes(2, "big") if n < 65536
                                                                     else bytes([0x80 | 127]) + n.to_bytes(8, "big")))
        return head + mask_key + bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

    def _read(self, n):
        while len(self._buf) < n:
            ch = self.sock.recv(65536)
            if not ch:
                raise ConnectionError("WS_CLOSED")
            self._buf += ch
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send(self, obj):
        import os as _os
        self.sock.sendall(self.frame(json.dumps(obj, ensure_ascii=False).encode("utf-8"), _os.urandom(4)))

    def recv(self):
        data = b""
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = int.from_bytes(self._read(2), "big")
            elif n == 127:
                n = int.from_bytes(self._read(8), "big")
            payload = self._read(n)
            op = b1 & 0x0F
            if op == 9:                                      # ping -> pong
                import os as _os
                self.sock.sendall(bytes([0x8A, 0x80]) + _os.urandom(4)); continue
            if op == 8:
                raise ConnectionError("WS_CLOSED")
            data += payload
            if b1 & 0x80:
                return json.loads(data.decode("utf-8"))

    def call(self, typ, **kw):
        self._id += 1
        self.send({"id": self._id, "type": typ, **kw})
        while True:
            m = self.recv()
            if m.get("id") == self._id and m.get("type") == "result":
                if not m.get("success"):
                    raise RuntimeError(f"WS_{(m.get('error') or {}).get('code', 'ERROR')}")
                return m.get("result")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class HAKalendar:
    """Operácie nad kalendárom HA: čítanie a vytváranie cez REST, úprava a mazanie cez WebSocket."""

    def __init__(self, token, entity):
        self.token, self.entity, self.ws = token, entity, None

    def udalosti(self, start, end):
        req = urllib.request.Request(f"{HA_URL}/api/calendars/{self.entity}?start={start}T00:00:00&end={end}T23:59:59",
                                     headers={"Authorization": f"Bearer {self.token}"})
        return opakuj(lambda: _urlopen_json(req, 15), popis="calendar list")

    def vytvor(self, summ, d, d_end, desc):
        ha_call(self.token, "/api/services/calendar/create_event", {"entity_id": self.entity, "summary": summ,
                "description": desc, "start_date": d, "end_date": d_end})

    def _w(self):
        if self.ws is None:
            self.ws = HaWS(HA_URL, self.token)
        return self.ws

    def uprav(self, uid, summ, d, d_end, desc):
        self._w().call("calendar/event/update", entity_id=self.entity, uid=uid,
                       event={"summary": summ, "dtstart": d, "dtend": d_end, "description": desc})

    def zmaz(self, uid):
        self._w().call("calendar/event/delete", entity_id=self.entity, uid=uid)

    def zavri(self):
        if self.ws:
            self.ws.close()


def _den(x):
    return str((x or {}).get("date") or (x or {}).get("dateTime") or "")[:10]


def zosulad_kalendar(kal, items, mena, dnes, koniec, mazat=True):
    """Zosúladí kalendár s položkami agenta. Mení a ruší IBA udalosti so značkou [edupage:…]; staršie udalosti agenta
    bez značky (rovnaké meno, deň a podobný názov, nie „Pridané hlasom“) si raz osvojí; ručné udalosti nemení."""
    stat = {"pridane": 0, "upravene": 0, "zmazane": 0, "osvojene": 0}
    ev = kal.udalosti(dnes.isoformat(), koniec.isoformat())
    tagged, cudzie = {}, []
    for e in ev:
        m = TAG.search(e.get("description") or "")
        (tagged.__setitem__(m.group(1), e) if m else cudzie.append(e))
    chcene = {it[4]: it for it in items}
    for zid, (summ, d, d_end, desc, _) in chcene.items():
        popis = f"{desc[:450]}\n\n[edupage:{zid}]".strip()
        e = tagged.get(zid)
        if e:
            if (e.get("summary"), _den(e.get("start")), _den(e.get("end"))) != (summ, d, d_end):
                kal.uprav(e["uid"], summ, d, d_end, popis); stat["upravene"] += 1
            continue
        kand = next((c for c in cudzie if _den(c.get("start")) == d and "Pridané hlasom" not in (c.get("description") or "")
                     and any((c.get("summary") or "").startswith(f"{mm}: ") for mm in mena)
                     and _podobne((c.get("summary") or "").replace(" (over dátum)", "").replace(" (začiatok)", ""),
                                  summ.replace(" (over dátum)", "").replace(" (začiatok)", ""))), None)
        if kand:
            kal.uprav(kand["uid"], summ, d, d_end, popis); cudzie.remove(kand); stat["osvojene"] += 1
        else:
            kal.vytvor(summ, d, d_end, popis); stat["pridane"] += 1
    if not mazat:                                        # výpadok EduPage alebo oblasti: nič nemazať
        stat["mazanie"] = "pozastavene"
        return stat
    for zid, e in tagged.items():
        if zid not in chcene and _den(e.get("start")) >= dnes.isoformat():
            kal.zmaz(e["uid"]); stat["zmazane"] += 1          # úloha hotová/odstránená, termín zo správy sa zmenil
    # staršie (neoznačené) udalosti agenta zo správ a akcií sa zmažú iba vtedy, ak ich v ten deň nahrádza nová položka toho dieťaťa
    for c in cudzie:
        d = c.get("description") or ""
        meno_c = next((mm for mm in mena if (c.get("summary") or "").startswith(f"{mm}: ")), None)
        nahrada = meno_c and any(it[1] == _den(c.get("start")) and it[0].startswith(f"{meno_c}: ") for it in chcene.values())
        if _den(c.get("start")) >= dnes.isoformat() and d.startswith(("Zo správy:", "Školská akcia z EduPage")) and nahrada:
            kal.zmaz(c["uid"]); stat["stare_zmazane"] = stat.get("stare_zmazane", 0) + 1
    return stat


def sync_calendar(token, now):
    """Úlohy, školské akcie a termíny zo správ -> školský kalendár: pridá, upraví, označí zrušené, zmaže zaniknuté."""
    if not KALENDAR:
        print("CALENDAR: VYPNUTY"); return {"stav": "VYPNUTY"}
    doc = load("agent.json") or {}
    start, end = now.date(), now.date() + timedelta(days=180)
    kal = HAKalendar(token, KALENDAR)
    try:
        deti = doc.get("deti", [])
        mazat = bool(deti) and all(k.get("status") == "ok" and all(v == "OK" for v in (k.get("oblasti") or {}).values()) for k in deti)
        st = zosulad_kalendar(kal, calendar_items(doc, start, end), [k["meno"] for k in deti], start, end, mazat=mazat)
        print("CALENDAR:", " ".join(f"{k}={v}" for k, v in st.items()))
        return {"stav": "OK", "detail": " ".join(f"{k}={v}" for k, v in st.items())}
    except Exception as e:
        print("CALENDAR_ERROR:", type(e).__name__, str(e)[:60])
        return {"stav": "CHYBA", "detail": type(e).__name__}
    finally:
        kal.zavri()

def post(token, entity, state, attrs):
    body = json.dumps({"state": state, "attributes": attrs}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{HA_URL}/api/states/{entity}", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    def _raz():
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status
    return opakuj(_raz, popis=entity)          # nastavenie stavu je idempotentné


def zamok_exportu(cesta=None):
    """Nezablokujúci zámok (flock na priečinku data/ – netreba zapisovať, funguje aj pri ReadOnlyPaths).
    Vráti otvorený deskriptor (držať do konca behu) alebo None, ak už beží iný export."""
    import fcntl
    fd = os.open(str(cesta or DATA), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="build sensors, print ids/counts only, send nothing")
    args = ap.parse_args()
    if os.geteuid() == 0:
        raise RuntimeError("DO_NOT_RUN_AS_ROOT")
    sensors = build()
    print("HA_EXPORT_SENSORS:", len(sensors))
    for eid, (st, at) in sensors.items():
        kind = "count" if isinstance(st, int) else ("len=%d" % len(str(st)))
        print("HA_SENSOR:", eid, kind)
    if args.dry_run:
        print("HA_EXPORT: DRY_RUN (HA_CALLS: 0)")
        return
    if not TOKEN.exists():
        print("HA_EXPORT: SKIPPED_NO_TOKEN – vytvor secrets/ha_token (long-lived token z HA, práva 0600), pozri secrets/README.md")
        return
    zamok = zamok_exportu()
    if zamok is None:
        print("HA_EXPORT: SKIPPED_LOCKED – iný export práve beží")
        return
    token = private_text(TOKEN)
    ok = 0
    for eid, (st, at) in sensors.items():
        try:
            if post(token, eid, st, at) in (200, 201):
                ok += 1
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                print(f"HA_EXPORT_ERROR: {exc.code} – Home Assistant odmietol token. Skontroluj secrets/ha_token (platný long-lived token).")
                raise SystemExit(1)
            print("HA_EXPORT_ERROR:", eid, "HTTP", exc.code)
        except (urllib.error.URLError, OSError) as exc:
            print(f"HA_EXPORT_ERROR: Home Assistant nie je dostupný na {HA_URL} ({type(exc).__name__}). "
                  "Skontroluj home_assistant_url v config/agent.json.")
            raise SystemExit(1)
    print("HA_EXPORT_OK:", ok, "/", len(sensors))
    kal = sync_calendar(token, datetime.now(TZ))
    zd = {}                                              # zdravie znova, už s výsledkom kalendára
    stav = health(zd, datetime.now(TZ), kalendar=kal)
    try:
        post(token, "sensor.edupage_zdravie", *zd["sensor.edupage_zdravie"])
        print("HA_ZDRAVIE:", stav, "problemov=%d" % zd["sensor.edupage_zdravie"][1]["pocet_problemov"])
    except Exception as e:
        print("HA_ZDRAVIE_ERROR:", type(e).__name__)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("HA_EXPORT_FAILED:", type(exc).__name__)
        raise SystemExit(1)

