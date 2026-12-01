#!/usr/bin/env python3
"""Texty hlasových odpovedí (namiesto šablón Jinja v HA).

Skladajú sa z rovnakých senzorov, ktoré vidí HA, takže odpovede sú totožné s pôvodnými šablónami,
ale dajú sa testovať a HA balíček ostáva malý. Výsledok ide do senzora sensor.edupage_<dieťa>_odpovede:
  jednoduché texty (prehlad, znamky, ulohy, …) a slovníky pre otázky s parametrom
  (priemer_predmet, znamky_predmet, preco_predmet, rozvrh_den).
"""
import datetime, re

DNI = ["pondelok", "utorok", "stredu", "štvrtok", "piatok", "sobotu", "nedeľu"]
MESIACE_G = ["januára", "februára", "marca", "apríla", "mája", "júna", "júla", "augusta", "septembra", "októbra", "novembra", "decembra"]
SLOVA = {"1": "jednotka", "2": "dvojka", "3": "trojka", "4": "štvorka", "5": "päťka"}


def _c(x):
    """Číslo s desatinnou čiarkou ako v šablónach (1.31 -> '1,31')."""
    return str(x).replace(".", ",")


def _d(s):
    return datetime.date.fromisoformat(str(s)[:10])


def _bez_bodky(s):
    return re.sub(r"[.]+$", "", str(s or ""))


def _pl(n, a, b, c):
    return a if n == 1 else (b if n < 5 else c)


def _znamka_cislo(z):
    """'1' / '1.0' -> '1'; '1-' -> '1-'; ostatné bez zmeny."""
    s = str(z if z is not None else "").strip()
    return s[:-2] if re.fullmatch(r"[1-5]\.0", s) else s


def _znamka_slovom(z):
    s = str(z if z is not None else "").strip()
    if re.fullmatch(r"[1-5](\.0)?", s):
        return SLOVA[s[0]]
    if re.fullmatch(r"[1-5]-", s):
        return SLOVA[s[0]] + " mínus"
    if re.fullmatch(r"[1-5]\+", s):
        return SLOVA[s[0]] + " plus"
    return s.replace("%", " percent")


def _cist(lessons):
    """'1. Matematika (08:00)' -> 'Matematika'; zrušená hodina ostáva ako 'Matematika – zrušená'."""
    return [re.sub(r" [(][0-9:]+[)]$", "", re.sub(r"^[0-9]+[.] ", "", x)) for x in lessons]


def _pocet(l):
    """Počet skutočných hodín (bez zrušených)."""
    return sum(1 for x in l if not x.endswith(" – zrušená"))


# hlasové odpovede podľa oblasti, z ktorej vychádzajú (pre poznámku o neaktuálnych údajoch)
MAPA_ODPOVEDI = {"rozvrh": ["priprava", "hodiny", "rozvrh_den"],
                 "znamky": ["znamky", "priemery", "priemer_predmet", "znamky_predmet", "preco_predmet", "trieda", "profil", "knizka"],
                 "notifikacie": ["ulohy", "dochadzka", "suplovanie", "akcie_cast", "spravy_cast", "prehlad"]}
MIESANE = {"prehlad", "profil"}     # súhrny z viacerých oblastí: pri chybe sa iba pripojí upozornenie


def _oznac_neaktualne(o, profil_attrs, meno):
    """STALE: k odpovedi sa pripojí, z kedy sú údaje. ERROR (žiadne platné údaje): odpoveď sa nahradí
    vetou, že sa údaje nepodarilo načítať – prázdny zoznam sa nevydáva za „nemá nič“."""
    import organizer
    na = organizer.neaktualne(profil_attrs or {}, list(MAPA_ODPOVEDI))
    for obl, (stav, cas) in na.items():
        pozn = organizer.poznamka((stav, cas), obl)
        chyba = f"{meno}: {organizer.NAZVY_OBLASTI[obl]} sa z EduPage nepodarilo načítať, skúsim to pri ďalšej synchronizácii."

        def uprav(t, kluc):
            if not isinstance(t, str) or not t:
                return t
            if stav == "ERROR" and kluc not in MIESANE:
                return chyba + (" " if kluc.endswith("_cast") else "")
            return t if pozn in t else (t.rstrip() + " " + pozn + (" " if kluc.endswith("_cast") else ""))
        for k in MAPA_ODPOVEDI[obl]:
            if k == "znamky" and o.get("znamky_info"):        # škôlka / bez známok: nie je čo označovať
                continue
            if isinstance(o.get(k), dict):
                o[k] = {kk: uprav(v, k) for kk, v in o[k].items()}
            elif k in o:
                o[k] = uprav(o[k], k)
    o["neaktualne_oblasti"] = {k: s for k, (s, _) in na.items()}
    return o


def odpovede(s, meno, today):
    """s = {prípona: (stav, atribúty)} senzorov dieťaťa (profil, znamky, ulohy, …)."""
    st = lambda k: (s.get(k) or (None, {}))[0]
    at = lambda k: (s.get(k) or (None, {}))[1] or {}
    ms = st("profil") == "materská škola"
    o = {}
    zajtra = today + datetime.timedelta(days=1)

    # príprava na najbližší deň
    den = st("priprava")
    if not den or den == "unknown":
        o["priprava"] = "Údaje o najbližšom dni zatiaľ nemám."
    else:
        dt, pa = _d(den), at("priprava")
        kedy = "zajtra" if dt == zajtra else f"v {DNI[dt.weekday()]} {dt.day}. {dt.month}."
        pr = pa.get("predmety") or []
        if ms:
            o["priprava"] = f"{kedy.capitalize()} má {meno} v škôlke: {', '.join(pr)}."
        else:
            t = f"{kedy.capitalize()} má {meno} {len(pr)} {_pl(len(pr), 'predmet', 'predmety', 'predmetov')}: {', '.join(pr)}. "
            ul = pa.get("ulohy") or []
            t += ("Úlohy: " + "".join(f"{u.get('predmet')}: {_bez_bodky(u.get('text'))}. " for u in ul)) if ul else "Úlohy na ten deň nie sú zapísané. "
            if pa.get("zbalit"):
                t += f"Nezabudnúť: {', '.join(pa['zbalit'])}. "
            pc = pa.get("precvicit") or []
            if pc:
                t += "Odporúčam precvičiť: " + "; ".join(f"{p['predmet']}" + (f", tému {p['tema']}" if p.get("tema") else "") + f" ({', '.join(p.get('dovody') or [])})" for p in pc) + "."
            else:
                t += "Známky z týchto predmetov sú v poriadku, nič netreba precvičovať."
            o["priprava"] = t

    # porovnanie s triedou
    ot = at("znamky").get("oproti_triede") or {}
    if ms:
        o["trieda"] = f"{meno} chodí do škôlky, známky v EduPage nemá."
    elif not ot:
        o["trieda"] = "Porovnanie s triedou zatiaľ nemám."
    else:
        l = [k for k, v in ot.items() if v <= -0.2]
        h = [k for k, v in ot.items() if v >= 0.2]
        r = [k for k, v in ot.items() if -0.2 < v < 0.2]
        o["trieda"] = "Oproti priemeru triedy: " + (f"lepšie v predmetoch {', '.join(l)}. " if l else "") + \
                      (f"Na úrovni triedy v predmetoch {', '.join(r)}. " if r else "") + (f"Horšie v predmetoch {', '.join(h)}." if h else "")

    # prehľad
    za, ua, dr = at("znamky"), at("ulohy"), at("profil_ziaka").get("dochadzka") or {}
    if ms:
        t = f"{meno} chodí do škôlky. "
        r = at("rozvrh_tyzden").get("dni") or {}
        if r:
            t += f"Najbližší deň má na programe {len(r[sorted(r)[0]])} aktivít. "
    else:
        stupen = at("profil").get("stupen")
        t = f"{meno}{' (' + stupen + ')' if stupen else ''}: "
        pr = za.get("priemery") or {}
        if pr:
            t += "priemery " + ", ".join(f"{k} {_c(v)}" for k, v in pr.items()) + ". "
        zn = za.get("posledne") or []
        if zn:
            d = _d(zn[0]["datum"])
            t += f"Posledná známka {zn[0]['predmet']} {_znamka_cislo(zn[0]['znamka'])} z {d.day}. {d.month}. "
        ul = ua.get("najblizsie") or []
        t += f"Nadchádzajúce úlohy: {len(ul)}, najbližšia {ul[0]['predmet']} na {DNI[_d(ul[0]['termin']).weekday()]}. " if ul else "Žiadne nadchádzajúce úlohy. "
    nh = int(dr.get("neospravedlnene_hodiny") or 0)
    t += f"Vymeškané v tomto školskom roku: {'' if ms else str(int(dr.get('hodiny') or 0)) + ' hodín, '}{int(dr.get('dni') or 0)} dní" + \
         (f", neospravedlnené hodiny {nh}" if nh > 0 else "") + f". Správy za týždeň: {int(st('spravy') or 0)}."
    o["prehlad"] = t

    # obedy
    for kedy in ("zajtra", "dnes"):
        v, a = st(f"obed_{kedy}"), at(f"obed_{kedy}")
        if v in (None, "unknown", "unavailable"):
            t = "Údaje z EduPage zatiaľ nemám."
        elif v == "nedostupné":
            t = (f"{'Škôlka' if ms else 'Škola'}, kam chodí {meno}, jedálny lístok v EduPage nezverejňuje."
                 if not at("profil").get("ma_jedalen") else f"{meno} nemá na {kedy} v EduPage jedálny lístok.")
        elif v == "chyba":
            t = "Jedálny lístok sa nepodarilo načítať z EduPage."
        else:
            t = f"{kedy.capitalize()} má {meno} na obed {', '.join(a.get('foods') or [])}." + \
                (" Je to ranný údaj z EduPage." if a.get("stale") else "") + (" Obed je odhlásený." if a.get("prihlaseny") is False else "")
        o[f"obed_{kedy}"] = t

    # rozvrh: zajtra / najbližší deň a jednotlivé dni
    r = at("rozvrh_tyzden").get("dni") or {}
    chyby = set(at("rozvrh_tyzden").get("chyby") or [])
    k = sorted(x for x in r if x >= zajtra.isoformat())
    zk = zajtra.isoformat()
    if zk in chyby:                                     # chyba načítania ≠ voľný deň
        o["hodiny"] = f"Rozvrh na zajtra sa z EduPage nepodarilo načítať."
    elif zajtra.weekday() < 5 and zk not in r and (r or chyby):
        o["hodiny"] = f"Rozvrh na zajtra z EduPage nemám."
    elif not k:
        o["hodiny"] = "Rozvrh z EduPage zatiaľ nemám."
    else:
        dt, l = _d(k[0]), _cist(r[k[0]])
        n = _pocet(l)
        ktory = f"{'vo' if dt.weekday() == 3 else 'v'} {DNI[dt.weekday()]} {dt.day}. {dt.month}."
        t = (f"Zajtra {meno} {'do škôlky nejde' if ms else 'nemá školu'}. Najbližšie {ktory} " if k[0] != zk else "Zajtra ")
        t += (f"má v škôlke na programe {n} aktivít." if ms else ("nemá žiadne hodiny." if not n else
              f"má {n} {_pl(n, 'hodinu', 'hodiny', 'hodín')}: {', '.join(l)}."))
        o["hodiny"] = t
    rd = {}
    for d in sorted(chyby):
        dt = _d(d)
        txt = f"Rozvrh na {DNI[dt.weekday()]} {dt.day}. {dt.month}. sa z EduPage nepodarilo načítať."
        rd.setdefault(str(dt.weekday()), txt)
        if dt == today:
            rd["dnes"] = txt
        if dt == zajtra:
            rd["zajtra"] = txt
    for d in sorted(r):
        dt, l = _d(d), _cist(r[d])
        txt = (f"V {DNI[dt.weekday()]} {dt.day}. {dt.month}. nemá {meno} nič." if not l else
               f"V {DNI[dt.weekday()]} {dt.day}. {dt.month}. má {meno}{' v škôlke' if ms else ''}: {', '.join(l)}.")
        rd.setdefault(str(dt.weekday()), txt)
        if dt == today:
            rd["dnes"] = txt
        if dt == zajtra:
            rd["zajtra"] = txt
    o["rozvrh_den"] = rd

    # úlohy
    v = st("ulohy")
    if ms:
        o["ulohy"] = f"{meno} chodí do škôlky, domáce úlohy v EduPage nemá."
    elif not at("profil").get("ma_ulohy"):
        o["ulohy"] = f"{meno} nemá v EduPage domáce úlohy."
    elif not v:
        o["ulohy"] = f"{meno} nemá v EduPage žiadne nadchádzajúce úlohy."
    else:
        n = int(v)
        o["ulohy"] = f"{meno} má {n} {_pl(n, 'úlohu', 'úlohy', 'úloh')}. " + "".join(
            f"Na {DNI[_d(u['termin']).weekday()]} {u.get('predmet') or ''}: {_bez_bodky(u.get('text'))}. " for u in (ua.get("najblizsie") or [])[:3])

    # známky
    pr = za.get("priemery") or {}
    info = (f"{meno} chodí do škôlky, známky v EduPage nemá." if ms else
            (f"{meno} nemá v EduPage známky." if not at("profil").get("ma_znamky") else None))
    o["znamky_info"] = info
    if info:
        o["znamky"] = info
    else:
        l = za.get("posledne") or []
        if not l:
            o["znamky"] = f"{meno} zatiaľ nemá žiadne známky."
        else:
            t = f"Za posledné dva týždne {meno} novú známku nemá. " if int(st("znamky") or 0) == 0 else ""
            o["znamky"] = t + "Posledné známky: " + ", ".join(
                f"{_d(g['datum']).day}. {_d(g['datum']).month}. {g['predmet']} {_znamka_cislo(g['znamka'])}" for g in l[:3]) + "."
    o["priemery"] = info or ("Priemery známok zatiaľ nemám." if not pr else f"{meno} má priemery: " + ", ".join(f"{k} {_c(v)}" for k, v in pr.items()) + ".")
    o["priemer_predmet"] = {} if info else {k: f"Z predmetu {k} má {meno} priemer {_c(v)}." for k, v in pr.items()}
    zp = {}
    for p in ([] if info else pr):
        l = [g for g in za.get("vsetky") or [] if g.get("predmet") == p]
        t = f"{p}: {len(l)} {_pl(len(l), 'známka', 'známky', 'známok')}, priemer {_c(pr[p])}. " + "; ".join(
            f"{_d(g['datum']).day}. {_d(g['datum']).month}. {_znamka_slovom(g['znamka'])}" + (f" ({g['za_co']})" if g.get("za_co") else "") for g in l[:8]) + "."
        zp[p] = t + (" Ďalšie staršie sú v EduPage." if len(l) > 8 else "")
    o["znamky_predmet"] = zp
    pp = {}
    for p, x in ({} if info else (at("analyza").get("predmety") or {})).items():
        sl = x.get("slabsie") or []
        t = f"{meno}, {p}: priemer {_c(x.get('priemer'))}, vývoj za mesiac: {x.get('trend30')}. "
        t += ("Horšie známky za 3 mesiace: " + "; ".join(
            f"{_znamka_slovom(z.get('znamka'))} {_d(z['datum']).day}. {_d(z['datum']).month}." + (f" za {z['za_co']}" if z.get("za_co") else "")
            + (f" (učivo: {z['ucivo'][0][:90]})" if z.get("ucivo") else "") for z in sl[-3:]) + ". ") if sl else \
            "Za posledné 3 mesiace nemá z tohto predmetu horšiu známku. "
        pp[p] = t + "Dôvod z EduPage nevidno – stojí za to spýtať sa učiteľa alebo pozrieť učivo."
    o["preco_predmet"] = pp

    # profil žiaka a dochádzka
    pz = at("profil_ziaka")
    d = pz.get("dochadzka") or {}
    dn = int(d.get("dni") or 0)
    dni_txt = f"{dn} {_pl(dn, 'deň', 'dni', 'dní')}"
    if ms:
        o["profil"] = f"{meno} chodí do škôlky, známky ani úlohy v EduPage nemá. Neprítomnosť v tomto školskom roku: {dni_txt}."
    else:
        t = f"{meno}{', ' + pz['stupen'] if pz.get('stupen') else ''}. "
        p = pz.get("celkovy_priemer")
        if p is not None:
            r = pz.get("rozdelenie") or {}
            t += f"Celkový priemer {_c(p)} z {pz.get('pocet_znamok')} známok: jednotky {r.get('1', 0)}, dvojky {r.get('2', 0)}, trojky a horšie {r.get('3', 0) + r.get('4', 0) + r.get('5', 0)}. "
            if pz.get("najlepsie"):
                t += f"Najlepšie: {' a '.join(x['predmet'] for x in pz['najlepsie'])}. "
            if pz.get("najslabsie"):
                t += "Najslabšie: " + " a ".join(f"{x['predmet']} {_c(x['priemer'])}" for x in pz["najslabsie"]) + ". "
            td = pz.get("trend_detail") or {}
            if pz.get("trend") == "zhoršuje sa":
                t += f"Posledný mesiac je priemer mierne horší, {_c(td.get('posledny_mesiac'))} oproti {_c(td.get('predtym'))}. "
            elif pz.get("trend") == "zlepšuje sa":
                t += f"Posledný mesiac sa zlepšuje, priemer {_c(td.get('posledny_mesiac'))}. "
            tr = pz.get("oproti_triede") or {}
            if tr.get("lepsie"):
                t += f"Oproti triede lepšie: {', '.join(tr['lepsie'])}. "
            if tr.get("horsie"):
                t += f"Oproti triede horšie: {', '.join(tr['horsie'])}. "
        else:
            t += "Známky zatiaľ nemá. "
        t += f"Vymeškané hodiny v tomto školskom roku: {int(d.get('hodiny') or 0)} ({dni_txt}), neospravedlnené {int(d.get('neospravedlnene_hodiny') or 0)}. Nehotové úlohy: {int(pz.get('nehotove_ulohy') or 0)}."
        o["profil"] = t
    if not d:
        o["dochadzka"] = "Údaje o dochádzke zatiaľ nemám."
    elif dn == 0:
        o["dochadzka"] = f"{meno} nemá v tomto školskom roku zapísanú žiadnu neprítomnosť."
    elif ms:
        o["dochadzka"] = f"{meno}: neprítomnosť v škôlke v tomto školskom roku {dni_txt}."
    else:
        nh = int(d.get("neospravedlnene_hodiny") or 0)
        o["dochadzka"] = (f"{meno}: v tomto školskom roku {int(d.get('hodiny') or 0)} vymeškaných hodín ({dni_txt}), ospravedlnených "
                          f"{int(d.get('ospravedlnene_hodiny') or 0)}, neospravedlnených {nh}." + (" Neospravedlnené môže znamenať, že ospravedlnenka ešte nie je spracovaná." if nh > 0 else ""))

    # žiacka knižka
    ka, kn = at("ziacka_knizka"), int(st("ziacka_knizka") or 0)
    if ms or kn == 0:
        o["knizka"] = f"{meno} " + ("chodí do škôlky, v žiackej knižke zatiaľ nie sú známky." if ms else "zatiaľ nemá v žiackej knižke žiadne známky.")
    else:
        roky, od = ka.get("roky") or {}, _d(ka["od"])
        ks = sorted(roky)
        t = f"{meno}, žiacka knižka od {MESIACE_G[od.month - 1]} {od.year}: spolu {kn} známok. "
        for rk in ks[-2:]:
            v = roky[rk]
            pl = v.get("polroky") or {}
            t += f"Školský rok {rk.replace('/', ' až ')}: priemer {_c(v['priemer'])} z {v['pocet']} známok" + \
                 (f", prvý polrok {_c(pl['1']['priemer'])}, druhý {_c(pl['2']['priemer'])}" if "1" in pl and "2" in pl else "") + ". "
        if len(ks) >= 2:
            a0, a1 = roky[ks[-2]]["predmety"], roky[ks[-1]]["predmety"]
            l = [f"{p} {_c(a0[p]['priemer'])} na {_c(v['priemer'])}" + (" (horšie)" if v["priemer"] - a0[p]["priemer"] >= 0.15 else
                 (" (lepšie)" if v["priemer"] - a0[p]["priemer"] <= -0.15 else "")) for p, v in a1.items() if p in a0]
            n = [p for p in a1 if p not in a0]
            t += (f"Oproti minulému roku: {', '.join(l)}. " if l else "") + (f"Nové predmety: {', '.join(n)}. " if n else "")
        zm = ka.get("zmeny") or []
        if zm:
            t += f"Posledná zmena: {zm[0].get('predmet')} {zm[0].get('datum')}, {zm[0].get('pole')} {zm[0].get('stare')} na {zm[0].get('nove')}."
        o["knizka"] = t

    # suplovanie
    dd = sorted({d for x in at("suplovanie").get("oznamenia") or [] for d in x.get("dni") or [] if d >= today.isoformat()})
    o["suplovanie"] = (f"{meno} nemá v EduPage žiadne ohlásené suplovanie." if not dd else
                       "Suplovanie je ohlásené na " + ", ".join(f"{DNI[_d(x).weekday()]} {_d(x).day}. {_d(x).month}." for x in dd) + " Podrobnosti sú v EduPage.")

    # časti pre spájanie viacerých detí v HA (akcie, správy)
    ak = at("akcie").get("najblizsie") or []
    o["akcie_cast"] = (f"{meno}: " + "; ".join(f"{a['nazov']}{' začínajú ' if a.get('typ') == 'sholiday' else ' '}{'vo' if _d(a['datum']).weekday() == 3 else 'v'} "
                                               f"{DNI[_d(a['datum']).weekday()]} {_d(a['datum']).day}. {_d(a['datum']).month}." for a in ak[:4]) + " ") \
        if ak else f"{meno}: žiadne ohlásené školské akcie. "
    n = int(st("spravy") or 0)
    zh = at("zo_sprav").get("zhrnutia") or []
    o["spravy_cast"] = f"{meno}: žiadna nová správa. " if n == 0 else \
        f"{meno}: {n}{' správa' if n == 1 else (' správy' if n < 5 else ' správ')} za týždeň. " + "".join(f"{_bez_bodky(z['zhrnutie'])}. " for z in zh[:2] if z.get("zhrnutie"))
    o["spravy_terminy"] = int(st("zo_sprav") or 0)
    return _oznac_neaktualne(o, at("profil"), meno)
