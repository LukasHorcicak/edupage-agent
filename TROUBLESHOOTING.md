# Riešenie problémov – EduPage agent

## Najprv: aký je stav?
- Hlasom: „Funguje EduPage agent?“
- V HA: `sensor.edupage_zdravie` – stav, atribút `veta` (zhrnutie) a `kontroly` (čo presne nie je v poriadku)
- Na serveri:
  ```bash
  systemctl list-timers 'edupage-agent*'
  journalctl -u edupage-agent-sync.service -n 40 --no-pager
  journalctl -u edupage-agent-export.service -n 20 --no-pager
  journalctl -u edupage-agent-backup.service -n 10 --no-pager
  ```
  Logy obsahujú iba kódy, stavy a počty, nikdy obsah správ ani známky.

| Stav zdravia | Význam | Čo robiť |
|---|---|---|
| `HEALTHY` | všetko v poriadku | – |
| `DEGRADED` | agent beží, ale niečo chýba: vynechaný beh, dieťa alebo oblasť z posledných platných údajov, záloha, Ollama, kalendár | podľa `kontroly` a tabuliek nižšie; hlasové odpovede hovoria „Pozor: … sú z …“ |
| `OFFLINE` | 3 a viac vynechaných behov, chýbajú údaje alebo žiadne dieťa nemá platné údaje | skontroluj časovače a log synchronizácie |
| senzor neaktualizovaný viac ako hodinu | neprebieha export do HA (agent, sieť, token) | log exportu; hlas povie „export zrejme nebeží“ |

## Kódy v logu synchronizácie
| Kód | Príčina | Riešenie |
|---|---|---|
| `ACCOUNTS_CHYBA` | chýba `secrets/accounts.json` | vytvor ho podľa [secrets/README.md](secrets/README.md) |
| `UNSAFE_FILE` | súbor s tajomstvami alebo `config/children.json` nepatrí používateľovi agenta alebo nemá práva 0600 | `chown edupage-agent: <súbor>; chmod 600 <súbor>` |
| `CONFIG_CHYBA` | `config/agent.json` nie je platný JSON alebo má zlý typ hodnoty (správa uvádza riadok a stĺpec) | oprav podľa `config/agent.example.json` |
| `CONFIG_UPOZORNENIE` | neznámy kľúč v `config/agent.json` (preklep) | oprav názov, inak sa ignoruje |
| `LOGIN_FAILED` | zlé meno, heslo alebo subdoména školy | oprav `accounts.json`; ostatné školy bežia ďalej |
| `TWO_FACTOR_REQUIRED` | účet má dvojfaktorové overenie | nepodporované |
| `NO_CHILD_ON_ACCOUNT` | účet nemá dieťa | použi rodičovský účet |
| `NETWORK` | EduPage nedostupné | nič, ďalší beh to skúsi znova; údaje ostanú posledné platné |
| `KNIZNICA` | chýba `edupage-api` | `.venv/bin/pip install -r requirements.txt` |
| `DO_NOT_RUN_AS_ROOT` | spustené ako root | `runuser -u edupage-agent -- …` |
| `OBLAST_<škola>_<oblasť>: STALE` | jedna oblasť (napr. známky) sa nenačítala | dočasné; ak trvá, EduPage mohlo zmeniť rozhranie – pozri verziu `edupage-api` |
| `AGENT_<škola>: STALE` | dieťa nemá čerstvé údaje, používajú sa posledné platné | podľa kódu chyby v tom istom riadku |
| `ORGANIZER_…`, `ANALYTIK_…`, `KNIZKA_…`, `KOMPAT_…: NONFATAL` | chyba jednej časti, zvyšok beží | nahlás s kódom; obsah údajov neposielaj |
| `PREV_AGENT_JSON: POSKODENY` | predchádzajúci `agent.json` sa nedal načítať | beží ďalej bez posledných platných údajov; prípadne obnov zo zálohy |

## Kódy v logu exportu do HA
| Kód | Príčina | Riešenie |
|---|---|---|
| `HA_EXPORT: SKIPPED_NO_TOKEN` | chýba `secrets/ha_token` | vytvor token (pozri nižšie) |
| `HA_EXPORT_ERROR: 401/403` | HA odmietol token | nový long-lived token **administrátora** (zápis senzorov cez REST vyžaduje admin) |
| `HA_EXPORT_ERROR: Home Assistant nie je dostupný` | zlá adresa, HA beží inde alebo je vypnutý | `home_assistant_url` v `config/agent.json`; skúška: `curl -s -o /dev/null -w '%{http_code}' <url>/api/` (401 = HA odpovedá) |
| `HA_RETRY` | krátky výpadok HA, volanie sa opakovalo | nič, ak nasleduje `HA_EXPORT_OK` |
| `HA_EXPORT: SKIPPED_LOCKED` | práve beží iný export | nič |
| `CALENDAR: VYPNUTY` | `kalendar` je prázdny | nastav `calendar.skola` a vytvor Local Calendar „Škola“ |
| `CALENDAR_ERROR` | kalendár neexistuje alebo HA odmietol volanie | over entitu kalendára; zdravie bude `DEGRADED` |
| `ODPOVEDE_ERROR` | chyba pri skladaní hlasových textov | nahlás; HA povie „Údaje z EduPage zatiaľ nemám“ |

## Záloha
| Kód | Riešenie |
|---|---|
| `ZALOHA_CHYBA: DB_INTEGRITY:…` | databáza je poškodená – **neprepisuj ju**, obnov ju podľa [BACKUP_RESTORE.md](BACKUP_RESTORE.md) |
| `ZALOHA_CHYBA` (iné) | miesto na disku (`df -h`), práva priečinka `data/` |
| „záloha je stará“ v zdraví | časovač: `systemctl status edupage-agent-backup.timer` |

## Hlasové odpovede
| Príznak | Príčina | Riešenie |
|---|---|---|
| „Toto sú súkromné školské informácie, na tomto zariadení ich nahlas nepoviem“ | zariadenie nie je v `doveryhodne_zariadenia` | ak má byť dôveryhodné, pridaj jeho device_id do oboch automatizácií balíčka (device_id nájdeš v HA: Nastavenia → Zariadenia → adresa stránky zariadenia) |
| „Neviem, koho myslíš“ | meno dieťaťa sa nezhoduje so senzormi | použi meno z `sensor.edupage_<dieťa>_profil` (prvé tri písmená stačia) |
| „Údaje z EduPage zatiaľ nemám“ | senzory po reštarte HA ešte nie sú nahrané | počkaj do 15 minút (export) |
| „Rozvrh na zajtra sa z EduPage nepodarilo načítať“ | chyba rozvrhu na ten deň | dočasné, ďalší beh |
| odpoveď končí „Pozor: … sú z …“ | oblasť je `STALE` | pozri zdravie a log synchronizácie |
| otázku zachytí iný zámer HA („povedz …“) | vstavaný HassBroadcast | automatizácia „povedz …“ ju presmeruje; over, že je zapnutá |
| LLM odpovie, že „správa obsahuje neobvyklé pokyny“ | detektor podvrhnutých pokynov | správu si prečítaj priamo v EduPage |

## Kalendár „Škola“
- Agent mení iba udalosti so značkou `[edupage:…]` v popise. Ručné a hlasom pridané udalosti nemení.
- Pri výpadku EduPage sa nič nemaže (`mazanie=pozastavene` v logu) – zaniknuté udalosti zmiznú po najbližšom úplnom behu.
- Udalosť zo správy s „(over dátum)“ má dátum, ktorý sa v texte správy nenašiel – skontroluj ho.

## Lokálny LLM (Ollama)
- Bez Ollamy agent funguje, iba bez zhrnutí správ (`ollama_url` prázdne).
- Pri výpadku sa správa skúsi znova v ďalších behoch (najviac 5-krát); po prvej chybe sa v tom istom behu ďalšie správy neskúšajú.
- Skúška dostupnosti: `curl -s <ollama_url>/api/tags`.

## Keď nič nepomôže
Spusti zber ručne a pozri prvú chybu:
```bash
runuser -u edupage-agent -- env EDUPAGE_AGENT_BASE=/var/lib/edupage-agent /var/lib/edupage-agent/.venv/bin/python /var/lib/edupage-agent/edupage_agent.py
runuser -u edupage-agent -- env EDUPAGE_AGENT_BASE=/var/lib/edupage-agent /var/lib/edupage-agent/.venv/bin/python /var/lib/edupage-agent/ha_export.py --dry-run
```
Pri hlásení chyby pošli iba kódy a verziu (`sensor.edupage_zdravie` → `verzia`), nie obsah správ, mená ani tajomstvá.
