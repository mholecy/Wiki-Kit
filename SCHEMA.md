# SCHEMA wiki (kit 0.1.14)

Pravidlá spoločné pre všetky projekty. Čo je projekt, čo je dôverné a aké má brány, hovorí `CLAUDE.md` a `wiki/wiki.yaml`. Tento súbor sa v projekte neupravuje; mení sa v kite a prenáša príkazom `wiki upgrade`.

Príkazy sa spúšťajú z koreňa projektu ako `tools/wiki/wiki <príkaz>`; ďalej len `wiki`.

## Tri princípy
1. **Fakt sa píše raz.** Stav úlohy je v registri, stav témy na jednej stránke. Prehľady sa generujú, ručne sa nepíšu.
2. **Čítanie má rozpočet.** Čítaj len vrstvu, ktorú úloha potrebuje.
3. **Správnosť sa overuje.** Po každej zmene beží `wiki check`. Tvrdenie bez overenia je označené ako tvrdenie.

## Kde čo je
```
raw/                 snímky zdrojov, po uložení nemenné: YYYY-MM-DD-<slug>.<ext>
outbox/              len to, čo sa má odoslať; wiki sem neodkazuje
wiki/
  brief.md           GENEROVANÉ: stav brán, úlohy s prioritou 1, otázky, rozrobená práca
  catalog.md         GENEROVANÉ: jeden riadok na tému a rozhodnutie
  records/           tasks, questions, people, systems, glossary (.yaml)
  decisions/         D-NNN-<slug>.md, jedno rozhodnutie na súbor
  topics/            aktuálny stav témy
  sources/           čo zaznelo v jednom zdroji a kto to tvrdil
  work/              pracovná pamäť rozrobenej práce
  views/             GENEROVANÉ pre človeka; agent ich nečíta
  archive/           uzavreté položky a stránky
  checks/            invarianty, baseline kontroly
  templates/         vzory stránok
```

## Ako čítať
| Vrstva | Čo | Kedy |
|---|---|---|
| L0 | tento súbor, `CLAUDE.md`, `wiki/brief.md` | vždy na začiatku |
| L1 | `wiki/catalog.md`; `wiki tasks`, `wiki questions`, `wiki find <pojem>` | keď hľadáš tému, úlohu, otázku, osobu |
| L2 | stránky v `decisions/` a `topics/` | podľa témy |
| L3 | `sources/`, `raw/`, `archive/`, `work/` | len ako dôkaz, alebo keď pokračuješ v rozrobenej práci |

Na téme čítaj najprv sekciu *V skratke*; detail len k bodu, ktorý potrebuješ. Registre nečítaj celé, pýtaj sa príkazom (`wiki tasks --open --person <slug>`). `wiki find` pozná aliasy a skloňované tvary.

## Čomu veriť
Kód na konkrétnom commite > rozhodnutie v stave `decided` > overené zistenie > tvrdenie aktéra.
- Tvrdenie aktéra sa v texte značí `[tvrdí <slug>: sources/…]`. Na rozhodnutie sa odkazuje jeho ID.
- **Správa agenta o vlastnej práci je tiež tvrdenie,** kým ju nepotvrdí CI, nezávislé review alebo človek. „Schválené“ píš vždy s tým, kto schválil.
- Keď niekto niečo overil a wiki to vie len z jeho správy, je to jeho tvrdenie; napíš, o čo sa opiera.
- `sources/` hovorí, čo kto povedal. Aktuálny stav je v `topics/`, `decisions/` a `records/`.
- Verzia kódu je len v hlavičke témy (`code: {paths, verified_at}`), nie v texte. Zastarané témy ukáže `wiki drift`.

## Ako písať
**Registre.** Polia vypíše `wiki schema tasks` (rovnako `questions`, `people`, `systems`, `glossary`). `wiki build` ich prepíše do jednotného tvaru; komentáre patria len do hlavičky súboru. Text s dvojbodkou, mriežkou alebo otáznikom daj do úvodzoviek.
- **Úloha** má práve jedného zodpovedného (`owner`), ostatní sú vo `with`. Ak ho zdroj neurčil, odhadni ho a napíš to do `note`. `note` je aktuálny stav jednou až dvoma vetami a prepisuje sa. Termín patrí do `due`. Keď sa zmení cieľ úlohy, starú zruš a založ novú; keď sa mení len termín alebo stav, prepíš ju. ID je krátky prefix a číslo; ďalšie dá `wiki id <prefix>`.
- **Otázka:** keď má niekto niečo zistiť, je to otázka, nie úloha. `ask` je ten, kto vie odpovedať, `owner` ten, kto odpoveď zháňa. ID dá `wiki id Q`. Najprv pozri `wiki questions --open --ask <slug>`, či už neexistuje.
- **Ľudia, systémy, pojmy:** osobu, tím alebo rolu pridaj skôr, než na ňu odkážeš; slug je `meno-priezvisko`, krátke tvary patria do `aliases`. `notes` a `facts` sú len overené fakty; tvrdenie patrí do témy.

**Téma** (`wiki schema topic`, vzor v `templates/topic.md`) sa číta na troch úrovniach:
1. `summary` v hlavičke: jedna veta, čo na stránke je.
2. `## V skratke` hneď pod nadpisom: 3 až 7 krátkych samostatných odrážok so stavovým slovom (rozhodnuté, navrhnuté, tvrdí X), každá s odkazom na sekciu s detailom.
3. Sekcie s detailom.

Téma opisuje stav. Nemá sekciu *História* ani datované sekcie; priebeh patrí do `work/`. Nad ~1 500 slov ju rozdeľ na podstránky a pôvodnú nechaj ako rozcestník (`type: hub`).

**Rozhodnutie** (`templates/decision.md`): ID dá `wiki id D`. Nemaže sa; nahradené dostane `status: superseded`, `superseded_by` a jeden riadok s odkazom na nové, inak sa nemení.

**Zdroj** (`templates/source.md`): jedna stránka na jeden zdroj, po zapísaní sa nemení.

**Práca** (`templates/work.md`): hlavy vetiev, kolá review, stav draftu. Hlavička hovorí, čo je overené:
- `review: {state, by}`: kto reviewoval,
- `verified`: čo naozaj bežalo a na ktorom commite,
- `not_verified`: čo nebežalo. Pri testoch porovnaj so zoznamom, ktorý púšťa CI projektu.

**Oprava prepíše stav, nepripíše sa pod neho.** Starú hodnotu drží git a `sources/`; do tela commitu napíš, čo sa nahradilo.

**Čísla a doslovné reťazce** ber z výstupu príkazu, nie z pamäti. Po zápise escape sekvencie alebo zvláštneho znaku prečítaj riadok späť zo súboru.

Jazyk stránok určuje projekt. Dátumy sú vždy absolútne (`2026-12-15`). Odhad a návrh odlíš slovom.

## Operácie
**Ingest** (nový zdroj: prepis, e-mail, dokument, analýza):
1. snímka do `raw/`: doslovná, okrem údajov, ktoré projekt zakazuje ukladať (`CLAUDE.md`); vynechané miesto v nej označ,
2. stránka v `sources/`,
3. položky v `records/`: nové úlohy, otázky, ľudia a systémy; **a prejdi otvorené úlohy a otázky** (`wiki tasks --open`, `wiki questions --open`), ktoré zdroj uzatvára alebo mení,
4. prípadné rozhodnutie v `decisions/`,
5. fakty do **jednej** témy, ktorá ich vlastní; ostatné stránky na ňu odkazujú,
6. `wiki build`, potom `wiki check`, kým nehlási žiadnu chybu,
7. commit.

**Otázka na projekt:** L0, potom L1, potom jedna až dve stránky. Čo wiki tvrdí o kóde, over v repe.

**Uzavretie:** úlohe nastav `status: done` alebo `cancelled`, otázke `answered` s odpoveďou alebo `obsolete`; `wiki build` ich presunie do `archive/`. Súboru vo `work/` nastav `status: closed`.

**Commit:** predmet `<typ>: text`, typ je `ingest`, `decision`, `update`, `query`, `lint`, `work` alebo `kit`. `ingest` a `decision` majú telo s aspoň dvoma odrážkami: čo sa zmenilo, ktoré ID, prečo. Commit, ktorý mení len `work/`, má typ `work`. Bez AI atribúcie. Commit, ktorý upravuje viac než 6 existujúcich stránok, je znak, že fakt je zapísaný na viacerých miestach.

Všetky príkazy vypíše `wiki --help`.
