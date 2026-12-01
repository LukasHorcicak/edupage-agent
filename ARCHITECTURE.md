# Architektúra – EduPage agent 1.0

## Prehľad
```
                 iba čítanie, jedno prihlásenie na školu
EduPage ───────────────────────────────────────────────► edupage_agent.py (synchronizácia, systemd timer)
                                                           │  ├─ ziacka_knizka.py ─► data/ziacka_knizka.sqlite
                                                           │  ├─ kompat_v1.py ─────► data/*.json (výstupy 1.x)
                                                           │  ├─ organizer.py, analytik.py (deterministické výpočty)
                                                           │  └─ Ollama na LAN (voliteľne) ─► zhrnutia správ
                                                           ▼
                                                    data/agent.json (0600)
                                                           │
ha_export.py (každých 15 min + po synchronizácii)          ▼
   ├─ odpovede.py: hotové texty hlasových odpovedí
   ├─ REST /api/states ──────────────────────────────────► Home Assistant: sensor.edupage_*
   ├─ REST + WebSocket calendar/event/* ─────────────────► Local Calendar „Škola“
   └─ sensor.edupage_zdravie (stav agenta)
zaloha.py (denne 2:30) ─► data/zalohy/*.tar.gz (bez tajomstiev)

Home Assistant: packages/edupage_agent.yaml
   ├─ automatizácia „hlasové vety“ – rýchle odpovede bez LLM (čítajú sensor.edupage_<dieťa>_odpovede)
   ├─ automatizácia „povedz …“ – rýchle vety, potom LLM agent
   └─ skripty pre LLM: „Školské termíny“ (čítanie), „Pridaj do školského kalendára“
```

## Moduly
| Modul | Úloha | Píše |
|---|---|---|
| `edupage_agent.py` | prihlásenie, zber po deťoch a oblastiach, stavy oblastí, posledné platné údaje, zhrnutia správ cez lokálny LLM | `data/agent.json`, `data/spravy-cache.json` |
| `ziacka_knizka.py` | trvalý archív známok, úloh, správ, dochádzky, udalostí a suplovania; história zmien | `data/ziacka_knizka.sqlite` |
| `kompat_v1.py` | výstupy pre staršie skripty a HA šablóny (rozvrh na zajtra, obedy, známky, úlohy) | `data/*.json` |
| `organizer.py` | písomky, platby, udalosti, zmeny vyučovania, týždenný prehľad; overenie dátumov a súm zo správ; detektor podvrhnutých pokynov; príznaky neaktuálnosti | – |
| `analytik.py` | priemery, trendy, polroky, slabšie oblasti, učivo, dochádzka, týždenný report | – |
| `odpovede.py` | texty hlasových odpovedí z rovnakých senzorov, ktoré vidí HA | – |
| `ha_export.py` | senzory, kalendár, zdravie agenta; opakovanie volaní, zámok exportu | Home Assistant (REST, WebSocket) |
| `zaloha.py` | záloha, overenie, obnova, rotácia | `data/zalohy/`, `data/zaloha-stav.json` |
| `nastavenia.py` | `config/agent.json`, premenné prostredia, verzia | – |
| `obed_odhlas.py` | jediná zápisová operácia do EduPage (ručne, predvolene iba kontrola) | EduPage (iba s `--vykonat`) |

## Plánovanie (systemd, čas Europe/Bratislava)
| Jednotka | Kedy | Poznámka |
|---|---|---|
| `edupage-agent-sync.timer` | Po–Pi 8–15 h každú hodinu, 20 h, 22 h; Ne 18 h | zámok `data/.sync.lock`; po zbere hneď export |
| `edupage-agent-export.timer` | každých 15 min a po štarte | obnoví senzory po reštarte HA; `data/` iba na čítanie |
| `edupage-agent-backup.timer` | denne 2:30, `Persistent=true` | počká na zámok synchronizácie; `secrets/` nedostupné |

Plán synchronizácie je zopakovaný v `ha_export.py` (`PLAN_PRACOVNE`, `PLAN_NEDELA`) kvôli hodnoteniu zdravia – pri zmene časovača ho uprav aj tam.

## Tok údajov a spoľahlivosť
- **Oblasti:** `predmety`, `rozvrh`, `znamky`, `notifikacie` majú stav `OK` / `STALE` / `ERROR`. Chyba oblasti prevezme posledné platné údaje (`STALE` + čas), bez nich ostáva `ERROR`. Prázdny zoznam sa nikdy nevydáva za „nič nie je“.
- **Dieťa:** pri zlyhaní prihlásenia si posledné platné údaje ponechajú všetky deti účtu (`stale`).
- **Neaktuálne údaje** vidno v organizéri, analýze aj hlasových odpovediach („Pozor: … sú z 29. 11. o 3:39“).
- **Mazanie:** známka sa označí ako zmazaná iba po úplnej synchronizácii a dvoch chýbaniach za sebou; kalendár pri akomkoľvek výpadku nič nemaže.
- **Kalendár:** agent spravuje iba udalosti so značkou `[edupage:<12 hex>]` (stabilné ID z dieťaťa, druhu, dátumu a zdroja); ručné a hlasom pridané udalosti nemení.
- **HA:** REST s 3 pokusmi (1 s, 3 s), 4xx sa neopakuje, vytvorenie udalosti sa opakuje iba pri nenadviazanom spojení. Zámok exportu (`flock` na `data/`) bráni súbežným exportom.
- **Zdravie:** `HEALTHY` / `DEGRADED` / `OFFLINE` podľa vynechaných plánovaných behov a kontrol (deti, oblasti, databáza, Ollama, kalendár, záloha).

## Rozhodnutia
| Rozhodnutie | Prečo |
|---|---|
| **Bez MQTT.** Do HA iba REST a WebSocket. | Žiadny ďalší broker na údržbu a zabezpečenie; agent nepotrebuje push v reálnom čase (údaje sa menia najviac raz za hodinu); senzory po reštarte HA obnoví export každých 15 minút. Pokusný export cez MQTT (0.9.5) bol odstránený pred vydaním. |
| **SQLite, bez databázového servera.** | Jeden súbor, zálohovateľný Backup API, žiadna služba navyše. Objem je malý (stovky záznamov za rok). |
| **LLM iba na neštruktúrované správy**, všetko ostatné deterministický Python. | Výpočty, texty odpovedí a overenie musia byť testovateľné a opakovateľné. Výstup LLM je iba návrh: dátum a suma sa preberajú až po overení v texte správy. |
| **Iba lokálny LLM (Ollama na LAN), žiadny cloud** pre údaje detí. | Ochrana osobných údajov; agent funguje aj bez LLM (`ollama_url` prázdne). |
| **Bez agentových frameworkov** (LangGraph, Hermes a pod.). | Úloha je pevný dátový tok; framework by pridal závislosti bez úžitku. |
| **Hlasové texty v Pythone** (`odpovede.py`), HA ich iba číta. | Testy pokryjú aj texty; automatizácia v HA je o polovicu menšia; jedna logika pre hlas aj LLM. |
| **Súkromie podľa zoznamu dôveryhodných zariadení**, nie podľa miestnosti. | Nové zariadenie je predvolene nedôveryhodné. |
| **Kód patrí rootu, služba iba `config/`, `data/`, `secrets/`, `.venv`.** | Služba ani proces pod jej účtom nemôže zmeniť kód. |
| **Bez notifikácií.** | Súhrny sú na požiadanie; EduPage notifikácie posiela sám. |

## Bezpečnostný model
Pozri [SECURITY.md](SECURITY.md): tajomstvá, izolácia služieb, nedôveryhodný obsah (prompt injection), súkromie v hlasovom ovládaní, recorder HA, zostávajúce riziká.

## Rozšírenie
- **Nový senzor:** pridaj ho v `ha_export.build_agent` a zapíš do [DATA_CATALOG.md](DATA_CATALOG.md).
- **Nová hlasová odpoveď:** text v `odpovede.py` (s testom), v HA trigger + vetva v automatizácii, ktorá iba číta atribút `_odpovede`.
- **Nová oblasť zberu:** stav v `oblasti`, polia v `OBLASTI_POLIA` (aby sa pri chybe prevzali posledné platné údaje).
- **Nová zápisová operácia do EduPage:** iba ako samostatný ručný príkaz s predvolenou kontrolou a výslovným potvrdením; test `Regresia10.test_iba_citanie_z_edupage` ju inak zastaví.
