---
name: wiki-agenda
description: Príprava na rozhovor s človekom (1:1, call, stretnutie) - čo dlží, čo naňho čaká a s čím pomáha, naprieč všetkými projektmi vlastníka. Použi, keď vlastník chystá rozhovor s niekým alebo sa pýta, čo s ním má otvorené.
---
# wiki-agenda

Pravidlá sú v `wiki/SCHEMA.md` (*Čomu veriť*); org vrstvu opisuje `CLAUDE.md`. `wiki` znamená `tools/wiki/wiki`, spúšťa sa z koreňa projektu. Agenda číta všetky projekty z `org.yaml` org vrstvy; projekt bez `org:` vidí len sám seba a povie to.

## Postup
1. `wiki agenda <slug> -v` (slug, meno alebo alias). Mimo projektu: `wiki agenda <slug> --org <cesta k org vrstve> -v`. Neznámy slug: vyber z navrhnutých, alebo hľadaj `wiki find <meno>`.
2. Riadky `nedostupné: …` nevynechaj: v ťaháku napíš, ktoré projekty agenda nevidela a prečo.
3. K položkám, o ktorých sa bude hovoriť, doplň kontext v projekte, kde sú: `wiki tasks --id <ID> -v`, `wiki questions --id <ID> -v`, prípadne stránku z `links` alebo `sources`. Najprv položky po termíne a s prioritou 1.
4. Over, či stav ešte platí: `wiki recent` v projekte a otvorená práca vo `work/`. Čo vieš len z poznámky, píš ako tvrdenie s dátumom `updated` (úloha) alebo `raised` (otázka).

## Výstup
Krátky ťahák pre vlastníka na 1:1, v skupinách z výpisu:
- čo od človeka potrebuje (Dlží: úlohy a otázky na neho), s projektom a termínom,
- na čo sa čaká naňho a s čím spolupracuje,
- čo vlastník sám zháňa a kto to vie,
- najviac 7 bodov na dohodu; ostatné len ako zoznam ID.

## Čo nerobiť
- Nič nezapisuj; agenda len číta. Čo z rozhovoru vzíde, zapíš potom postupom `wiki-ingest` v projekte, ktorého sa to týka.
- Nepresúvaj položky medzi projektmi a nemeň org vrstvu kvôli agende.
- Nepíš mená ani kontakty, ktoré `CLAUDE.md` projektu zakazuje.
