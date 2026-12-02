# Zoznam zmien

## Nevydané
- **Balíček HA – obed:** každá hlasová veta so slovom „obed“ odpovie jedálnym lístkom (predtým ju mohla zachytiť veta rozvrhu „čo má {dieťa} v {deň}“, napr. „čo má dnes Janka na obed v škole“). Bez mena dieťaťa povie obed všetkých detí s jedálňou. Nové vety: „čo je dnes v škole na obed“, „čo majú deti zajtra na obed“, „aký je dnešný obed“ a ďalšie.
- **Skript „Školské termíny“** vracia aj pole `obedy` (dnes a zajtra pre každé dieťa), takže LLM vie odpovedať na otázky o obede.
- Kód agenta bez zmeny.

## 1.0.0-rc.1 (2026-12-01): kandidát na vydanie 1.0
Verzia 1.0.0 bude vydaná po 14 dňoch prevádzky bez chyby (najskôr 13. 12. 2026). Zmeny oproti 0.9.5 v skratke:
- **Integrita údajov:** stavy oblastí `OK` / `STALE` / `ERROR`, posledné platné údaje pri výpadku, nič sa nemaže pri výpadku (známky, kalendár).
- **Správnosť:** skutočné vyučovacie hodiny, chyba rozvrhu nie je voľno, dátumy zo správ vrátane roka, sumy iba pri mene alebo platbe, označenie neaktuálnych výsledkov.
- **Spoľahlivosť HA:** opakovanie volaní, bez duplicitných udalostí, zámok exportu, hlasové texty v Pythone (automatizácia o polovicu menšia). Bez MQTT.
- **Bezpečnosť:** súkromie podľa dôveryhodných zariadení, ochrana proti podvrhnutým pokynom v správach, kód patrí rootu, SECURITY.md.
- **Prevádzka:** denná záloha s overenou obnovou, senzor zdravia `HEALTHY` / `DEGRADED` / `OFFLINE` aj hlasom, zrozumiteľné chyby konfigurácie.
- **Kvalita:** 125 testov pokrývajúcich povinné scenáre, overená čistá inštalácia, upgrade a obnova na novom stroji; kompletná dokumentácia.

Podrobnosti po etapách:

### Etapa 9: dokumentácia
- **Nový ARCHITECTURE.md:** moduly, plánovanie, tok údajov a spoľahlivosť, rozhodnutia (bez MQTT, SQLite, LLM iba na správy a iba lokálne, bez agentových frameworkov, texty v Pythone, súkromie podľa zariadení, kód patrí rootu, bez notifikácií), rozšírenie.
- **Nový TROUBLESHOOTING.md:** stavy zdravia, všetky kódy v logoch synchronizácie, exportu a zálohy s riešením, hlasové odpovede, kalendár, Ollama, ručná diagnostika.
- **README:**
  - nové funkcie (organizér a analytik, spoľahlivosť, monitoring a záloha)
  - presné počty (37 typov otázok, 189 vetných variantov)
  - časovač zálohy, skrátená architektúra s odkazom
  - odporúčaný jednoduchší blok `recorder`
- **Oprava odporúčania k tokenu HA (SECURITY.md, secrets/README.md):** zápis senzorov cez REST v Home Assistante vyžaduje administrátora, takže token používateľa bez administrátorských práv by agenta zastavil. Odporúčanie je teraz: samostatný používateľ HA pre agenta, token chránený ako heslo správcu.
- **secrets/README.md:** odstránené zastarané „jeden účet = jedno dieťa“ (od 0.9.0 sa podporuje viac detí na účte).
- Overené: relatívne odkazy medzi dokumentmi, názvy jednotiek a súborov, čistota distribúcie; testy 125/125.

### Etapa 8: testovanie
- **Nové regresné testy (`Regresia10`):**
  - neautorizovaná akcia: statická kontrola, že agent volá na EduPage iba čítacie metódy a jedinú zápisovú akciu (`ulozJedlaStravnika`) má iba `obed_odhlas.py` za podmienkou `--vykonat`; overené aj podvrhnutým zakázaným volaním
  - odhlásenie obeda mimo rozsahu dátumov bez siete
  - tajomstvá iba 0600 a vlastník (aj symlink sa odmietne), odmietnutie behu pod rootom (agent, export, záloha)
  - súkromie v balíčku HA (predvolene prázdny zoznam dôveryhodných zariadení, kontrola súkromia prvá)
  - distribúcia bez IP adries, e-mailov, ID a tokenov z prostredia autora
- **Chybná konfigurácia** `config/agent.json` (neplatný JSON, zlý typ) skončí jednou vetou `CONFIG_CHYBA: …` s riadkom a stĺpcom namiesto tracebacku; neznáme kľúče sa ignorujú s upozornením.
- **Overené ručne:**
  - čistá inštalácia `install.sh` v Debian 12 (LXC) vrátane chýbajúceho `python3-venv`, práv, časovačov, zálohy a exportu bez tokenu
  - upgrade bez straty konfigurácie, tajomstiev a údajov
  - obnova zálohy na nový stroj
  - výpadok Ollamy na kópii produkčných údajov (po prvej chybe sa ďalšie správy v behu nezdržiavajú, zhrnutia ostanú)
- README: matica povinných scenárov a testov.
- Testy: 125 (+8).

### Etapa 7: monitoring
- **`sensor.edupage_zdravie`** má stav `HEALTHY` / `DEGRADED` / `OFFLINE` (predtým `ok`/`chyba` podľa veku zberu do 3 hodín, takže cez noc a víkend vždy „chyba“).
- **Termín zberu** sa hodnotí podľa plánu časovača: 1–2 vynechané plánované behy = `DEGRADED`, 3 a viac = `OFFLINE`; víkendová prestávka nie je chyba.
- **Kontroly:** zber, každé dieťa a jeho oblasti, `PRAGMA quick_check` Žiackej knižky (iba čítanie), dostupnosť Ollamy (ak je nastavená), výsledok zosúladenia kalendára z toho istého behu, posledná záloha (chyba alebo staršia ako 50 h), nespracované správy, počet problémov, verzia agenta, čas exportu.
- **Atribút `veta`:** zhrnutie stavu jednou až dvoma vetami pre hlas.
- **Hlasová otázka** „Funguje EduPage agent?“ / „Aký je stav školského agenta?“ (trigger `stav_agenta`, nie je súkromná). Ak sa senzor viac ako hodinu neaktualizoval, HA povie, že export nebeží.
- **Verzia** agenta na jednom mieste: `nastavenia.VERZIA_AGENTA`.
- **Oprava:** `zaloha-stav.json` a manifest zálohy majú čas s časovým pásmom (na serveri v UTC sa inak ukazovala zlá hodina).
- Testy: 117 (+9: plán zberu, HEALTHY, víkend, vynechaný beh, deň bez zberu, chýbajúce údaje, dieťa a oblasť, záloha, Ollama, databáza, kalendár, čas zálohy).

### Etapa 6: zálohovanie
- **Nový `zaloha.py`:**
  - `vytvor`, `over`, `obnov`, `zoznam`
  - záloha `data/` a `config/` do `data/zalohy/edupage-RRRRMMDD-HHMMSS.tar.gz` (0600) s manifestom SHA-256
  - databázy SQLite cez Backup API a `PRAGMA integrity_check`; poškodená databáza zálohu zastaví
  - **bez `secrets/`**, zámkov a starých kópií
  - obnova overí archív, odmietne nebezpečné cesty a bez `--prepisat` nič neprepíše
- **Rotácia:** najnovšia záloha z každého z posledných 7 dní a 4 týždňov, cudzie súbory sa nemažú.
- **Stav poslednej zálohy** alebo chyby v `data/zaloha-stav.json` (pre monitoring).
- **Systemd:** `edupage-agent-backup.service` a `.timer` (denne 2:30, `Persistent=true`, čaká na zámok synchronizácie, sandbox, `secrets/` nedostupné); `install.sh` ich inštaluje a zapína.
- **BACKUP_RESTORE.md:** RPO 24 h, RTO 60 min, obnova poškodenej databázy aj na nový stroj, skúška obnovy, upozornenie, že lokálne zálohy nechránia pred stratou stroja.
- Testy: 108 (+5: bez tajomstiev a overená, obnova do prázdneho cieľa a ochrana pred prepísaním, poškodená databáza, poškodený archív, rotácia).

### Etapa 5: bezpečnosť
- **Súkromie podľa zariadenia namiesto miestnosti:** súkromné odpovede (známky, správy, dochádzka, profil, analýza) zaznejú iba pri písaní v aplikácii HA alebo zo zariadení v zozname `doveryhodne_zariadenia`. Každé iné zariadenie, aj novo pridané, ich odmietne. Predtým bol zoznam zakázaných miestností, takže nové zariadenie v inej miestnosti hovorilo všetko. Platí pre rýchle vety aj „povedz…“.
- **Ochrana proti podvrhnutým pokynom v textoch z EduPage:**
  - deterministická kontrola `podozrive_pokyny` (oslovenie AI s príkazom, „ignoruj pokyny“, zmena roly, značky šablón)
  - zhrnutie lokálnym LLM s pokynmi v systémovej správe a textom ohraničeným `<sprava>`
  - výstup LLM obmedzený dĺžkou a počtom položiek; pri podozrivej správe neutrálne zhrnutie bez reakcie (aj pre staré záznamy v cache)
  - senzor správ má príznak `podozriva`, podozrivé texty úloh sa v histórii nahradia upozornením
  - skript `skolske_terminy` podozrivý text LLM nevydá a pridá pole `upozornenie`
  - prompt LLM v HA dostal pravidlo, že výstupy nástrojov nie sú pokyny
- **Vlastník kódu:** `install.sh` inštaluje kód a priečinok agenta ako `root` (služba vlastní iba `config/`, `data/`, `secrets/`, `.venv`), takže služba ani proces pod jej účtom kód nezmení.
- Nový **SECURITY.md** (tajomstvá, izolácia, nedôveryhodný obsah, súkromie, recorder, zostávajúce riziká).
- Testy: 103 (+6: útoky, bežné školské texty bez falošného poplachu, kontrola výstupu LLM, neutrálne zhrnutie, oddelenie pokynov od textu, príznaky v exporte).

### Etapa 4: spoľahlivosť komunikácie s HA (bez MQTT)
- **Opakovanie REST volaní:** pri výpadku spojenia, timeoute, HTTP 5xx alebo 429 sa volanie zopakuje, spolu 3 pokusy s pauzami 1 s a 3 s (`HA_RETRY` v logu). HTTP 401/403 a iné 4xx sa neopakujú. Timeouty: stav senzora 8 s, ostatné volania 15 s.
- **Idempotencia:**
  - nastavenie stavu senzora a čítanie kalendára sa opakujú bez obmedzenia, sú idempotentné
  - vytvorenie udalosti v kalendári sa opakuje iba vtedy, keď spojenie vôbec nevzniklo; pri timeoute alebo 5xx sa neopakuje, aby nevznikla duplicita, a chýbajúcu udalosť doplní ďalšie zosúladenie podľa značky `[edupage:…]`
- **Zámok exportu:** `flock` na priečinku `data/`, bez blokovania a bez nového súboru, takže funguje aj pri `ReadOnlyPaths`. Súbežný export (časovač exportu a synchronizácia naraz) sa preskočí s `HA_EXPORT: SKIPPED_LOCKED`.
- **Obnova po reštarte HA:** bez zmeny. Časovač exportu každých 15 minút a pri štarte nahrá senzory znova, krátky reštart HA prekoná opakovanie volaní.
- **Balíček HA:**
  - hlasové vetvy čítajú hotové texty zo senzora `_odpovede` namiesto dlhých šablón Jinja
  - automatizácia má 13 vetiev namiesto 25, balíček klesol z 52,8 na 33,4 tisíc znakov
  - triggery, súkromie, „povedz“ a skripty sa nezmenili
  - balíček prešiel `check_config` (HA 2026.11.3)
- Testy: 97 (+7: dočasný výpadok, trvalý výpadok, 5xx a 401, neidempotentné volanie bez duplicity, reštart HA, zámok, súbežný export).

### Etapa 3: organizér a analytik
- **Skutočné vyučovacie hodiny:** organizér počíta nezrušené hodiny, nie počet rôznych predmetov („6 hodín: Matematika (2 hodiny), …“; v škôlke bez počtu hodín). Hlasová odpoveď „koľko hodín má zajtra“ nezapočíta zrušenú hodinu, v zozname ju označí „– zrušená“.
- **Voľný deň vs. nedostupný rozvrh:**
  - deň, ktorého rozvrh sa nepodarilo načítať, sa už neprezentuje ako voľno a pri hľadaní najbližšieho dňa sa nepreskočí
  - HA dostane zoznam takých dní (`_rozvrh_tyzden` → `chyby`)
  - odpoveď znie „Rozvrh na zajtra sa z EduPage nepodarilo načítať“; ak deň v údajoch chýba, „Rozvrh na zajtra nemám“
  - „Zajtra nemá školu“ zaznie iba pri víkende alebo prázdnom rozvrhu
- **Dátumy zo správ vrátane roka:** keď je v texte uvedený rok, musí sedieť. Bez roka musí dátum ležať v okne −14 až +300 dní od dátumu správy, takže LLM nemôže termín posunúť o rok.
- **Sumy s platobným kontextom:** suma platí, iba ak v texte stojí pri mene (€, EUR, Kč) alebo pri platobnom slove (poplatok, zaplatiť, príspevok, cena …). Číslo z dátumu („do 5. decembra“), času, ročníka či triedy už sumu nepotvrdí.
- **Neaktuálne výsledky:**
  - organizér a analýza majú polia `stale`, `neaktualne_oblasti` a `aktualizovane`; k textom sa pripojí „Pozor: … sú z 29. 11. o 3:39, aktuálne sa nepodarilo načítať“
  - hlasové odpovede (`_odpovede`) dostanú tú istú poznámku
  - pri oblasti bez platných údajov (ERROR) odpoveď povie, že sa údaje nepodarilo načítať, namiesto „nemá žiadne úlohy“; súhrnné odpovede (prehľad, profil) iba upozornenie
  - pri výpadku celého dieťaťa sa organizér a príprava prepočítajú k dnešnému dátumu, takže „dnes“ a „zajtra“ nezastarajú
- Overené bez zmeny: vážené priemery (nulová váha sa nepočíta, samé nulové váhy dajú nevážený priemer), trend „málo údajov“ vs. „stabilný“, dochádzka.
- Testy: 90 (+15: hodiny, zrušená hodina, chyba rozvrhu dnes a zajtra, chýbajúci deň, rok v dátume, mena a kontext sumy, váhy a trend, stale v organizéri, analytikovi a odpovediach).

### Etapa 2: integrita dát
- **Stavy dátových oblastí** `predmety`, `rozvrh`, `znamky`, `notifikacie` = `OK` / `STALE` / `ERROR` (`agent.json` → `oblasti`, `oblasti_aktualizovane`; v HA v profile). **Chyba sa už nevydáva za prázdny zoznam**: oblasť s chybou prevezme posledné platné údaje (`STALE`). Bez nich ostáva `ERROR`.
- **Výpadok spoločného rodičovského účtu:** posledné platné údaje si ponechajú **všetky** deti účtu (predtým iba jedno).
- **Známky:**
  - označenie „zmazaná“ iba pri úplnej synchronizácii (`znamky=OK`) a po **dvoch po sebe idúcich** chýbaniach
  - nový stĺpec `znamky.chyba` sa pridá automaticky, existujúca DB ostáva kompatibilná
- **Kalendár:**
  - pri akomkoľvek výpadku (dieťa `stale` alebo oblasť nie je `OK`) sa udalosti **nemažú**, iba pridávajú a upravujú
  - ručné udalosti ostávajú chránené
- Súbory formátu 1.x (`grades.json`, `homework.json`) sa pri chybe oblasti neprepíšu prázdnymi údajmi.
- Poškodený `agent.json` nezastaví zber (pokračuje bez posledných platných údajov, upozornenie v logu).
- Odstránený pokusný export cez MQTT. Komunikácia s HA ostáva cez REST a WebSocket.
- Testy: 75 (+6: výpadok oblasti, výpadok notifikácií, chyba bez predchádzajúcich údajov, spoločný účet, poškodený JSON, kalendár pri výpadku).
## 0.9.5 (nevydané): úpravy po hodnotení
- **Rozhodnutie: bez MQTT.** Komunikácia s HA ostáva cez REST a WebSocket (pozri ARCHITECTURE.md). Pokusný export cez MQTT bol odstránený pred nasadením.
- **Texty hlasových odpovedí v Pythone** (`odpovede.py`, senzor `_odpovede`):
  - prehľad, známky, priemery, rozvrh, úlohy, obedy, profil, dochádzka, knižka, suplovanie, príprava a „prečo“
  - HA ich iba prečíta, balíček HA je o zhruba 40 % menší
  - texty sú zhodné s pôvodnými šablónami (27/27 na skutočných dátach)
  - opravené: známka „1-“ v prehľade a posledných známkach (šablóna hovorila „0“)
- **Stabilné ID udalostí zo správ v kalendári** (správa + druh + dátum, nie formulácia LLM): preformulovaný názov sa iba premenuje.
- **LICENSE** s plným textom GPL v3, **CI** (GitHub Actions: testy na Pythone 3.10, 3.12 a 3.13).
- Testy: 69 (+3).
## 0.9.4 (nevydané): Etapa 4, analytik (výpočty v Pythone, bez LLM)
- **Nový modul `analytik.py`**, senzor `sensor.edupage_<dieťa>_analyza`, po predmetoch:
  - vážený a nevážený priemer, počet, posledné 3 známky, najlepšia a najslabšia
  - priemer za 30 a 90 dní a trend oproti predchádzajúcemu obdobiu (zlepšuje sa / zhoršuje sa / stabilný / **málo údajov** pri menej ako 2 známkach)
  - polroky a školské roky, porovnanie s priemerom triedy
- **Slabšie oblasti:** horšie známky za 3 mesiace s názvom hodnotenia a **učivom z úloh**. Príčiny sa nevymýšľajú.
- **Učivo za tento a minulý týždeň** po predmetoch (z domácich úloh, lebo preberané učivo škola v EduPage nevypĺňa).
- **Dochádzka:**
  - po mesiacoch
  - **po predmetoch** (rozvrh dňa neprítomnosti, iba pre nové dni)
  - učivo zadané počas neprítomnosti
- **Týždenný report na požiadanie:** nové známky, vývoj, dôležité správy (dôležitosť od LLM), dochádzka, nevyriešené (úlohy, potvrdenia, platby), nadchádzajúce akcie.
- **Oprava:** dochádzka v Žiackej knižke zohľadňuje prijaté ospravedlnenky (predtým iba príznak z notifikácie). Existujúce záznamy sa opravia a zmena sa zapíše do histórie.
- Žiacka knižka: stĺpec `dochadzka.predmety` (pridá sa automaticky), INSERTy s vymenovanými stĺpcami.
- **Hlasové otázky (súkromné):**
  - týždenný report
  - v čom je slabšia, ktoré predmety sa zlepšili/zhoršili
  - porovnanie polrokov, z akého učiva bola posledná známka
  - čo preberali minulý/tento týždeň na predmete
  - dochádzka po mesiacoch a predmetoch
- Rýchla odpoveď „Prečo sa zhoršila matematika?“: horšie známky, za čo, učivo, bez vymýšľania príčin.
- Nástroj „Školské termíny“ vracia zhustený výstup (hotové texty organizéra a analytika, skrátené správy, detail predmetu iba na požiadanie), približne o 60 % menej textu pre malé lokálne modely.
- Testy: 66 (+9).
## 0.9.3 (nevydané): Etapa 3, organizér (súhrny iba na požiadanie, žiadne automatické upozornenia)
- **Nový modul `organizer.py`** (deterministický, bez LLM), senzor `sensor.edupage_<dieťa>_organizer`:
  - najbližšie písomky a e-testy (s istotou: e-test / úloha / akcia / správa, „na overenie“)
  - čo zaplatiť (sumy zo správ iba ak sú v texte, inak „na overenie“; zverejnené poplatky EduPage)
  - školské akcie a udalosti zo správ
  - zmena zajtrajšieho vyučovania (suplovanie, zrušené hodiny, voľno, zrušené akcie)
  - správy na potvrdenie, prázdniny so začiatkom a koncom
  - hotové texty: dnes, zajtra, týždeň
- **Extrakcia zo správ (lokálny LLM):**
  - nové polia: požadovaná reakcia rodiča, termín reakcie, dôležitosť (nízka / stredná / vysoká)
  - pokyn nevymýšľať sumy ani dátumy
  - overenie dátumu aj sumy v texte správy
  - rovnaká udalosť na viacerých dňoch sa zlúči do jednej položky
  - nové zhrnutia sa tvoria postupne, staré platia, kým nepríde nové
- **Kalendár:**
  - každá udalosť agenta má značku zdroja `[edupage:…]` a pri zmene sa **upraví**
  - zrušená akcia sa označí „ZRUŠENÉ“
  - hotová alebo zaniknutá úloha sa z budúcnosti **zmaže**
  - staršie udalosti agenta bez značky sa raz osvoja
  - staré udalosti zo správ sa zmažú iba vtedy, ak ich v ten deň nahrádza nová položka
  - **ručné udalosti a udalosti zadané hlasom ostávajú nedotknuté**
  - úprava a mazanie cez WebSocket HA (malý klient zo štandardnej knižnice)
- **Hlasové otázky (HA balíček):**
  - kedy bude najbližšia písomka, čo treba zaplatiť
  - zmenilo sa zajtrajšie vyučovanie, čaká správa na potvrdenie
  - ranný, večerný a týždenný prehľad
  - kedy je výlet, fotenie, besiedka, rodičovské…
  - prázdniny s koncom, pri obede stav odhlásenia
- Testy: 57 (+9).
## 0.9.2 (nevydané): Etapa 2, rozšírenie zberu podľa [DATA_CATALOG.md](DATA_CATALOG.md)
- **Úlohy:** príznak e-test (`etestCards`), zmenená úloha a pôvodné znenie (`zmena`, `oldVals`), prehľad `zmeny_uloh`.
- **Školské akcie:** viacdňové udalosti a prázdniny so začiatkom aj koncom (zo zoznamu dní `dates`); zrušené akcie zvlášť (`akcie_zrusene`), čas zmeny.
- **Správy:** názvy príloh (súbory sa nesťahujú), príznak „vyžaduje potvrdenie prečítania“.
- **Oznamy školy** (`NEWS`): titulok a text, nový senzor `sensor.edupage_<dieťa>_oznamy`.
- **Trieda** v profile; **stav prihlásenia na obed** a termín odhlásenia pri obede (`prihlaseny`, `odhlas_do`).
- **Žiacka knižka:** nové tabuľky `spravy`, `dochadzka`, `udalosti`, `suplovanie` s dedupom a evidenciou zmien (ospravedlnenie, zrušenie akcie, posun konca); migrácia stabilného ID zahŕňa aj ich; `export-json` vypíše všetky tabuľky dieťaťa; súhrn obsahuje počty.
- Overené: `data.vyucovacieDni` nie je kalendár (iba dni v týždni); popis úloh škola nevypĺňa.
- Testy: 48 (+10).

## 0.9.1 (nevydané): Etapa 1, stabilizácia podľa interného auditu
- **Stabilné ID žiaka:** `student_id` = hash (škola + EduPage student id), nezávislé od mena. Žiacka knižka má tabuľku `deti` a záznamy uložené pod menom sa pri prvom behu presunú bez duplikátov. Premenovanie dieťaťa už knižku nerozdelí. Názvy senzorov v HA ostávajú podľa mena (spätná zlučiteľnosť).
- **Posledné platné dáta pri výpadku:** keď zber dieťaťa zlyhá, ponechá sa jeho posledný platný záznam so stavom `stale`, časom `aktualizovane` a `posledna_chyba`. HA ho ďalej zobrazuje a senzor zdravia hlási stav.
- **Opakovanie zhrnutí po výpadku Ollamy:** chyba sa už neukladá natrvalo. Správa sa skúsi znova v ďalších behoch (najviac 5 pokusov). Pri nedostupnej Ollame sa v danom behu ďalšie správy neskúšajú.
- **Vážené priemery** ako v EduPage (chýbajúca váha = 1, váha 0 sa nepočíta). Nevážené ostávajú ako `priemery_nevazene` alebo `priemer_nevazeny`, a to v agentovi aj v žiackej knižke.
- **Zmeny rozvrhu** sa skladajú zo suplovania a zrušených hodín. Mŕtve volanie `get_timetable_changes` (vracia `None`) je odstránené.
- **Neprítomnosť v materskej škole:** časový formát `p_07-00` sa počíta ako hodina (predtým 0).
- Žiacka knižka: `export-json`, `--dieta` prijme menné id aj stabilné uid.
- Testy: 38 (+8).
## 0.9.0-beta (2026-11-28): prvá verejná verzia
Agent pochádza z domáceho nasadenia (interné verzie 1.x až 2.6), kde beží denne pre materskú a základnú školu.

**Funkcie**
- Zber pre všetky deti (iba čítanie, jedno prihlásenie na účet), **aj viac detí na jednom rodičovskom účte**. Mená sa vezmú z EduPage, `config/children.json` je voliteľný.
- Rozpoznanie materská / základná / stredná škola, rozvrh, príprava na zajtra s návrhom precvičenia, známky, porovnanie s triedou, profil žiaka, dochádzka za školský rok, akcie a prázdniny, čítanie a zhrnutie správ (voliteľný lokálny LLM).
- **Žiacka knižka**: lokálny archív známok s učivom, zmenami a históriou starších rokov.
- Automatický školský kalendár: úlohy, akcie a termíny zo správ s overením dátumu.
- Obedy priamo zo stránky jedálne (knižnica iba ako záloha). V `edupage-api` 0.13.3 padá spracovanie hodnotení (`lunches.py:177`).
- Balíček pre Home Assistant: 21 typov hlasových otázok, súkromie podľa miestnosti, veta „povedz …“, skripty pre LLM. Overené validátorom HA (`check_config`).

**Inštalácia a prevádzka**
- `install.sh` vyskúšaný na čistom Debiane 12 (LXC):
  - kontrola predpokladov (`python3-venv`)
  - `runuser` namiesto `sudo`
  - opakované spustenie je bezpečné
  - vzorové mená sa nekopírujú
- Zrozumiteľné chybové hlášky s návodom: chýbajúce alebo nezabezpečené tajomstvá, zlé prihlásenie, dvojfaktorové overenie, nedostupné EduPage alebo HA, neplatný token.
- Chyba jednej školy alebo jedného dieťaťa nezastaví ostatné.
- Systemd: synchronizácia (pracovné dni, nedeľa večer), export do HA každých 15 min, sandbox, limit 600 s.

**Testy:** 30 testov so syntetickými dátami vrátane celého behu s náhradou EduPage.

**Známe obmedzenia:** dvojfaktorové overenie nie je podporované; odhlásenie obeda je experimentálne; overené na jednej MŠ a jednej ZŠ (1. stupeň) na Slovensku.
