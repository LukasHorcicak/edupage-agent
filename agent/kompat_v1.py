#!/usr/bin/env python3
"""Kompatibilné výstupy formátu 1.x z jedného prihlásenia agenta.

Nahrádza school_sync.py, meal_sync.py, grades_sync.py a homework_sync.py (každý sa prihlasoval zvlášť).
Zapisuje rovnaké súbory v rovnakom formáte, aby edupage_changes.py, family_summary.py a ha_export.py
fungovali bez zmeny:
  data/school-schedule.json  (rozvrh na zajtra)
  data/school-meals.json     (obed dnes a zajtra, pri chybe ponechá posledný platný lístok)
  data/grades.json           (známky dieťaťa so známkami, formát school_2)
  data/homework.json         (úlohy za 14 dní, formát school_2)
Iba čítanie z EduPage. Výstupy 0600, atómový zápis.
"""
import json, math, os, tempfile, traceback
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(os.environ.get("EDUPAGE_AGENT_DATA", "/var/lib/edupage-agent/data"))
try:
    from nastavenia import CFG as _CFG
    TZ = ZoneInfo(_CFG["timezone"])
except Exception:                                        # samostatné použitie modulu
    TZ = ZoneInfo("Europe/Bratislava")


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.stem + "-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _safe(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    return str(v)


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else None


def _clean(v, n=250):
    return v.strip()[:n] if isinstance(v, str) else None


def _subject(s):
    if s is None:
        return None
    for a in ("name", "short", "short_name"):
        v = getattr(s, a, None)
        if isinstance(v, str) and v.strip():
            return v.strip()[:100]
    return None


def menu_data(client, domain, target):
    """edupageData.novyListok zo stránky /menu/ (rovnaký zdroj ako web jedálne)."""
    if not domain:
        raise ValueError("NO_DOMAIN")
    html = client.session.get(f"https://{domain}.edupage.org/menu/?date={target:%Y%m%d}", timeout=20).content.decode("utf-8", "ignore")
    if "edupageData: " not in html:
        return {}                                        # škola nemá jedáleň v EduPage (napr. materská škola)
    data = json.loads(html.split("edupageData: ")[1].split(",\r\n")[0])
    return next((v for v in data.values() if isinstance(v, dict) and "novyListok" in v), {}).get("novyListok") or {}


def obed_priamo(client, domain, target):
    """Obed (jedlo "2") v tvare meal_sync 1.x bez knižnice edupage_api (tá padá na hodnoteniach, lunches.py:177)."""
    nl = menu_data(client, domain, target)
    meal = (nl.get(target.isoformat()) or {}).get("2") if isinstance(nl, dict) else None
    rows = [x for x in ((meal or {}).get("rows") or []) if isinstance(x, dict)]
    if not meal or not rows:
        return {"status": "unavailable", "order_status": "unknown", "ordered_meal_raw": None, "foods": []}
    stav = (meal.get("evidencia") or {}).get("stav")
    return {"status": "available", "order_status": "unverified",
            "ordered_meal_raw": _clean((meal.get("evidencia") or {}).get("obj"), 40),
            "stav_raw": _clean(stav, 10), "prihlaseny": None if stav is None else not str(stav).endswith("X"),
            "odhlas_do": _clean(meal.get("odhlas_do"), 20),
            "foods": [{"name": _clean(x.get("nazov")), "allergens": _clean(x.get("alergenyStr")),
                       "weight": _clean(x.get("hmotnostiStr")),
                       "menu": _clean((x.get("menusStr") or "").strip().rstrip(":").strip(), 40)} for x in rows]}


class Kompat:
    """Zbiera údaje počas behu agenta (po škole) a na konci zapíše súbory 1.x."""

    def __init__(self, now=None):
        self.now = now or datetime.now(TZ)
        self.schedule, self.meals = [], []
        self.grades = self.homework = None

    # --- rozvrh na zajtra (school_sync.py --day tomorrow)
    def rozvrh(self, client, school):
        target = self.now.date() + timedelta(days=1)
        r = {"school": school, "status": "error", "lessons": [], "changes": [], "changes_count": None, "error_type": None}
        try:
            tt = client.get_my_timetable(target)
            if tt is None:
                r["status"] = "unavailable"
            else:
                r["lessons"] = [{"period": l.period, "start": l.start_time.isoformat(), "end": l.end_time.isoformat(),
                                 "subject": _subject(l.subject), "cancelled": bool(l.is_cancelled)} for l in tt.lessons]
                r["status"] = "ok"
            try:
                ch = client.get_timetable_changes(target)
                r["substitution_status"] = "parsed" if isinstance(ch, list) else "unknown"
                if isinstance(ch, list):
                    r["changes_count"] = len(ch)
                    r["changes"] = [{"period": c.lesson_n} for c in ch]
            except Exception:
                r["changes_count"] = None
        except Exception as e:
            r.update(status="error", error_type=type(e).__name__, lessons=[], changes=[], changes_count=None)
        self.schedule.append(r)

    # --- obedy dnes a zajtra (meal_sync.py) – priamo z /menu/, knižnica edupage_api iba ako záloha
    def obedy(self, client, school, domain=None):
        r = {"school": school, "status": "ok", "days": {}, "error_type": None}
        for target in (self.now.date(), self.now.date() + timedelta(days=1)):
            key = target.isoformat()
            try:
                try:
                    r["days"][key] = obed_priamo(client, domain, target)
                    continue
                except Exception:
                    pass                                 # neznámy formát stránky -> skúsi knižnicu
                m = client.get_meals(target)
                if m is None or m.lunch is None:
                    r["days"][key] = {"status": "unavailable", "order_status": "unknown", "ordered_meal_raw": None, "foods": []}
                else:
                    r["days"][key] = {"status": "available", "order_status": "unverified",
                                      "ordered_meal_raw": _clean(m.lunch.ordered_meal, 40),
                                      "foods": [{"name": _clean(i.name), "allergens": _clean(i.allergens), "weight": _clean(i.weight),
                                                 "menu": _clean(i.number, 40)} for i in (m.lunch.menus or [])]}
            except Exception as e:
                tb = traceback.extract_tb(e.__traceback__)
                r["days"][key] = {"status": "error", "error_type": type(e).__name__,
                                  "error_where": f"{Path(tb[-1].filename).name}:{tb[-1].lineno}" if tb else None,
                                  "order_status": "unknown", "ordered_meal_raw": None, "foods": []}
        self.meals.append(r)

    def chyba_skoly(self, school, err):
        """Prihlásenie zlyhalo – záznam ako v 1.x (status error)."""
        self.schedule.append({"school": school, "status": "error", "lessons": [], "changes": [], "changes_count": None, "error_type": err})
        self.meals.append({"school": school, "status": "error", "days": {}, "error_type": err})

    # --- známky (grades_sync.py) – z už stiahnutého zoznamu
    def znamky(self, grades, school):
        if self.grades is not None or not grades:
            return                                      # formát 1.x drží jedno dieťa: prvé so známkami
        self.grades = {"schema_version": 1, "school": school, "generated_at": self.now.isoformat(),
                       "grades": [{"id": _safe(g.event_id), "date": g.date.isoformat() if g.date is not None else None,
                                   "subject": _safe(g.subject_name), "title": _safe(g.title), "grade": _safe(g.grade_n),
                                   "percent": _safe(g.percent), "importance": _safe(g.importance), "verbal": _safe(g.verbal),
                                   "comment": _safe(g.comment)} for g in grades]}

    # --- úlohy za 14 dní (homework_sync.py) – z už stiahnutých notifikácií
    def ulohy(self, events, school, ma_ulohy):
        if self.homework is not None or not ma_ulohy:
            return
        since = self.now.date() - timedelta(days=14)
        rec, missing = [], 0
        for e in events or []:
            if getattr(getattr(e, "event_type", None), "name", None) != "HOMEWORK":
                continue
            ts = getattr(e, "timestamp", None)
            if ts is not None and ts.date() < since:
                continue
            eid = getattr(e, "event_id", None)
            if not isinstance(eid, int) or isinstance(eid, bool):
                missing += 1; continue
            rec.append({"event_id": eid, "text": (e.text.strip()[:3000] if isinstance(getattr(e, "text", None), str) else None),
                        "timestamp": _iso(ts), "created_at": _iso(getattr(e, "created_at", None)),
                        "event_time": _iso(getattr(e, "event_time", None)), "is_done_flag": getattr(e, "is_done", None) is True,
                        "due_date_verified": False, "completion_verified": False})
        rec.sort(key=lambda x: (x["timestamp"] or "", x["event_id"]))
        self.homework = {"schema_version": 1, "source": "edupage", "school": school, "generated_at": self.now.isoformat(),
                         "history_from": since.isoformat(), "homework": rec, "skipped_missing_event_id": missing}

    def _keep_last_good(self):
        try:
            prev = json.loads((DATA / "school-meals.json").read_text(encoding="utf-8"))
        except Exception:
            return 0
        pm = {s.get("school"): s for s in prev.get("schools", []) if isinstance(s, dict)}
        kept = 0
        for s in self.meals:
            old_s = pm.get(s["school"])
            for day, meal in s["days"].items():
                old = ((old_s or {}).get("days") or {}).get(day)
                if meal.get("status") == "error" and isinstance(old, dict) and old.get("status") == "available":
                    new = dict(old); new["stale"] = True
                    new["stale_since"] = old.get("stale_since") or prev.get("generated_at")
                    new["last_error_type"] = meal.get("error_type")
                    s["days"][day] = new; kept += 1
        return kept

    def zapis(self):
        """Zapíše súbory 1.x. Známky a úlohy iba ak prišli (inak ostane posledná verzia, ako pri 1.x)."""
        tomorrow = (self.now.date() + timedelta(days=1)).isoformat()
        _save(DATA / "school-schedule.json", {"schema_version": 1, "source": "edupage", "generated_at": self.now.isoformat(),
                                              "date": tomorrow, "schools": self.schedule})
        kept = self._keep_last_good()
        _save(DATA / "school-meals.json", {"schema_version": 1, "source": "edupage", "generated_at": self.now.isoformat(),
                                           "schools": self.meals})
        if self.grades is not None:
            _save(DATA / "grades.json", self.grades)
        if self.homework is not None:
            _save(DATA / "homework.json", self.homework)
        meal_err = [f"{s['school']}:{d}:{m.get('error_type')}@{m.get('error_where')}" for s in self.meals
                    for d, m in s["days"].items() if m.get("status") == "error"]
        return {"rozvrh_ok": sum(s["status"] == "ok" for s in self.schedule), "obedy_ponechane": kept,
                "znamky": len((self.grades or {}).get("grades", [])) if self.grades else None,
                "ulohy": len((self.homework or {}).get("homework", [])) if self.homework else None,
                "chyby_obedov": meal_err}
