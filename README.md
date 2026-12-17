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
| `skills/` | skilly pre Claude Code (`wiki-ingest`, `wiki-check`, `wiki-audit`, `wiki-agenda`, `wiki-init`); v projekte sú v `.claude/skills/` |
| `decisions/` | rozhodnutia o wiki systéme |

## Nový projekt
```
tool/wiki init <cesta> --name "<názov>" [--repo <priečinok repa tímu>] [--email <autor commitov>]
```
Založí priečinok s `wiki/`, `raw/`, `outbox/`, kópiou nástroja v `tools/wiki/`, skillmi v `.claude/skills/`, hookmi a prvým commitom. Keď sa do `.claude/skills/` zapísať nedá (sandbox agenta), vypíše príkaz, ktorý treba spustiť v termináli. Bez `--email` vezme `git config user.email` platný pre cieľový priečinok; keď ani ten nie je, autor commitov sa nekontroluje a veta o ňom v `CLAUDE.md` chýba. Keď sa nepodarí skopírovať nástroj, skončí kódom 1 a vypíše príkaz, ktorý založenie dokončí (`<kit>/tool/wiki --root <cesta> upgrade` a prvý commit). `--no-commit` prvý commit vynechá; `--kit <cesta>` povie, kde je kit, keď sa `init` nespúšťa z neho. Cieľový priečinok nemusí byť prázdny: `init` ho odmietne, len keď už obsahuje `wiki/`, `CLAUDE.md` alebo `tools/wiki/` (vtedy patrí na rad `--adopt`), alebo `wiki/wiki.yaml` (vtedy `wiki upgrade`). Potom v projekte doplň:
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
- Projekt sa na ňu odkáže kľúčom `org: <cesta>` vo `wiki/wiki.yaml` (absolútna alebo relatívna ku koreňu projektu; `null` alebo bez kľúča = bez org vrstvy) a vlastník ho zapíše do `org.yaml` (nástroj `org.yaml` nemení).
- Slug z org vrstvy platí v projekte všade, kde sa žiada slug osoby (`owner`, `with`, `waiting_on`, `ask`, `actors`). Meno a aliasy z nej používa `wiki find` (hlavička výpisu to označí), `wiki agenda` a filtre osôb vo `wiki tasks` a `wiki questions`.
- `wiki check`: chyba `org-conflict`, keď je ten istý slug v projekte aj v org vrstve s iným menom; upozornenie `org-duplicate`, keď meno alebo alias osoby z projektu patrí v org vrstve inému slugu; upozornenie `org`, keď sa org vrstva nedá prečítať, register v nej má chybu tvaru či hodnotu odrezanú mriežkou, `org.yaml` projekt neuvádza, alebo je v nej e-mail či telefón. Chyba v org vrstve commit projektu neblokuje a vypne len to, čoho sa týka: problém v `org.yaml` len zoznam projektov pre agendu, chyba registra ľudí nevypne systémy a naopak, chybná položka registra sa nepoužije, ostatné platia. Slug, ktorý projekt nepozná, je chyba `unknown-slug`, ak ho nepozná ani prečítaný register ľudí org vrstvy; keď sa ten register nedal použiť celý (chýba, nedá sa prečítať, nie je to YAML) alebo má položka slugu chybu, je to len upozornenie `org-unknown-slug`. Hodnota, ktorá nemá tvar slugu (`Jana Typo`), je chyba `unknown-slug` vždy, aj keď sa org vrstva nedala použiť.
- Pri commite: hook `pre-commit` spúšťa `wiki check --staged --quiet`, ktorý vypíše len chyby a commit pri nich zastaví. Keď má org vrstva problém (upozornenie `org` alebo `org-unknown-slug`), vypíše navyše jeden riadok `pozor: org vrstva …`: koľko slugov ostalo neoverených a prečo sa org vrstva nepoužila; commit to neblokuje, podrobnosti vypíše `wiki check`.
- Nástroj org vrstvu len číta: `wiki build` ju neprepisuje, nič do nej nepresúva, nemá generované prehľady ani hooky. Zápis a commit v nej robí agent alebo vlastník.

## Práca v projekte
Príkazy sa spúšťajú z koreňa projektu: `tools/wiki/wiki <príkaz>`. Odinakiaľ s globálnym prepínačom pred príkazom: `tools/wiki/wiki --root <koreň projektu> <príkaz>`; bez neho nástroj hľadá `wiki/wiki.yaml` od aktuálneho priečinka nahor.

| Príkaz | Čo robí |
|---|---|
| `build` | upraví registre do kanonického tvaru, presunie uzavreté položky do archívu, vygeneruje `brief.md`, `catalog.md` a `views/` |
| `check` | overí registre, odkazy, tvar stránok, citlivé údaje a generované súbory; nič nemení; pri chybe kód 1; `-q` vypíše len chyby; `--changed` nálezy viazané na stránku len pre zmenené súbory; `--staged` navyše prehľadá na e-maily a telefóny aj verziu pripravenú na commit (index), nielen súbory na disku, a posúdi, koľko existujúcich stránok commit mení (používa ho hook `pre-commit`); `--update-baseline` zapíše dnešné nálezy ako známe a ďalšie behy ich skryjú |
| `find <pojem>` | hľadá vo wiki s aliasmi a skloňovanými tvarmi; diakritika ani veľké písmená nerozhodujú; výraz z viacerých slov nájde súbory, v ktorých sú všetky (celé meno, alias či pojem sa hľadá ako celok); `--all` aj archív, `views/` a generované súbory; `--files` len súbory s počtom výskytov; `--limit N` riadkov na súbor (predvolene 5) |
| `tasks`, `questions` | výpisy z registrov; `--open`, `--all` (aj archív), `--id A1 A2` alebo `--id A1,A2`, `-v` podrobne; register, ktorý chýba alebo sa nedá načítať (bez práva čítania, nie je UTF-8, rozbitý YAML, nie je zoznam), je chyba s kódom 2, nie prázdny výpis |
| | `tasks`: `--owner`, `--person` (vlastník, spolupracovník alebo ten, na koho sa čaká), `--waiting-on`, `--gate`, `--status`, `--priority 1-3`, `--overdue` (otvorené po termíne) |
| | `questions`: `--ask` (kto vie odpovedať), `--owner` (kto odpoveď zháňa), `--blocks <brána alebo ID>` |
| | filtre osôb (`--owner`, `--person`, `--waiting-on`, `--ask`) berú slug, meno alebo alias, aj z org vrstvy; nejednoznačné meno je chyba so zoznamom slugov |
| `id Q`, `id D`, `id <prefix>` | ďalšie voľné ID otázky, rozhodnutia alebo úlohy s daným prefixom (`wiki id P` → `P10`) |
| `recent` | posledné zmeny z gitu; `-n N` počet (predvolene 15), `--work` aj commity `work:` |
| `drift` | témy, ktorých kód sa od overenia zmenil |
| `schema <názov>` | polia registra alebo hlavičky stránky |
| `agenda <slug>` | čo človek dlží (úlohy, kde je `owner`, otázky, kde je v `ask`), čo naňho čaká (`waiting_on`), s čím spolupracuje (`with`), čo zháňa (otázky, kde je `owner`) a o čom rozhoduje (`Rozhoduje`: navrhnuté rozhodnutia, kde je `decided_by`, bez neho `proposed_by`), naprieč projektmi z `org.yaml`; slug, meno alebo alias; `-v` aj poznámky; `--org <cesta>` odkiaľkoľvek; bez org vrstvy (alebo keď sa nedá prečítať) len aktuálny projekt, projekt chýbajúci v `org.yaml` prečíta tiež; projekt, ktorý sa nedá prečítať (aj register úloh či otázok, ktorý sa nedá načítať), vypíše ako `nedostupné` a pokračuje; register, ktorý sa načítal, ale má chyby, len poznamená; nič nezapisuje |
| `init-org <cesta>` | založí org vrstvu (pozri vyššie) |
| `invariants` | otázky invariantov pre čistého agenta; `--grade <odpovede.yaml>` ich vyhodnotí (kmeň platí od začiatku slova) a zapíše `wiki/checks/last-audit.yaml` s commitom tohto aj predošlého auditu (`previous_commit`) |
| `guard-repo <klon>` | stav stráže v klone repa tímu (kód 1, keď hook chýba, je iný alebo nie je spustiteľný); `--install` nasadí hooky: odkazy na súkromný priestor, autor, AI atribúcia; `--force` prepíše aj cudzie hooky |
| `hooks` | znova nasadí hooky wiki (`commit-msg`, `pre-commit`); `--force` prepíše aj cudzie |
| `init <cesta>` | založí projekt (pozri *Nový projekt*); `--name`, `--repo`, `--email`, `--kit`, `--no-commit`, `--adopt` |
| `version` | verzia nástroja |
| `upgrade` | prenesie do projektu novú verziu nástroja, `SCHEMA.md`, vzory stránok a skilly; po skopírovaní nástroja dokončí zvyšok už nová verzia; skill, ktorý sa líšil od kitu, prepíše a pôvodný súbor odloží vedľa ako `SKILL.md.orig`; `--kit <cesta>` vezme verziu z iného kitu a zapíše ho ako `kit:` do `wiki/wiki.yaml`; nižšiu verziu nástroja odmietne (kód 1), kým nedostane `--allow-downgrade` |

## Zmena kitu
1. Uprav `tool/`, `SCHEMA.md`, `template/` alebo `skills/`.
2. Pusti testy: `python3 -m unittest discover -s tool/tests` (musia prejsť na systémovom Pythone 3.9). Postup a pravidlá sú v `CONTRIBUTING.md`.
3. Zvýš `tool/VERSION` a číslo v prvom riadku `SCHEMA.md`; zmeny opíš v sekcii `## Verzia …` tu aj v `decisions/K-001-wiki-v2.md`.

Polia registrov a hlavičiek sú definované raz, v `tool/wikitool/schema.py`. Z toho istého miesta ich berie validácia, zápis aj `wiki schema`.

## Upgrade projektu
V každom projekte spusti `tools/wiki/wiki upgrade`, potom `build` a `check`. Nástroj berie novú verziu z kitu zapísaného ako `kit:` vo `wiki/wiki.yaml`, alebo z `--kit <cesta>`.

`kit:` vo `wiki/wiki.yaml` a kópia nástroja v `tools/wiki/` sú spúšťaný kód: `upgrade` z kitu kopíruje a spúšťa Python, hooky volajú `tools/wiki/wiki`. Nasmeruj ich len na kit, ktorému veríš, a zmenu `kit:` v cudzom commite posúď ako zmenu kódu.

Projekt s nástrojom 0.1.5 alebo starším: jeho `upgrade` o skilloch nevie a nové kroky nedokončí. Spusti upgrade nástrojom z kitu, `<kit>/tool/wiki --root <projekt> upgrade`, alebo `tools/wiki/wiki upgrade` dvakrát. Od 0.1.6 stačí jeden `upgrade`: starý nástroj len skopíruje nový a ten dokončí zvyšok (`upgrade --finish`).

Odmietnutie nižšej verzie robí nástroj projektu, preto platí až od nástroja 0.1.8. `kit:` po `upgrade --kit` zapíše nová verzia v `upgrade --finish`, takže to platí aj pri upgrade zo starších verzií. Pri návrate na nižšiu verziu s `--allow-downgrade` ho zapíše nástroj projektu (0.1.8 a novší) po dokončení upgradu, lebo nástroj 0.1.7 a starší `kit:` nezapisuje.

Upgrade z 0.1.6 na 0.1.7 prenesie aj nové skilly `wiki-agenda` a `wiki-init` a kľúč `org:` do `wiki/wiki.yaml` nepridáva; projekt bez neho je projekt bez org vrstvy.

`wiki check` upozorní (`skills`, nie chyba), keď skill z kitu v `.claude/skills/` chýba alebo sa od kitu líši. Kto skilly v projekte nechce, nastaví vo `wiki/wiki.yaml` `skills: false`; `upgrade` ich potom neprenesie a `check` mlčí.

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
