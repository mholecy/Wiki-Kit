# -*- coding: utf-8 -*-
"""Zmluvy medzi dokumentáciou, kódom a testovou infraštruktúrou (audit T5, T6).

- dokumentované `wiki <príkaz> --prepínač` existujú v `cli.parser()`,
- kódy nálezov, ktoré menuje skill `wiki-check`, `check.py` naozaj hlási,
- staré kity v `fixtures/` sú tie správne verzie a nič neprezradia,
- CI má pripnuté verzie,
- kópia vzorového projektu (`support.new_project`) je rovnocenná čerstvému `init`.

Spustenie: cd tool/tests && python3 -m unittest test_contract -v"""
import ast
import contextlib
import glob
import hashlib
import io
import os
import re
import shutil
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import (EMAIL, FIXTURES, HERE, KIT, TOOL, forbidden_words, new_project, old_kit, sh,  # noqa: E402
                     snapshot, yaml)

from wikitool import cli, scaffold  # noqa: E402
from wikitool.util import read, write  # noqa: E402

OLD_KITS = ("0.1.5", "0.1.6", "0.1.7")


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)


# -- T6: staré kity z fixtures namiesto histórie gitu -----------------------------------------------------
class OldKitFixturesTest(TmpCase):
    def test_old_kit_fixtures_have_their_version(self):
        for version in OLD_KITS:
            kit = old_kit(self, version, "k" + version)          # old_kit overí aj tool/VERSION
            self.assertTrue(os.access(os.path.join(kit, "tool", "wiki"), os.X_OK), version)
            self.assertTrue(os.path.isfile(os.path.join(kit, "SCHEMA.md")), version)
            self.assertTrue(os.path.isdir(os.path.join(kit, "template")), version)
            self.assertFalse(os.path.exists(os.path.join(kit, "tool", "tests")), version)
            self.assertEqual(os.path.isdir(os.path.join(kit, "skills")), version != "0.1.5", version)

    def test_old_kit_fixtures_hold_only_plain_members(self):
        for version in OLD_KITS:
            with tarfile.open(os.path.join(FIXTURES, "kit-%s.tar.gz" % version)) as tar:
                members = tar.getmembers()
            self.assertGreater(len(members), 40, version)
            for m in members:
                self.assertTrue(m.isfile() or m.isdir(), (version, m.name))
                self.assertFalse(m.name.startswith("/") or ".." in m.name.split("/"), (version, m.name))
                self.assertEqual((m.uid, m.gid, m.uname, m.gname), (0, 0, "", ""), (version, m.name))

    def test_old_kit_fixtures_leak_nothing(self):
        words = [w.encode("utf-8") for w in ("/Users/", "/Volumes/") + forbidden_words()]
        scanned = 0
        for version in OLD_KITS:
            kit = old_kit(self, version, "k" + version)
            for folder, _dirs, files in os.walk(kit):
                for name in files:
                    with open(os.path.join(folder, name), "rb") as handle:
                        data = handle.read()
                    scanned += 1
                    for word in words:
                        self.assertNotIn(word.lower(), data.lower(), (version, os.path.relpath(folder, kit), name))
        self.assertGreaterEqual(scanned, 150)

    def test_fixture_readme_lists_current_checksums(self):
        readme = read(os.path.join(FIXTURES, "README.md"))
        for version in OLD_KITS:
            name = "kit-%s.tar.gz" % version
            with open(os.path.join(FIXTURES, name), "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            self.assertIn("%s  %s" % (digest, name), readme)

    def test_no_test_reads_git_history(self):
        # vzory sú poskladané z kúskov, aby nenašli samy seba
        pattern = re.compile("|".join((r"git(?: -C \S+)? " + "archive\\b", r'"git",[^\]\n]*"' + 'archive"',
                                       r"\barchive" + r"_kit\b")))
        files = sorted(glob.glob(os.path.join(HERE, "*.py")))
        self.assertGreater(len(files), 5)
        for path in files:
            for number, line in enumerate(read(path).split("\n"), 1):
                self.assertIsNone(pattern.search(line), "%s:%d: %s" % (os.path.basename(path), number, line))


# -- T6: vzorový projekt sa kopíruje, nezakladá pre každý test --------------------------------------------
class GoldenProjectTest(TmpCase):
    def test_copies_are_equal_independent_and_match_a_fresh_init(self):
        first = new_project(os.path.join(self.tmp, "a"))
        second = new_project(os.path.join(self.tmp, "b"))
        self.assertEqual(snapshot(first), snapshot(second))
        for root in (first, second):
            self.assertEqual(sh(["git", "status", "--porcelain"], root).stdout, "", root)
            log = sh(["git", "log", "--format=%ae"], root).stdout.split()
            self.assertEqual(log, [EMAIL], root)
            self.assertTrue(os.access(os.path.join(root, ".git", "hooks", "pre-commit"), os.X_OK), root)
        write(os.path.join(first, "wiki", "topics", "nova.md"), "# Nová\n")
        with open(os.path.join(first, "wiki", "wiki.yaml"), "a") as handle:
            handle.write("# zmena\n")
        third = new_project(os.path.join(self.tmp, "c"))
        for root in (second, third):
            self.assertFalse(os.path.exists(os.path.join(root, "wiki", "topics", "nova.md")), root)
            self.assertNotIn("# zmena", read(os.path.join(root, "wiki", "wiki.yaml")), root)
        fresh = os.path.join(self.tmp, "fresh")
        self.assertTrue(scaffold.init(fresh, "Test", email=EMAIL, commit=True).ok)
        self.assertEqual(snapshot(third), snapshot(fresh))

    def test_key_includes_name_and_repo(self):
        plain = new_project(os.path.join(self.tmp, "plain"))
        app = new_project(os.path.join(self.tmp, "app"), repo="app")
        beta = new_project(os.path.join(self.tmp, "beta"), "Beta")
        self.assertIn("repo: null", read(os.path.join(plain, "wiki", "wiki.yaml")))
        self.assertIn('repo: "app"', read(os.path.join(app, "wiki", "wiki.yaml")))
        self.assertIn("Beta", read(os.path.join(beta, "CLAUDE.md")))
        self.assertNotIn("Beta", read(os.path.join(plain, "CLAUDE.md")))

    def test_commit_starts_no_background_maintenance(self):
        """Údržba gitu na pozadí by menila `.git` vzoru, kým sa kopíruje (`shutil.Error`)."""
        root = new_project(os.path.join(self.tmp, "a"))
        trace = os.path.join(self.tmp, "trace")
        res = sh(["git", "commit", "-q", "--no-verify", "--allow-empty", "-m", "kit: x"], root,
                 dict(os.environ, GIT_TRACE=trace))
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("git commit", read(trace))
        self.assertNotRegex(read(trace), r"git (maintenance|gc) ")


# -- T5a: dokumentované príkazy a prepínače existujú -------------------------------------------------------
FENCE = re.compile(r"```.*?```", re.S)
SPAN = re.compile(r"`[^`\n]+`")
# volanie: `wiki`, `tools/wiki/wiki`, `tool/wiki` alebo `<kit>/tool/wiki`, voliteľne `--root X` (aj `--root <…>`),
# príkaz a jeho argumenty po koniec úseku kódu alebo po oddeľovač shellu; mená berú aj číslice, `_` a veľké či akcentované písmená, aby
# preklep v prípone (`--open2`, `check_bad`) neprešiel ako kratšie platné meno
PREFIX = r"(?:tools/wiki/|(?:<kit>/)?tool/)?wiki "
ROOT = r"(?:--root (?:<[^>`\n]+>|[^\s<]\S*) )?"
NAME = r"[a-z][\w-]*"
INVOCATION = re.compile(r"(?<![\w/.-])" + PREFIX + "(" + ROOT + ")(" + NAME + r")((?: +[^`\n|;&]*)?)")
FLAG = re.compile(r"(?<![\w-])(--" + NAME + ")")
COMMAND_SPAN = re.compile("`" + PREFIX + ROOT + "(" + NAME + ")")
BARE_FLAG = re.compile("`(--" + NAME + ")")


def documents():
    skills = sorted(os.path.relpath(p, KIT) for p in glob.glob(os.path.join(KIT, "skills", "*", "*.md")))
    return ["SCHEMA.md", "README.md", "CONTRIBUTING.md", os.path.join("template", "CLAUDE.md")] + skills


def parser_flags():
    """({príkaz: {prepínače}}, {prepínače hlavného parsera})."""
    parser = cli.parser()
    sub = [a for a in parser._actions if a.dest == "command"][0]
    flags = dict((name, set(o for a in sp._actions for o in a.option_strings)) for name, sp in sub.choices.items())
    return flags, set(o for a in parser._actions for o in a.option_strings)


def code_chunks(text):
    """Len kód: bloky ``` ``` a úseky `...` mimo nich; próza sa nečíta."""
    return FENCE.findall(text) + SPAN.findall(FENCE.sub("", text))


def flag_mentions(text):
    """[(príkaz, prepínač, nájdený text)] pre každé `wiki <príkaz> ... --prepínač` v kóde dokumentu."""
    found = []
    for chunk in code_chunks(text):
        for m in INVOCATION.finditer(chunk):
            for flag in FLAG.findall(m.group(3)):
                found.append((m.group(2), flag, m.group(0)))
    return found


class DocumentedFlagsTest(unittest.TestCase):
    def setUp(self):
        self.flags, self.top = parser_flags()

    def unknown(self, mentions):
        return [(cmd, flag, seen) for cmd, flag, seen in mentions
                if cmd in self.flags and flag not in self.flags[cmd] | self.top]

    def test_documented_flags_exist(self):
        checked = {}
        for rel in documents():
            mentions = [m for m in flag_mentions(read(os.path.join(KIT, rel))) if m[0] in self.flags]
            self.assertEqual(self.unknown(mentions), [], rel)
            checked[rel] = len(mentions)
        # stráž proti prázdnemu prechodu: extraktor niečo naozaj overil, aj v každom skille s prepínačom
        self.assertGreaterEqual(sum(checked.values()), 30, checked)
        for rel in documents():
            if rel.startswith("skills") and any("--" in c for c in code_chunks(read(os.path.join(KIT, rel)))):
                self.assertGreater(checked[rel], 0, rel)

    def test_documented_commands_exist(self):
        seen = 0
        for rel in documents():
            for command in COMMAND_SPAN.findall(read(os.path.join(KIT, rel))):
                self.assertIn(command, self.flags, (rel, command))
                seen += 1
        self.assertGreaterEqual(seen, 30)

    def test_bare_flags_exist(self):
        known = set(self.top).union(*self.flags.values())
        seen = 0
        for rel in documents():
            for flag in BARE_FLAG.findall(read(os.path.join(KIT, rel))):
                self.assertIn(flag, known, (rel, flag))
                seen += 1
        self.assertGreaterEqual(seen, 10)

    def test_extractor_catches_unknown_flag(self):
        text = ("Spusti `wiki check --stagedd`, potom\n```\ntools/wiki/wiki --root /p find sklad --limitt 3 | head\n```\n"
                "a `wiki build --zle` aj `wiki check --staged`; v próze wiki check --nikde sa nečíta.\n"
                "Potom `<kit>/tool/wiki --root <koreň projektu> init --namee x` a `wiki recent --work_bad`.")
        self.assertEqual(sorted((c, f) for c, f, _ in self.unknown(flag_mentions(text))),
                         [("build", "--zle"), ("check", "--stagedd"), ("find", "--limitt"), ("init", "--namee"),
                          ("recent", "--work_bad")])
        self.assertEqual(sorted(c for c, _f, _s in flag_mentions(text)),
                         ["build", "check", "check", "find", "init", "recent"])

    def test_extractor_keeps_suffix_typos_whole(self):
        self.assertEqual(COMMAND_SPAN.findall("`wiki check_bad` a `<kit>/tool/wiki --root <x> init2`"),
                         ["check_bad", "init2"])
        self.assertEqual(BARE_FLAG.findall("`--open2` `--open_bad`"), ["--open2", "--open_bad"])


# -- T5b: kódy, ktoré menuje skill wiki-check, check.py hlási ------------------------------------------------
CODE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
EMITTERS = ("err", "warn", "report")


def emitted_codes(source):
    """Kódy nálezov, ktoré zdroj hlási: prvý argument `err`/`warn`/`report` aj `(self.err if … else self.warn)(…)`,
    druhý argument `Finding(level, code, …)`. Nekonštantný kód (len posúva ďalej) sa preskočí."""
    codes = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        if isinstance(func, ast.IfExp) or name in EMITTERS:
            position = 0
        elif name == "Finding":
            position = 1
        else:
            continue
        if len(node.args) > position:
            arg = node.args[position]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and CODE.match(arg.value):
                codes.add(arg.value)
    return codes


def skill_codes(text):
    """Kódy, ktorými sa začínajú odrážky skillu: `- `kód`, `kód`: …`."""
    codes = []
    for group in re.findall(r"(?m)^\s+- ((?:`[a-z][a-z0-9-]*`(?:, )?)+):", text):
        codes.extend(re.findall(r"`([^`]+)`", group))
    return codes


class CheckCodesTest(unittest.TestCase):
    def test_wiki_check_skill_names_existing_codes(self):
        named = skill_codes(read(os.path.join(KIT, "skills", "wiki-check", "SKILL.md")))
        self.assertGreaterEqual(len(named), 8, named)
        emitted = emitted_codes(read(os.path.join(KIT, "tool", "wikitool", "check.py")))
        self.assertEqual(sorted(set(named) - emitted), [])

    def test_code_extractor_sees_all_emit_forms(self):
        emitted = emitted_codes(read(os.path.join(KIT, "tool", "wikitool", "check.py")))
        self.assertGreaterEqual(len(emitted), 40, sorted(emitted))
        # work-stale: self.warn; unreadable: (self.err if … else self.warn)(…); email: report(…) zo sensitive;
        # unknown-person, topic-code: kódy z kola 2
        for code in ("work-stale", "unreadable", "email", "phone", "unknown-person", "topic-code"):
            self.assertIn(code, emitted)
        sample = ("def f(self, lvl, code):\n    self.warn('a-b', p, m)\n    err('c', p, m)\n"
                  "    Finding('error', 'd-1', p, m)\n    (self.err if lvl else self.warn)('e', p, m)\n"
                  "    self.warn(code, p, m)\n    self.warn('Nie kód', p, m)\n    other('x', p)\n")
        self.assertEqual(emitted_codes(sample), {"a-b", "c", "d-1", "e"})

    def test_skill_code_extractor_reads_only_bullet_heads(self):
        text = ("2. Z upozornení (`pozor`):\n   - `a-b`, `c`: text s `wiki check` a `d`.\n"
                "   - `e`: ďalší.\n   - text bez kódu `f`.\n")
        self.assertEqual(skill_codes(text), ["a-b", "c", "e"])


# -- dokumentácia kitu a rozpočet úvodného čítania --------------------------------------------------------
class KitTest(unittest.TestCase):
    def test_schema_matches_version_and_budget(self):
        version = read(os.path.join(TOOL, "VERSION")).strip()
        text = read(os.path.join(KIT, "SCHEMA.md"))
        self.assertIn("(kit %s)" % version, text.split("\n")[0])
        self.assertLessEqual(len(text.split()), 1000)
        claude = read(os.path.join(KIT, "template", "CLAUDE.md"))
        self.assertLessEqual(len(text.split()) + len(claude.split()) + 800, 2100)

    def test_schema_names_only_existing_commands(self):
        text = read(os.path.join(KIT, "SCHEMA.md"))
        parser = cli.parser()
        sub = [a for a in parser._actions if a.dest == "command"][0]
        commands = set(sub.choices)
        for name in set(re.findall(r"`wiki ([a-z][a-z-]*)", text)):
            self.assertIn(name, commands, name)

    def test_templates_have_valid_headers(self):
        from wikitool import schema as sch
        folder = os.path.join(KIT, "template", "wiki", "templates")
        for kind in sch.PAGES:
            text = read(os.path.join(folder, "%s.md" % kind))
            head = yaml.safe_load(text.split("---\n")[1])
            known = set(f.name for f in sch.PAGES[kind]["fields"])
            self.assertEqual(set(head) - known, set(), kind)
            for field in sch.PAGES[kind]["fields"]:
                if field.required:
                    self.assertIn(field.name, head, "%s.%s" % (kind, field.name))


class Docs017Test(unittest.TestCase):
    """0.1.7, bod 6: verzia a dokumentácia."""

    def test_version_readme_decision_and_template(self):
        readme = read(os.path.join(KIT, "README.md"))
        for needle in ("`agenda <slug>`", "`init-org", "--adopt", "org.yaml", "wiki-agenda", "wiki-init"):
            self.assertIn(needle, readme)
        missing = readme.split("## Čo v0.1 nemá")[1]
        for built in ("wiki agenda", "wiki-agenda", "wiki-init"):
            self.assertNotIn(built, missing)
        decision = read(os.path.join(KIT, "decisions", "K-001-wiki-v2.md"))
        self.assertIn("## Verzia 0.1.7", decision)
        for needle in ("--adopt", "org vrstv", "agenda", "upozornen"):
            self.assertIn(needle, decision.split("## Verzia 0.1.7")[1])
        claude = read(os.path.join(KIT, "template", "CLAUDE.md"))
        self.assertIn("org:", claude)
        self.assertIn("wiki agenda", claude)
        schema_text = read(os.path.join(KIT, "SCHEMA.md"))
        self.assertNotIn("org.yaml", schema_text)

    def test_readme_says_owner_lists_project_in_org_yaml(self):
        readme = read(os.path.join(KIT, "README.md"))
        self.assertNotIn("sám sa zapíše", readme)
        self.assertIn("vlastník ho zapíše do `org.yaml`", readme)

    def test_readme_tools_wiki_limit_matches_behaviour(self):
        """Recenzia 2 N11: `--adopt` nástroj zhodný s kitom prijme, odmietne len iný."""
        missing = read(os.path.join(KIT, "README.md")).split("## Čo v0.1 nemá")[1]
        line = [line for line in missing.split("\n") if "tools/wiki/" in line][0]
        self.assertIn("nezmenenou kópiou nástroja z kitu", line)

    def test_docs_say_org_problem_is_narrow_and_warns_unknown_slug(self):
        readme = read(os.path.join(KIT, "README.md"))
        decision = read(os.path.join(KIT, "decisions", "K-001-wiki-v2.md")).split("## Verzia 0.1.7")[1]
        for text in (readme, decision):
            self.assertIn("org-unknown-slug", text)
            self.assertNotIn("len proti projektu", text)
            self.assertNotIn("nepoužije celá", text)


class Docs018Test(unittest.TestCase):
    """0.1.8: verzia a dokumentácia."""

    def test_version_and_sections(self):
        readme = read(os.path.join(KIT, "README.md"))
        decision = read(os.path.join(KIT, "decisions", "K-001-wiki-v2.md"))
        for text in (readme, decision):
            self.assertIn("## Verzia 0.1.8", text)
            section = text.split("## Verzia 0.1.8")[1].split("\n## ")[0]
            for needle in ("--allow-downgrade", "`kit:`", "wiki.tmp-", "kódom 1", "chýbajúc", "plural",
                           "--email", "`url`", "SCHEMA.md"):
                self.assertIn(needle, section)
        for needle in ("--allow-downgrade", "chýba alebo sa nedá načítať", "git config user.email"):
            self.assertIn(needle, readme.split("## Verzia 0.1.8")[0])


class Docs0110Test(unittest.TestCase):
    """0.1.10: sekcie po audite; sekcie 0.1.9 ostávajú ako história."""
    DOCS = ("README.md", os.path.join("decisions", "K-001-wiki-v2.md"))

    def section(self, rel, version):
        text = read(os.path.join(KIT, rel))
        self.assertIn("## Verzia %s\n" % version, text, rel)
        return text.split("## Verzia %s\n" % version)[1].split("\n## ")[0]

    def test_version_and_sections(self):
        self.assertEqual(read(os.path.join(TOOL, "VERSION")).strip(), "0.1.14")
        self.assertIn("(kit 0.1.14)", read(os.path.join(KIT, "SCHEMA.md")).split("\n")[0])
        for rel in self.DOCS:
            section = self.section(rel, "0.1.14")
            for needle in ("`wiki-intake`", "`kontrola_dat.py`", "`policies/`", "druhy a počty"):
                self.assertIn(needle, section, (rel, needle))
        for needle in ("`build`", "`check`", "guard-repo --install"):
            self.assertIn(needle, self.section("README.md", "0.1.14"), needle)
        for rel in self.DOCS:
            section = self.section(rel, "0.1.13")
            for needle in ("`repos`", "`raw_dirs`", "`raw-dirs`", "immutable", "must_contain"):
                self.assertIn(needle, section, (rel, needle))
        for needle in ("--update-baseline", "guard-repo --install", "0.1.12"):
            self.assertIn(needle, self.section("README.md", "0.1.13"), needle)
        for rel in self.DOCS:
            section = self.section(rel, "0.1.12")
            for needle in ("--all", "unscanned", "org-duplicate", "archív", "kód"):
                self.assertIn(needle, section, (rel, needle))
        for rel in self.DOCS:
            section = self.section(rel, "0.1.11")
            for needle in ("errors[].input", "<!--", "ubuntu-24.04"):
                self.assertIn(needle, section, (rel, needle))
        for rel in self.DOCS:
            section = self.section(rel, "0.1.10")
            for needle in ("guard-repo <klon> --install", "pre-push", "unscanned", "unknown-dir", "immutable",
                           "baseline", "wiki.yaml", "kódom 2", "register", ".orig", "symlink", "archív", "ruff",
                           "SHA"):
                self.assertIn(needle, section, (rel, needle))

    def test_sections_of_0_1_9_stay(self):
        for rel in self.DOCS:
            section = self.section(rel, "0.1.9")
            for needle in ("guard-repo <klon> --install", "--staged", "unknown-person", "topic-code",
                           "unreadable", "aliasy"):
                self.assertIn(needle, section, (rel, needle))

    def test_readme_names_known_limits(self):
        limits = read(os.path.join(KIT, "README.md")).split("## Čo v0.1 nemá")[1].split("\n## ")[0]
        for needle in ("pevnú linku", "začína `09`", "unscanned", "`outbox/`", "`CLAUDE.md`", "guard.block",
                       "[text][značka]"):
            self.assertIn(needle, limits)

    def test_contributing_says_what_to_do_with_old_hooks(self):
        text = read(os.path.join(KIT, "CONTRIBUTING.md"))
        for needle in ("OWN_HOOKS", "OLD_OWN_HOOKS", "GUARD_VERSION"):
            self.assertIn(needle, text)


class SkillTest(unittest.TestCase):
    """Audit 0.1.10, A13: skill `wiki-check` pozná nové kódy."""

    def test_skill_names_new_codes_within_limit(self):
        text = read(os.path.join(KIT, "skills", "wiki-check", "SKILL.md"))
        for code in ("unscanned", "unknown-dir", "immutable"):
            self.assertIn("`%s`" % code, text)
        self.assertLess(len(text.split()), 450)


class WorkflowTest(unittest.TestCase):
    """Audit 0.1.10, C12: CI púšťa ruff v pevnej verzii a akcie berie podľa SHA."""

    def setUp(self):
        self.text = read(os.path.join(KIT, ".github", "workflows", "ci.yml"))
        self.jobs = yaml.safe_load(self.text)["jobs"]

    def test_actions_are_pinned_to_a_sha_with_a_version(self):
        lines = [line.strip() for line in self.text.split("\n") if "uses:" in line]
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line, r"^- uses: [\w.-]+/[\w.-]+@[0-9a-f]{40}  # v\d+\.\d+\.\d+$")

    def test_ruff_has_a_pinned_version(self):
        runs = " ; ".join(step.get("run", "") for job in self.jobs.values() for step in job["steps"])
        self.assertRegex(runs, r"ruff==\d+\.\d+\.\d+")
        self.assertIn("ruff check .", runs)


class DocsFollowupTest(unittest.TestCase):
    """Audit WS-R2: dokumentácia a drobnosti."""

    def test_staged_help_mentions_index_scan(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["check", "--help"])
        self.assertIn("navyše prehľadá verziu pripravenú na commit (e-maily, telefóny) a posúdi počet súborov "
                      "pripravených na commit", " ".join(out.getvalue().split()))

    def test_readme_describes_staged_find_and_filters(self):
        readme = read(os.path.join(KIT, "README.md"))
        row = [line for line in readme.split("\n") if line.startswith("| `check` |")][0]
        self.assertIn("verziu pripravenú na commit", row)
        find_row = [line for line in readme.split("\n") if line.startswith("| `find <pojem>` |")][0]
        self.assertIn("diakritik", find_row)
        self.assertIn("všetky", find_row)
        missing = readme.split("## Čo v0.1 nemá")[1]
        self.assertNotIn("aliasy z org vrstvy vo filtroch", missing)
        self.assertIn("Rozhoduje", [line for line in readme.split("\n") if line.startswith("| `agenda <slug>` |")][0])

    def test_wiki_yaml_explains_empty_trailers(self):
        text = read(os.path.join(KIT, "template", "wiki", "wiki.yaml"))
        self.assertIn("`trailers: []`", text)

    def test_agenda_has_no_unused_os_import(self):
        self.assertNotIn("\nimport os\n", read(os.path.join(KIT, "tool", "wikitool", "agenda.py")))


class ReadmeR2Test(unittest.TestCase):
    """Audit WS-R2, review: README o agende a filtroch osôb."""

    def test_agenda_row_has_comma_after_with(self):
        readme = read(os.path.join(KIT, "README.md"))
        row = [line for line in readme.split("\n") if line.startswith("| `agenda <slug>` |")][0]
        self.assertIn("(`with`), čo zháňa", row)

    def test_org_section_mentions_person_filters(self):
        readme = read(os.path.join(KIT, "README.md"))
        line = [row for row in readme.split("\n") if row.startswith("- Slug z org vrstvy platí")][0]
        self.assertIn("`wiki tasks`", line)
        self.assertIn("`wiki questions`", line)


if __name__ == "__main__":
    unittest.main()
