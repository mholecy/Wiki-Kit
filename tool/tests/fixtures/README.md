# Staré verzie kitu pre testy upgradu

`kit-0.1.5.tar.gz`, `kit-0.1.6.tar.gz` a `kit-0.1.7.tar.gz` sú kity týchto verzií. Testy upgradu
(`SkillsTest`, `Upgrade015Test`, `Upgrade016Test`, `UpgradeKit018Test`, `ToolTmpLeftover018Test`) ich
rozbaľujú cez `old_kit(test, verzia)` zo `support.py`. Predtým ich brali z histórie gitu
(`git archive <sha>`); bez plnej histórie sa vtedy potichu preskočili.

| Súbor | Verzia | Commit, z ktorého vznikol |
|---|---|---|
| `kit-0.1.5.tar.gz` | 0.1.5 | `fbf5954` |
| `kit-0.1.6.tar.gz` | 0.1.6 | `1072673` |
| `kit-0.1.7.tar.gz` | 0.1.7 | `f11db95` |

Commity po prepise histórie nemusia existovať. Zdrojom pravdy sú potom tarbally, nie skript.

## Ako vznikli
`python3 tool/tests/fixtures/make_kit_fixtures.py` z koreňa kitu (`make_kit_fixtures.py` sa nezačína na
`test`, discover ho nespúšťa):
- obsah: `SCHEMA.md`, `template/`, `tool/` (s `tool/vendor`, `tool/VERSION`, spustiteľným `tool/wiki`)
  a `skills/`, ak ho commit má (0.1.6, 0.1.7). Starý `scaffold.py` číta z kitu práve tieto cesty.
- bez: `tool/tests` (staré testy sa nepoužívajú), `README.md`, `decisions/`, `.gitignore`.
- `tool/vendor` ostáva, aby starý kit bežal so svojím PyYAML, nie s dnešným.
- deterministicky: položky zoradené podľa mena, vlastník 0/0 bez mien, práva `& 0o755`, čas
  2026-01-01, gzip bez mena a času. Dva behy dajú bajtovo rovnaké súbory (na tej istej verzii zlib).

## Očistenie
Pri balení skript nahradí v obsahu súborov:
- v `tool/wikitool/query.py` prezývku v príklade docstringu `_same_word` (prvé dva tvary za
  ``tvarom slova `form`? ``) vymyslenou `Dodyho ~ Dody` (audit G2, rovnako ako dnešný kód; náhrada má
  rovnakú dĺžku). Vzor v skripte pôvodné slovo nemenuje; ak sa nenájde práve raz, skript skončí chybou.

Kontrola po vyrobení (nesmie nič nájsť):
```
for f in tool/tests/fixtures/kit-*.tar.gz; do
  tar -xzOf "$f" | grep -a -n -i -E '<mená firiem, ľudí, domény>|/Users/|/Volumes/'
done
```
`OldKitFixturesTest.test_old_kit_fixtures_leak_nothing` (`test_contract.py`) to robí pri každom behu
s absolútnymi cestami a so slovami z voliteľného `tool/tests/.forbidden-words`.

## Kontrolné súčty (sha256)
`test_contract.py` overuje, že tu sú súčty súborov, ktoré ležia vedľa; nový tarball teda prejde len
s aktualizovaným zoznamom.
```
32b65ea7c6a4b82e9c4f0e3e9f3dbba7babe4dace3c4dfdebc8e71504cbf0802  kit-0.1.5.tar.gz
c2d4cf7485fa6a18c021347582c487aa15be180898eeacddc62bdf4f7d28d9d6  kit-0.1.6.tar.gz
d2e68c0c163599aef5b79508426e55d25b62763d6d44e34d930e2f271d7ab9aa  kit-0.1.7.tar.gz
```
