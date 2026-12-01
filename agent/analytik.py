#!/usr/bin/env python3
"""Školský analytik – deterministické výpočty z histórie v Žiackej knižke (bez LLM).

Pre každý predmet: vážený a nevážený priemer, počet, posledné známky, najlepší a najslabší výsledok,
vývoj za 30 a 90 dní oproti predchádzajúcemu obdobiu, polroky a školské roky, porovnanie s triedou.
Prepojenie známok s učivom (úlohy z predmetu pred známkou), učivo za tento a minulý týždeň,
dochádzka po mesiacoch a predmetoch, týždenný report. Pri nedostatku údajov sa záver nerobí („málo údajov“).
Nevymýšľa príčiny – uvádza iba to, čo je v údajoch (názov hodnotenia, učivo z úloh).
"""
import datetime, json

MIN_ZNAMOK = 2          # minimum známok v každom porovnávanom období
PRAH_TRENDU = 0.3       # rozdiel priemerov, od ktorého ide o zlepšenie/zhoršenie
SLOVA = {1: "jednotka", 2: "dvojka", 3: "trojka", 4: "štvorka", 5: "päťka"}


def _wavg(v):
    """[(číslo, váha)] -> vážený priemer (chýbajúca váha = 1, váha 0 sa nepočíta)."""
    if not v:
        return None
    p = [(x, 1.0 if w is None else float(w)) for x, w in v]
    s = sum(w for _, w in p if w > 0)
    return round(sum(x * w for x, w in p if w > 0) / s, 2) if s > 0 else round(sum(x for x, _ in v) / len(v), 2)


def _avg(v):
    return round(sum(x for x, _ in v) / len(v), 2) if v else None


def _trend(teraz, predtym):
    """Porovnanie dvoch období; menší priemer = lepšie. Pri malom počte známok bez záveru."""
    if len(teraz) < MIN_ZNAMOK or len(predtym) < MIN_ZNAMOK:
        return "málo údajov"
    d = _wavg(teraz) - _wavg(predtym)
    return "zlepšuje sa" if d <= -PRAH_TRENDU else ("zhoršuje sa" if d >= PRAH_TRENDU else "stabilný")


def _slovo(z):
    try:
        x = float(z)
        return SLOVA.get(int(x), str(z)) if x == int(x) else str(z)
    except (TypeError, ValueError):
        return str(z or "")


def _pl(n, a, b, c):
    """1 deň / 2 dni / 5 dní"""
    return f"{n} {a if n == 1 else (b if 2 <= n <= 4 else c)}"


def _kr(d):
    d = datetime.date.fromisoformat(d[:10])
    return f"{d.day}. {d.month}."


def predmety(znamky, today):
    """znamky = riadky knižky (aktívne): datum, predmet, znamka, cislo, vaha, za_co, ucivo, priemer_triedy, skolsky_rok, polrok."""
    t = today.isoformat()
    d30, d60 = (today - datetime.timedelta(days=30)).isoformat(), (today - datetime.timedelta(days=60)).isoformat()
    d90, d180 = (today - datetime.timedelta(days=90)).isoformat(), (today - datetime.timedelta(days=180)).isoformat()
    sy = today.year if today.month >= 9 else today.year - 1
    rok = f"{sy}/{str(sy + 1)[2:]}"
    po = {}
    for z in znamky:
        if z.get("cislo") is None or (z.get("datum") or "") > t:
            continue
        po.setdefault(z.get("predmet") or "?", []).append(z)
    out = {}
    for p, zs in sorted(po.items()):
        zs.sort(key=lambda z: z["datum"])
        tento = [z for z in zs if z.get("skolsky_rok") == rok]
        if not tento:
            continue                                     # predmet už nie je v tomto roku
        v = lambda xs: [(z["cislo"], z.get("vaha")) for z in xs]
        okno = lambda a, b: [z for z in zs if a <= z["datum"] < b]
        najl = min(tento, key=lambda z: (z["cislo"], z["datum"]))
        najh = max(tento, key=lambda z: (z["cislo"], z["datum"]))
        diff_tr = [z["cislo"] - _num(z["priemer_triedy"]) for z in tento if _num(z.get("priemer_triedy")) is not None]
        polroky, roky = {}, {}
        for z in zs:
            polroky.setdefault(f"{z.get('skolsky_rok')}-{z.get('polrok')}", []).append((z["cislo"], z.get("vaha")))
            roky.setdefault(z.get("skolsky_rok"), []).append((z["cislo"], z.get("vaha")))
        out[p] = {
            "priemer": _wavg(v(tento)), "priemer_nevazeny": _avg(v(tento)), "pocet": len(tento),
            "posledne": [{"datum": z["datum"], "znamka": z.get("znamka"), "za_co": z.get("za_co")} for z in tento[-3:][::-1]],
            "najlepsia": {"znamka": najl.get("znamka"), "datum": najl["datum"], "za_co": najl.get("za_co")},
            "najslabsia": {"znamka": najh.get("znamka"), "datum": najh["datum"], "za_co": najh.get("za_co")},
            "d30": {"priemer": _wavg(v(okno(d30, t + "~"))), "pocet": len(okno(d30, t + "~"))},
            "d90": {"priemer": _wavg(v(okno(d90, t + "~"))), "pocet": len(okno(d90, t + "~"))},
            "trend30": _trend(v(okno(d30, t + "~")), v(okno(d60, d30))),
            "trend90": _trend(v(okno(d90, t + "~")), v(okno(d180, d90))),
            "oproti_triede": round(sum(diff_tr) / len(diff_tr), 2) if diff_tr else None,
            "polroky": {k: _wavg(x) for k, x in sorted(polroky.items())},
            "roky": {k: _wavg(x) for k, x in sorted(roky.items())},
            "slabsie": [{"datum": z["datum"], "znamka": z.get("znamka"), "za_co": z.get("za_co"), "ucivo": (z.get("ucivo") or [])[:2]}
                        for z in tento if z["datum"] >= d90 and (z["cislo"] >= 2 or (_wavg(v(tento)) and z["cislo"] - _wavg(v(tento)) >= 0.5))][-5:],
        }
    return out


def _num(x):
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None


def polrok_porovnanie(pred, today):
    """Aktuálny polrok oproti predchádzajúcemu, po predmetoch (iba kde sú známky v oboch)."""
    sy = today.year if today.month >= 9 else today.year - 1
    if today.month >= 9 or today.month == 1:
        teraz, predtym = f"{sy}/{str(sy + 1)[2:]}-1", f"{sy - 1}/{str(sy)[2:]}-2"
    else:
        teraz, predtym = f"{sy}/{str(sy + 1)[2:]}-2", f"{sy}/{str(sy + 1)[2:]}-1"
    out = {}
    for p, a in pred.items():
        x, y = a["polroky"].get(teraz), a["polroky"].get(predtym)
        if x is not None and y is not None:
            d = round(x - y, 2)
            out[p] = {"teraz": x, "predtym": y, "rozdiel": d,
                      "vyvoj": "lepšie" if d <= -PRAH_TRENDU else ("horšie" if d >= PRAH_TRENDU else "podobne")}
    return {"teraz": teraz, "predtym": predtym, "predmety": out}


def ucivo_tyzdne(ulohy, today):
    """Učivo z úloh po predmetoch: tento týždeň (od pondelka) a minulý týždeň."""
    po = today - datetime.timedelta(days=today.weekday())
    mpo = po - datetime.timedelta(days=7)
    out = {}
    for u in ulohy:
        d = u.get("termin") or u.get("zadane")
        if not d or not u.get("predmet") or not u.get("text"):
            continue
        kam = "tento_tyzden" if po.isoformat() <= d[:10] <= (po + datetime.timedelta(days=6)).isoformat() else \
              ("minuly_tyzden" if mpo.isoformat() <= d[:10] < po.isoformat() else None)
        if kam:
            xs = out.setdefault(u["predmet"], {"tento_tyzden": [], "minuly_tyzden": []})[kam]
            if u["text"] not in xs:
                xs.append(u["text"][:160])
    return out


def dochadzka(dni, ulohy):
    """dni = riadky knižky (den, hodiny[json], ospravedlnene, predmety[json]); mesiace a predmety + učivo počas neprítomnosti."""
    mes, pred, zmeskane = {}, {}, []
    for r in dni:
        hod = json.loads(r.get("hodiny") or "[]")
        m = mes.setdefault(r["den"][:7], {"dni": 0, "hodiny": 0, "neospravedlnene": 0})
        m["dni"] += 1; m["hodiny"] += len(hod); m["neospravedlnene"] += 0 if r.get("ospravedlnene") else len(hod)
        for p in json.loads(r.get("predmety") or "[]"):
            pred[p] = pred.get(p, 0) + 1
        uc = [f"{u['predmet']}: {u['text'][:100]}" for u in ulohy if (u.get("zadane") or u.get("termin") or "")[:10] == r["den"] and u.get("text")]
        if uc:
            zmeskane.append({"den": r["den"], "ucivo": uc[:4]})
    return {"mesiace": dict(sorted(mes.items())), "predmety": dict(sorted(pred.items(), key=lambda kv: -kv[1])),
            "ucivo_pocas_nepritomnosti": zmeskane[-5:]}


def analyzuj(rec, znamky, ulohy, dni, today):
    meno = rec.get("meno") or ""
    pred = predmety(znamky, today)
    pol = polrok_porovnanie(pred, today)
    uc = ucivo_tyzdne(ulohy, today)
    doch = dochadzka(dni, ulohy)
    zlep = [p for p, a in pred.items() if a["trend30"] == "zlepšuje sa"]
    zhor = [p for p, a in pred.items() if a["trend30"] == "zhoršuje sa"]
    stab = [p for p, a in pred.items() if a["trend30"] == "stabilný"]
    malo = [p for p, a in pred.items() if a["trend30"] == "málo údajov"]
    # texty (deterministické, bez LLM)
    if not pred:
        text_slabe = text_trend = text_polrok = text_posledna = f"{meno} nemá v tomto školskom roku známky."
    else:
        slabe = sorted(((p, a) for p, a in pred.items() if a["slabsie"]), key=lambda pa: -(pa[1]["priemer"] or 0))
        if slabe:
            casti = []
            for p, a in slabe[:3]:
                z = max(a["slabsie"], key=lambda x: (_num(x.get("znamka")) or 0, x["datum"]))   # najhoršia, pri zhode posledná
                c = f"{p} (priemer {str(a['priemer']).replace('.', ',')}): {_slovo(z['znamka'])} {_kr(z['datum'])}" + (f" za {z['za_co']}" if z.get("za_co") else "")
                if z.get("ucivo"):
                    c += f", vtedy sa preberalo: {z['ucivo'][0][:100]}"
                casti.append(c)
            text_slabe = f"{meno}: slabšie výsledky za posledné 3 mesiace – " + "; ".join(casti) + "."
        else:
            text_slabe = f"{meno}: za posledné 3 mesiace žiadne slabšie známky (všetko jednotky)."
        text_trend = f"{meno} za posledný mesiac oproti predchádzajúcemu: " + "; ".join(
            x for x in (f"zlepšenie v {', '.join(zlep)}" if zlep else "", f"zhoršenie v {', '.join(zhor)}" if zhor else "",
                        f"stabilne v {', '.join(stab)}" if stab else "", f"málo známok na porovnanie v {', '.join(malo)}" if malo else "") if x) + "."
        pp = pol["predmety"]
        if pp:
            text_polrok = f"{meno}, tento polrok oproti minulému: " + "; ".join(
                f"{p} {str(a['predtym']).replace('.', ',')} na {str(a['teraz']).replace('.', ',')} ({a['vyvoj']})" for p, a in pp.items()) + "."
        else:
            text_polrok = f"{meno}: na porovnanie polrokov zatiaľ nie je dosť známok."
        posl = max((dict(z, predmet=p) for p, a in pred.items() for z in a["posledne"][:1]), key=lambda z: z["datum"])
        zn = next((z for z in znamky if z["datum"] == posl["datum"] and z.get("predmet") == posl["predmet"]), {})
        text_posledna = (f"{meno}: posledná známka {_slovo(posl['znamka'])} z predmetu {posl['predmet']} {_kr(posl['datum'])}"
                         + (f" za {posl['za_co']}" if posl.get("za_co") else "")
                         + (f". Učivo podľa úloh: {'; '.join(x[:100] for x in (zn.get('ucivo') or [])[:2])}." if zn.get("ucivo") else ". Učivo k nej v úlohách nie je."))
    mes = doch["mesiace"]
    text_doch = (f"{meno}, neprítomnosť po mesiacoch: " + "; ".join(
        f"{k[5:]}/{k[:4]}: {_pl(v['dni'], 'deň', 'dni', 'dní')}, {_pl(v['hodiny'], 'hodina', 'hodiny', 'hodín')}" + (f" (neospravedlnené {v['neospravedlnene']})" if v["neospravedlnene"] else "") for k, v in mes.items()) + "."
                 + (f" Najviac vymeškané predmety: " + ", ".join(f"{p} {n}×" for p, n in list(doch["predmety"].items())[:4]) + "." if doch["predmety"] else "")) \
        if mes else f"{meno}: v tomto školskom roku bez zapísanej neprítomnosti."
    out = {"predmety": pred, "polrok": pol, "ucivo": uc, "dochadzka": doch,
           "zlepsenie": zlep, "zhorsenie": zhor, "stabilne": stab, "malo_udajov": malo,
           "text_slabe": text_slabe, "text_trend": text_trend, "text_polrok": text_polrok, "text_posledna": text_posledna,
           "text_dochadzka": text_doch, "text_report": tyzdenny_report(rec, pred, doch, today)}
    return oznac_neaktualne(out, rec)


MAPA_ANALYZA = {"text_slabe": ["znamky"], "text_trend": ["znamky"], "text_polrok": ["znamky"], "text_posledna": ["znamky"],
                "text_dochadzka": ["notifikacie"], "text_report": ["znamky", "notifikacie"]}


def oznac_neaktualne(an, rec):
    """Analýza z knižky, ktorá sa pri výpadku oblasti neaktualizovala: príznak stale + čas + poznámka v textoch."""
    import organizer
    return organizer.oznac_neaktualne(an, rec, MAPA_ANALYZA)


def tyzdenny_report(rec, pred, doch, today):
    """Report pre rodiča za posledných 7 dní + čo je pred nami (na požiadanie)."""
    meno = rec.get("meno") or ""
    od = today - datetime.timedelta(days=7)
    o, ods = rec.get("organizer") or {}, od.isoformat()
    casti = [f"Týždenný report – {meno} ({od.day}. {od.month}. až {today.day}. {today.month}.)."]
    nove = [g for g in (rec.get("znamky") or {}).get("vsetky") or [] if (g.get("datum") or "") >= ods]
    casti.append(("Nové známky: " + ", ".join(f"{g['predmet']} {_slovo(g['znamka'])}" + (f" ({g['nazov']})" if g.get("nazov") else "") for g in nove[:6]) + ".")
                 if nove else "Nové známky: žiadne.")
    zl = [p for p, a in pred.items() if a["trend30"] == "zlepšuje sa"]
    zh = [p for p, a in pred.items() if a["trend30"] == "zhoršuje sa"]
    if zl or zh:
        casti.append("Vývoj za mesiac: " + "; ".join(x for x in (f"zlepšenie v {', '.join(zl)}" if zl else "", f"zhoršenie v {', '.join(zh)}" if zh else "") if x) + ".")
    elif pred:
        casti.append("Vývoj za mesiac: bez výraznej zmeny.")
    dol = [s for s in rec.get("spravy") or [] if (s.get("datum") or "") >= ods and (s.get("analyza") or {}).get("dolezitost") == "vysoká"]
    sp = [s for s in rec.get("spravy") or [] if (s.get("datum") or "") >= ods]
    casti.append(f"Správy: {len(sp)}" + (f", dôležité: " + "; ".join((s.get("analyza") or {}).get("zhrnutie", "")[:90].rstrip(".") for s in dol[:3]) if dol else "") + ".")
    tyz_abs = [d for d in (rec.get("dochadzka") or {}).get("posledne") or [] if (d.get("den") or "") >= ods and d.get("typ") == "STUDENT_ABSENT"]
    casti.append(f"Dochádzka: {len(tyz_abs)} {'deň' if len(tyz_abs) == 1 else 'dni'} neprítomnosti." if tyz_abs else "Dochádzka: bez neprítomnosti.")
    neh = [u for u in rec.get("ulohy") or [] if not u.get("hotovo") and (u.get("termin") or "") >= today.isoformat()]
    nevyr = []
    if neh:
        nevyr.append(f"úlohy {len(neh)}")
    if o.get("potvrdit"):
        nevyr.append(f"správy na potvrdenie {len(o['potvrdit'])}")
    if [p for p in o.get("platby") or [] if p.get("do")]:
        nevyr.append(f"platby so splatnosťou {len([p for p in o['platby'] if p.get('do')])}")
    casti.append(("Nevyriešené: " + ", ".join(nevyr) + ".") if nevyr else "Nevyriešené: nič.")
    nadch = [e for e in o.get("udalosti") or [] if e["datum"] <= (today + datetime.timedelta(days=14)).isoformat()]
    if nadch:
        casti.append("Nadchádzajúce: " + "; ".join(f"{_kr(e['datum'])} {e['nazov'][:60]}" for e in nadch[:4]) + ".")
    return " ".join(casti)
