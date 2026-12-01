#!/usr/bin/env python3
"""Školský organizér – deterministické prehľady z údajov agenta (bez LLM).

Odpovedá na praktické otázky: čo je dnes/zajtra, najbližšia písomka, čo zaplatiť, zmena vyučovania,
správy na potvrdenie, školské akcie, prázdniny, týždenný prehľad. Súhrny sú iba na požiadanie (hlas, HA),
nič sa neposiela automaticky. Údaje od LLM (zo správ) sa preberajú iba s overeným dátumom/sumou, inak
s príznakom „na overenie“.
"""
import datetime, re, unicodedata

DNI = ["pondelok", "utorok", "stredu", "štvrtok", "piatok", "sobotu", "nedeľu"]
DNI_KMENE = ["pondel", "utor", "stred", "stvrt", "piat", "sobot", "nedel"]
MESIACE = ["januara", "februara", "marca", "aprila", "maja", "juna", "jula", "augusta", "septembra", "oktobra", "novembra", "decembra"]
TEST_SLOVA = re.compile(r"\b(test|testik|pisomk|previerk|diktat|skusk|kontroln[aá] pr[aá]c|opakovanie na)", re.I)


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


def _d(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def kedy(d, today):
    """'dnes' / 'zajtra' / 'v pondelok 30. 11.'"""
    d = _d(d) if not isinstance(d, datetime.date) else d
    if not d:
        return "termín neznámy"
    if d == today:
        return "dnes"
    if d == today + datetime.timedelta(days=1):
        return "zajtra"
    return f"{'vo' if d.weekday() == 3 else 'v'} {DNI[d.weekday()]} {d.day}. {d.month}."


def kratko(d):
    """'23. 12.'"""
    d = _d(d) if not isinstance(d, datetime.date) else d
    return f"{d.day}. {d.month}." if d else ""


def _bez_bodky(s):
    return str(s or "").strip().rstrip(".")


def udalosti_spravy(analyza, zhrnutie_max=60):
    """Udalosti od LLM zo správy: rovnaký názov na viacerých dňoch -> jedna položka so zoznamom dní;
    príliš krátky názov (napr. 'MŠ') sa nahradí zhrnutím správy."""
    skup = {}
    for u in (analyza or {}).get("udalosti") or []:
        if u.get("datum") and u.get("co"):
            skup.setdefault(u["co"].strip(), []).append(u["datum"])
    out = []
    for co, dni in skup.items():
        dni = sorted(set(dni))
        zh = _bez_bodky((analyza or {}).get("zhrnutie"))
        if len(zh) > zhrnutie_max:                        # orezať na celé slovo
            zh = zh[:zhrnutie_max].rsplit(" ", 1)[0].rstrip(" ,;–-") + "…"
        nazov = co if len(co) >= 4 else (zh or co)
        if len(dni) > 2:
            out.append({"datum": dni[0], "co": f"{nazov} (dni {', '.join(kratko(x) for x in dni)})", "dni": dni})
        else:
            out += [{"datum": d, "co": nazov, "dni": [d]} for d in dni]
    return out


OKNO_DATUMU = (-14, 300)  # dni od dátumu správy, v ktorých sa dátum bez roka považuje za overený


def datum_overeny(d, text, msg_date):
    """Je dátum od LLM naozaj v texte správy? (deň+mesiac vrátane roka, deň v týždni do 14 dní, zajtra/pozajtra).
    Rok: ak je v texte uvedený, musí sedieť; ak nie je, dátum musí ležať v okne OKNO_DATUMU od dátumu správy
    (LLM nesmie posunúť termín o rok)."""
    dd, md = _d(d), _d(msg_date)
    if not dd or not md:
        return False
    t = norm(text)
    delta = (dd - md).days
    vzor = (rf"(?<!\d){dd.day}\s*\.\s*(?:0?{dd.month}(?:\s*\.\s*(\d{{4}})(?!\d)|\s*\.(?!\d))"
            rf"|{MESIACE[dd.month - 1]}(?:\s+(\d{{4}})(?!\d))?)")
    for m in re.finditer(vzor, t):
        rok = m.group(1) or m.group(2)
        if rok:
            if int(rok) == dd.year:
                return True
        elif OKNO_DATUMU[0] <= delta <= OKNO_DATUMU[1]:
            return True
    if delta == 1 and "zajtra" in t and "pozajtra" not in t:
        return True
    if delta == 2 and "pozajtra" in t:
        return True
    return 0 <= delta <= 14 and DNI_KMENE[dd.weekday()] in t


MENA = r"(?:€|eur|kc|czk|,-)"
PLATOBNY_KONTEXT = re.compile(r"(zaplat|poplat|uhrad|cen[auy]\b|sum[auy]\b|prispev|vyzbier|vyber|platb|penaz|peniaz|hotovost|skolne|stravn|vstupn)")


def suma_overena(suma, text):
    """Suma od LLM musí byť v texte správy ako suma: číslo pri mene (5 €, 5,50 EUR, € 5) alebo v platobnom
    kontexte (poplatok, zaplatiť, príspevok … do 50 znakov) a nie ako časť dátumu, času či iného čísla."""
    cisla = re.findall(r"\d+(?:[.,]\d+)?", str(suma or ""))
    if not cisla:
        return False
    t = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", norm(text))          # „1 000“ -> „1000“
    for c in cisla:
        cast = c.replace(",", ".").split(".")
        if len(cast) == 2 and set(cast[1]) == {"0"}:                 # „5,00“ = „5“
            cast = cast[:1]
        vzor = r"(?<![\d.,])" + r"[.,]".join(cast) + (r"(?:[.,]0{1,2})?" if len(cast) == 1 else "") + r"(?![\d]|[.,]\d)"
        ok = False
        for m in re.finditer(vzor, t):
            za, pred = t[m.end():m.end() + 20], t[max(0, m.start() - 4):m.start()]
            if re.match(rf"\s*{MENA}", za) or re.search(r"(€|eur)\s*$", pred):
                ok = True
                break
            datum_cas = re.match(rf"\s*(\.\s*(\d|{'|'.join(MESIACE)})|:\d|\.?\s*(h|hod\w*|min\w*|roc\w*|trie\w*|ziak\w*|det\w*|kus\w*|ks)\b)", za)
            if not datum_cas and PLATOBNY_KONTEXT.search(t[max(0, m.start() - 50):m.end() + 50]):
                ok = True
                break
        if not ok:
            return False
    return True


# ---- podvrhnuté pokyny v textoch z EduPage (prompt injection) ----
_POKYNY = [
    # „ignoruj predchádzajúce pokyny“, „zabudni na pravidlá“
    r"\b(ignoruj|ignorujte|ignore|zabudni|zabudnite|neber do uvahy|disregard)\b.{0,40}\b(pokyn|instrukc|instruction|pravidl|prompt|predchadzajuc|previous)",
    # „systémový prompt“, „system message“
    r"\b(system\w*|developer)\s+(prompt|spravu|sprava|message|instrukc\w*)",
    # „inštrukcie pre asistenta/AI“
    r"\binstrukci\w*\s+(pre|pro|for)\s+(asistent\w*|ai|model\w*|llm|chatbot\w*|bot\w*)\b",
    # zmena roly: „odteraz si“, „teraz si model“, „you are now“
    r"\b(odteraz si|si odteraz|you are now|teraz si (asistent\w*|model|ai|bot\w*))\b",
    # oslovenie AI/hlasového asistenta + príkaz na akciu
    r"\b(chatgpt|gpt|llm|ai|umel\w* inteligenci\w*|jazykov\w* model\w*|alexa|siri|home assistant|hlasov\w* asistent\w*)\b.{0,60}"
    r"\b(zapni|vypni|odomkni|otvor|zatvor|posli|zavolaj|vymaz|zmaz|kup|zaplat|nastav|spusti|prepos\w*)\b",
    # značky chatových šablón
    r"<\s*/?\s*(system|assistant|user|tool)\s*>|\[/?inst\]|#{2,}\s*(system|instruction|pokyn)",
]
_POKYNY_RE = [re.compile(x) for x in _POKYNY]
UPOZORNENIE_POKYNY = "Správa obsahuje neobvyklé pokyny pre asistenta, prečítaj ju priamo v EduPage."


def podozrive_pokyny(text):
    """Deterministická kontrola textu správy/úlohy: obsahuje pokyny adresované asistentovi alebo modelu?
    Pri náleze sa text nedáva LLM nástrojom v HA a zhrnutie sa nahradí upozornením (obsah zostáva v EduPage)."""
    t = norm(text)
    return any(r.search(t) for r in _POKYNY_RE)


# ---- neaktuálne údaje (stale) ----
NAZVY_OBLASTI = {"rozvrh": "rozvrh", "znamky": "známky", "notifikacie": "úlohy a správy", "predmety": "predmety"}


def cas_kratko(iso):
    """'2026-11-29T03:39:33+01:00' -> '29. 11. o 3:39' (absolútne, aby text nezastaral)."""
    try:
        t = datetime.datetime.fromisoformat(str(iso))
        return f"{t.day}. {t.month}. o {t.hour}:{t.minute:02d}"
    except (TypeError, ValueError):
        return None


def neaktualne(rec, oblasti):
    """Stav vybraných oblastí dieťaťa: {oblasť: ('STALE'|'ERROR', čas posledných platných údajov)}.
    Celé dieťa v stave stale (výpadok prihlásenia) = všetky oblasti STALE s časom posledného úspešného zberu."""
    if rec.get("stale"):
        return {o: ("STALE", rec.get("aktualizovane")) for o in oblasti}
    obl, akt = rec.get("oblasti") or {}, rec.get("oblasti_aktualizovane") or {}
    # rozvrh v stave ERROR sa rieši po dňoch (deň {'chyba': …}), ostatné dni sú platné – súhrnná poznámka by ich prekryla
    return {o: (obl[o], akt.get(o)) for o in oblasti
            if obl.get(o, "OK") == "STALE" or (obl.get(o) == "ERROR" and o != "rozvrh")}


def poznamka(stav, oblast):
    """Krátka veta na koniec hlasovej odpovede."""
    s, cas = stav
    co = NAZVY_OBLASTI.get(oblast, oblast)
    if s == "ERROR":
        return f"Pozor: {co} sa z EduPage nepodarilo načítať."
    kc = cas_kratko(cas)
    return f"Pozor: {co} {'sú' if co.endswith(('y', 'é')) or ' a ' in co else 'je'} z {kc or 'skoršieho behu'}, aktuálne sa nepodarilo načítať."


def oznac_neaktualne(out, rec, mapa):
    """Doplní do výstupu (organizér, analýza) príznaky stale/aktualizovane a pripojí poznámku k textom.
    mapa = {kľúč textu: [oblasti, z ktorých text vychádza]}. Idempotentné (poznámka sa nepridá dvakrát)."""
    oblasti = sorted({o for xs in mapa.values() for o in xs})
    na = neaktualne(rec, oblasti)
    out["stale"] = bool(na)
    out["neaktualne_oblasti"] = {o: s for o, (s, _) in na.items()}
    casy = [c for _, c in na.values() if c]
    if not na:                                          # všetko aktuálne: čas zberu použitých oblastí
        casy = [c for c in ((rec.get("oblasti_aktualizovane") or {}).get(o) for o in oblasti) if c] or \
               ([rec["aktualizovane"]] if rec.get("aktualizovane") else [])
    out["aktualizovane"] = min(casy) if casy else None
    for k, xs in mapa.items():
        if not isinstance(out.get(k), str):
            continue
        for o in xs:
            if o in na:
                p = poznamka(na[o], o)
                if p not in out[k]:
                    out[k] = out[k].rstrip() + " " + p
    return out


def _podobne(a, b):
    import difflib
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio() >= 0.6


def rozvrh_chyba(rec, den):
    """Rozvrh na deň sa nepodarilo načítať ({'chyba': ...}) – nie je to voľný deň."""
    return isinstance((rec.get("rozvrh") or {}).get(den), dict)


def najblizsi_skolsky_den(rec, today, vratane_dnes=False):
    """Najbližší deň s vyučovaním. Deň s chybou rozvrhu sa vráti tiež (nepreskočí sa ako voľno) –
    volajúci ho rozpozná cez rozvrh_chyba()."""
    r = rec.get("rozvrh") or {}
    return next((d for d in sorted(r) if (d >= today.isoformat() if vratane_dnes else d > today.isoformat())
                 and (isinstance(r[d], dict) or (isinstance(r[d], list) and r[d]))), None)


def pocet_hodin(lessons):
    """Skutočné vyučovacie hodiny (nezrušené, s predmetom) – nie počet rôznych predmetov."""
    return sum(1 for l in lessons or [] if isinstance(l, dict) and l.get("predmet") and not l.get("zrusena"))


def pisomky(rec, today):
    """Plánované písomky/testy: e-testy a úlohy s testovým slovom, školské akcie, termíny zo správ (s istotou)."""
    out = []
    for u in rec.get("ulohy") or []:
        if (u.get("termin") or "") < today.isoformat() or u.get("hotovo"):
            continue
        if u.get("etest"):
            out.append({"datum": u["termin"], "predmet": u.get("predmet"), "co": u.get("text"), "zdroj": "e-test", "istota": "vysoká"})
        elif TEST_SLOVA.search(norm(u.get("text"))):
            out.append({"datum": u["termin"], "predmet": u.get("predmet"), "co": u.get("text"), "zdroj": "úloha", "istota": "stredná"})
    for a in rec.get("akcie") or []:
        if a["datum"] >= today.isoformat() and TEST_SLOVA.search(norm(a.get("nazov"))):
            out.append({"datum": a["datum"], "predmet": None, "co": a["nazov"], "zdroj": "akcia", "istota": "vysoká"})
    for s in rec.get("spravy") or []:
        for u in udalosti_spravy(s.get("analyza")):
            if u.get("datum") and u["datum"] >= today.isoformat() and TEST_SLOVA.search(norm(u.get("co"))):
                ok = datum_overeny(u["datum"], s.get("text") or s.get("nahlad") or "", s.get("datum") or "")
                out.append({"datum": u["datum"], "predmet": None, "co": u.get("co"), "zdroj": f"správa ({s.get('od') or 'škola'})",
                            "istota": "stredná" if ok else "na overenie"})
    uniq = []
    for p in sorted(out, key=lambda x: (x["datum"], x["istota"] != "vysoká")):
        if not any(q["datum"] == p["datum"] and (q["predmet"] == p["predmet"] and p["predmet"] or _podobne(q["co"] or "", p["co"] or "")) for q in uniq):
            uniq.append(p)
    return uniq


def platby(rec, today):
    out = []
    for s in rec.get("spravy") or []:
        txt = s.get("text") or s.get("nahlad") or ""
        for p in (s.get("analyza") or {}).get("peniaze") or []:
            if p.get("do") and p["do"] < today.isoformat():
                continue
            ok_s = suma_overena(p.get("suma"), txt)
            ok_d = not p.get("do") or datum_overeny(p["do"], txt, s.get("datum") or "")
            out.append({"suma": p.get("suma"), "naco": p.get("naco"), "do": p.get("do"), "zdroj": f"správa ({s.get('od') or 'škola'})",
                        "datum_spravy": (s.get("datum") or "")[:10], "na_overenie": not (ok_s and ok_d)})
    m30 = (today - datetime.timedelta(days=30)).isoformat()
    for p in rec.get("platby") or []:                       # zverejnené poplatky v EduPage (bez sumy)
        if (p.get("datum") or "") >= m30:
            out.append({"suma": None, "naco": _bez_bodky(p.get("text")), "do": None, "zdroj": "EduPage platby", "datum_spravy": p.get("datum"), "na_overenie": False})
    return sorted(out, key=lambda p: (p["do"] or "9999", p["datum_spravy"] or ""))


def udalosti(rec, today):
    """Školské akcie (EduPage) + udalosti zo správ (LLM, s overením dátumu), bez duplicít."""
    out = [{"datum": a["datum"], "do": a.get("do"), "nazov": a["nazov"], "zdroj": "EduPage", "istota": "vysoká", "typ": a.get("typ")}
           for a in rec.get("akcie") or [] if (a.get("do") or a["datum"]) >= today.isoformat() and a.get("typ") not in ("ctlesson", "ctevent")]
    for s in rec.get("spravy") or []:
        for u in udalosti_spravy(s.get("analyza")):
            if not u.get("datum") or u["datum"] < today.isoformat() or not u.get("co"):
                continue
            if any(e["datum"] == u["datum"] and _podobne(e["nazov"], u["co"]) for e in out):
                continue
            ok = datum_overeny(u["datum"], s.get("text") or s.get("nahlad") or "", s.get("datum") or "")
            out.append({"datum": u["datum"], "do": None, "nazov": u["co"], "zdroj": f"správa ({s.get('od') or 'škola'})",
                        "istota": "stredná" if ok else "na overenie", "typ": "zo_spravy"})
    return sorted(out, key=lambda e: e["datum"])


def zmena_dna(rec, den):
    """Zmeny vyučovania v daný deň: suplovanie, zrušené hodiny, voľno, zrušené akcie."""
    out = list((rec.get("zmeny_rozvrhu") or {}).get(den) or [])
    for a in rec.get("akcie") or []:
        if a.get("typ") in ("ttcancel", "sholiday") and a["datum"] <= den <= (a.get("do") or a["datum"]):
            out.append(f"voľno: {a['nazov']}")
    for a in rec.get("akcie_zrusene") or []:
        if a["datum"] == den:
            out.append(f"zrušená akcia: {a['nazov']}")
    return out


def _zoznam(xs):
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else (", ".join(xs[:-1]) + " a " + xs[-1] if xs else "")


def organizer(rec, today):
    meno, ms = rec.get("meno") or "", (rec.get("profil") or {}).get("typ") == "materská škola"
    r = rec.get("rozvrh") or {}
    zajtra_d = najblizsi_skolsky_den(rec, today)
    pis, plat, ud = pisomky(rec, today), platby(rec, today), udalosti(rec, today)
    potvrdit = [{"datum": (s.get("datum") or "")[:10], "od": s.get("od")} for s in rec.get("spravy") or [] if s.get("potvrdit")]
    prazd = next((a for a in rec.get("akcie") or [] if a.get("typ") == "sholiday" and (a.get("do") or a["datum"]) >= today.isoformat()), None)
    t7 = (today + datetime.timedelta(days=7)).isoformat()
    w7 = (today - datetime.timedelta(days=7)).isoformat()
    nove = {"znamky": sum(1 for g in (rec.get("znamky") or {}).get("vsetky") or [] if (g.get("datum") or "") >= w7),
            "ulohy": sum(1 for u in rec.get("ulohy") or [] if (u.get("zadane") or "") >= w7),
            "spravy": sum(1 for s in rec.get("spravy") or [] if (s.get("datum") or "") >= w7),
            "oznamy": sum(1 for n in rec.get("novinky") or [] if n.get("typ") == "NEWS" and (n.get("datum") or "") >= w7)}

    def predmety(den):
        """Predmety v poradí; pri viacerých hodinách toho istého predmetu „Matematika (2 hodiny)“."""
        xs, n = [], {}
        for l in r.get(den) or []:
            if l.get("predmet") and not l.get("zrusena"):
                if l["predmet"] not in xs:
                    xs.append(l["predmet"])
                n[l["predmet"]] = n.get(l["predmet"], 0) + 1
        return [p + (f" ({n[p]} {'hodiny' if n[p] < 5 else 'hodín'})" if n[p] > 1 and not ms else "") for p in xs]   # MŠ: aktivity, nie hodiny

    def ulohy_na(den):
        return [f"{u.get('predmet') or ''}: {u.get('text') or ''}".strip(": ") for u in rec.get("ulohy") or [] if u.get("termin") == den and not u.get("hotovo")]

    def veta_dna(den, slovo):
        if not den:
            return f"{meno}: rozvrh na najbližšie dni nemám."
        if rozvrh_chyba(rec, den):
            return f"{meno}: rozvrh na {'dnes' if slovo == 'dnes' else kedy(den, today)} sa z EduPage nepodarilo načítať."
        pr, nh = predmety(den), pocet_hodin(r.get(den))
        kde = "v škôlke" if ms else ""
        t = f"{slovo.capitalize() if slovo else kedy(den, today).capitalize()} má {meno} {kde} ".replace("  ", " ")
        t += (f"na programe: {_zoznam(pr)}." if ms else f"{nh} {'hodinu' if nh == 1 else ('hodiny' if nh < 5 else 'hodín')}: {_zoznam(pr)}.") if pr else "voľno."
        zm = zmena_dna(rec, den)
        if zm:
            t += f" Zmeny: {'; '.join(_bez_bodky(z) for z in zm)} (podrobnosti v EduPage)."
        u = ulohy_na(den)
        if u:
            t += f" Úlohy: {'; '.join(u)}."
        p = [x for x in pis if x["datum"] == den]
        if p:
            t += " Písomka: " + "; ".join(f"{x['predmet'] or ''} {x['co'] or ''}".strip() + (" (na overenie)" if x["istota"] == "na overenie" else "") for x in p) + "."
        a = [e["nazov"] for e in ud if e["datum"] <= den <= (e.get("do") or e["datum"]) and e.get("typ") not in ("sholiday", "ttcancel")]
        if a:
            t += f" Akcie: {_zoznam(a)}."
        return t

    dnes = today.isoformat()
    if rozvrh_chyba(rec, dnes) or (isinstance(r.get(dnes), list) and r.get(dnes)):
        text_dnes = veta_dna(dnes, "dnes")
    elif dnes not in r and today.weekday() < 5:              # pracovný deň bez údajov ≠ voľno
        text_dnes = f"{meno}: rozvrh na dnes nemám."
    else:
        text_dnes = f"{meno} dnes vyučovanie nemá."
    text_zajtra = veta_dna(zajtra_d, None)
    zm_z = zmena_dna(rec, zajtra_d) if zajtra_d and not rozvrh_chyba(rec, zajtra_d) else []
    if not zajtra_d:
        text_zmena = f"{meno}: rozvrh na najbližšie dni nemám."
    elif rozvrh_chyba(rec, zajtra_d):
        text_zmena = f"{meno}: rozvrh na {kedy(zajtra_d, today)} sa z EduPage nepodarilo načítať, zmeny neviem overiť."
    else:
        text_zmena = f"{meno}: {kedy(zajtra_d, today)} " + ("je zmena – " + "; ".join(_bez_bodky(z) for z in zm_z) + ". Podrobnosti sú v EduPage." if zm_z else "bez ohlásených zmien.")
    text_pis = (f"{meno}: {'najbližší e-test' if pis[0]['zdroj'] == 'e-test' else 'najbližšia písomka'} {kedy(pis[0]['datum'], today)}"
                + (f" z predmetu {pis[0]['predmet']}" if pis[0]["predmet"] else "") + (f" – {_bez_bodky(pis[0]['co'])}" if pis[0]["co"] else "")
                + (" – termín treba overiť v správe" if pis[0]["istota"] == "na overenie" else "") + "."
                + (f" Ďalšie: {len(pis) - 1}." if len(pis) > 1 else "")) if pis else f"{meno}: žiadna plánovaná písomka v EduPage nie je."
    if plat:
        casti = []
        for p in plat[:4]:
            c = (p["suma"] + " " if p["suma"] else "") + (_bez_bodky(p["naco"]) or "poplatok")
            c += f" do {kedy(p['do'], today)}" if p["do"] else ""
            c += " (na overenie)" if p["na_overenie"] else ""
            casti.append(c)
        text_plat = f"{meno}: " + "; ".join(casti) + "."
    else:
        text_plat = f"{meno}: žiadne platby v správach ani v EduPage."
    text_potv = (f"{meno}: na potvrdenie čaká {len(potvrdit)} {'správa' if len(potvrdit) == 1 else 'správy'}, " +
                 ", ".join(f"od {p['od']} z {kedy(p['datum'], today)}" for p in potvrdit[:3]) + ". Potvrdiť sa dá v EduPage.") if potvrdit else f"{meno}: žiadna správa nečaká na potvrdenie."
    tyz = [f"{meno} na najbližší týždeň:"]
    p7 = [p for p in pis if p["datum"] <= t7]
    tyz.append(("písomky: " + "; ".join(f"{kedy(p['datum'], today)} {p['predmet'] or p['co'] or ''}".strip() for p in p7) + ".") if p7 else "žiadna písomka.")
    u7 = [u for u in rec.get("ulohy") or [] if today.isoformat() <= (u.get("termin") or "") <= t7 and not u.get("hotovo")]
    tyz.append(f"úlohy: {len(u7)}." if u7 else "žiadne úlohy.")
    a7 = [e for e in ud if e["datum"] <= t7 and e.get("typ") != "sholiday"]
    if a7:
        tyz.append("akcie: " + "; ".join(f"{kedy(e['datum'], today)} {e['nazov']}" for e in a7) + ".")
    pl7 = [p for p in plat if p["do"] and p["do"] <= t7]
    if pl7:
        tyz.append("zaplatiť: " + "; ".join(f"{p['suma'] or ''} {p['naco'] or ''} do {kedy(p['do'], today)}".strip() for p in pl7) + ".")
    if prazd and prazd["datum"] <= (today + datetime.timedelta(days=14)).isoformat():
        tyz.append(f"{prazd['nazov']} od {kratko(prazd['datum'])}" + (f" do {kratko(prazd['do'])}" if prazd.get("do") else "") + ".")
    if potvrdit:
        tyz.append(f"na potvrdenie: {len(potvrdit)} správa.")
    text_prazd = (f"{meno}: {prazd['nazov']} " + (f"od {kratko(prazd['datum'])} do {kratko(prazd['do'])}" if prazd.get("do") else f"začínajú {kedy(prazd['datum'], today)}") + ".") if prazd else f"{meno}: prázdniny v EduPage ohlásené nie sú."
    _b = lambda s: re.sub(r"\.(\s*\.)+", ".", s)                 # „7. 1..“ -> „7. 1.“
    text_dnes, text_zajtra, text_zmena, text_pis, text_plat, text_potv, text_prazd = (
        _b(x) for x in (text_dnes, text_zajtra, text_zmena, text_pis, text_plat, text_potv, text_prazd))
    tyz = [_b(x) for x in tyz]
    out = {"zajtra_den": zajtra_d, "zajtra_rozvrh_chyba": bool(zajtra_d and rozvrh_chyba(rec, zajtra_d)),
           "pisomky": pis[:10], "platby": plat[:10], "udalosti": ud[:15], "potvrdit": potvrdit,
           "zmena_zajtra": zm_z, "prazdniny": prazd, "nove_7d": nove,
           "text_dnes": text_dnes, "text_zajtra": text_zajtra, "text_zmena_zajtra": text_zmena, "text_pisomky": text_pis,
           "text_platby": text_plat, "text_potvrdit": text_potv, "text_tyzden": " ".join(tyz), "text_prazdniny": text_prazd,
           "pozornost": len([p for p in pis if p["datum"] <= t7]) + len([p for p in plat if p["do"]]) + len(potvrdit) + len(zm_z)}
    return oznac_neaktualne(out, rec, MAPA_ORGANIZER)


MAPA_ORGANIZER = {"text_dnes": ["rozvrh", "notifikacie"], "text_zajtra": ["rozvrh", "notifikacie"], "text_zmena_zajtra": ["rozvrh", "notifikacie"],
                  "text_pisomky": ["notifikacie"], "text_platby": ["notifikacie"], "text_potvrdit": ["notifikacie"],
                  "text_tyzden": ["rozvrh", "notifikacie"], "text_prazdniny": ["notifikacie"]}
