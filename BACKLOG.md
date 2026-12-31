# Backlog kitu

Čo treba opraviť alebo zvážiť. Hotová položka sa zmaže v commite, ktorý ju vyrieši; čo sa zmenilo, hovorí `README.md` a `decisions/K-001-wiki-v2.md`. Zamietnutá ostane dole aj s dôvodom, aby ju ďalšia review nenavrhla znova.

Pôvod: architektonická review 2026-12-28 nad 0.1.11 (`505498f`). Chyby B-1 až B-8 z nej opravuje 0.1.12. B-10 až B-25 a R-6 našla review 0.1.13 (2026-12-29); čo z nich chýba, je opravené ešte v 0.1.13.

## Otvorené
Nič.

## Zamietnuté
| Kandidát | Prečo nie | Čo by to zmenilo |
|---|---|---|
| Modul „zdravie registra“ | `Register` už stav dáva; príkazy naň reagujú zámerne rôzne, spoločný výsledok by vrátil všetky polia späť. Zdieľa sa len `require_buildable` a `lost_archives` | piaty príkaz, ktorý potrebuje všetky stavy (`wiki doctor`, výstup JSON), alebo ďalšia chyba tohto druhu |
| Modul „sken citlivých údajov“ | hľadanie, povolené hodnoty aj maskovanie sú už raz, v `Checker.sensitive_text`; projekt, index a org vrstva sa líšia pravidlami | štvrtý zdroj (`outbox/`, správy commitov) alebo druhý volajúci `phones` a `emails`. Ten pribudol v 0.1.14 (`kontrola_dat.py` v skille `wiki-intake`); verdikt ostáva: skill nemá povolené hodnoty ani maskovanie, vypisuje len počty, takže spoločné je len samotné hľadanie a to v `sensitive.py` už je. Zmenil by to tretí volajúci |
| Jeden plán prenosu súborov kitu | `init`, `--adopt`, `upgrade` a skilly majú pre ten istý stav súboru rôzne pravidlá; plán by mal asi päť prepínačov | `--dry-run`, štvrtý režim, alebo zjednotenie pravidiel |
| Modul „ľudia“ | `match_people` a `similar` sú už spoločné, `find` hľadá zámerne širšie; bol by to len presun | tretí príkaz, ktorý potrebuje zhodu, nejednoznačnosť aj návrhy |
| Štruktúrované chyby registra | každá chyba blokuje prepis, druh chyby nik nepotrebuje; ohrozilo by kľúče v baseline | chyba, ktorá prepis neblokuje, alebo výstup JSON |
| Presunúť `init-org` k `init` do `scaffold` (R-5) | kostra org vrstvy by bola inde než kód, ktorý jej tvar číta, a `scaffold` by závisel od `org`; spoločná bola len kontrola e-mailu a tá je v `util` | `init-org`, ktorý kopíruje šablónu alebo nástroj z kitu |
| Rozdeliť `hooks`, presunúť `drift` či editor `wiki.yaml` | len presun, rozhranie sa nezmenší | |
| Zlúčiť nálezy z disku a z indexu podľa cesty bez ohľadu na veľkosť písmen | na disku, ktorý ju rozlišuje, by baseline jedného súboru skryla rovnaký údaj v inom; dvojité hlásenie je menšie zlo. Zlúčia sa len vtedy, keď disk obe cesty nerozlišuje (`Checker._walked_paths`) | |
| Ďalej spresňovať `RepoPlace._moved` (repo bez `.git` v koreni, koreň sa zisťuje zo súborov na disku) | prísnejšie pravidlo zastaví viac čistých commitov, voľnejšie prepustí viac únikov. Ostáva: únik prejde, keď v koreni neostal ani jeden nezmenený sledovaný súbor, niektorý z nich je presunutý do projektu (alebo z neho o úroveň vyššie) a pripravený súbor s adresou už na disku nie je; čistý commit sa zastaví, keď je v podobnom projekte toho istého repa zmazaný súbor bez `git add`. Riadok z hlášky v hooku rieši oboje | kit začne hooky do takého repa nasadzovať sám |
