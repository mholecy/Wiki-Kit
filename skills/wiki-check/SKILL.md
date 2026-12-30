---
name: wiki-check
description: Kontrola projektovej wiki pred commitom. Použi pred každým commitom vo wiki a keď chceš vedieť, čo treba opraviť; vypíše len nálezy, ktoré treba riešiť.
---
# wiki-check

Čo kontroly znamenajú, hovorí `wiki/SCHEMA.md`; logika je v nástroji. `wiki` znamená `tools/wiki/wiki`, spúšťa sa z koreňa projektu.

## Postup
1. `wiki build`, potom `wiki check`. Každú chybu (`CHYBA`) oprav a pusti obe znova, kým nie je 0 chýb.
2. Z upozornení (`pozor`) vyber tie, ktoré treba riešiť:
   - `work-stale`: otvorený súbor vo `work/` bez zmeny dlhšie než limit. Prácu dokonči alebo súboru nastav `status: closed`.
   - `blocked-by-closed`, `blocks-closed`: úlohu alebo otázku drží položka, ktorá je už uzavretá. Väzbu odstráň alebo otázku uzavri.
   - `blocked-by-question`, `blocked-without-reason`: väzba je zapísaná zle alebo chýba.
   - `invariant-stale`: invariant závisí od zmeneného rozhodnutia; patrí do `wiki-audit`.
   - `org`, `org-unknown-slug`: org vrstva alebo jej položka sa nedá použiť a slugy z nej sa neoverujú (pri commite to hook ukáže jedným riadkom `pozor: org vrstva …`). Oprav cestu `org:` vo `wiki/wiki.yaml` alebo chybu v org vrstve (commit tam, nie v projekte); preklep v slugu oprav v projekte.
   - `org-duplicate`: osoba je v projekte pod iným slugom než v org vrstve. V projekte použi slug z org vrstvy, inak ju agenda nenájde.
   - `unknown-person`: `proposed_by` alebo `decided_by` rozhodnutia nemá slug z `people.yaml` ani z org vrstvy, takže ho `wiki agenda` nikomu neukáže. Napíš slug.
   - `topic-code`: pole `code` témy má zlý tvar alebo menuje repo, ktoré nie je v `repo` ani `repos` vo `wiki/wiki.yaml`; `wiki drift` ju neoverí. Oprav `code`.
   - `unreadable`: súbor nie je UTF-8 alebo chýba právo čítania, takže časť kontroly neprebehla. Oprav kódovanie či právo; ako chyba blokuje commit.
   - `unscanned`: v súboroch (PDF, obrázky) sa e-maily a telefóny hľadať nedajú. Prejdi ich sám.
   - `immutable`: commit mení alebo maže uložený zdroj (`raw/`, `sources/`, originál z `raw_dirs`). Vráť ho; výnimka je vynechanie citlivého údaja.
   - `unknown-dir`: stránky mimo priečinkov wiki. Presuň ich.
   - `skills`: skilly z kitu chýbajú alebo sa líšia. Spusti `wiki upgrade`, alebo ich vlastník vypne `skills: false`.
3. `wiki drift`: témy, ktorých kód sa od overenia zmenil (`DRIFT`) alebo sa nedá overiť (`NEOVERENÉ`). Tému neprepisuj naslepo; over ju v repe a nastav `code.verified_at` na commit, na ktorom si ju overil.
4. Ak chystáš commit: `wiki check --staged` upozorní, keď commit mení priveľa existujúcich stránok.

## Výstup
Len zoznam toho, čo treba opraviť: súbor, nález, navrhnutá oprava. Ak je všetko v poriadku, jedna veta. Upozornenia, ktoré si vedome nechal, vymenuj s dôvodom.
