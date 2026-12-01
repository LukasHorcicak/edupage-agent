# EduPage agent pre Home Assistant

[![testy](https://github.com/LukasHorcicak/edupage-agent/actions/workflows/testy.yml/badge.svg)](https://github.com/LukasHorcicak/edupage-agent/actions/workflows/testy.yml)
[![verzia](https://img.shields.io/github/v/release/LukasHorcicak/edupage-agent?include_prereleases&label=verzia)](https://github.com/LukasHorcicak/edupage-agent/releases)
[![licencia](https://img.shields.io/badge/licencia-GPL--3.0--or--later-blue)](LICENSE)

Lokálny agent, ktorý z EduPage iba číta údaje o deťoch, sprístupní ich v Home Assistante ako senzory a odpovedá na hlasové otázky po slovensky:
- rozvrh a príprava na zajtra
- známky a Žiacka knižka
- úlohy a správy od učiteľov
- dochádzka, akcie a obedy

Všetko beží doma, nič neposiela do cloudu. Zhrnutia správ robí voliteľne lokálny LLM (Ollama) na vlastnej sieti.

> Neoficiálny projekt, nie je spojený s EduPage ani so spoločnosťou aSc Applied Software Consultants. Používa neoficiálne rozhranie, ktoré sa môže kedykoľvek zmeniť.

## Čo vie

| Oblasť | Funkcie |
|---|---|
| Deti | ľubovoľný počet detí aj škôl, **aj viac detí na jednom rodičovskom účte**; mená sa vezmú z EduPage (alebo z `children.json`); automatické rozpoznanie **materská / základná / stredná škola** a stupňa (rozvrh, veková skupina jedálne, známky) |
| Rozvrh | 5 školských dní dopredu, zmeny, suplovanie, „čo má zajtra“, cez víkend „najbližšie v pondelok“ |
| Príprava | predmety na zajtra, úlohy na ten deň, čo zbaliť (telesná → úbor…), **návrh precvičiť** pri zhoršení známok aj s učivom |
| Známky | posledné známky, **vážené priemery** (ako EduPage) aj nevážené, známky z predmetu so zdôvodnením, porovnanie s triedou, trend |
| **Žiacka knižka** | trvalý lokálny archív známok naprieč školskými rokmi (SQLite): učivo pri každej známke (úlohy z predmetu za 10 dní pred ňou), opravené a zmazané známky, prehľad po rokoch a polrokoch, export do CSV |
| Úlohy | nadchádzajúce úlohy a história (z nej je vidieť preberané učivo), automaticky v kalendári |
| Správy | čítanie celých správ hlasom, zhrnutie lokálnym LLM, **termíny zo správ** (fotenie, výlet, platby, čo priniesť) automaticky v kalendári; dátum sa overí v texte správy, inak má položka „(over dátum)“ |
| Akcie | školské akcie a prázdniny z EduPage priamo do kalendára |
| Dochádzka | vymeškané hodiny za školský rok, ospravedlnené a neospravedlnené |
| Obedy | jedálny lístok dnes a zajtra (priamo zo stránky jedálne); **experimentálne** odhlásenie a prihlásenie obeda (CLI, predvolene iba kontrola) |
| Organizér a analytik | písomky, platby, zmeny vyučovania, prehľady na požiadanie; priemery, trendy, slabšie oblasti, učivo, týždenný report (všetko výpočty v Pythone, bez LLM) |
| Spoľahlivosť | pri výpadku EduPage, jednej oblasti alebo HA ostanú posledné platné údaje a odpovede povedia, z kedy sú; nič sa nemaže; opakovanie volaní do HA |
| Monitoring a záloha | `sensor.edupage_zdravie` (HEALTHY / DEGRADED / OFFLINE) aj hlasom; denná záloha bez tajomstiev a overená obnova |
| Hlas | 37 typov otázok a 189 vetných variantov bez LLM (odpoveď do 0,1 s), voľné otázky cez LLM nástroj, **súkromie podľa zariadenia** (známky a správy povedia iba dôveryhodné zariadenia zo zoznamu `doveryhodne_zariadenia`, ostatné ich odmietnu) |

## Architektúra
```
EduPage ──(iba čítanie)──> edupage_agent.py ──> data/agent.json + Žiacka knižka (SQLite)
                                 └─ voliteľne lokálny LLM (Ollama na LAN) -> zhrnutia správ
ha_export.py ──REST/WebSocket──> Home Assistant: sensor.edupage_*, kalendár „Škola“, zdravie agenta
zaloha.py ──> data/zalohy/ (denne)
```
Bez MQTT, bez databázového servera, bez cloudu. Moduly, plánovanie, tok údajov a rozhodnutia sú v [ARCHITECTURE.md](ARCHITECTURE.md).
Systemd: `edupage-agent-sync.timer` (pracovné dni 8–15 h každú hodinu, 20 a 22 h, nedeľa 18 h), `edupage-agent-export.timer` (každých 15 min; obnoví senzory aj po reštarte HA) a `edupage-agent-backup.timer` (denne 2:30).

## Požiadavky
- Linux server, VM alebo LXC (Debian/Ubuntu), Python 3.10+ s balíkom `python3-venv`, systemd (`install.sh` predpoklady skontroluje)
- Home Assistant (testované 2026.11) s long-lived tokenom administrátora (pozri [SECURITY.md](SECURITY.md))
- rodičovský účet EduPage (jedno aj viac detí na účte, bez dvojfaktorového overenia)
- voliteľne Ollama s modelom, ktorý vie JSON výstup (testované `qwen3.5:9b`), a konverzačný agent v HA s Assist API

## Inštalácia
```bash
git clone https://github.com/LukasHorcicak/edupage-agent.git && cd edupage-agent
sudo ./install.sh
```
Alebo stiahni ZIP z [Releases](https://github.com/LukasHorcicak/edupage-agent/releases), over kontrolný súčet (`sha256sum -c edupage-agent-*.zip.sha256`), rozbaľ a spusti `sudo ./install.sh`.
**Upgrade:** rovnako – `install.sh` prepíše iba kód a systemd jednotky; `config/`, `data/` a `secrets/` ostanú.
Potom:
1. Vytvor `/var/lib/edupage-agent/secrets/accounts.json` a `secrets/ha_token` (vlastník `edupage-agent`, práva 0600), pozri [secrets/README.md](secrets/README.md).
2. Nastav `config/agent.json` (adresa HA, voliteľne Ollama, kalendár). Voliteľne `config/children.json`, ak chceš iné mená, než má EduPage (vzor v `config/children.example.json`; pri viacerých deťoch na účte zoznam v poradí EduPage).
3. Otestuj ručne (príkazy vypíše `install.sh`), potom zapni timery:
   `sudo systemctl enable --now edupage-agent-sync.timer edupage-agent-export.timer edupage-agent-backup.timer`
4. V Home Assistante:
   - pridaj integráciu **Local Calendar** s názvom „Škola“
   - skopíruj [homeassistant/packages/edupage_agent.yaml](homeassistant/packages/edupage_agent.yaml) do `packages/` a uprav `doveryhodne_zariadenia` (device_id osobných zariadení) a `agent_id`
   - do promptu LLM agenta vlož [homeassistant/prompt/skola_prompt_sk.md](homeassistant/prompt/skola_prompt_sk.md)
   - sprístupni skripty „Školské termíny“ a „Pridaj do školského kalendára“

### Nastavenia (`config/agent.json`)
| Kľúč | Význam | Predvolené |
|---|---|---|
| `home_assistant_url` | adresa HA | `http://homeassistant.local:8123` |
| `ollama_url` | Ollama na LAN; prázdne znamená bez zhrnutí správ | prázdne |
| `ollama_model` | model pre zhrnutia | `qwen3.5:9b-q4_K_M` |
| `timezone` | časové pásmo | `Europe/Bratislava` |
| `kalendar` | entita kalendára; prázdne znamená bez zápisu | `calendar.skola` |
| `llm_max_za_beh` | max. nových správ na zhrnutie v jednom behu | `5` |

Každý kľúč sa dá prepísať premennou prostredia `EDUPAGE_AGENT_<KĽÚČ>` a koreňový priečinok premennou `EDUPAGE_AGENT_BASE`.

## Hlasové otázky (príklady)
- „Na čo sa má Janka pripraviť na zajtra?“, „Čo si má zbaliť?“, „Koľko hodín má zajtra Miško?“
- „Ako si vedie Janka v škole?“, „Daj mi profil Janky“, „Ako je na tom oproti triede?“
- „Aké známky má Janka z matematiky?“, „Povedz mi všetky známky zo slovenčiny“
- „Žiacka knižka Janka“, „Ako sa zlepšila oproti minulému roku?“
- „Prečítaj správu zo školy“, „Prečítaj predchádzajúcu správu“, „Zhrň mi správy“
- „Koľko hodín vymeškala Janka?“, „Aké akcie má škola?“, „Kedy sú prázdniny?“
- Organizér (na požiadanie): „Kedy bude najbližšia písomka?“, „Čo treba zaplatiť?“, „Zmenilo sa zajtrajšie vyučovanie?“, „Čaká správa na potvrdenie?“, „Ranný / večerný / týždenný prehľad“, „Kedy je výlet?“
- Stav agenta: „Funguje EduPage agent?“, „Aký je stav školského agenta?“ (senzor `sensor.edupage_zdravie`: HEALTHY / DEGRADED / OFFLINE)
- Analytik (súkromné): „Týždenný report pre Janku“, „V čom je Janka slabšia?“, „Ktoré predmety sa Janke zlepšili?“, „Ako sa Janka vyvíja oproti minulému polroku?“, „Z akého učiva dostala Janka poslednú známku?“, „Čo preberali minulý týždeň na matematike?“, „Z akých predmetov vymeškala Janka?“
- Cez LLM: „Dokedy má vrátiť požičanú knihu?“, „Čo preberali, keď dostala dvojku z testu?“

## Keď niečo nefunguje
Agent pri chybe vypíše kód a návod, napríklad:
```text
EDUPAGE_AGENT_FAILED: ACCOUNTS_CHYBA – Chýba secrets/accounts.json s prihlásením do EduPage. Formát je v secrets/README.md.
AGENT_school_1: error … ERROR=LOGIN_FAILED – Prihlásenie do EduPage zlyhalo. Skontroluj meno, heslo a subdoménu školy…
HA_EXPORT_ERROR: Home Assistant nie je dostupný na http://… Skontroluj home_assistant_url v config/agent.json.
```
Chyba jednej školy alebo jedného dieťaťa nezastaví ostatné a pre dieťa ostanú jeho posledné platné údaje (stav `stale` a čas aktualizácie v profile). Stav vidno v senzore `sensor.edupage_zdravie` alebo hlasom („Funguje EduPage agent?“).
Všetky kódy, príznaky a riešenia sú v [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Súkromie a bezpečnosť
Podrobnosti, ochrana proti podvrhnutým pokynom v správach a zostávajúce riziká sú v [SECURITY.md](SECURITY.md).
- Heslá a token sú iba v `secrets/` (0600, kontrola vlastníka). Výstupy majú práva 0600. Do logu idú iba počty, nikdy obsah.
- Služby bežia pod vlastným systémovým používateľom so sandboxom systemd (`ProtectSystem=strict`, zápis iba do `data/`).
- Z EduPage agent iba číta. Jediná zápisová operácia je `obed_odhlas.py`, ktorý predvolene iba kontroluje. Zmenu urobí až s `--vykonat`, iba od dnes do +14 dní, skontroluje termín a stav a po zmene výsledok overí.
- LLM dostane text správy iba vtedy, keď nastavíš `ollama_url` na vlastnej sieti. Do cloudu nejde nič.
- Texty správ a známky sú v atribútoch senzorov HA, takže ich ukladá aj recorder HA. **Odporúčame ich vylúčiť** (senzory jednotlivých detí; `sensor.edupage_zdravie` a `sensor.edupage_sync` ostanú v histórii pre monitoring):
  ```yaml
  recorder:
    exclude:
      entity_globs:
        - sensor.edupage_*_*
  ```
  Ak `configuration.yaml` už má časť `recorder:`, doplň iba `exclude:`. Vylúčenie platí odteraz; staršiu históriu zmaže automatické čistenie recorderu.
- **Záloha:** denne o 2:30 do `data/zalohy/` (bez tajomstiev, 7 dní a 4 týždne). Obnova a odporúčanie kópie mimo stroja sú v [BACKUP_RESTORE.md](BACKUP_RESTORE.md).
- Žiacka knižka je jediná kópia histórie, keď EduPage staré roky skryje. Raz za rok sa oplatí urobiť export:
  `ziacka_knizka.py export --dieta janka > janka.csv`

## Obmedzenia
- Neoficiálne rozhranie EduPage (knižnica `edupage-api` + stránka jedálne), pri zmene EduPage môže prestať fungovať.
- Účty s dvojfaktorovým overením nie sú podporované.
- Odhlásenie obeda (`obed_odhlas.py --vykonat`) je experimentálne: overená je kontrola a odmietnutie, ostrá zmena zatiaľ nie.
- Testované na jednej materskej a jednej základnej škole (1. stupeň) na Slovensku. Hlasové vety sú po slovensky.
- Dochádzka sa skladá z notifikácií EduPage. Čo škola nezapíše, v nej chýba.
- Platby z EduPage obsahujú iba text bez sumy a splatnosti.

## Testy
```bash
python3 -m unittest discover -s tests -v
```
125 testov so syntetickými dátami, bez siete (spúšťaj ako bežný používateľ, testy celého behu sa pod rootom preskočia; bez PyYAML sa preskočia testy balíčka HA). CI spúšťa testy na Pythone 3.10, 3.12 a 3.13.

| Povinný scenár | Testy (trieda) |
|---|---|
| Výpadok EduPage, zlé heslo, spoločný účet viacerých detí | `BehAgenta`, `Integrita10` |
| Výpadok jednej oblasti (známky, notifikácie, rozvrh) | `Integrita10`, `OrganizerAnalytik10` |
| Neaktuálne údaje v hlasových odpovediach | `OrganizerAnalytik10` |
| Výpadok, reštart a súbežný export do Home Assistanta | `SpolahlivostHA10` |
| Kalendár: nič sa nemaže pri výpadku, ručné udalosti chránené | `Etapa3Kalendar`, `KalendarVypadok10` |
| Výpadok lokálneho LLM (Ollama) | `Etapa1.test_opakovanie_zhrnutia_po_vypadku_ollamy`, `Zdravie10` |
| Podvrhnuté pokyny v správach (prompt injection) | `Bezpecnost10` |
| Neautorizovaná akcia v EduPage (iba čítanie, zápis obeda len s `--vykonat`) | `Regresia10` |
| Nedôveryhodné zariadenie, súkromie v balíčku HA | `Regresia10.test_sukromie_v_balicku_ha` |
| Tajomstvá iba 0600 a vlastník, odmietnutie behu pod rootom | `Regresia10` |
| Chybná konfigurácia = jedna zrozumiteľná veta | `Regresia10.test_chybna_konfiguracia_jedna_veta` |
| Záloha bez tajomstiev, poškodená DB a archív, obnova, rotácia | `Zaloha10` |
| Zdravie agenta HEALTHY / DEGRADED / OFFLINE | `Zdravie10` |
| Distribúcia bez údajov z prostredia autora | `Regresia10.test_distribucia_bez_udajov_labu` |

Ručne overené pred vydaním (verzia 1.0, 1. 12. 2026): čistá inštalácia `install.sh` v Debian 12 LXC, upgrade bez straty konfigurácie a tajomstiev, obnova zálohy na nový stroj (BACKUP_RESTORE.md, postup B).

## Licencia
GPL-3.0-or-later, rovnako ako závislosť [`edupage-api`](https://github.com/EdupageAPI/edupage-api). Pozri [LICENSE](LICENSE).
