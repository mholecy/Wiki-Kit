# wiki-kit

Spoločný základ pre súkromné projektové wiki, ktoré vedie agent. Kit drží pravidlá, nástroj a šablónu na jednom mieste; každý projekt z neho dostane kópiu.

## Prečo
Wiki vedená agentom ako voľné markdown stránky rastie rýchlejšie, než sa dá čítať. Tá istá udalosť sa ručne prepisuje do viacerých prehľadov, stránky si začnú odporovať, pracovné poznámky medzi sessions nemajú domov a nikto nemeria, či wiki odpovedá správne. Kit preto:
- drží úlohy, otázky, ľudí, systémy a pojmy v registroch (`records/*.yaml`) s pevnou schémou; prehľady (`brief.md`, `catalog.md`, `views/`) sa z nich generujú,
- dáva úvodnému čítaniu rozpočet slov a tému drží ako stav s krátkym zhrnutím hore,
- oddeľuje pracovnú pamäť (`work/`) od overených faktov a tvrdenie agenta berie ako tvrdenie, kým ho niečo nepotvrdí,
- kontroly robí nástroj (`wiki check`, hooky), nie návod.

Rozhodnutie aj jeho história sú v `decisions/K-001-wiki-v2.md`.

## Požiadavky
- Python 3.9 alebo novší; nič sa neinštaluje. PyYAML je pribalený v `tool/vendor/yaml` (licencia MIT, text v `tool/vendor/yaml/LICENSE`).
- git; hooky sú skripty pre POSIX `sh`.
- macOS alebo Linux. Windows sa netestuje.
- Claude Code je voliteľný: skilly v `skills/` sú postupy pre neho, nástroj `wiki` funguje aj bez neho.

## Rýchly štart
```
tool/wiki init ~/projekty/novy --name "Nový projekt"
cd ~/projekty/novy
tools/wiki/wiki check
```
`init` založí projekt s prvým commitom; ďalej podľa časti *Nový projekt*. Príkazy nástroja vypíše `tools/wiki/wiki --help`, verziu `tools/wiki/wiki version`.

## Čo tu je
| Cesta | Čo |
|---|---|
| `SCHEMA.md` | pravidlá spoločné pre všetky projekty; v projekte je ako `wiki/SCHEMA.md` |
| `tool/` | nástroj `wiki` (Python 3.9+, bez inštalácie, PyYAML pribalený vo `vendor/`) |
| `template/` | kostra projektu: `CLAUDE.md`, `wiki/wiki.yaml`, prázdne registre, vzory stránok |
| `skills/` | skilly pre Claude Code (`wiki-ingest`, `wiki-check`, `wiki-audit`, `wiki-agenda`, `wiki-init`, `wiki-intake`); v projekte sú v `.claude/skills/` |
| `decisions/` | rozhodnutia o wiki systéme |

## Nový projekt
```
tool/wiki init <cesta> --name "<názov>" [--repo <priečinok repa tímu>] [--email <autor commitov>]
```
Založí priečinok s `wiki/`, `raw/`, `outbox/`, kópiou nástroja v `tools/wiki/`, skillmi v `.claude/skills/`, hookmi a prvým commitom; do neho idú len súbory, ktoré `init` zapísal. Keď sa do `.claude/skills/` zapísať nedá (sandbox agenta), vypíše príkaz, ktorý treba spustiť v termináli. Bez `--email` vezme `git config user.email` platný pre cieľový priečinok; keď ani ten nie je, autor commitov sa nekontroluje a veta o ňom v `CLAUDE.md` chýba. Keď sa nepodarí skopírovať nástroj, skončí kódom 1 a vypíše príkaz, ktorý založenie dokončí (`<kit>/tool/wiki --root <cesta> upgrade` a prvý commit). `--no-commit` prvý commit vynechá; `--kit <cesta>` povie, kde je kit, keď sa `init` nespúšťa z neho. Cieľový priečinok nemusí byť prázdny: `init` ho odmietne, len keď už obsahuje `wiki/`, `CLAUDE.md` alebo `tools/wiki/` (vtedy patrí na rad `--adopt`), alebo `wiki/wiki.yaml` (vtedy `wiki upgrade`), alebo keď `tools` je odkaz (symlink) mimo projektu. Existujúce súbory ostanú, ako boli, aj tie pripravené na commit; do existujúceho `.gitignore` doplní chýbajúce riadky a v prvom commite ho vynechá, ak v ňom boli necommitnuté zmeny. Doménu z e-mailu autora pridá medzi povolené, okrem verejnej pošty (`gmail.com`, `azet.sk`, …). Potom v projekte doplň:
1. popis projektu a pravidlo dôvernosti v `CLAUDE.md`,
2. brány, povolené e-mailové domény a prípadne stráž repa vo `wiki/wiki.yaml`,
3. ľudí a systémy vo `wiki/records/`.

## Existujúca wiki
```
tool/wiki init <cesta> --name "<názov>" [--repo …] [--email …] --adopt
```
Prevezme ručne vedenú wiki: doplní `tools/wiki/`, `wiki/SCHEMA.md`, `wiki/wiki.yaml`, prázdne registre, vzory stránok, prázdne priečinky, chýbajúce riadky `.gitignore` a skilly. Žiadny existujúci súbor neprepíše ani nezmaže: kde šablóna koliduje (`CLAUDE.md`, vzor stránky, skill), zapíše ju vedľa ako `<súbor>.kit`. Nerobí commit, nespúšťa `wiki build` a nenasadzuje hooky; vypíše, čo pridal, čo zapísal ako `.kit` a ďalšie kroky (registre, archív starých prehľadov, zlúčenie `CLAUDE.md.kit`, `build`, `check`, `hooks`). Postup pre agenta je v skille `wiki-init`. `wiki check` nad práve prevzatou wiki hlási chyby tvaru starých stránok, ale nepadá. Bez `--adopt` `init` priečinok s `wiki/`, `CLAUDE.md` alebo `tools/wiki/` odmietne; projekt, ktorý už má `wiki/wiki.yaml`, sa prenáša cez `wiki upgrade`.

## Org vrstva
Vlastník vedie viac projektov a tí istí ľudia a systémy sú vo viacerých. Org vrstva je priečinok mimo projektov:
```
<org>/
  org.yaml              projects: [{name: …, path: <absolútna cesta ku koreňu projektu>}]
  records/people.yaml   ľudia: rovnaké polia ako v projekte
  records/systems.yaml  systémy: rovnaké polia ako v projekte
  policies/             pravidlá spoločné pre projekty (hlavička title, type: policy, updated)
  README.md             čo sem patrí: len ľudia, systémy a pravidlá firmy, žiadne dáta klientov ani projektov
```
- `wiki init-org <cesta> [--email …]` (z kitu aj z projektu) založí kostru, git bez remote a prvý commit; neprázdny priečinok odmietne.
- Projekt sa na ňu odkáže kľúčom `org: <cesta>` vo `wiki/wiki.yaml` (absolútna, od `~` alebo relatívna ku koreňu projektu; `null` alebo bez kľúča = bez org vrstvy) a vlastník ho zapíše do `org.yaml` (nástroj `org.yaml` nemení).
- Slug z org vrstvy platí v projekte všade, kde sa žiada slug osoby (`owner`, `with`, `waiting_on`, `ask`, `actors`). Meno a aliasy z nej používa `wiki find` (hlavička výpisu to označí), `wiki agenda` a filtre osôb vo `wiki tasks` a `wiki questions`.
- `wiki check`: chyba `org-conflict`, keď je ten istý slug v projekte aj v org vrstve s iným menom; upozornenie `org-duplicate`, keď meno alebo alias osoby z projektu patrí v org vrstve inému slugu (diakritika nerozhoduje); upozornenie `org`, keď sa org vrstva nedá prečítať, register v nej má chybu tvaru či hodnotu odrezanú mriežkou, `org.yaml` projekt neuvádza, alebo je v nej e-mail či telefón (hľadajú sa v tých istých príponách ako v projekte, zvyšok spočíta `unscanned`). Chyba v org vrstve commit projektu neblokuje a vypne len to, čoho sa týka: problém v `org.yaml` len zoznam projektov pre agendu, chyba registra ľudí nevypne systémy a naopak, chybná položka registra sa nepoužije, ostatné platia. Slug, ktorý projekt nepozná, je chyba `unknown-slug`, ak ho nepozná ani prečítaný register ľudí org vrstvy; keď sa ten register nedal použiť celý (chýba, nedá sa prečítať, nie je to YAML) alebo má položka slugu chybu, je to len upozornenie `org-unknown-slug`. Hodnota, ktorá nemá tvar slugu (`Jana Typo`), je chyba `unknown-slug` vždy, aj keď sa org vrstva nedala použiť.
- Pri commite: hook `pre-commit` spúšťa `wiki check --staged --quiet`, ktorý vypíše len chyby a commit pri nich zastaví. Keď má org vrstva problém (upozornenie `org` alebo `org-unknown-slug`), vypíše navyše jeden riadok `pozor: org vrstva …`: koľko slugov ostalo neoverených a prečo sa org vrstva nepoužila; commit to neblokuje, podrobnosti vypíše `wiki check`. Rovnako jedným riadkom oznámi, že commit mení alebo maže uložený zdroj (`immutable`), alebo že to v `raw_dirs` neoveril, lebo git nevydal stránky zdrojov.
- Nástroj org vrstvu len číta: `wiki build` ju neprepisuje, nič do nej nepresúva, nemá generované prehľady ani hooky. Zápis a commit v nej robí agent alebo vlastník.

## Práca v projekte
Príkazy sa spúšťajú z koreňa projektu: `tools/wiki/wiki <príkaz>`. Odinakiaľ s globálnym prepínačom pred príkazom: `tools/wiki/wiki --root <koreň projektu> <príkaz>`; bez neho nástroj hľadá `wiki/wiki.yaml` od aktuálneho priečinka nahor.

| Príkaz | Čo robí |
|---|---|
| `build` | upraví registre do kanonického tvaru, presunie uzavreté položky do archívu, vygeneruje `brief.md`, `catalog.md` a `views/`; keď živý register chýba alebo má chybu, nezapíše nič a skončí kódom 2 (chýbajúci obnov z gitu, naozaj prázdny založ s obsahom `[]`); rovnako odmietne, keď na disku chýba archív, ktorý je v poslednom commite |
| `check` | overí registre, odkazy, tvar stránok, citlivé údaje a generované súbory; nič nemení; pri chybe kód 1; `-q` vypíše len chyby (a po jednom riadku o org vrstve, zmenených zdrojoch a o tom, že ich neoveril); `--changed` nálezy viazané na stránku vynechá, keď je jej súbor podľa gitu rovnaký ako v poslednom commite (aj vtedy, keď ich spôsobila zmena inde, napríklad zmazaný cieľ odkazu); `--staged` navyše prehľadá na e-maily a telefóny aj verziu pripravenú na commit (index), nielen súbory na disku, posúdi, koľko existujúcich stránok commit mení, a upozorní na zmenu uloženého zdroja: v `raw/` každého, v priečinkoch z `raw_dirs` len toho, na ktorý v poslednom commite ukazuje `raw:` stránky zdroja (používa ho hook `pre-commit`); `--update-baseline` zapíše dnešné nálezy ako známe a ďalšie behy ich skryjú, okrem `generated-stale`, `not-canonical`, `raw-dirs`, `staged`, `unreadable` a `unscanned` |
| `find <pojem>` | hľadá vo wiki s aliasmi a skloňovanými tvarmi; diakritika ani veľké písmená nerozhodujú; výraz z viacerých slov nájde súbory, v ktorých sú všetky (celé meno, alias či pojem sa hľadá ako celok); číslo na konci slova sa hľadá celé (`P1` nenájde `P10`); `--all` aj archív, `views/` a generované súbory; `--files` len súbory s počtom výskytov; `--limit N` riadkov na súbor (predvolene 5) |
| `tasks`, `questions` | výpisy z registrov; `--open`, `--all` (aj archív), `--id A1 A2` alebo `--id A1,A2`, `-v` podrobne; register, ktorý chýba alebo sa nedá načítať (bez práva čítania, nie je UTF-8, rozbitý YAML, nie je zoznam), je chyba s kódom 2, nie prázdny výpis; rovnako `--all`, keď na disku chýba archív, ktorý je v poslednom commite; keď sa načíta, ale má chyby, povie to riadok pod výpisom |
| | `tasks`: `--owner`, `--person` (vlastník, spolupracovník alebo ten, na koho sa čaká), `--waiting-on`, `--gate`, `--status`, `--priority 1-3`, `--overdue` (otvorené po termíne) |
| | `questions`: `--ask` (kto vie odpovedať), `--owner` (kto odpoveď zháňa), `--blocks <brána alebo ID>`, `--status` |
| | uzavreté položky presúva `build` do archívu, preto `--status done` či `--status answered` potrebuje aj `--all` |
| | filtre osôb (`--owner`, `--person`, `--waiting-on`, `--ask`) berú slug, meno alebo alias, aj z org vrstvy; nejednoznačné meno je chyba so zoznamom slugov; neznáma osoba, brána či `--blocks` a prázdna hodnota je chyba s kódom 2 a návrhom podobných |
| `id Q`, `id D`, `id <prefix>` | ďalšie voľné ID otázky, rozhodnutia alebo úlohy s daným prefixom (`wiki id P` → `P10`); na veľkosti písmen existujúceho prefixu nezáleží; keď na disku chýba archív úloh či otázok, ktorý je v poslednom commite, skončí kódom 2, aby nedal použité ID druhýkrát |
| `recent` | posledné zmeny z gitu; `-n N` počet (predvolene 15), `--work` aj commity `work:` |
| `drift` | témy, ktorých kód sa od overenia zmenil (`DRIFT`, kód 1) alebo sa overiť nedajú, aj pre chybnú hlavičku (`NEOVERENÉ`, kód 2); sleduje `repo` a každé z `repos` (pozri *Viac repozitárov a originály mimo `raw/`*) |
| `schema <názov>` | polia registra alebo hlavičky stránky |
| `agenda <slug>` | čo človek dlží (úlohy, kde je `owner`, otázky, kde je v `ask`), čo naňho čaká (`waiting_on`), s čím spolupracuje (`with`), čo zháňa (otázky, kde je `owner`) a o čom rozhoduje (`Rozhoduje`: navrhnuté rozhodnutia, kde je `decided_by`, bez neho `proposed_by`), naprieč projektmi z `org.yaml`; slug, meno alebo alias; `-v` aj poznámky; `--org <cesta>` odkiaľkoľvek; bez org vrstvy (alebo keď sa nedá prečítať) len aktuálny projekt, projekt chýbajúci v `org.yaml` prečíta tiež; projekt, ktorý sa nedá prečítať (aj register úloh či otázok, ktorý sa nedá načítať), vypíše ako `nedostupné` a pokračuje; register, ktorý sa načítal, ale má chyby, len poznamená; nič nezapisuje |
| `init-org <cesta>` | založí org vrstvu (pozri vyššie) |
| `invariants` | otázky invariantov pre čistého agenta; `--grade <odpovede.yaml>` ich vyhodnotí (odpoveď musí obsahovať všetky kmene z `must_contain`, kmeň platí od začiatku slova) a zapíše `wiki/checks/last-audit.yaml` s commitom tohto aj predošlého auditu (`previous_commit`) |
| `guard-repo <klon>` | stav stráže v klone repa tímu (kód 1, keď hook chýba, je iný alebo nie je spustiteľný); `<klon>` musí byť koreň vlastného git repozitára; `--install` nasadí hooky `pre-commit`, `commit-msg` a `pre-push`: odkazy na súkromný priestor (v obsahu, názvoch súborov a správach), autor, AI atribúcia; `--force` prepíše aj cudzie hooky; hook, ktorý nie je preukázateľne z kitu, odloží ako `<hook>.orig` |
| `hooks` | znova nasadí hooky wiki (`commit-msg`, `pre-commit`); projekt musí byť koreň vlastného git repozitára; lokálne upravený hook odloží ako `<hook>.orig`; `--force` prepíše aj cudzie, s rovnakou zálohou |
| `init <cesta>` | založí projekt (pozri *Nový projekt*); `--name`, `--repo`, `--email`, `--kit`, `--no-commit`, `--adopt` |
| `version` | verzia nástroja |
| `upgrade` | prenesie do projektu novú verziu nástroja, `SCHEMA.md`, vzory stránok a skilly; po skopírovaní nástroja dokončí zvyšok už nová verzia; skill, ktorý sa líšil od kitu, prepíše a každý odlišný súbor odloží vedľa ako `<súbor>.orig`, upravený hook wiki ako `<hook>.orig`; cez odkaz (symlink) mimo projektu nezapisuje; `--kit <cesta>` vezme verziu z iného kitu a zapíše ho ako `kit:` do `wiki/wiki.yaml`; nižšiu verziu nástroja odmietne (kód 1), kým nedostane `--allow-downgrade` |

### Viac repozitárov a originály mimo `raw/`
Tri kľúče vo `wiki/wiki.yaml`, `repos` a `raw_dirs` sú nepovinné:
```yaml
repo: app                       # hlavné repo tímu, predvolené pre `code`
repos: [".", sluzba]            # ďalšie repozitáre; "." = repo samotného projektu
raw_dirs: [docs/zmluvy]         # priečinky, v ktorých okrem raw/ smú ležať originály zdrojov
```
- **`repos`.** Téma, ktorá tvrdí niečo o kóde v inom repe než `repo`, ho v hlavičke pomenuje; pri viacerých je `code` zoznam, každé repo raz:
  ```yaml
  code:
    - {paths: [src/sklad/], verified_at: abc1234}
    - {repo: ".", paths: [tools-app/export.mjs], verified_at: def5678}
  ```
  `verified_at` je commit, na ktorom sa overovalo; porovnávajú sa commity, nie rozrobené súbory. Keď jeden commit zmení kód v `.` aj tému, `drift` ju ohlási a `verified_at` sa posunie ďalším commitom. `.` platí, len keď je koreň projektu koreňom git repozitára. Ďalší klon si pridaj do `.gitignore` a nasaď naň stráž (`guard-repo <klon> --install`).
- **`raw_dirs`.** Pole `raw:` na stránke zdroja smie ukazovať na súbor alebo podpriečinok v nich, nie na priečinok sám. E-maily a telefóny sa v nich hľadajú ako v `raw/` (vypína to `scan_raw`). Cesty sa porovnávajú bez ohľadu na veľkosť písmen. Chybná položka je chyba `raw-dirs`, ktorú baseline neskryje.

## Zmena kitu
1. Uprav `tool/`, `SCHEMA.md`, `template/` alebo `skills/`.
2. Pusti testy: `python3 -m unittest discover -s tool/tests` (musia prejsť na systémovom Pythone 3.9). Postup a pravidlá sú v `CONTRIBUTING.md`.
3. Zvýš `tool/VERSION` a číslo v prvom riadku `SCHEMA.md`; zmeny opíš v sekcii `## Verzia …` tu aj v `decisions/K-001-wiki-v2.md`.

Polia registrov a hlavičiek sú definované raz, v `tool/wikitool/schema.py`. Z toho istého miesta ich berie validácia, zápis aj `wiki schema`.

## Upgrade projektu
V každom projekte spusti `tools/wiki/wiki upgrade`, potom `build` a `check`. Keď sa zmenila verzia stráže, nasaď ju znova v každom klone repa tímu (`tools/wiki/wiki guard-repo <klon> --install`). Nástroj berie novú verziu z kitu zapísaného ako `kit:` vo `wiki/wiki.yaml`, alebo z `--kit <cesta>`.

`kit:` vo `wiki/wiki.yaml` a kópia nástroja v `tools/wiki/` sú spúšťaný kód: `upgrade` z kitu kopíruje a spúšťa Python, hooky volajú `tools/wiki/wiki`. Nasmeruj ich len na kit, ktorému veríš, a zmenu `kit:` v cudzom commite posúď ako zmenu kódu.

Projekt s nástrojom 0.1.5 alebo starším: jeho `upgrade` o skilloch nevie a nové kroky nedokončí. Spusti upgrade nástrojom z kitu, `<kit>/tool/wiki --root <projekt> upgrade`, alebo `tools/wiki/wiki upgrade` dvakrát. Od 0.1.6 stačí jeden `upgrade`: starý nástroj len skopíruje nový a ten dokončí zvyšok (`upgrade --finish`).

Odmietnutie nižšej verzie robí nástroj projektu, preto platí až od nástroja 0.1.8. `kit:` po `upgrade --kit` zapíše nová verzia v `upgrade --finish`, takže to platí aj pri upgrade zo starších verzií. Pri návrate na nižšiu verziu s `--allow-downgrade` ho zapíše nástroj projektu (0.1.8 a novší) po dokončení upgradu, lebo nástroj 0.1.7 a starší `kit:` nezapisuje.

Upgrade z 0.1.6 na 0.1.7 prenesie aj nové skilly `wiki-agenda` a `wiki-init` a kľúč `org:` do `wiki/wiki.yaml` nepridáva; projekt bez neho je projekt bez org vrstvy.

`wiki check` upozorní (`skills`, nie chyba), keď skill z kitu v `.claude/skills/` chýba alebo sa od kitu líši. Kto skilly v projekte nechce, nastaví vo `wiki/wiki.yaml` `skills: false`; `upgrade` ich potom neprenesie a `check` mlčí.

## Verzia 0.1.14
Nový skill na príjem projektu alebo prototypu. Po upgrade spusti `build` a `check`; stráž v klonoch sa nemení, `guard-repo --install` netreba. Registre, stránky ani `wiki/wiki.yaml` meniť netreba.
- **Skill `wiki-intake`** prejde podklady, zistí, čo už wiki vie, a pripraví do `outbox/` návrhy správ s otázkami pre zákazníka, Legal a IT. Nič neodosiela.
- **`kontrola_dat.py` v tom istom skille** hľadá v podkladoch stopy reálnych údajov a tajomstiev skôr, než ich agent otvorí: e-maily, telefóny, IBAN, rodné čísla, mená, tabuľky a záznamy o ľuďoch, kľúče a heslá. Vypíše cesty, druhy a počty nálezov, nikdy hodnoty. Kód 0 je bez nálezu, 1 podozrenie, 2 zlé použitie alebo sa nedalo prezrieť nič, 3 slabý nález alebo neprezretá časť. Do Office, ZIP a zakódovaných blokov nazrie, do PDF, obrázkov a histórie gitu nie. Mená v súvislom texte, údaje firiem, adresy ani dátumy narodenia nespozná; čo nevidí, vypíše. Vypisuje aj názvy súborov, a v tých meno byť môže. V návrhoch správ spoľahlivo nájde kontakty a tajomstvá, jedno či dve mená nie.
- **Bez nálezu nie je potvrdenie.** Agent podklady neotvorí, kým vlastník alebo zákazník výslovne nepotvrdí, že údaje sú vymyslené. Potvrdenie sa zapíše s odtlačkom, ktorý skript vypíše; iný obsah treba potvrdiť znova. Čo robiť pri podozrení, hovorí `podozrenie.md`.
- **Zoznamy otázok sú všeobecné.** Koho sa vo firme pýtať, kadiaľ a čo tam platí navyše, patrí do `policies/` org vrstvy; skill ich číta a majú prednosť.
- **`wiki-init`** na konci odkazuje na nový skill. `upgrade` preto odloží jeho doterajší súbor ako `SKILL.md.orig`; ak si ho neupravoval, zálohu zmaž.

## Verzia 0.1.13
Kód vo viacerých repozitároch a originály zdrojov mimo `raw/`. Po upgrade spusti `build` a `check`; stráž v klonoch sa nemení, `guard-repo --install` netreba. Projekt, ktorý nové kľúče nepoužije, nemusí robiť nič.
- **`repos` vo `wiki/wiki.yaml`** pridá ďalšie repozitáre pre `drift`, aj repo samotného projektu (`.`). V hlavičke témy pribudlo `code.repo` a `code` smie byť zoznam. Jeden chýbajúci klon označí ako `NEOVERENÉ` len svoje položky, ostatné sa overia.
- **`raw_dirs` vo `wiki/wiki.yaml`** povolí originály aj v iných priečinkoch, napríklad `docs/zmluvy`. Hľadajú sa v nich e-maily a telefóny; `immutable` upozorní len na súbor, na ktorý v poslednom commite ukazuje stránka zdroja. Chybu v tomto kľúči hlási kód `raw-dirs`, ktorý baseline nikdy neskryje.
- **Kľúče a zoznamový `code` pridávaj až po upgrade.** Nástroj 0.1.12 ich hlási ako chyby, ktoré zastavia commit; pred návratom na staršiu verziu ich odstráň.
- **`must_contain` v invariantoch:** odpoveď musí obsahovať všetky kmene. Kód to robil vždy, komentár v šablóne tvrdil opak. `upgrade` súbor `wiki/checks/invariants.yaml` nemení, komentár si oprav ručne.
- **Chybný `code` v hlavičke:** hláška má nový text, takže nález uložený v baseline sa ohlási znova a zastaví commit; oprav hlavičku, alebo spusti `wiki check --update-baseline`. `drift` už odmietne aj neznámy kľúč v `code`; doteraz ho ticho preskočil.
- **Nulový znak v `code`** už nezhodí celý `drift`: téma je `NEOVERENÉ` (kód 2), ostatné sa overia a `check` ju hlási ako chybu hlavičky. Iné znaky v `code.paths` platia ďalej. Odkaz s `%00` je nefunkčný odkaz; na Pythone 3.12 zhodil celý `check`.
- **`check --staged` nájde e-mail a telefón, aj keď git a disk nie sú to isté** (platí pre každý projekt). Doteraz bez slova prešiel: súbor, ktorého priečinok po `git add` nahradil symlink; súbor, ktorý má v gite cestu `Raw/…` alebo `Wiki/…`; adresa v cieli symlinku (`…/GoogleDrive-meno@firma.sk/…`), aj keď je symlinkom celé `raw/`; v podpriečinku väčšieho repa aj projekt, ktorého hook beží v linkovanom worktree, ktorého repo má oddelený git priečinok alebo ktorý má v gite iné písmená v názve priečinka. Repo bez `.git` v koreni (`git --git-dir … --work-tree …`) funguje tiež, aj so submodulmi; keď sa jeho koreň zistiť nedá, commit sa zastaví a hláška poradí riadok do hooku. Commit, ktorý doteraz prešiel, sa preto môže zastaviť: údaj vynechaj, alebo ho povoľ v `allow_sensitive`.
- **Súbor, ktorý git zapisuje inak než disk** (diakritika v NFD, veľkosť písmen), má v `raw/` a `wiki/` jeden nález s cestou z disku. Známa adresa už commit nezastaví, `git add` z hlášky funguje, PDF sa v `unscanned` ráta raz a `immutable` platí aj pre `Raw/` a `Wiki/sources/`. Stratený archív spozná `build` aj vtedy, keď má git priečinok `Wiki/`; doteraz stratu nevidel. Rada `git checkout HEAD -- …` pri chýbajúcom registri či archíve menuje cestu tak, ako ju má git, takže súbor naozaj obnoví, a upozornenie `many-files` ráta aj stránky pod `Wiki/`.
- **`wiki --help` do zavretej rúry** (`| head`) skončí kódom 141 a na plný disk kódom 2 aj na Pythone 3.12 s `PYTHONUNBUFFERED`; doteraz vrátil 0, hoci nápovedu nevypísal.
- **`drift` na macOS** prečíta aj `repo` zapísané inou veľkosťou písmen než priečinok. Pri klone bez práva na čítanie povie, že sa repo nedá čítať, namiesto chyby gitu.
- **`check --changed` už nevynechá nález stránky,** ktorú git zapisuje inak než disk (diakritika v NFD na macOS, iná veľkosť písmen) alebo ktorú nesleduje či neporovnáva: je v `.gitignore`, vo vnorenom repe, je to symlink alebo má v gite príznak, že sa jej zmeny nemajú sledovať. Skryje len nálezy na súboroch, o ktorých git vie, že sa od posledného commitu nezmenili, preto môže ukázať viac než doteraz.
- **Riadiace znaky vo výpisoch** (`check`, `drift`, `tasks`, `questions`, `find`, `recent`, `agenda`, `invariants`, výpisy ostatných príkazov a chybové hlášky; napr. ESC alebo nový riadok v názve úlohy, v `code.verified_at` či v názve súboru) sa vypíšu ako `\x1b` a `\n`: nesfarbia terminál a nezlomia hlášku. `verified_at` s takým znakom ostáva platný tvar, lebo git ním commit nájsť môže (`HEAD^{/text správy}`); keď ho nenájde, téma je `NEOVERENÉ` ako doteraz. Nález s novým riadkom (odkaz s `%0A`) sa už dá uložiť do baseline.
- **Znak mimo rozsahu Unicode v YAML** (`"\U00110000"`): hláška je po slovensky a ukáže miesto v texte; doteraz bola podľa verzie Pythonu a čísla znaku anglická (`chr() arg not in range`) alebo bez miesta.

## Verzia 0.1.12
Opravy z architektonickej review. Po upgrade spusti `build` a `check`; stráž v klonoch sa nemení, `guard-repo --install` netreba.
- **Org vrstva sa prehľadáva ako projekt.** E-mail či telefón v `.csv`, `.eml`, `.vcf`, `A.MD` a ďalších príponách doteraz ostal bez nálezu. Súbor, ktorý nie je UTF-8, sa prehľadá tiež. Čo sa prehľadať nedá (PDF, obrázky), spočíta jedno upozornenie `unscanned` za org vrstvu. Všetko sú upozornenia, commit neblokujú.
- **Stratený archív.** `tasks --all` a `questions --all` skončia kódom 2 a poradia obnovu z gitu; doteraz vypísali, že úloha neexistuje, s kódom 0. Povie o ňom aj `find --all` a `questions --blocks`. Dôležité pre skripty.
- **`check` neradí `wiki build`, ktorý by odmietol** (chýba register či archív, ID s rôznym obsahom na dvoch miestach, nečitateľný priečinok, priečinok na mieste archívu).
- **`find` a `agenda` povedia,** že register s menami chýba alebo sa nedá načítať, a teda hľadali bez aliasov.
- **`org-duplicate`** nerozlišuje diakritiku, rovnako ako `agenda`: `Peťo` a `Peto` je to isté meno.
- **`upgrade` a chránené `.claude/skills/`.** Príkaz na prenos skillov už nemá pred sebou odrážku a dá sa vložiť do terminálu. Keď sa skilly od kitu nelíšia, nevypíše sa vôbec. Pri upgrade z 0.1.11 a staršej vypisuje ešte starý nástroj, odrážku pred príkazom zmaž.
- **Počet chýb registra** pod výpisom `tasks` a `questions` sedí s výpisom `check` aj vtedy, keď je ID v súbore viackrát.
- **`guard.trailers` v hooku `commit-msg` samotnej wiki:** platia aj triedy POSIX (`[[:space:]]`) a `^` či `$` na každom riadku, tak ako v stráži klonu; doteraz ich hook potichu ignoroval. Vzor s neznámou či neuzavretou triedou, s triedou na kraji rozsahu (`[[:space:]-z]`) alebo mimo zátvorky (`a[:space:]b`) je chyba konfigurácie a commit zastaví. **Vzory, ktoré sa v hranatej zátvorke spoliehajú na lomku, prepíš:** `[\s]`, `[\w.-]`, `[ \-_]` či `[^\]]` v hooku wiki doteraz platili, grep v stráži ich však číta inak (lomka je tam obyčajný znak), preto sú teraz tiež chyba konfigurácie. Namiesto nich napíš `[[:space:]]`, `[[:alnum:]_.-]`, `[ _-]` a `[^]]`. Zápisy `[[=a=]]`, `[[.a.]]` a rozšírenia GNU (`\<`) hook wiki nepozná, v strážach klonov platia.

## Verzia 0.1.11
Malá oprava po zverejnení 0.1.10. Po upgrade spusti `build`; stráž v klonoch sa nemení, `guard-repo --install` netreba.
- **Hranaté zátvorky v kóde.** Otázka či nadpis s kódom ako `` `errors[].input` `` sa v `brief.md`, `catalog.md` a `views/` zobrazí bez lomiek. Mimo kódu sa zátvorky označia ďalej, aby z nich nevznikol odkaz. Registre sa nemenia.
- **Dlhý riadok s množstvom `<!--`** sa číta lineárne (800 000 znakov: 1,6 s → 0,07 s). Kto si vzal 0.1.10 hneď po vydaní, túto opravu ešte nemá.
- **Testy a CI** nezávisia od mena v gite ani od rýchlosti stroja; Python 3.9 na Linuxe beží na `ubuntu-24.04`.

## Verzia 0.1.10
Opravy z druhého auditu.

**Po upgrade urob**
1. V každom klone repa tímu znova nasaď stráž: `tools/wiki/wiki guard-repo <klon> --install`. `upgrade` hooky v klonoch nemení a `guard-repo <klon>` dovtedy hlási inú verziu.
2. V projekte spusti `build`, potom `check`.
3. Pozri `allowed_email_domains` vo `wiki/wiki.yaml`: starší `init --email` tam mohol pridať verejnú poštu (`gmail.com`), ktorá povolí každú jej adresu. Upgrade ju neodstráni.

**Čo môže nanovo zastaviť commit alebo príkaz**
- telefón bez popisu alebo v inom zápise (`0905123456`, `0905/123 456`, `00421 …`, tabuľka, vCard, tvrdé medzery),
- e-mail či telefón v súboroch, ktoré sa doteraz nehľadali (pozri *Citlivé údaje*),
- neznámy kľúč najvyššej úrovne vo `wiki/wiki.yaml`, doména v tvare `@x` alebo `*.x`, hodnota v `allow_sensitive`, ktorá nie je text (`+421905123456` bez úvodzoviek je v YAML číslo), `repo` nastavené na priečinok samotnej wiki (pod `tools/` smie byť, napríklad `tools/app`, len nie `tools` ani `tools/wiki`),
- odkaz na kotvu bez `_`, ktorý v nadpise je: kotvy sú ako na GitHube (`## raz_dva` je `#raz_dva`); chyba ponúkne najbližšiu,
- chýbajúci register, alebo archív, ktorý je v poslednom commite a na disku chýba: `build` skončí kódom 2 a nič nezapíše; pri archíve odmietne aj `id`,
- `generated-stale`, `not-canonical`, `staged` a `unreadable`, ktoré doteraz skrýval baseline,
- filter s preklepom alebo prázdnou hodnotou (`tasks --owner nikto`) skončí kódom 2 namiesto prázdneho výpisu; dôležité pre skripty.

**Stráž v klonoch, verzia 4**
- `pre-push` kontroluje aj obsah: pridané riadky, názvy pridaných súborov, správy commitov a anotovaných značiek. Berie len odchádzajúce commity; čo už je na tom istom vzdialenom repozitári (podľa posledného `fetch`), push nezastaví. Pri pushi na URL namiesto mena vzdialeného repozitára sa odpočíta len cieľová vetva. Keď git zlyhá alebo značka neukazuje na commit, push zastaví.
- `pre-commit` kontroluje aj názvy pridaných súborov a obsah binárnych. Pri merge sa ráta len riadok, ktorý je nový oproti všetkým rodičom.
- Diff v správe (`git commit -v`) sa neráta; v riadkoch s `#` sa hľadá len AI atribúcia. To platí aj pre hook wiki.
- `guard-repo` prijme len koreň vlastného git repozitára (aj worktree). Hook, ktorý nie je preukázateľne nezmenený z kitu, pred výmenou odloží ako `<hook>.orig`; stráž verzie 3 a staršej sa overiť nedá, preto zálohu dostane vždy.

**Citlivé údaje**
- Pribudli prípony `.markdown`, `.vcf`, `.log`, `.xml`, `.tsv` a `.rtf`, na veľkosti písmen nezáleží. Číta sa aj UTF-16 a v `.eml` kódované hlavičky, telá a textové prílohy.
- `unscanned`: jedno upozornenie s počtom a príponami za súbory, v ktorých sa hľadať nedá (PDF, docx, obrázky, odkaz na priečinok).
- Adresa repa (`git@host:cesta`) ani názov obrázka (`logo@2x.png`) už nie sú e-mail.

**Kontrola wiki**
- `unknown-dir`: stránky mimo priečinkov wiki. `immutable` (len `--staged`): commit mení alebo maže uložený zdroj. Obe sú upozornenia.
- Baseline nikdy neskryje `generated-stale`, `not-canonical`, `staged`, `unreadable` a `unscanned`; `--update-baseline` povie, koľko nálezov nezapísal.
- Kotvou je aj nadpis podčiarknutý `===` či `---` a `<a id="…">`. Odkazy v kóde a v HTML komentári sa nekontrolujú.
- `check --staged` a `--changed` fungujú aj v projekte, ktorý je podpriečinkom väčšieho repa.

**Registre a príkazy**
- `tasks` a `questions` nad registrom s chybami to napíšu pod výpis; pri uzavretom stave bez `--all` poradia `--all`.
- `find P1` nenájde `P10`; presné meno má prednosť pred skloňovaným tvarom; `id p` pokračuje v rade `P`.
- `drift` hlási tému s chybnou hlavičkou ako `NEOVERENÉ` (kód 2).
- Chyba systému je jedna veta s kódom 2; hodnota, ktorá nesedí so značkou YAML, je chyba registra, nie traceback.

**`init`, `upgrade` a `hooks`**
- `init` v neprázdnom priečinku commitne len súbory, ktoré zapísal, a do existujúceho `.gitignore` doplní riadky zo šablóny.
- `init`, `upgrade` ani inštalácia skillov nezapisujú cez odkaz (symlink) na priečinok mimo projektu: odmietnu alebo preskočia a povedia ktorý.
- `hooks` a `upgrade` lokálne upravený hook wiki odložia ako `<hook>.orig`.
- `init --email` nepridá doménu verejnej pošty medzi povolené; adresa sama povolená je.
- Relatívny `kit:` sa číta od koreňa projektu, nie od aktuálneho priečinka; cesta smie začínať `~`.

**Výkon** (200 živých a 1000 archivovaných úloh, Python 3.9): `tasks --open` je kratší asi o 85 %, `check` a `build` asi o 60 %. Príkazy čítajú archív, až keď ho potrebujú.

**CI** púšťa aj `ruff` v pevnej verzii; akcie sú pripnuté na SHA.

## Verzia 0.1.9
Opravy z auditu pred zverejnením kitu. Po upgrade spusti `build` a `check`; súbor, ktorý doteraz prešiel, môže teraz hlásiť chybu (prvé dva body).
- **Prísny YAML.** Registre, hlavičky stránok, `wiki/wiki.yaml`, `wiki/checks/invariants.yaml` aj org vrstva odmietnu dvakrát uvedený kľúč a kotvy či aliasy (`&a`, `*a`). Doteraz vyhrala posledná hodnota potichu; teraz je to chyba s riadkom.
- **Nečitateľný súbor** (nie UTF-8, bez práva čítania) je nález `unreadable`, nie traceback. Keď kvôli nemu niečo ostalo neoverené (citlivé údaje, invarianty), je to chyba a commit zastaví.
- **Stráž v klonoch repa tímu, verzia 3.** Chybný vzor alebo zlyhaný `git diff`, `awk` či `grep` commit zastaví, nie pustí; súbor, ktorý nie je UTF-8, už `awk` nezastaví a neskryje únik v ďalších súboroch commitu. `upgrade` hooky v klonoch nemení: pre každý klon spusti `tools/wiki/wiki guard-repo <klon> --install`; `guard-repo <klon>` dovtedy hlási, že hook je iný.
- **`check --staged`** hľadá citlivé údaje aj v obsahu indexu (to, čo pôjde do commitu), nielen v pracovnom strome.
- **Nové upozornenia v `check`:** `unknown-person` (`proposed_by` alebo `decided_by` bez slugu osoby; `wiki agenda` ukazuje navrhnuté rozhodnutia v sekcii „Rozhoduje“) a `topic-code` (pole `code` témy prešlo kontrolou hlavičky, ale `wiki drift` ju neoverí, napr. `code: {}`). Hlavička a bloky kódu sa čítajú podľa CommonMark, nadpisy sekcií sa uznajú aj po anglicky.
- **`build` si nepokazí register:** viacriadkový text (aj s `#`) ostane celý, komentár mimo hlavičky `build` nezahodí, ale register neprepíše a ohlási ho; zápis je atómový (prerušený zápis nenechá polovičný súbor) a pri archivácii sa najprv zapíše cieľ, potom zdroj.
- **`find`** nerozlišuje diakritiku a viac slov hľadá ako „všetky slová“.
- **Výkon:** `check` nad veľkou wiki overuje odkazy lineárne (600 stránok: 19 s → 0,3 s).
- **Repo:** README, `CONTRIBUTING.md`, CI na Linuxe a macOS, testy rozdelené do modulov so staršími kitmi ako fixtures.

## Verzia 0.1.8
Zvyšky z recenzie 0.1.7 a pravidlo o URL zdroja:
- **`upgrade --kit` a nižšia verzia.** `kit:` vo `wiki/wiki.yaml` ostával na starom kite, `check` potom falošne hlásil `skills` a ďalší `upgrade` potichu vrátil starú verziu. Teraz `upgrade --kit X` zapíše `kit: X` (ostatné riadky a komentáre ostanú) a upgrade, ktorý by verziu znížil, odmietne bez `--allow-downgrade`.
- **Zvyšok `tools/wiki.tmp-*`.** Prerušené kopírovanie nástroja nechalo dočasný priečinok, ktorý by commit pribral. Šablóna `.gitignore` ho ignoruje, `init --adopt` a `upgrade` riadok doplnia a `init` aj `upgrade` staré zvyšky pred kopírovaním zmažú. Pri prvom upgrade z 0.1.7 kopíruje ešte starý nástroj, ktorý ich nemaže; zmaže ich až nová verzia v `upgrade --finish`.
- **Zlyhané kopírovanie nástroja** v `init` a `upgrade` je jedna veta s kódom 1, nie traceback; `init` vypíše príkaz, ktorý založenie dokončí, a pod ním ostatné vety výpisu. `upgrade` starý nástroj zmaže až po výmene, takže pri zlyhaní ostane celý.
- **`tasks` a `questions` nad chýbajúcim registrom** skončia chybou s kódom 2 ako nad nenačítateľným; súbor bez práva čítania sa hlási ako právo, nie ako UTF-8.
- **Tvar slova za číslom** (1 úloha, 2 úlohy, 5 úloh) dáva jedna funkcia `plural` v `tool/wikitool/util.py`; štítky typu `chýb N` ostávajú.
- **`init` bez `--email`** berie `git config user.email` cieľa; bez neho vetu o autorovi do `CLAUDE.md` nezapíše.
- **URL externého zdroja.** Vzor `wiki/templates/source.md` má pole `url` (povinné pri externom zdroji, inak sa vynechá) a skill `wiki-ingest` to hovorí v kroku 2; `SCHEMA.md` sa nemení (rozpočet úvodného čítania).

## Sandbox
Niektoré prostredia agentov nevedia prečítať globálnu konfiguráciu gitu. Čítacie príkazy (`recent`, `drift`, `check`) si v takom prípade poradia bez nej. Príkazy, ktoré sa na konfiguráciu spoliehajú (`guard-repo --install`, `hooks`, commit), sa zastavia s chybou; spusti ich tam, kde git funguje. Keď sandbox nedovolí zápis do `.git/hooks`, `hooks` a `guard-repo --install` vypíšu jednu vetu a presný príkaz pre vlastníka a skončia kódom 1; rovnako inštalácia skillov do `.claude/skills/`. Testy kitu si konfiguráciu gitu vypínajú samy, takže prejdú aj tam.

## Čo v0.1 nemá
- kontrolu mien proti zoznamu z korpusu,
- pevnú linku bez popisu: `02/1234 5678` v texte nenájde, `Tel: 02/1234 5678` a `+421 2 1234 5678` áno; naopak samostatné 10-miestne číslo, ktoré začína `09` (napríklad číslo objednávky), berie ako telefón a treba ho povoliť v `allow_sensitive`,
- hľadanie e-mailov a telefónov v PDF, dokumentoch Office a obrázkoch (len ich spočíta v upozornení `unscanned`), v `outbox/`, v `CLAUDE.md` a v názvoch súborov,
- kontrolu commitu, pri ktorom git hook `pre-commit` nespustí (merge bez konfliktu, `cherry-pick`),
- predvolené vzory stráže pre všetko z `raw/` a `outbox/`: obrázky a iné súbory mimo bežných dokumentov (`md`, `txt`, `eml`, `pdf`, `docx`, …) v repe tímu nechytia, lebo repo môže mať vlastné `raw/`; `json`, `html` a `csv` len s dátumom na začiatku názvu (`raw/2026-01-01-export.json`); ostatné dokumenty v koreňovom `raw/` repa naopak zastavia; oboje sa mení v `guard.block`, ktorý predvolené vzory nahradí celé,
- stráž nad priečinkami z `raw_dirs`: predvolené vzory v klone repa tímu poznajú len `raw/` a `outbox/`; vzor sa dá zadať v `guard.block`, ten ale predvolené nahradí celé,
- kontrolu odkazov so značkou (`[text][značka]`): overujú sa len odkazy `[text](cesta)`,
- presun ľudí a systémov z projektov do org vrstvy (robí ho agent ručne), generovaný prehľad v org vrstve a hooky pre ňu,
- slug systému v poliach úloh a otázok: `owner`, `with`, `waiting_on`, `ask` berú len ľudí (z projektu aj z org vrstvy),
- kontrolu tvaru stránok v `policies/` org vrstvy (kontrolujú sa v nich len e-maily a telefóny),
- `--adopt` nad priečinkom, ktorý už má `tools/wiki/`, ktorý nie je nezmenenou kópiou nástroja z kitu: odmietne ho, lebo by ho musel prepísať (nezmenenú kópiu, napríklad z nedokončeného `--adopt`, prijme); `.kit`, ktorý už existuje, nechá ako súbor vlastníka a šablónu nezapíše,
- komentár za hodnotou na tom istom riadku: v registri je vždy chyba (kanonický zápis by ho zahodil, komentár patrí do hlavičky súboru), v hlavičke stránky a vo `wiki/checks/invariants.yaml` len vtedy, keď YAML odrezal hodnotu (`title: PR #22`, `summary: #3 …`); kľúč so zámerne prázdnou hodnotou a komentárom za ním (`note: # doplniť`) je tiež chyba, komentár patrí na vlastný riadok; komentár za kľúčom, ktorého hodnota pokračuje na ďalších riadkoch (`code: # …` a pod ním `paths:`), je v hlavičke stránky v poriadku,
- kmeň invariantu uprostred slova: kmeň sa hľadá len od začiatku slova, koncovku (`-ový`) ako kmeň zadať nejde,
- zachovanie lokálnej úpravy skillu: `upgrade` ju prepíše, pôvodný súbor odloží ako `SKILL.md.orig` (ďalší ako `.orig.2`, …) a vypíše ho; zálohu odloží aj pri bežnej zmene skillu v kite, lebo lokálnu úpravu od staršej verzie nerozlíši; úprava patrí do kitu, zálohu treba zmazať ručne; príkaz, ktorý `upgrade` vypíše, keď do `.claude/skills/` nemôže zapisovať, zálohu nerobí,
- presný `previous_commit` vo `wiki/checks/last-audit.yaml` v okrajových prípadoch: súbor v tvare spred tohto poľa s dnešným dátumom dá `null` (skill potom prejde všetky témy) a audit cez polnoc berie prvé vyhodnotenie z predošlého dňa ako predošlý audit; rozbitý súbor `--grade` prepíše s upozornením a `previous_commit: null`.

## Licencia
MIT, text v `LICENSE`. Pribalený PyYAML v `tool/vendor/yaml` má vlastnú licenciu MIT (`tool/vendor/yaml/LICENSE`).
