---
name: wiki-init
description: Založenie projektovej wiki z kitu, prevzatie existujúcej ručne vedenej wiki (`wiki init --adopt`) s prenosom obsahu do registrov, a založenie org vrstvy. Použi, keď vlastník zakladá projekt alebo chce existujúcu wiki previesť na kit.
---
# wiki-init

Pravidlá sú v `SCHEMA.md` kitu, príkazy v `README.md` kitu. `<kit>` je priečinok kitu: `wiki init` a `wiki init-org` sa spúšťajú ako `<kit>/tool/wiki`, ostatné príkazy z koreňa projektu ako `tools/wiki/wiki`.

## Prevzatie existujúcej wiki
1. `<kit>/tool/wiki init <cesta> --name "<názov>" [--email <autor commitov>] --adopt`. Nič existujúce neprepíše; kolízie zapíše vedľa ako `.kit`. Výpis si nechaj. `wiki/SCHEMA.md` a vzory vo `wiki/templates/` patria kitu: ďalší `wiki upgrade` ich prepíše, aj tie, ktoré `--adopt` nechal; vlastné pravidlá prenes do `CLAUDE.md`.
2. **Registre:** úlohy, otázky, ľudí a systémy zo starých stránok prenes do `wiki/records/` (polia: `wiki schema tasks`, …). Človeka, ktorý je v org vrstve, nezakladaj znova; použi jej slug.
3. **Archív:** staré prehľady (zoznam úloh, log, index, stav) presuň celé a bez úprav do `wiki/archive/`. Vedie sa ledger: stará stránka → kam išiel každý živý bod (ID úlohy či otázky, téma), alebo prečo nikam.
4. **CLAUDE.md:** zlúč `CLAUDE.md.kit` do `CLAUDE.md` (pravidlá projektu ostanú, štruktúra a príkazy sú z kitu); ostatné `.kit` porovnaj s originálom a zmaž.
5. `wiki build`, potom `wiki check`; opakuj, kým nehlási chybu. Starú tému uprav do tvaru zo `SCHEMA.md`, alebo ju presuň do archívu.
6. **Nezávislá kontrola prenosu:** čistý subagent bez kontextu tejto session dostane ledger a `wiki/archive/` a overí, že každý živý bod má miesto v registri alebo téme. Nálezy oprav a zopakuj krok 5.
7. Commit `kit: prevzatie wiki`, ledger v tele.

## Nový projekt
1. `<kit>/tool/wiki init <cesta> --name "<názov>" [--repo <priečinok repa>] [--email <autor commitov>]`.
2. Doplň `CLAUDE.md` (popis, dôvernosť), brány a domény vo `wiki/wiki.yaml`, ľudí do `wiki/records/people.yaml`.
3. `wiki build`, `wiki check`, commit.
4. Prvé otázky, úlohy a správy zákazníkovi pripraví skill `wiki-intake`.

## Org vrstva
Vlastník s viacerými projektmi: `<kit>/tool/wiki init-org <cesta> [--email <autor>]` raz; v každom projekte `org: <cesta>` vo `wiki/wiki.yaml` a projekt do `org.yaml`. Spoločných ľudí a systémy prenes do `records/` org vrstvy ručne; nástroj ich nepresúva.

## Čo spustí vlastník sám
Sandbox agenta nedovolí zápis do `.git/hooks` a `.claude/skills`. Nástroj vtedy vypíše presný príkaz; odovzdaj ho vlastníkovi:
- `wiki hooks` (hooky wiki),
- `wiki guard-repo --install <klon>` (stráž repa tímu, po každom klonovaní),
- kopírovanie skillov do `.claude/skills/`, potom commit.

## Hotovo, keď
`wiki check` hlási 0 chýb, hooky sú nasadené, ledger je v commite a kontrola prenosu nenašla stratený bod.
