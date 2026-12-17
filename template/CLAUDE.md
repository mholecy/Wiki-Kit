# {{PROJECT}} — súkromný pracovný priestor

DOPLŇ päť riadkov: čo je {{PROJECT}}, pre koho je, v akej fáze sa nachádza a kto o ňom rozhoduje.

| Cesta | Čo to je | Kto to vidí |
|---|---|---|
<!-- IF REPO -->
| `{{REPO}}/` | git repozitár tímu: kód a dokumentácia projektu | celý tím |
<!-- END REPO -->
| `wiki/`, `raw/`, `outbox/`, `CLAUDE.md` | súkromná wiki: rozhodnutia, zistenia, úlohy, otázky | len vlastník a jeho agent |

## Začni tu
1. Prečítaj `wiki/SCHEMA.md` (pravidlá) a `wiki/brief.md` (aktuálny stav).
2. Ďalej čítaj len to, čo úloha potrebuje: `wiki/catalog.md` a príkazy `tools/wiki/wiki find`, `tasks`, `questions`.

## Pravidlá tohto projektu
- **Wiki vedie agent.** Novú informáciu (rozhodnutie, zistenie, úlohu, otázku) zapíš v tej istej session, bez pýtania, postupom *Ingest* zo `SCHEMA.md`.
- **Po každej zmene wiki:** `tools/wiki/wiki build`, `tools/wiki/wiki check`, potom commit. Tento repozitár nemá remote a nikdy sa nepushuje.
- **Commity** sú bez AI atribúcie (žiadne `Co-Authored-By`, žiadne „Generated with“)<!--IF EMAIL-->, autor je `{{EMAIL}}`<!--END EMAIL-->. Platí aj pre delegovanú prácu; napíš to do jej zadania.
- **Org vrstva** (`org:` vo `wiki/wiki.yaml`): spoloční ľudia a systémy, ich slug platí aj tu. Agenda naprieč projektmi: `tools/wiki/wiki agenda <slug>`.
- **Dôvernosť:** DOPLŇ, čo sa do wiki nesmie písať (napr. mená a kontakty ľudí klienta).
<!-- IF REPO -->

## Repo `{{REPO}}/`
- **Repo nesmie vedieť o tomto priestore.** Žiadne cesty `../`, `wiki/`, `raw/`, žiadne citácie z wiki v kóde, dokumentácii, správach commitov ani v popisoch PR. Čo má platiť pre tím, prepíš do repa ako samostatný fakt.
- **Čo sa verzuje, žije v repe.** Wiki na kód odkazuje cestou v spätných apostrofoch; verzia je v hlavičke témy.
- **Po každom klonovaní** nasaď stráž: `tools/wiki/wiki guard-repo --install <klon>`. Patrí to aj do zadania delegovanej práce.
- **Commit ani push do repa** nerob bez výslovného pokynu.
<!-- END REPO -->
