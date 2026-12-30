# Ako prispieť do kitu

Kit je nástroj `wiki` (`tool/`), pravidlá (`SCHEMA.md`), šablóna projektu (`template/`) a skilly (`skills/`). Čo je čo, opisuje `README.md`; prečo to tak je, `decisions/K-001-wiki-v2.md`.

## Testy
```
python3 -m unittest discover -s tool/tests -v
```
Jeden modul alebo jeden test:
```
cd tool/tests && python3 -m unittest test_contract.KitTest -v
python3 tool/tests/test_upgrade.py
```
- Testy musia prejsť na systémovom Pythone 3.9 (macOS) aj na novšom Pythone; CI ich púšťa na Ubuntu a macOS s Pythonom 3.9 a 3.12; Python 3.9 na macOS beží na Intel runneri, lebo pre arm64 ho setup-python nemá (`.github/workflows/ci.yml`).
- Bez nových závislostí. Jediná je PyYAML, pribalený v `tool/vendor/yaml` (MIT); kód pod `tool/vendor/` sa neupravuje.
- Testy majú namiesto globálnej konfigurácie gitu vlastnú (`GIT_CONFIG_GLOBAL` = `tool/tests/gitconfig`), takže nezávisia od stroja. Vypína údržbu gitu na pozadí: tá by menila `.git`, kým ho test kopíruje. Históriu kitu z gitu nečítajú.
- Test patrí do súboru podľa oblasti, nie podľa auditu či verzie; z čoho vznikol, povie docstring triedy (`Audit 0.1.10, B6: …`).
- Spoločné pomôcky (`Base`, `OrgBase`, `CloneBase`, `sh`, `old_kit`, …) sú v `tool/tests/support.py`; nový testový modul ich berie odtiaľ. `Base` projekt nezakladá v každom teste: `support.new_project` raz za beh spustí `wiki init` a potom kopíruje (beh je asi 3× kratší). Test, ktorý overuje samotný `init`, volá `scaffold.init` priamo.
- Testy upgradu zo starých verzií berú kit 0.1.5, 0.1.6 a 0.1.7 z `tool/tests/fixtures/kit-*.tar.gz`. Ako vznikli a čo sa z nich vyčistilo (prezývka v docstringu, `tool/tests`), opisuje `tool/tests/fixtures/README.md`. Pred commitom nového tarballu prejdi jeho obsah (`tar -xzOf … | grep -a -i -E …`) so svojím zoznamom zakázaných slov a aktualizuj kontrolné súčty v tom README.
- `test_contract.py` stráži zmluvu dokumentácie s kódom: každé `wiki <príkaz> --prepínač` v `SCHEMA.md`, `README.md`, `CONTRIBUTING.md`, `template/CLAUDE.md` a skilloch existuje v `cli.parser()` a každý kód nálezu, ktorý menuje skill `wiki-check`, hlási `check.py`.
- Voliteľne: súbor `tool/tests/.forbidden-words` (jedno slovo na riadok, `#` je komentár, je v `.gitignore`) so slovami, ktoré nesmú uniknúť do skillov kitu ani do starých kitov vo `fixtures/`, napríklad mená firiem a ľudí. Bez neho test kontroluje len absolútne cesty.
- Štýl: `ruff check .` (nastavenie v `pyproject.toml`, `tool/vendor/` je vynechaný). CI ho púšťa v pevnej verzii (`ruff==…` v `ci.yml`); akcie sú tam pripnuté na SHA s verziou v komentári.

## Postup zmeny
1. **Najprv červený test.** Chyba alebo nové správanie dostane test, ktorý bez opravy padá. Commituje sa samostatne:
   `kit: test: <čo test overuje> (červený, <odkiaľ požiadavka>)`.
2. **Potom oprava**, ktorá ho zazelená: `kit: <čo sa zmenilo> (<odkiaľ požiadavka>)`.
3. Hlášky pre používateľa sú po slovensky, v tóne existujúcich hlášok. Zmena textu, ktorý testy citujú, patrí do toho istého commitu ako úprava testu.

## Zmena hookov (`tool/wikitool/hooks.py`)
- Kto zmení `OWN_HOOKS` (hooky wiki), pridá doterajší text do `OLD_OWN_HOOKS`. Podľa neho `upgrade` spozná nezmenený hook zo staršieho kitu; bez toho by ho v každom projekte odložil ako `<hook>.orig`.
- Kto zmení skripty stráže (`guard_scripts`), zvýši `GUARD_VERSION`, dopíše k nemu, čo sa zmenilo, a do sekcie verzie napíše, že stráž treba v klonoch nasadiť znova.
- Skripty sú pre POSIX `sh` (aj `dash`) a nástroje BSD aj GNU.

## Rozpočet úvodného čítania (L0)
Agent v projekte číta na začiatku `wiki/SCHEMA.md`, `CLAUDE.md` a `brief.md`, spolu najviac 2 100 slov. Preto `KitTest` stráži:
- `SCHEMA.md` má najviac 1 000 slov,
- `SCHEMA.md` + `template/CLAUDE.md` + 800 slov rezervy na brief je najviac 2 100.

Oba súbory sú blízko hranice. Nové pravidlo patrí radšej do skillu (`skills/*/SKILL.md`, každý pod 450 slov) alebo do správania nástroja (`wiki check`) než do nich.

## Nová verzia
Verzia je na troch miestach a test (`DocsNNNTest`) ich drží v zhode:
1. `tool/VERSION`,
2. prvý riadok `SCHEMA.md` (`(kit X.Y.Z)`),
3. sekcia `## Verzia X.Y.Z` v `README.md` aj v `decisions/K-001-wiki-v2.md`: čo sa zmenilo a prečo.

Projekty prechádzajú na novú verziu cez `tools/wiki/wiki upgrade` (pozri *Upgrade projektu* v `README.md`).
