# Dátový katalóg – EduPage agent

Stav k 1. 12. 2026, verzia 1.0.0-rc.1 (pôvodne 28. 11. 2026 po Etape 2, verzia 0.9.2; zmeny z vtedy sú označené **[E2]**, z verzie 1.0 **[1.0]**). Zistené read-only sondou na rodičovských účtoch (1 materská škola, 1 základná škola, 1. stupeň) s knižnicou `edupage-api` 0.13.3. Sonda vypisovala iba názvy polí, typy a počty, nie obsah.

Legenda: **Áno** / **Čiastočne** / **Nie** / **Nedostupné** (údaj na účte nie je alebo ho knižnica nevracia).

## Prehľad

| # | Údaj | Zdroj | Cez knižnicu | Získava sa | Historicky | V HA | Ďalšie využitie |
|---|---|---|---|---|---|---|---|
| 1 | Profil žiaka (meno, ID) | `data.dbi.students[id]` (`firstname`, `callname`, `classid`), `parentStudentids` | Áno | Čiastočne: meno, typ školy, stupeň | Nie | `_profil`, `_profil_ziaka` | **stabilné ID žiaka** (EduPage student id) namiesto mena |
| 2 | Trieda | `dbi.classes[classid]` | Áno | **Áno [E2]** | Nie | `_profil.trieda` **[E2]** | trieda v profile, zmena triedy medzi rokmi |
| 3 | Školský rok | `get_school_year()`, odvodené z dátumu | Áno | Áno (odvodené) | Áno (v knižke) | Áno (knižka) | – |
| 4 | Rozvrh | `get_my_timetable(dátum)` (predmet, hodina, čas, učitelia, učebňa, skupiny, `is_cancelled`) | Áno | Áno, 5 školských dní | Nie | `_rozvrh_tyzden` (deň s chybou načítania v `chyby`, zrušená hodina „– zrušená“ **[1.0]**), `_hodiny_zajtra` | rozvrh v deň absencie → **vymeškané hodiny podľa predmetu** |
| 5 | Zmeny rozvrhu | `get_timetable_changes()` je **nefunkčné** (v 0.13.3 vracia `None`); náhrada: `SUBSTITUTION` + `is_cancelled` | Čiastočne | **Áno [E1]** (zo suplovania a zrušených hodín) | Áno **[E2]** (tabuľka `suplovanie`) | `zmeny_rozvrhu` v agent.json | nahradiť notifikáciami (č. 6) a `is_cancelled` |
| 6 | Suplovanie | notifikácia `SUBSTITUTION` (dotknuté dni + text) | Áno | Áno | Nie | `_suplovanie` | upozornenie „zmenilo sa zajtrajšie vyučovanie“ |
| 7 | Preberané učivo | `Lesson.curriculum` | **Nedostupné**: pole existuje, ale 0 zo 110 hodín za 10 dní (oba účty) | Náhradou: texty úloh (`nazov`, `popis`) | Áno (úlohy v knižke) | `ulohy_z_predmetu`, `ucivo` pri známkach | ak škola začne `curriculum` vypĺňať, zbierať automaticky |
| 8 | Známky | `get_grades()`, `get_grades_for_term(rok, polrok)`; notifikácia `GRADE` | Áno | Áno, aj staršie roky | **Áno** (knižka + zmeny, zmazania) | `_znamky`, `_ziacka_knizka` | – |
| 8a | – váha | `importance` (21/25 vyplnené, 5 rôznych hodnôt) | Áno | Ukladá sa | Áno | `vsetky[].vaha` | **vážený priemer** (dnes sa nepoužíva) |
| 8b | – učiteľ, poznámka, body, % | `teacher`, `comment` (6/25), `max_points`/`percent` (2/25) | Áno | Áno | Áno (knižka) | čiastočne | – |
| 9 | Priemer triedy | `class_grade_avg` (23/25) | Áno | Áno | Áno (pri známke) | `oproti_triede` | porovnanie s triedou po polrokoch |
| 10 | Priemery žiaka | výpočet z č. 8 | – | Áno, **nevážené** | Áno (knižka: po rokoch a polrokoch) | `priemery`, profil, knižka | vážený priemer, 30/90 dní |
| 11 | Domáce úlohy | notifikácia `HOMEWORK` (`nazov`, `date`, `predmetid`, `etestCards`, `zmena`, `oldVals`, `is_done`); `popis` škola nevypĺňa (0/149) | Áno | Áno + **e-test, zmenená úloha a pôvodné znenie [E2]** | Áno (text, termín, predmet) | `_ulohy` (`etest`, `zmenena`, `zmeny_uloh`) **[E2]**, kalendár | sledovať **zmenu termínu** (`zmena`/`oldVals`), popis úlohy |
| 12 | Plánované testy a písomky | samostatný typ neexistuje; e-testy = úlohy s `etestCards>0` (37 zo 149); udalosti plánovača (`dbi.event_types`) – tento rok žiadne | Čiastočne | Nie (iba ako bežná úloha) | Nie | Nie | „najbližšia písomka“ z e-testov, názvov úloh, udalostí a správ (s označením istoty) |
| 13 | Správy učiteľov | notifikácia `MESSAGE` (plný text, autor, `confirmations`, `attachements`) | Áno | Áno: 10 posledných za 30 dní, plný text + zhrnutie LLM | **Áno [E2]** (tabuľka `spravy`, dedup, zhrnutie sa doplní aj neskôr) | `_spravy`, `_zo_sprav` | história správ v knižke |
| 14 | Oznamy školy | `NEWS` (`title`), `GENERIC_NOTIFICATION`, `CONTEST` | Áno | Áno (titulok + text) **[E2]** | Nie | `_oznamy` **[E2]** | súhrn „čo nové v škole“ |
| 15 | Prílohy správ a úloh | `MESSAGE.attachements` = {cesta: názov súboru} (35 správ s prílohou); úlohy 0 | Áno (metadáta) | **Názvy súborov [E2]** (súbory sa nesťahujú) | Áno (pri správe) **[E2]** | `prilohy_nazvy` **[E2]** | názvy príloh a odkaz do EduPage (súbory nesťahovať) |
| 16 | Potvrdenie prečítania | `confirmations.receipt` (1 správa); či rodič už potvrdil, údaj nehovorí | Áno (čítanie) | **Áno – príznak „vyžaduje potvrdenie“ [E2]** | Áno **[E2]** | `potvrdit` **[E2]** | pripomenúť „správa čaká na potvrdenie“ (zápis nie) |
| 17 | Školské udalosti, výlety | notifikácia `EVENT` (`date`, `typ`, `period`, `durationperiods`, `cancelled`, `changed`, `repeat`, `dates`) | Áno | Áno + **viacdňové z `dates`, zrušené zvlášť [E2]** | **Áno [E2]** (tabuľka `udalosti`, zrušenie a zmena v `zmeny`) | `_akcie` (+ `zrusene`) **[E2]**, kalendár | **zrušenie a zmena** udalosti v kalendári; opakované udalosti (`dates`) |
| 18 | Pomôcky | štruktúrovane nie je; zo správ (LLM „priniesť“) a podľa predmetov (pravidlá) | – | Áno (heuristika + LLM) | Nie | `_priprava.zbalit`, kalendár | – |
| 19 | Platby a splatnosť | `PAYMENTS_PUBLISHED`: iba text „Bol zverejnený poplatok za …“; suma a splatnosť **nie**; stránka Platby v knižnici nie je | Čiastočne | Áno (text) + LLM zo správ | Nie | `_profil_ziaka.platby` | stránka platieb je mimo knižnice, neoverená (nezavádzať bez potreby) |
| 20 | Absencie | `STUDENT_ABSENT` (ZŠ: hodiny `p_1…p_n`; MŠ: časy `p_07-00`), `isExcused` | Áno | Áno (dni, hodiny; **MŠ opravené [E1]**; **po predmetoch z rozvrhu dňa a s prijatými ospravedlnenkami [E4]**) | **Áno [E2]** (tabuľka `dochadzka`, zmena ospravedlnenia v `zmeny`, `predmety` **[E4]**) | `_dochadzka`, profil, `_analyza` (mesiace, predmety) **[E4]** | **MŠ: dnes 0 hodín** (časy sa nespočítajú); po mesiacoch; po predmetoch cez rozvrh |
| 21 | Ospravedlnenky | `EXCUSED_LESSON` (od–do, typ, prijatá/zamietnutá), `EXCUSED_LESSON_REMINDER` | Áno | Áno | Nie | profil (súhrn) | pripomenúť chýbajúcu ospravedlnenku |
| 22 | Príchod do školy | `ARRIVAL_TO_SCHOOL` (čas, typ) | Áno | Nie | Nie | Nie | iba ak to rodina chce (súkromie) |
| 23 | Jedálny lístok | stránka `/menu/` (`novyListok`) | Mimo knižnice (knižnica padá na hodnoteniach) | Áno, dnes a zajtra | Nie | `_obed_dnes`, `_obed_zajtra` | týždenný lístok |
| 24 | Prihlásenie na obed | `/menu/` `evidencia.stav`, `obj`; termín `odhlas_do` | Mimo knižnice | **Áno [E2]** (`prihlaseny`, `odhlas_do`) | Nie | `_obed_*` (`prihlaseny`, `odhlas_do`) **[E2]** | atribút „prihlásený áno/nie“ pri obede |
| 25 | Výdaj obeda | `FOOD_SERVED` (čas, menu) | Áno | Nie | Nie | Nie | – (nízka hodnota) |
| 26 | Receptúry | `POST /menu/ mobile_getReceptura` | Mimo knižnice | Nie v agentovi (iba laboratórny modul pre Mealie) | Nie | Nie | – |
| 27 | Prázdniny a voľné dni | `EVENT typ=sholiday/ttcancel`; viacdňové majú zoznam dní `dates`. `data.vyucovacieDni` je iba 8 príznakov dní v týždni, **nie kalendár** (overené) | Áno | **Áno, so začiatkom aj koncom [E2]** | Áno **[E2]** (tabuľka `udalosti`) | `_akcie`, kalendár | – |
| 28 | Zvonenie | `data.zvonenia`, `get_next_ringing_time` | Áno | Nie | – | Nie | – |
| 29 | Fotoalbumy, súťaže, žiadosti | `ALBUM`, `CONTEST`, `PROCESS`, `ENROLLMENT` | Áno | Nie | Nie | Nie | – (mimo účelu agenta) |

## Zhrnutie

**Dostupné, ale nevyužité alebo len čiastočne (kandidáti na rozšírenie):**
1. Stabilné ID žiaka (EduPage student id) a trieda.
2. Váhy známok pre vážený priemer.
3. Zmeny termínov úloh (`zmena`, `oldVals`) a popisy úloh.
4. Zrušenie a zmena školských udalostí (`cancelled`, `changed`, opakovanie `dates`).
5. Vyučovacie dni (`vyucovacieDni`) pre presné prázdniny a voľné dni.
6. Absencie v MŠ v časovom formáte a absencie podľa predmetu (rozvrh v daný deň).
7. Prihlásenie na obed ako atribút v HA.
8. Názvy príloh a potvrdenie prečítania pri správach.
9. Oznamy školy (`NEWS`) v HA.
10. E-testy (`etestCards`) ako náznak plánovaného testu.

**Historicky sa po Etape 2 uchováva:** známky (so zmenami), úlohy, správy, dochádzka po dňoch, školské udalosti (vrátane zrušenia), suplovanie. **Neuchováva sa:** zmeny úloh (iba aktuálny prehľad posledných 10), oznamy školy.

**Nedostupné cez knižnicu alebo na týchto účtoch:**
- preberané učivo (`curriculum` prázdne)
- zmeny rozvrhu (`get_timetable_changes` vracia `None`)
- sumy a splatnosti platieb
- samostatné plánované písomky
- slovné hodnotenie (`get_text_grades` = 0)

Agent tieto údaje nesmie dopĺňať odhadom.

## Aktuálnosť údajov (verzia 1.0)

| Pole | Kde | Význam |
|---|---|---|
| `oblasti` | `agent.json`, `_profil` | `predmety`, `rozvrh`, `znamky`, `notifikacie` = `OK` / `STALE` (posledné platné údaje z predchádzajúceho behu) / `ERROR` (bez platných údajov) |
| `oblasti_aktualizovane` | `agent.json`, `_profil` | čas posledných platných údajov každej oblasti |
| `stale`, `aktualizovane` | dieťa, `_profil` | celé dieťa z predchádzajúceho behu (výpadok prihlásenia) |
| `stale`, `neaktualne_oblasti`, `aktualizovane` | `_organizer` (rozvrh, notifikácie), `_analyza` (známky, notifikácie) | výsledok vychádza z neaktuálnych údajov; texty majú na konci „Pozor: …“ |
| `neaktualne_oblasti` | `_odpovede` | hlasové odpovede s poznámkou alebo s vetou „nepodarilo sa načítať“ |
| `chyby` | `_rozvrh_tyzden` | dni, ktorých rozvrh sa nepodarilo načítať (nie voľné dni) |
| `zajtra_rozvrh_chyba` | `_organizer` | najbližší školský deň má chybu rozvrhu |

Údaje zo správ (LLM) sa preberajú s overením: dátum musí byť v texte správy (pri uvedenom roku aj rok, inak okno −14 až +300 dní), suma musí v texte stáť pri mene alebo pri platobnom slove. Inak dostane položka príznak „na overenie“.

## Zdravie agenta (`sensor.edupage_zdravie`, verzia 1.0)

| Pole | Význam |
|---|---|
| stav | `HEALTHY` / `DEGRADED` (1–2 vynechané behy, výpadok dieťaťa alebo oblasti, záloha, Ollama, kalendár, databáza) / `OFFLINE` (3+ vynechané behy, chýbajú údaje, žiadne dieťa s platnými údajmi) |
| `veta` | hlasové zhrnutie stavu |
| `kontroly` | `{názov: {stav: OK/WARN/FAIL, detail}}` – zber, dieta_<meno>, databaza, ollama, kalendar, zaloha |
| `deti` | status, oblasti, posledná chyba a čas údajov každého dieťaťa |
| `posledny_zber`, `planovany_zber`, `posledna_zaloha`, `posledny_export` | časy |
| `nespracovane_spravy` | správy za 14 dní bez zhrnutia lokálnym modelom |
| `pocet_problemov`, `verzia` | |

Zdroj zálohy: `data/zaloha-stav.json` (čas, archív, veľkosť, počet súborov alebo `chyba`).
