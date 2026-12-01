# Záloha a obnova – EduPage agent

## Ciele
| | Hodnota | Ako sa dosahuje |
|---|---|---|
| **RPO** (najviac stratených údajov) | 24 hodín | denná záloha o 2:30 (`edupage-agent-backup.timer`, `Persistent=true`) |
| **RTO** (čas obnovy) | 60 minút | obnova archívu trvá sekundy; zvyšok je kontrola, prípadne inštalácia na nový stroj a zadanie tajomstiev |

Väčšinu údajov vie agent znova stiahnuť z EduPage pri ďalšej synchronizácii. **Nenahraditeľná je Žiacka knižka** (`data/ziacka_knizka.sqlite`): história známok vrátane rokov, ktoré EduPage už nezobrazuje, a záznam zmien a zmazaných známok.

## Čo sa zálohuje
- `data/` – Žiacka knižka a ďalšie databázy SQLite (cez Backup API, konzistentne aj počas zápisu, s kontrolou `PRAGMA integrity_check`), `agent.json`, cache zhrnutí správ, výstupy pre staršie skripty
- `config/` – `agent.json`, `children.json`
- **Nezálohuje sa:** `secrets/` (heslá EduPage, token HA), zámky, staré kópie `*.before-*`, samotné zálohy

Archív: `data/zalohy/edupage-RRRRMMDD-HHMMSS.tar.gz` (čas servera, práva 0600). Obsahuje `manifest.json` s kontrolným súčtom SHA-256 každého súboru. Stav poslednej zálohy (alebo chyby) je v `data/zaloha-stav.json`.

**Rotácia:** najnovšia záloha z každého z posledných 7 dní a z každého z posledných 4 týždňov (spolu najviac ~11 archívov). Iné súbory v priečinku sa nemažú.

## Dôležité: zálohy sú na tom istom stroji
Lokálne zálohy chránia pred poškodením databázy, chybou v aktualizácii alebo omylom zmazanými údajmi. **Nechránia pred stratou disku alebo celého stroja.** Na to skopíruj `data/zalohy/` pravidelne mimo stroja (NAS, iný server) alebo zálohuj celý virtuálny stroj (napr. Proxmox vzdump). Archívy obsahujú osobné údaje detí – kopíruj ich iba na dôveryhodné miesto a nie do cloudu bez šifrovania.

## Ovládanie
Všetko pod používateľom agenta (nie root):
```bash
U=edupage-agent; B=/var/lib/edupage-agent
alias zaloha="runuser -u $U -- env EDUPAGE_AGENT_BASE=$B $B/.venv/bin/python $B/zaloha.py"
zaloha vytvor                    # ručná záloha (+ rotácia)
zaloha zoznam
zaloha over $B/data/zalohy/edupage-20261129-023000.tar.gz
systemctl list-timers edupage-agent-backup.timer
journalctl -u edupage-agent-backup.service -n 20      # ZALOHA_OK / ZALOHA_CHYBA
```

## Obnova A – poškodená alebo zmazaná databáza na tom istom stroji
1. Zastav časovače: `systemctl stop edupage-agent-sync.timer edupage-agent-export.timer edupage-agent-backup.timer`
2. Vyber archív a over ho: `zaloha zoznam`, `zaloha over <archív>` (musí vypísať `ZALOHA_OVERENA`)
3. Odlož súčasný stav (nemaž ho): `runuser -u $U -- mv $B/data $B/data.pokazene-$(date +%Y%m%d)` a `runuser -u $U -- install -d -m 700 $B/data`
   - ak chceš obnoviť iba Žiacku knižku, rozbaľ archív do prázdneho priečinka (`zaloha obnov <archív> --ciel /tmp/obnova`) a skopíruj len `data/ziacka_knizka.sqlite`
4. Obnov: `zaloha obnov <archív> --ciel $B` (bez `--prepisat` odmietne prepísať existujúce súbory)
5. Over: `runuser -u $U -- env EDUPAGE_AGENT_BASE=$B $B/.venv/bin/python $B/edupage_agent.py`, potom `ha_export.py`; v logu `EDUPAGE_AGENT_OK` a `HA_EXPORT_OK`
6. Zapni časovače: `systemctl start edupage-agent-sync.timer edupage-agent-export.timer edupage-agent-backup.timer`

Kalendár v HA sa pri obnove nemaže: agent spravuje iba udalosti so značkou `[edupage:…]` a pri ďalšom behu ich zosúladí.

## Obnova B – nový stroj
1. Nainštaluj agenta (`sudo ./install.sh`), časovače zatiaľ nezapínaj.
2. Skopíruj archív na nový stroj, napr. do `/root/`, a nastav práva čitateľné pre používateľa agenta len dočasne (alebo ho daj do `$B/data/zalohy/`, vlastník `$U`, 0600).
3. Obnov do prázdneho stroja: `zaloha obnov <archív> --ciel $B --prepisat` (prepíše vzorový `config/agent.json` z inštalácie).
4. **Zadaj tajomstvá znova** – nie sú v zálohe: `secrets/accounts.json` a `secrets/ha_token` (0600, vlastník `$U`), pozri `secrets/README.md`.
5. Skontroluj `config/agent.json` (adresa HA a Ollamy na novej sieti).
6. Over ako v bode A5, potom `systemctl enable --now edupage-agent-sync.timer edupage-agent-export.timer edupage-agent-backup.timer`.

## Skúška obnovy
Raz za čas (aspoň po väčšej aktualizácii) obnov najnovší archív do dočasného priečinka a porovnaj počty záznamov so živou databázou:
```bash
T=$(runuser -u $U -- mktemp -d); zaloha obnov <archív> --ciel $T
runuser -u $U -- $B/.venv/bin/python -c "import sqlite3,sys; print([sqlite3.connect(p).execute('select count(*) from znamky').fetchone()[0] for p in sys.argv[1:]])" $B/data/ziacka_knizka.sqlite $T/data/ziacka_knizka.sqlite
rm -rf $T
```
Posledná skúška v labe (29. 11. 2026): overenie a obnova 0,17 s, zhodné počty (163 známok, 149 úloh, 20 správ, 11 dní dochádzky), konfigurácia zhodná, práva 0600, žiadne tajomstvá v archíve.

## Ročný export knižky
Nezávisle od záloh sa oplatí raz ročne urobiť čitateľný export: `ziacka_knizka.py export --dieta janka > janka.csv`.
