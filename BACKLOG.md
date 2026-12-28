# Backlog kitu

Čo treba opraviť alebo zvážiť. Hotová položka sa zmaže v commite, ktorý ju vyrieši; čo sa zmenilo, hovorí `README.md` a `decisions/K-001-wiki-v2.md`. Zamietnutá ostane dole aj s dôvodom, aby ju ďalšia review nenavrhla znova.

Pôvod: architektonická review 2026-12-28 nad 0.1.11 (`505498f`). Chyby B-1 až B-8 z nej opravuje 0.1.12.

## Otvorené
| ID | Čo | Rozsah |
|---|---|---|
| B-9 | Na Pythone 3.15 vypíše neplatný znak v YAML (`"\UFFFFFFFF"`) anglické `chr() arg not in range` namiesto slovenskej vety; padá jeden test. V 3.9 a 3.12, ktoré púšťa CI, je to v poriadku | `records._value_error` |
| R-4 | Testy z `test_audit_*` a `test_followups` presúvať do súborov podľa oblasti, keď sa v nich aj tak robí; označenie auditu v docstringu nechať | priebežne |
| R-5 | `org` importuje `scaffold` kvôli `init-org` a `_check_email`: presunúť zakladanie k `init` | len popri inej zmene v `org` |

## Zamietnuté
| Kandidát | Prečo nie | Čo by to zmenilo |
|---|---|---|
| Modul „zdravie registra“ | `Register` už stav dáva; príkazy naň reagujú zámerne rôzne, spoločný výsledok by vrátil všetky polia späť. Zdieľa sa len `require_buildable` a `lost_archives` | piaty príkaz, ktorý potrebuje všetky stavy (`wiki doctor`, výstup JSON), alebo ďalšia chyba tohto druhu |
| Modul „sken citlivých údajov“ | hľadanie, povolené hodnoty aj maskovanie sú už raz, v `Checker.sensitive_text`; projekt, index a org vrstva sa líšia pravidlami | štvrtý zdroj (`outbox/`, správy commitov) alebo druhý volajúci `phones` a `emails` |
| Jeden plán prenosu súborov kitu | `init`, `--adopt`, `upgrade` a skilly majú pre ten istý stav súboru rôzne pravidlá; plán by mal asi päť prepínačov | `--dry-run`, štvrtý režim, alebo zjednotenie pravidiel |
| Modul „ľudia“ | `match_people` a `similar` sú už spoločné, `find` hľadá zámerne širšie; bol by to len presun | tretí príkaz, ktorý potrebuje zhodu, nejednoznačnosť aj návrhy |
| Štruktúrované chyby registra | každá chyba blokuje prepis, druh chyby nik nepotrebuje; ohrozilo by kľúče v baseline | chyba, ktorá prepis neblokuje, alebo výstup JSON |
| Rozdeliť `hooks`, presunúť `drift` či editor `wiki.yaml` | len presun, rozhranie sa nezmenší | |
