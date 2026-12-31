# K-001 Wiki v2: fakt sa píše raz, čítanie má rozpočet, správnosť sa overuje

**Stav:** rozhodnuté pre kit v0.1 (krok 1 schválil vlastník 2026-12-15) · **Pôvod:** návrh vznikol na jednom projekte v dňoch 2026-12-14 a 2026-12-15, prešiel štyrmi externými review a tromi meraniami.

## Problém
Wiki vedená agentom ako voľné markdown stránky rástla rýchlejšie, než sa dala čítať. Každá udalosť sa ručne prepisovala do viacerých prehľadov, takže si stránky začali odporovať. Pracovné poznámky medzi sessions nemali domov a skončili v zozname úloh. Nikto nemeral, či wiki odpovedá správne.

## Rozhodnutie
1. **Úlohy, otázky, ľudia, systémy a pojmy sú registre** (`records/*.yaml`) s pevnou schémou. Prehľady pre čítanie (`brief.md`, `catalog.md`, `views/`) sa z nich generujú a závisia len od obsahu súborov.
2. **Čítanie má vrstvy L0 až L3.** Úvodné čítanie je `SCHEMA.md`, `CLAUDE.md` a `brief.md`, spolu do 2 100 slov.
3. **Téma má tri úrovne:** jedna veta v hlavičke, sekcia *V skratke* s krátkymi samostatnými odrážkami, detail. Opisuje stav, nie priebeh.
4. **Pracovná pamäť je vo `work/`** a nie je pravda, kým ju niekto neoverí. Hlavička hovorí, čo bežalo a čo nie.
5. **Správa agenta o vlastnej práci je tvrdenie,** kým ju nepotvrdí niečo nezávislé.
6. **Logika je v nástroji, nie v návode.** Skill je len postup pre agenta; kontroly robí `wiki check`.

## Prečo
- Meranie: agent s obmedzeným čítaním odpovedal úplne, keď bol fakt v krátkej samostatnej odrážke hore na stránke, a neúplne, keď bol v dlhom odseku alebo len v denníku.
- Skutočné zlyhania neboli chyby čítania, ale neoverené tvrdenia agenta zapísané ako fakt. Preto polia `review`, `verified` a `not_verified`.
- Kontrola, ktorá závisí od dátumu alebo od histórie gitu, padá sama od seba. Preto sú generované súbory čistou funkciou obsahu.

## Čo zámerne nie je
Súbor na každú úlohu, vektorová databáza, tvrdé limity slov, kontrola „fakt bez značky“, hľadanie podobných otázok regexom.

## Odchýlky v0.1 od návrhu
- Stará hodnota po oprave nejde do sekcie *História* na stránke; drží ju git a telo commitu. Téma tak ostáva čistým stavom.
- Sekcia *V skratke* je povinná až od 300 slov tela.
- Stráž repa delí vzory na blokujúce a upozorňujúce, lebo samotné `../` je v kóde bežné.
- `wiki find` hľadá dlhšie tvary podľa kmeňa (bez koncovej samohlásky), aby našiel skloňované mená.

## Skúška na prázdnom projekte (2026-12-15)
Dvaja čistí agenti postupne spracovali dva vymyslené zdroje len podľa `CLAUDE.md`, `SCHEMA.md` a nápovede nástroja. Druhý zdroj prvý na troch miestach menil. Obaja skončili s čistým `wiki check`; druhý prepísal stav, nahradil rozhodnutie a uzavrel otázku aj úlohy, bez toho, aby stará hodnota ostala na stránke ako platná.

Z ich pripomienok vzniklo vo verziách 0.1.1 a 0.1.2:
- termín úlohy (`due`), kto otázku zháňa (`owner`), navrhovateľ rozhodnutia (`proposed_by`), `wiki id <prefix>` pre úlohy,
- kontrola e-mailov a telefónov aj v `raw/` a pravidlo, že snímka zakázané údaje vynecháva,
- varovanie o počte súborov počíta len upravené existujúce stránky,
- pravidlá: otázka namiesto úlohy „zistiť“, kedy úlohu prepísať a kedy založiť novú, sprostredkované overenie je tvrdenie, pri ingeste prejsť otvorené položky.

Nezapracované: upozornenie na termín v názve úlohy bez `due`; pole `role` v `people.yaml` môže niesť neoverené tvrdenie.

## Nezávislá recenzia verzie 0.1.2 (2026-12-15)
Recenzent našiel štyri kritické a štyri stredné chyby a päť drobností; každú reprodukoval vlastný červený test (17 testov) a opravy sú vo verzii 0.1.3:
- `wiki build` už neprepíše register, v ktorom má položka akúkoľvek chybu poľa alebo dvakrát ten istý kľúč. Predtým chybnú hodnotu ticho zmazal a `wiki check` potom nič nehlásil.
- `wiki init --email` pridá doménu autora medzi povolené a skončí chybou, keď sa prvý commit nepodarí; názov projektu a repa sa do `wiki.yaml` zapisuje bezpečne.
- Pri nečitateľnej konfigurácii gitu funguje `drift` a `recent`; nasadenie hookov a kontrola autora sa zastavia, namiesto aby prešli.
- `wiki check --changed` skrýva len nálezy viazané na jednu stránku; cesty s diakritikou sa čítajú správne.
- Stráž repa blokuje aj `CLAUDE.md` obálky, generované súbory a `views/`, a autora berie z `git var`.
- Chybný `wiki.yaml` sa hlási ako nález, nástroj na ňom nepadá. `recent` číta celú históriu, `drift` hlási cestu, ktorá v repe nie je, `find` pozná skloňovaný alias a nepridáva krstné mená.
- Brief sa do rozpočtu slov zmestí vždy, lebo skracuje najdlhší zoznam.

Neprijaté: blokovať `../CLAUDE.md` (repo môže mať vlastný `CLAUDE.md` a odkaz naň z podpriečinka je v poriadku; ostáva ako upozornenie) a blokovať frázu „podľa našej wiki“ (závisí od jazyka; dá sa doplniť v `guard.block` projektu).

## Druhé kolo recenzie, nad verziou 0.1.3 (2026-12-15)
Verdikt recenzenta: verzia je použiteľná a migráciu prvého projektu neblokuje. Zostalo päť drobností; štyri reprodukoval červený test, piatu spustenie testov s rozbitou konfiguráciou gitu. Všetky sú opravené vo verzii 0.1.4:
- `wiki drift` rozumie vzoru v `code.paths` (`tools/*.py`). Číta ho rovnako ako `git diff`, teda `*` prejde aj cez lomku. Predtým vzor hlásil ako cestu, ktorá v repe nie je.
- `wiki find` pozná pády štvorpísmenových mien na -a a -o (Béla, Sára, Jano). Kmeň má tri písmená, preto sa k nemu berú len pádové koncovky, inak by Kata našla aj katalóg. Platí len pre ľudí; pojmy a systémy sa hľadajú ako doteraz.
- Cesta v registri ani v hlavičke stránky nesmie obsahovať `..`. Predtým `sources: [sources/../wiki.yaml]` prešlo, lebo sa kontroloval len začiatok cesty a existencia súboru. To isté platí pre `raw:` v zdroji, ktoré navyše musí začínať `raw/` (vlastný doplnok).
- Otvorená otázka, ktorá má blokovať už uzavretú úlohu, otázku alebo bránu, dostane upozornenie `blocks-closed`.
- Testy si vypínajú globálnu konfiguráciu gitu, takže nezávisia od stroja, na ktorom bežia.

Známe obmedzenia, ktoré ostávajú: trojpísmenové mená (Eva, Iva) sa podľa pádu nerozpoznajú, treba ich hľadať v základnom tvare alebo cez slug; krátke meno na -o nájde aj ženské meno s rovnakým kmeňom (Jano a Jana).

## Prvé použitie na existujúcej wiki (2026-12-15, verzia 0.1.5)
Pri presune úloh a otázok prvého projektu sa ukázalo, že väzba „otázka drží úlohu“ sa dala zapísať na dvoch miestach: v `blocks` otázky aj v `blocked_by` úlohy. Nezávislý prechod našiel 16 väzieb zapísaných len na jednej strane. Od 0.1.5 sa píše len pri otázke; `wiki tasks`, brief a tracker ju pri úlohe ukážu samy a otázka v `blocked_by` dostane upozornenie `blocked-by-question`.

## Verzia 0.1.6
Prvé použitie na veľkej existujúcej wiki ukázalo päť medzier:
- **Hodnota odrezaná mriežkou.** YAML číta ` #` ako začiatok komentára, takže `title: D-029 PR #22 sa dokončí` dalo len `D-029 PR` a `wiki build` by skrátenú hodnotu zapísal späť do registra. `wiki check` to hlási ako chybu `hash-comment` (súbor, riadok, kľúč) v registri aj v hlavičke stránky a `wiki build` taký register neprepíše. Mriežka v úvodzovkách, v bloku a v URL s kotvou nevadí.
- **`wiki questions -v` a viac ID.** Agenti volali prepínače, ktoré existovali len pri úlohách. `-v` ukáže aj zdroje otázky; `--id` pri úlohách aj otázkach prijme viac hodnôt aj zoznam s čiarkou a ID bez výsledku vypíše.
- **Brief a otázky, ktoré držia úlohy brány.** Riadok brány písal len otázky, ktoré ju držia priamo, a čitateľ z nuly vyvodil, že bránu nič nedrží. Teraz uvádza zvlášť počet priamo a cez jej otvorené úlohy; každá otázka sa ráta raz.
- **Vyhodnotenie invariantov.** `wiki invariants` vypíše otázky pre čistého agenta bez kmeňov slov a `--grade` jeho odpovede vyhodnotí (bez ohľadu na veľkosť písmen a diakritiku). Výsledok s dátumom a commitom ide do `checks/last-audit.yaml`, od ktorého sa pri ďalšom audite hľadajú zmenené témy.
- **Skilly.** Kit dodáva `wiki-ingest`, `wiki-check` a `wiki-audit`; sú to len postupy s príkazmi, pravidlá ostávajú v `SCHEMA.md` a kontroly v nástroji (bod 6 rozhodnutia). `wiki init` a `wiki upgrade` ich kopírujú do `.claude/skills/`. Keď to sandbox agenta nedovolí, vypíšu príkaz pre vlastníka, lebo zápis do tohto priečinka je vedome vyhradený človeku.

Po nezávislej recenzii (2026-12-15) sa vo verzii 0.1.6 ešte zmenilo:
- **Mriežka hneď za dvojbodkou.** `note: #22 je hotové` YAML načíta ako prázdnu hodnotu, takže `wiki build` poznámku ticho zmazal. Pravidlo je teraz jednotné: v registri je chybou každý komentár, ktorý nestojí na vlastnom riadku (za holou hodnotou, za `:`, za hodnotou v úvodzovkách, za `]` a za značkou bloku `|`), lebo kanonický zápis by ho zahodil. V hlavičke stránky je chybou, keď YAML odrezal hodnotu (aj `title: PR #`); komentár za hodnotou v úvodzovkách tam ostáva, stránku nik neprepisuje. Komentár na vlastnom riadku ostáva dovolený tam, kde bol.
- **Kmeň od začiatku slova.** `--grade` hľadal kmeň kdekoľvek v slove, takže zakázané `ano` našlo „odporúčanom“ a povinné `nie` splnilo „riešenie“. Kmeň sa teraz zhoduje len od začiatku slova; prázdny kmeň je chyba invariantu a odpoveď odrezaná mriežkou chyba vstupu.
- **Commit predošlého auditu.** `--grade` prepisoval v `last-audit.yaml` jediný `commit`, a skill `wiki-audit` potom hľadal zmenené témy od commitu, ktorý práve sám zapísal. Súbor má teraz aj `previous_commit`: pri prvom vyhodnotení v nový deň je to `commit` doterajšieho súboru, ďalšie vyhodnotenie v ten istý deň ho prevezme (patrí k tomu istému auditu). Starý tvar bez tohto poľa ostáva platný.
- **Drobnosti.** `--id` bez ID je chyba namiesto prázdneho výpisu; `upgrade` vypíše skill, ktorý prepísal, lebo sa líšil od kitu.

Po druhom kole recenzie (2026-12-15):
- **Upgrade v jednom kroku.** `upgrade` spúšťa nástroj projektu, teda starý kód, a ten o novom kroku (skilly) nevedel; projekt na 0.1.5 ich po upgrade nemal a nič to nehlásilo. Starý nástroj teraz len skopíruje nový a zvyšok dokončí nová verzia ako `upgrade --finish`, takže ďalšie verzie môžu pridávať kroky bez dvojitého spúšťania; každá verzia musí `--finish` poznať. Nástroj 0.1.5 sa zmeniť nedá, preto `check` upozorní (`skills`), keď skill z kitu chýba alebo sa líši; kto skilly nechce, vypne to `skills: false`.
- **Komentár za kľúčom s vnorenou hodnotou.** `code: # …` a pod ním `paths:` hlásil `check` ako odrezanú hodnotu, hoci YAML načíta všetko. V hlavičke stránky to nie je nález; v registri ostáva chybou, lebo kanonický zápis by komentár zahodil, a správa radí presunúť ho do hlavičky súboru alebo zmazať. Rada pri komentári za hodnotou ponúka okrem úvodzoviek aj túto možnosť, lebo `priority: 2` v úvodzovkách by zmenilo typ.
- **Invarianty a mriežka.** `checks/invariants.yaml` sa kontroluje rovnako ako hlavička stránky; odrezaná otázka či kmeň je chyba v `check` aj v `wiki invariants`.
- **Drobnosti.** Kontrola mriežky je opäť lineárna; hodnota cez zlom riadku iný ako `\n` (`\x85`, `\u2028`) sa kontroluje tiež; prepisovaný skill sa odloží ako `SKILL.md.orig`; `--grade` upozorní na rozbitý `last-audit.yaml` a dátum pred dátumom v súbore berie ako ten istý audit.

## Verzia 0.1.7
Vlastník vedie viac projektov a chystá sa na rozhovory s ľuďmi, ktorí sú vo viacerých z nich. Druhá ručne vedená wiki sa nedala prevziať a hooky v sandboxe agenta končili tracebackom.
- **Prevzatie existujúcej wiki (`wiki init --adopt`).** `init` odmietal priečinok s `wiki/` či `CLAUDE.md` a odkazoval na `upgrade`, ktorý ale potrebuje `wiki/wiki.yaml`. `--adopt` doplní, čo chýba, a žiadny existujúci súbor neprepíše ani nezmaže: kolíziu zapíše vedľa ako `<súbor>.kit`, do `.gitignore` len doplní riadky. Nerobí commit, build ani hooky, lebo staré stránky ešte nemajú nový tvar; poradie prenosu je v skille `wiki-init`. `wiki check` nad prevzatou wiki nepadá ani na stránke v inom kódovaní či bez práva čítania.
- **Org vrstva.** Priečinok mimo projektov s `org.yaml` (zoznam projektov), registrami ľudí a systémov a `policies/`; zakladá ho `wiki init-org`, projekt sa naň odkáže `org:` vo `wiki/wiki.yaml`. Slug z nej platí v projekte, meno a aliasy z nej používa `find` aj `agenda`. Rozhodnutia:
  - nástroj org vrstvu len číta: žiadny kanonický zápis, generovaný prehľad ani hooky, ľudí z projektov do nej nepresúva; zápis je vedomý krok agenta alebo vlastníka;
  - chyba v org vrstve je v projekte upozornenie `org`, nie chyba, a nesmie zablokovať commit projektu. Preto vypne len to, čoho sa týka: problém v `org.yaml` len zoznam projektov, chyba jedného registra nie druhý, chybná položka len seba. Slug, ktorý projekt nepozná, je chyba `unknown-slug` len vtedy, keď ho nepozná ani prečítaný register ľudí org vrstvy; keď sa register nedal použiť celý alebo má položka slugu chybu, je to upozornenie `org-unknown-slug` (prvá verzia v takom prípade vypla celú vrstvu a zablokovala commit v každom projekte s `org:`). Hodnota bez tvaru slugu je chyba `unknown-slug` vždy, lebo v žiadnom registri byť nemôže. Hook `pre-commit` (`check --quiet`) pri upozornení `org` alebo `org-unknown-slug` vypíše jeden súhrnný riadok (koľko slugov sa neoverilo a prečo), aby sa vypnuté overenie pri commite neskrylo;
  - chybou je len `org-conflict` (ten istý slug, iné meno), lebo by tvrdil o osobe dve veci; meno či alias osoby pod iným slugom je upozornenie `org-duplicate`, agenda by ju pod jedným slugom nenašla;
  - citlivé údaje sa v org vrstve hľadajú tými istými pravidlami ako v projekte, nález je upozornenie `org`;
  - org vrstva nepatrí do `SCHEMA.md` (rozpočet úvodného čítania); opisuje ju `README.md` a riadok v šablóne `CLAUDE.md`.
- **`wiki agenda <slug>`.** Pred rozhovorom: čo človek dlží, čo naňho čaká, s čím spolupracuje a čo zháňa, naprieč projektmi z `org.yaml`. Len číta. Projekt, ktorý sa nedá prečítať (chýba, sandbox, rozbitý register, staršia schéma), vypíše ako `nedostupné` a agendu nezhodí. Aktuálny projekt, ktorý v `org.yaml` chýba, prečíta tiež; nečitateľná org vrstva zúži agendu na aktuálny projekt (s `--org` je to chyba).
- **Skilly `wiki-agenda` a `wiki-init`** v rovnakom tvare ako doterajšie: len postup s príkazmi.
- **Hooky bez práva zápisu.** `wiki hooks` a `wiki guard-repo --install` pri zamietnutom zápise do `.git/hooks` vypíšu jednu vetu a presný príkaz pre vlastníka a skončia kódom 1, rovnako ako inštalácia skillov.

## Verzia 0.1.8
Zvyšky z recenzie 0.1.7 a pravidlo, ktoré projekty mali len vo vlastnom `CLAUDE.md`.
- **`upgrade --kit` mení aj `kit:`.** Nástroj sa preniesol z iného kitu, ale `kit:` vo `wiki/wiki.yaml` ostal na starom. `check` potom porovnával skilly so starým kitom (falošné `skills`) a radil `upgrade`, ktorý projekt potichu vrátil na starú verziu. `kit:` teraz zapíše `upgrade --finish`, teda už nová verzia, aby to platilo aj pri prechode zo starších nástrojov. Pri návrate na nižšiu verziu `--finish` beží v nástroji 0.1.7 alebo staršom, ktorý `kit:` nezapisuje; preto ho po dokončení zapíše aj nástroj, ktorý upgrade spustil; riadok sa mení len v hodnote, komentár a ostatné riadky ostanú.
- **Nižšia verzia len výslovne.** Upgrade, ktorý by verziu nástroja znížil, odmietne s jednou vetou a kódom 1; prejde s `--allow-downgrade`. Rovnaká verzia prejde ako doteraz. Kontrolu robí nástroj projektu, preto chráni až projekty s nástrojom 0.1.8.
- **Zvyšok kopírovania.** Proces zabitý počas kopírovania nástroja nechal `tools/wiki.tmp-*`, ktorý by ďalší `git add -A` commitol. Šablóna `.gitignore` ho ignoruje, `init --adopt` a `upgrade` riadok doplnia (len pridávajú) a `init` aj `upgrade` staré zvyšky pred kopírovaním zmažú. Zmaže ich aj `upgrade --finish`, lebo pri prvom upgrade z 0.1.7 kopíruje ešte starý nástroj, ktorý o nich nevie.
- **Zlyhané kopírovanie bez tracebacku.** `init` a `upgrade` vypíšu jednu vetu a skončia kódom 1. `init` dokončí všetko ostatné okrem commitu a vypíše príkaz `<kit>/tool/wiki --root <cesta> upgrade` s prvým commitom: `init` znova nejde (priečinok už má `wiki/wiki.yaml`) a projekt nemá vlastný nástroj, cez ktorý by šiel `upgrade`. Ostatné vety výpisu (napr. odkiaľ je e-mail autora) idú pod príkaz. Starý nástroj sa pri výmene najprv presunie do dočasného priečinka a zmaže sa až po nej; zlyhaná výmena ho vráti na miesto.
- **Chýbajúci register.** `tasks` a `questions` nad chýbajúcim registrom vypisovali „0 otázok“, hoci `check` hlási chybu a agenda projekt označí ako nedostupný. Teraz je to chyba s kódom 2 ako pri nenačítateľnom registri; archív chýbať smie. Súbor bez práva čítania sa hlási ako právo, nie ako zlé kódovanie.
- **Tvar slova za číslom** z jednej funkcie (`plural`), nie z podmienok rozptýlených po kóde. Štítok `wiki check: chýb N, upozornení M` ostáva, číslo v ňom nestojí pred podstatným menom.
- **`init` bez `--email`** berie `git config user.email` platný pre cieľ (po `git init`, takže aj podmienené nastavenie podľa cesty). Bez e-mailu sa veta o autorovi do `CLAUDE.md` nezapíše, namiesto prázdnych backtickov; výpis povie, že sa autor nekontroluje.
- **URL externého zdroja** je pole `url` vo vzore stránky zdroja a krok 2 skillu `wiki-ingest`; `check` hlavičku s ním aj bez neho prijme. Do `SCHEMA.md` nejde, lebo úvodné čítanie projektov je na hranici rozpočtu.

## Verzia 0.1.9
Audit pred zverejnením kitu (testy, koncept, chyby a výkon, pripravenosť repa). Rozhodnutia:
- **YAML je prísny všade, kde ho wiki číta.** Dvakrát uvedený kľúč a kotvy či aliasy sú chyba s riadkom. Tichá posledná hodnota schovala preklep; alias by kanonický zápis rozbalil a register by sa pri `build` zmenil sám.
- **Stráž zlyháva bezpečne.** Hook v klone repa tímu commit zastaví pri chybnom vzore a pri zlyhanom `git diff`, `awk` či `grep`; súbor, ktorý nie je UTF-8, `awk` (spustený s `LC_ALL=C`) už nezhodí, takže neskryje únik v ďalších súboroch. Prepustiť citlivý údaj je horšie než zastaviť commit vetou. Verzia hooku je 3; `upgrade` hooky v klonoch nemení, nasadí ich `guard-repo <klon> --install`.
- **Nečitateľný súbor je nález `unreadable`.** Upozornenie, keď sa nič nestratilo, chyba, keď kvôli nemu niečo ostalo neoverené (citlivé údaje, invarianty, `wiki/checks/last-audit.yaml`).
- **`check --staged` prehľadáva citlivé údaje aj v indexe**, lebo commit nesie obsah indexu, nie disku; pracovný strom kontroluje ďalej a štruktúrne kontroly posudzujú len ten.
- **`unknown-person` a `topic-code` sú upozornenia, nie chyby.** Rozhodnutie s menom namiesto slugu je platné, len ho `wiki agenda` nikomu neukáže; zlý tvar `code` je chyba `frontmatter` ako doteraz, `topic-code` pokrýva len hodnoty, ktoré ňou prejdú a `wiki drift` ich aj tak neoverí (`code: {}`, `paths` či `verified_at` len z medzier, `verified_at` začínajúce `-`). Predikát pre `topic-code` je ten istý ako v `drift`.
- **Zápis súborov je atómový** (dočasný súbor a `os.replace`); pri archivácii sa najprv zapíše cieľ, aby prerušenie položku zdvojilo, nie stratilo.
- **Bez nových závislostí.** PyYAML ostáva pribalený (`tool/vendor`), Python 3.9 ostáva minimum; CI beží na Linuxe a macOS s 3.9 a 3.12.
- **Testy** sú rozdelené podľa oblastí so spoločným `support.py`; staršie kity (0.1.5–0.1.7) sú fixtures namiesto `git archive`, takže testy nezávisia od histórie repa. Kontraktové testy overujú, že dokumentované príkazy, prepínače a kódy nálezov existujú.

## Verzia 0.1.14
Pri nových projektoch sa tie isté otázky pre zákazníka, Legal a IT skladali zakaždým odznova a podklady mohli obsahovať reálne údaje. Pribudol skill `wiki-intake`. Rozhodnutia:
- **Kontrola dát beží pred otvorením súboru.** Keď agent súbor prečíta, údaje už sú v jeho kontexte. Preto je to skript (`kontrola_dat.py`), nie pokyn „pozri sa, či tam nie sú mená“.
- **Skript vypisuje len druhy a počty,** nikdy hodnoty ani ich časť, lebo jeho výpis číta agent. Podozrivý súbor posúdi vlastník podľa `podozrenie.md`.
- **E-maily, telefóny a kódovanie číta `sensitive.py`,** ten istý modul ako `check`. Vlastné výrazy skriptu boli horšie: zamieňali `chart.js@4.4.0` za e-mail a na dlhom texte bez medzier sa zasekli. Tajomstvá, mená, tabuľky a záznamy ostávajú v skille: `check` ich nehľadá a v commite by brzdili.
- **Bez nálezu nie je „vymyslené“.** Mená v súvislom texte sa spoľahlivo spoznať nedajú, preto podklady otvára až výslovné potvrdenie človeka, nie výsledok skriptu. Potvrdenie platí pre odtlačok obsahu, inak by sa vzťahovalo aj na neskôr vymenený súbor.
- **Štyri kódy, nie dva.** Súbor, ktorý sa prezrel len sčasti (obrázok v tabuľke, poškodený archív, preskočený priečinok), nesmie vyzerať ako čistý ani ako podozrivý; má kód 3. Pád skriptu je kód 2, nie 1.
- **Vzor vo formulári je „over“, nie podozrenie** (`name@company.com`, `+421 900 000 000`, `demo1234`). Podozrenie smie zrušiť len vlastník; keby ho vyvolal každý prihlasovací formulár, začal by ho odklikávať.
- **Zoznamy a postup pri podozrení sú vo vedľajších súboroch skillu** (`zakaznik.md`, `interne.md`, `prototyp.md`, `podozrenie.md`): `SKILL.md` má limit 450 slov a súbor sa číta, až keď ho postup potrebuje.
- **Všeobecné je v kite, firemné v org vrstve** (`policies/`). Kit je spoločný pre všetkých; mená, adresáti a cesty jednej firmy do neho nepatria. Pri rozpore má prednosť org vrstva.
- **Schéma registrov sa nemení.** Otázky, úlohy a brány na príjem projektu stačia; stav príjmu by bol druhá kópia toho istého.

## Verzia 0.1.13
Projekt mal sledovaný kód aj priamo v repe wiki a originály zdrojov v `docs/`, kde majú ostať. Rozhodnutia:
- **`repos` je zoznam v konfigurácii**, nie voľná cesta v hlavičke témy: preklep v `code.repo` sa ohlási, aj keď klon na stroji nie je. `repo` ostáva predvolené, takže doterajšie hlavičky aj výstup `drift` platia bez zmeny.
- **Tvar `code` číta jedna funkcia pre `check` aj `drift`** (`_code_spec`), súlad s konfiguráciou druhá (`code_targets`). Neznámy kľúč je chyba: `{rep: sluzba}` by sa inak potichu overil proti predvolenému repu.
- **`.` platí len pre projekt, ktorý je koreňom git repozitára.** Podpriečinok väčšieho repa by miešal cesty projektu a repa a nik ho nepotrebuje.
- **`raw_dirs` je výslovný zoznam**, nie „čokoľvek v projekte“: určuje, kde sa hľadajú e-maily a telefóny.
- **Cesty z gitu sa v `--staged` porovnávajú v NFC a bez ohľadu na veľkosť písmen,** v `raw/` a `wiki/` rovnako ako v `raw_dirs`: index na macOS môže mať priečinok zapísaný inak než disk a presné porovnanie by únik prepustilo. Platí to aj na disku, kde je `Raw/` naozaj iný priečinok: u kolegu na macOS to bude `raw/` a únik sa nevráti. Nález z indexu dostane cestu z disku, aby platil baseline, len keď disk obe cesty nerozlišuje a v indexe je jediný taký záznam; inak ostane pod cestou z indexu, lebo dvojité hlásenie je menšie zlo než skrytý únik. Pole `raw:` ostáva presné, taký odkaz by inde nikam neviedol.
- **Obsah z indexu sa preskočí, len keď je rovnaký ako na disku a sken disku na ten súbor naozaj narazil.** Samotná zhoda nestačí: za symlinkom na priečinok sa súbor otvorí, ale sken doň nevojde.
- **Cieľ symlinku je obsah commitu,** preto sa prehľadá, aj keď symlink stojí namiesto celého `raw/`; cesta cloudového priečinka nesie adresu účtu. Názvy súborov sa neprehľadávajú.
- **Kde je projekt v podpriečinku väčšieho repa, sa neháda z názvov** (`RepoPlace`): s GIT_DIR, ktoré git nastaví hooku vo worktree či pri oddelenom git priečinku, by git za koreň vzal priečinok projektu a každá cesta by vypadla z rozsahu skenu. Koreň je priečinok, ktorého `.git` je práve GIT_DIR, inak jediný, od ktorého git aspoň jeden súbor z indexu pozná ako nezmenený (`git diff-files`). Index si pamätá číslo súboru na disku (inode), preto nevyhrá ani kópia s rovnakými názvami a obsahom; počítanie názvov, ktoré na disku sú, ju rozlíšiť nevedelo. Presunutý súbor si inode nechá, preto koreň neurčí, keď od neho chýba súbor projektu, ktorý od iného priečinka na disku je. Keď sa to zistiť nedá, commit sa zastaví a hláška poradí riadok do hooku.
- **`immutable` v `raw_dirs` platí len pre odkazované súbory**, lebo `docs/` obsahuje aj živé dokumenty. Odkazy sa čítajú zo stránok v `HEAD`: originál sa smie upraviť v tom istom commite, v ktorom vzniká jeho stránka.
- **Chyby `raw_dirs` majú vlastný kód `raw-dirs`**, ktorý baseline neskryje; skrytá chyba by vypla sken priečinka bez stopy. Známy limit: preklep v samotnom kľúči (`raw_dir`) je bežná chyba `config` a tú baseline skryť vie.
- **`must_contain` ostáva „všetky“**, opravil sa komentár v šablóne, nie kód.

## Verzia 0.1.12
Architektonická review nad 0.1.11 a opravy chýb, ktoré našla. Rozhodnutia:
- **Veľké refaktory sa nerobia.** Päť kandidátov dostalo nezávislý verdikt a každý skončil malým rezom: pravidlá sa medzi príkazmi líšia zámerne a spoločný modul by mal toľko prepínačov, koľko ušetrí riadkov. Dôvody a čo by verdikt zmenilo, sú v `BACKLOG.md`.
- **Či sa dá spustiť `build`, vie jedna funkcia** (`require_buildable`); pýta sa jej `build` aj `check`. `check` predtým radil build, ktorý odmietol. Nález ostáva chybou, mení sa len rada, inak by hook commit pustil.
- **`tasks --all` a `questions --all` nad strateným archívom odmietnu** (kód 2) ako `id`: „0 úloh“ by klamalo. Archív, ktorý ešte nevznikol, je v poriadku. V `check` ostáva strata upozornením. `find --all` len upozorní, zvyšok wiki prehľadal.
- **Org vrstva má tie isté prípony ako projekt** z jedného miesta (`sensitive.scannable`); vlastný zoznam zaostal, keď sa v 0.1.10 rozšíril projektový. `unscanned` za ňu je samostatné upozornenie s vlastným kódom, nie `org`: PDF v org vrstve nemá pripomínať hook pri každom commite.
- **`guard.trailers` sú vzory pre grep** a hook wiki sa im prispôsobuje: triedy POSIX preloží a hľadá po riadkoch. Neznáma či neuzavretá trieda, trieda na kraji rozsahu, trieda mimo zátvorky a lomka ako v Pythone (`[\s]`) sú chyba konfigurácie, nie vzor, ktorý nikdy neplatí alebo ho hook a stráž čítajú inak.
- **`org-duplicate` porovnáva celé mená a aliasy bez diakritiky, nie priezviská.** Dvaja Novákovci nie sú jedna osoba.

## Verzia 0.1.11
Opravy z prvého behu CI a z prvého upgradu projektov na 0.1.10. Rozhodnutia:
- **V kóde sa zátvorky neoznačujú.** Lomka pred `[` má zabrániť odkazu z textu otázky či nadpisu; v kóde (`` `errors[].input` ``) odkaz nevznikne a lomka by sa zobrazila. Čo je kód, určuje tá istá funkcia ako pri kontrole odkazov.
- **Testy lineárneho času merajú pomer, nie sekundy.** Pevný limit na pomalom CI padal a na rýchlom stroji schoval kvadratické čítanie riadku s množstvom `<!--`. Test porovná čas pre vstup a jeho osminu.
- **Testy si meno autora commitu nastavujú samy**, lebo na čistom Linuxe žiadne nie je. Python 3.9 v CI beží na `ubuntu-24.04`, novšie Ubuntu ho v `setup-python` nemá.

## Verzia 0.1.10
Druhý audit: kde kontrola mlčala, hoci niečo neoverila, a kde pokazila cudziu prácu. Rozhodnutia:
- **Stráž kontroluje obsah aj pri pushi.** `pre-push` doteraz videl len autora a správy, takže commit z klonu bez hooku či po `rebase` obsah nikto neoveril. Verzia 4 číta pridané riadky, názvy súborov a značky odchádzajúcich commitov. Commity, ktoré na tom istom vzdialenom repozitári už sú, neráta: kolegu za cudzí obsah zastaviť nemá. Pri neúplnom výstupe gitu push zastaví, lebo „bez nálezu“ smie povedať len po prečítaní všetkého. `upgrade` hooky v klonoch ani teraz nemení (o klonoch nevie); nasadí ich `guard-repo <klon> --install`.
- **Merge:** ráta sa len riadok nový oproti všetkým rodičom. Inak by merge zastavil za obsah, ktorý v repe už je, a ľudia by stráž obchádzali.
- **Hooky len do vlastného repa.** `git rev-parse` v podpriečinku nájde repo nad ním a stráž by strážila niečo iné. Preto `guard-repo` a `hooks` chcú koreň repozitára a neradia `--force`.
- **Pred výmenou hooku záloha `.orig`,** keď sa nedá dokázať, že je nezmenený z kitu. Stráž má na to v hlavičke súčet, vlastné hooky sa porovnávajú so známymi textami. Stráž do verzie 3 súčet nemá, preto zálohu dostane vždy: zbytočný súbor je lacnejší než stratená úprava.
- **Telefón sa hľadá v tvaroch, ktoré ľudia píšu,** aj bez popisu, keď ide o slovenský mobil alebo medzinárodné číslo. Pevnú linku bez popisu od sumy, dátumu či čísla dokladu spoľahlivo odlíšiť nejde, preto sa nehľadá. Samostatné 10-miestne číslo od `09` sa za telefón berie: falošný nález sa povolí, únik sa nevráti.
- **Čo sa prehľadať nedá, sa povie.** `unscanned` je jedno súhrnné upozornenie, nie nález na súbor ani chyba: PDF v `raw/` je bežné a commit nesmie blokovať, ale nula nálezov nemá vyzerať ako overené. `outbox/` a `CLAUDE.md` ostávajú mimo rozsahu.
- **Baseline skrýva len to, s čím sa dá žiť.** Zastarané prehľady a nekanonický register opraví `wiki build`; `staged`, `unreadable` a `unscanned` hovoria, že kontrola niečo nevidela. Do baseline sa preto nezapíšu a staré kľúče v ňom sa ignorujú.
- **Chýbajúci register nie je prázdny.** `build` by ho založil prázdny a stratu zakryl. Preto odmietne všetko zapísať a poradí obnovu z gitu; archív, ktorý chýba oproti poslednému commitu, odmietne rovnako (nový len s dnešnými položkami by stratu zakryl) a `id` tiež, lebo by dal použité ID druhýkrát. V `check` je to upozornenie. Obsah generovaných súborov od gitu nezávisí, posledný commit rozhodne len o tom, či `build` zapisuje.
- **Preklep je chyba, nie ticho.** Neznámy kľúč vo `wiki.yaml` nástroj potichu ignoroval, takže nastavenie neplatilo (`scan_rav: false`), filter s neznámym slugom vypísal „0 úloh“. Prvé je chyba `config`, druhé končí kódom 2 s návrhom. Keď sa register ľudí nedá prečítať, nástroj netvrdí, že osoba neexistuje.
- **`immutable` a `unknown-dir` sú upozornenia.** Uložený zdroj sa smie zmeniť, keď treba vynechať citlivý údaj; hook na to upozorní jedným riadkom. Stránka mimo známych priečinkov môže byť zo starej wiki, len ju `catalog.md` neuvedie.
- **Kotvy ako na GitHube** vrátane `_`, nadpisov podčiarknutých `===` a `<a id>`. Vlastné pravidlo prijalo odkazy, ktoré na GitHube nefungovali.
- **`init` commituje len to, čo zapísal,** a cez symlink mimo projektu nezapisuje ani `init`, ani `upgrade`. `git add -A` v neprázdnom priečinku bral do prvého commitu cudzie súbory.
- **Verejná pošta sa medzi povolené domény nepridá.** `gmail.com` by povolil adresu ktoréhokoľvek klienta; adresu autora pozná `check` z `commit_email`. Existujúci `wiki.yaml` sa nemení, je to nastavenie projektu.
- **Archív sa číta, až keď ho príkaz potrebuje,** a text registra sa skenuje raz. Archív len rastie a bežný výpis ho nepotrebuje. `check`, `build` a `id` ho čítajú vždy, takže jeho chyba sa nestratí. Nálezy sa nemenia, overujú to náhodné texty v teste.
- **CI** púšťa `ruff` v pevnej verzii a akcie sú pripnuté na SHA, aby výsledok nezmenila cudzia nová verzia.

Známe obmedzenia sú v `README.md` (*Čo v0.1 nemá*).
