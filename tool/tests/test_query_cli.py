# -*- coding: utf-8 -*-
"""Audit WS-D: dotazy (find, tasks, questions, id, recent, drift), príkazový riadok a agenda.

Spustenie: cd tool/tests && python3 -m unittest test_query_cli -v
"""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, TASK, TOPIC_HEAD, Base, OrgBase, sh  # noqa: E402

from wikitool import cli, query, scaffold, schema  # noqa: E402
from wikitool.util import read, write  # noqa: E402


def run_cli(argv):
    """cli.main bez --root; aj chyba argparse (SystemExit) je (kód, výstup)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue()


class CliBase(Base):
    def wiki(self, *args):
        return run_cli(["--root", self.root] + list(args))


TASKS = """\
- {id: A1, title: Zmluva, gate: brana-a, priority: 1, status: in_progress, owner: jana-novakova, waiting_on: [peter-kral], updated: 2026-01-02}
- {id: A2, title: Server, priority: 2, status: todo, owner: it-tim, with: [peter-kral], updated: 2026-01-02}
- {id: A3, title: Sieť, priority: 3, status: blocked, owner: peter-kral, updated: 2026-01-02}
"""
QUESTIONS = """\
- {id: Q-001, ask: [peter-kral], owner: jana-novakova, question: 'Kedy príde server?', why: 'Bez neho  nie je nasadenie.', blocks: [A2], status: open, raised: 2026-01-03}
- {id: Q-002, ask: [jana-novakova], question: 'Kto podpíše?', blocks: [A1], status: answered, answer: 'Podpíše   riaditeľ.', raised: 2026-01-03}
"""


def ids(out):
    return sorted(line.split()[0] for line in out.split("\n") if line[:1] in ("A", "Q") and line[1:2] in "0123456789-")


# --- T1: príkazy bez testu -------------------------------------------------------------------

class CliCommandsTest(CliBase):
    def test_version(self):
        code, out = self.wiki("version")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), scaffold.version())
        self.assertNotEqual(out.strip(), "?")

    def test_schema_list_each_name_and_unknown(self):
        code, out = self.wiki("schema")
        self.assertEqual(code, 0, out)
        self.assertIn("registre:", out)
        names = list(schema.REGISTERS) + list(schema.PAGES)
        for name in names:
            self.assertIn(name, out)
            code, text = self.wiki("schema", name)
            self.assertEqual(code, 0, (name, text))
            self.assertTrue(text.strip(), name)
            self.assertNotIn("Traceback", text)
        code, out = self.wiki("schema", "nic-take")
        self.assertEqual(code, 2, out)
        self.assertIn("neznáma schéma `nic-take`", out)
        self.assertNotIn("Traceback", out)

    def test_no_arguments_prints_help(self):
        code, out = run_cli([])
        self.assertEqual(code, 2, out)
        self.assertIn("usage: wiki", out)

    def test_unknown_hook_kind(self):
        msg = self.path("msg.txt")
        write(msg, "update: x\n")
        code, out = self.wiki("hook", "pre-nic", msg)
        self.assertEqual(code, 2, out)
        self.assertIn("neznámy hook `pre-nic`", out)

    def test_check_today_valid_and_invalid(self):
        self.wiki("build")
        code, out = self.wiki("check", "--today", "2026-01-10")
        self.assertEqual(code, 0, out)
        self.assertIn("wiki check:", out)
        for command in (["check"], ["invariants", "--grade", "x.yaml"], ["agenda", "jana-novakova"]):
            for bad in ("zajtra", "2026-13-01", "10.1.2026"):
                code, out = self.wiki(*(command + ["--today", bad]))
                self.assertEqual(code, 2, (command, bad, out))
                self.assertNotIn("Traceback", out)
                self.assertIn("--today musí byť dátum YYYY-MM-DD", out)


# --- CLI1: skrytý príkaz `hook` --------------------------------------------------------------

class HelpTest(unittest.TestCase):
    def test_help_hides_hook_and_has_no_suppress_marker(self):
        code, out = run_cli(["--help"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("==SUPPRESS==", out)
        self.assertNotRegex(out, r"(?m)^\s+hook\b")
        self.assertNotIn(",hook,", out)
        for command in ("build", "check", "find", "agenda", "version"):
            self.assertRegex(out, r"(?m)^\s+%s\b" % command)


# --- B7: hook nad súborom, ktorý chýba alebo nie je UTF-8 ------------------------------------

class HookFileTest(CliBase):
    def test_missing_and_binary_message_file_is_clean_error(self):
        code, out = self.wiki("hook", "commit-msg", self.path("nie-je.txt"))
        self.assertNotEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("nie-je.txt", out)
        binary = self.path("msg.bin")
        with open(binary, "wb") as handle:
            handle.write(b"update: \xff\xfe\n")
        code, out = self.wiki("hook", "commit-msg", binary)
        self.assertNotEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("UTF-8", out)


# --- B13: prázdny výraz, záporné počty ------------------------------------------------------

class ArgumentRangesTest(CliBase):
    def test_empty_find_term_is_error(self):
        for term in ("", "   ", "\t"):
            code, out = self.wiki("find", term)
            self.assertEqual(code, 2, (term, out))
            self.assertNotIn("Traceback", out)
            self.assertIn("prázdny", out)

    def test_find_limit_and_recent_count_ranges(self):
        for args in (["find", "Sklad", "--limit", "-1"], ["recent", "-n", "0"], ["recent", "-n", "-1"],
                     ["recent", "-n", "x"]):
            code, out = self.wiki(*args)
            self.assertEqual(code, 2, (args, out))
            self.assertNotIn("Traceback", out)
        self.assertEqual(self.wiki("find", "Sklad", "--limit", "0")[0], 0)
        self.assertEqual(self.wiki("recent", "-n", "1")[0], 0)

    def test_recent_count_is_exact(self):
        for n in range(3):
            self.put("wiki/topics/t%d.md" % n, TOPIC_HEAD + "# T%d\n" % n)
            sh(["git", "add", "-A"], self.root)
            self.assertEqual(sh(["git", "commit", "-q", "--no-verify", "-m", "update: t%d" % n], self.root).returncode, 0)
        code, out = self.wiki("recent", "-n", "1")
        self.assertEqual(code, 0, out)
        heads = [line for line in out.split("\n") if line and not line.startswith(" ")]
        self.assertEqual(len(heads), 1, out)
        self.assertIn("update: t2", heads[0])
        heads = [line for line in self.wiki("recent", "-n", "2")[1].split("\n") if line and not line.startswith(" ")]
        self.assertEqual(len(heads), 2)


# --- B3: `wiki id` nad registrom, ktorý sa nedá načítať -------------------------------------

class NextIdBrokenRegisterTest(CliBase):
    def test_broken_register_is_error_not_first_id(self):
        self.put("wiki/records/tasks.yaml", TASKS)
        self.put("wiki/records/questions.yaml", QUESTIONS)
        self.assertEqual(self.wiki("id", "Q")[1].strip(), "Q-003")
        self.assertEqual(self.wiki("id", "A")[1].strip(), "A4")
        for command, rel in ((["id", "Q"], "wiki/records/questions.yaml"), (["id", "A"], "wiki/records/tasks.yaml"),
                             (["id", "P"], "wiki/records/tasks.yaml")):
            original = read(self.path(rel))
            self.put(rel, "a: [\n")
            code, out = self.wiki(*command)
            self.assertEqual(code, 2, (command, out))
            self.assertIn(rel, out)
            self.assertNotIn("Traceback", out)
            self.put(rel, original)
        self.put("wiki/archive/questions.yaml", "a: [\n")
        code, out = self.wiki("id", "Q")
        self.assertEqual(code, 2, out)
        self.assertIn("wiki/archive/questions.yaml", out)

    def test_missing_archive_is_fine(self):
        self.put("wiki/records/tasks.yaml", TASKS)
        self.assertFalse(os.path.exists(self.path("wiki/archive/tasks.yaml")))
        self.assertEqual(self.wiki("id", "A"), (0, "A4\n"))
        code, out = self.wiki("tasks", "--all")
        self.assertEqual(code, 0, out)
        self.assertIn("-- 3 úlohy", out)


# --- T4: filtre ----------------------------------------------------------------------------

class FiltersTest(CliBase):
    def setUp(self):
        super(FiltersTest, self).setUp()
        self.put("wiki/records/tasks.yaml", TASKS)
        self.put("wiki/records/questions.yaml", QUESTIONS)

    def test_task_filters(self):
        self.assertEqual(ids(self.wiki("tasks", "--status", "todo")[1]), ["A2"])
        self.assertEqual(ids(self.wiki("tasks", "--waiting-on", "peter-kral")[1]), ["A1"])
        self.assertEqual(ids(self.wiki("tasks", "--gate", "brana-a")[1]), ["A1"])
        self.assertEqual(ids(self.wiki("tasks", "--priority", "2")[1]), ["A2"])
        self.assertEqual(ids(self.wiki("tasks", "--person", "peter-kral")[1]), ["A1", "A2", "A3"])
        self.assertEqual(self.wiki("tasks", "--status", "nic")[0], 2)

    def test_question_filters_and_output(self):
        code, out = self.wiki("questions", "--blocks", "A2")
        self.assertEqual(code, 0, out)
        self.assertEqual(ids(out), ["Q-001"])
        self.assertIn("prečo: Bez neho nie je nasadenie.", out)
        self.assertIn("drží: A2", out)
        self.assertIn("zháňa: jana-novakova", out)
        out = self.wiki("questions", "--id", "Q-002")[1]
        self.assertIn("odpoveď: Podpíše riaditeľ.", out)
        self.assertEqual(ids(self.wiki("questions", "--open")[1]), ["Q-001"])

    def test_find_limit(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n" + "".join("sklad riadok %d\n" % n for n in range(4)))
        out = self.wiki("find", "riadok", "--limit", "1")[1]
        self.assertIn("wiki/topics/sklad.md (4)", out)
        self.assertIn("sklad riadok 0", out)
        self.assertNotIn("sklad riadok 1", out)
        self.assertIn("… a ďalšie 3", out)
        out = self.wiki("find", "riadok", "--limit", "3")[1]
        self.assertIn("… a ďalší 1", out)
        out = self.wiki("find", "riadok", "--limit", "0")[1]
        self.assertIn("wiki/topics/sklad.md (4)", out)
        self.assertNotIn("sklad riadok", out)

    def test_find_root_from_subdirectory(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\nSklad beží.\n")
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.path("wiki/topics"))
        code, out = run_cli(["find", "beží"])
        self.assertEqual(code, 0, out)
        self.assertIn("wiki/topics/sklad.md (1)", out)
        os.chdir(self.tmp)
        code, out = run_cli(["find", "beží"])
        self.assertEqual(code, 2, out)
        self.assertIn("wiki/wiki.yaml", out)


# --- C2: aliasy vo filtroch -----------------------------------------------------------------

class PersonAliasFilterTest(CliBase):
    def setUp(self):
        super(PersonAliasFilterTest, self).setUp()
        self.put("wiki/records/tasks.yaml", TASKS)
        self.put("wiki/records/questions.yaml", QUESTIONS)

    def test_alias_name_and_surname_resolve_to_slug(self):
        self.assertEqual(ids(self.wiki("tasks", "--owner", "Janka")[1]), ["A1"])
        self.assertEqual(ids(self.wiki("tasks", "--owner", "IT tím")[1]), ["A2"])
        self.assertEqual(ids(self.wiki("tasks", "--person", "Peťo")[1]), ["A1", "A2", "A3"])
        self.assertEqual(ids(self.wiki("tasks", "--waiting-on", "Kráľ")[1]), ["A1"])
        self.assertEqual(ids(self.wiki("questions", "--ask", "Peťo")[1]), ["Q-001"])
        self.assertEqual(ids(self.wiki("questions", "--owner", "Nováková")[1]), ["Q-001"])

    def test_ambiguous_alias_and_unknown_person_are_errors(self):
        self.put("wiki/records/people.yaml", read(self.path("wiki/records/people.yaml"))
                 + "\n- {slug: jana-mala, kind: person, name: Jana Malá, aliases: [Janka]}\n")
        for args in (["tasks", "--owner", "Janka"], ["questions", "--ask", "Janka"]):
            code, out = self.wiki(*args)
            self.assertEqual(code, 2, (args, out))
            self.assertIn("jana-mala", out)
            self.assertIn("jana-novakova", out)
            self.assertNotIn("Traceback", out)
        self.assertEqual(ids(self.wiki("tasks", "--owner", "jana-novakova")[1]), ["A1"])
        code, out = self.wiki("tasks", "--owner", "nikto-taky")
        self.assertEqual(code, 2, out)
        self.assertIn("`--owner nikto-taky`: osobu nepoznám", out)


# --- C1: diakritika a viac slov vo find -----------------------------------------------------

class FindFoldingTest(CliBase):
    def setUp(self):
        super(FindFoldingTest, self).setUp()
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\nS Novakovou sa dohodlo, že sklad beží v noci.\n"
                 "Cez deň je sklad zatvorený.\n")
        self.put("wiki/topics/noc.md", "---\ntitle: Noc\ntype: topic\nsummary: Čo beží v noci.\nupdated: 2026-01-10\n"
                 "sources: []\n---\n# Noc\nV noci sa nič nerobí.\n")

    def test_diacritics_fold_both_ways(self):
        out = self.wiki("find", "Novákovou")[1]
        self.assertIn("wiki/topics/sklad.md (1)", out)
        self.assertIn("  9: S Novakovou sa dohodlo", out)        # riadok podľa originálu, text nezmenený
        out = self.wiki("find", "den")[1]
        self.assertIn("Cez deň je sklad zatvorený.", out)
        out = self.wiki("find", "novakova")[1]
        self.assertIn("slug jana-novakova", out)
        self.assertIn("wiki/topics/sklad.md", out)

    def test_multi_word_needs_every_word_in_file(self):
        code, out = self.wiki("find", "sklad noci")
        self.assertEqual(code, 0, out)
        self.assertIn("wiki/topics/sklad.md", out)
        self.assertNotIn("wiki/topics/noc.md", out)
        self.assertIn("Cez deň je sklad zatvorený.", out)        # riadok s ktorýmkoľvek slovom
        out = self.wiki("find", "noci", "--files")[1]
        self.assertIn("wiki/topics/noc.md", out)
        self.assertIn("nič;", self.wiki("find", "sklad neexistuje")[1])

    def test_name_with_short_extra_word_is_not_a_name(self):
        # „Nováková PR“ nie je pád mena Nováková: hľadá sa po slovách a súbor bez „PR“ nevyhovuje
        out = self.wiki("find", "Nováková PR")[1]
        self.assertIn("+ PR  (v súbore všetky slová)", out)
        self.assertNotIn("wiki/topics/sklad.md", out)
        code, out = self.wiki("tasks", "--owner", "Nováková PR")
        self.assertEqual(code, 2, out)
        self.assertIn("osobu nepoznám", out)
        self.assertIn("slug jana-novakova", self.wiki("find", "jana-nováková")[1])

    def test_full_name_stays_one_term(self):
        self.put("wiki/topics/x.md", TOPIC_HEAD + "# X\nJanke to potvrdil tím.\n")
        out = self.wiki("find", "Jana Nováková")[1]
        self.assertIn("slug jana-novakova", out)
        self.assertIn("wiki/topics/x.md (1)", out)


# --- B6 a T4: drift ------------------------------------------------------------------------

CODE_HEAD = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: %s\n")


class DriftEdgeTest(CliBase):
    repo = "app"

    def setUp(self):
        super(DriftEdgeTest, self).setUp()
        self.clone = self.path("app")

    def make_clone(self):
        os.makedirs(self.clone)
        for args in (["init", "-q"], ["config", "user.email", EMAIL], ["config", "user.name", "Tester"]):
            sh(["git"] + args, self.clone)

    def commit(self, name, body):
        write(os.path.join(self.clone, name), body)
        sh(["git", "add", "-A"], self.clone)
        self.assertEqual(sh(["git", "commit", "-q", "-m", "zmena " + name], self.clone).returncode, 0)
        return sh(["git", "rev-parse", "--short", "HEAD"], self.clone).stdout.strip()

    def topic(self, code, name="sklad"):
        self.put("wiki/topics/%s.md" % name, CODE_HEAD % code + "# Sklad\n")

    def test_no_code_header(self):
        code, out = self.wiki("drift")
        self.assertEqual((code, out.strip()), (0, "žiadna téma nemá v hlavičke `code`"))

    def test_repo_null_missing_and_not_git(self):
        self.topic('{paths: [src/a.py], verified_at: "abc"}')
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("repo `app` tu nie je", out)
        os.makedirs(self.clone)          # priečinok je, ale nie je to git repozitár (je vnútri repa wiki)
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("nie je git repozitár", out)
        text = read(self.path("wiki/wiki.yaml")).replace('repo: "app"', "repo: null")
        self.put("wiki/wiki.yaml", text)
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("nie je `repo`", out)

    def test_invalid_specs_are_unverified(self):
        self.make_clone()
        first = self.commit("src/a.py", "a = 1\n")
        self.commit("src/b.py", "b = 1\n")
        cases = {
            "retazec": '{paths: "src/a.py", verified_at: "%s"}' % first,
            "prazdne": '{paths: [], verified_at: "%s"}' % first,
            "cislo": '{paths: [5], verified_at: "%s"}' % first,
            "bez-commitu": "{paths: [src/a.py]}",
            "pomlcka": '{paths: [src/a.py], verified_at: "--output=/tmp/x"}',
            "mapa": "src/a.py",
        }
        for name, spec in cases.items():
            self.topic(spec, name)
        self.topic('{paths: [src/a.py], verified_at: "%s"}' % first, "dobra")
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("ok wiki/topics/dobra.md", out)
        for name in cases:
            line = [ln for ln in out.split("\n") if "wiki/topics/%s.md" % name in ln]
            self.assertEqual(len(line), 1, (name, out))
            self.assertTrue(line[0].startswith("NEOVERENÉ "), (name, out))
            self.assertNotIn("DRIFT", line[0])
        self.assertIn("`code.paths`", [ln for ln in out.split("\n") if "prazdne.md" in ln][0])
        self.assertIn("`code.verified_at`", [ln for ln in out.split("\n") if "pomlcka.md" in ln][0])

    def test_rev_expression_is_resolved_once(self):
        self.make_clone()
        self.commit("src/a.py", "a = 1\n")
        self.commit("src/a.py", "a = 2\n")
        self.topic('{paths: [src/a.py], verified_at: "HEAD~1"}')
        code, out = self.wiki("drift")
        self.assertEqual(code, 1, out)
        self.assertIn("DRIFT wiki/topics/sklad.md: od HEAD~1 sa zmenilo src/a.py", out)

    def test_non_ancestor_commit(self):
        self.make_clone()
        self.commit("src/a.py", "a = 1\n")
        sh(["git", "checkout", "-q", "-b", "bokom"], self.clone)
        side = self.commit("src/a.py", "a = 9\n")
        sh(["git", "checkout", "-q", "-"], self.clone)
        self.topic('{paths: [src/a.py], verified_at: "%s"}' % side)
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("NEOVERENÉ wiki/topics/sklad.md: klon je starší než %s alebo je na inej vetve" % side, out)

    def test_failed_diff_is_unverified(self):
        self.make_clone()
        first = self.commit("src/a.py", "a = 1\n")
        self.topic('{paths: [src/a.py], verified_at: "%s"}' % first)
        real = query.git

        def failing(args, cwd, check=True):
            if args[0] == "diff":
                return real(["diff", "--no-such-flag"], cwd, check=False)
            return real(args, cwd, check=check)
        with mock.patch.object(query, "git", failing):
            code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("NEOVERENÉ wiki/topics/sklad.md: git diff zlyhal", out)
        self.assertNotIn("ok wiki/topics/sklad.md", out)


# --- B14b: agenda a register ľudí, ktorý sa nedá načítať -----------------------------------

class AgendaPeopleRegisterTest(OrgBase):
    def test_broken_people_register_is_named(self):
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.make_org()
        self.put("wiki/records/people.yaml", "a: [\n")
        code, out = self.wiki("agenda", "eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("A1", out)
        self.assertIn("wiki/records/people.yaml", out)
        code, out = self.wiki("agenda", "Peťo")         # Peťo je len v rozbitom registri projektu
        self.assertEqual(code, 2, out)
        self.assertIn("wiki/records/people.yaml", out)
        self.assertNotIn("Traceback", out)


# --- 0.1.12: stratený archív a register, z ktorého `find` a agenda neberú mená ----------------

class LostArchiveTest(CliBase):
    """B-2: archív, ktorý je v poslednom commite a na disku chýba, nie je prázdny."""

    def setUp(self):
        super(LostArchiveTest, self).setUp()
        self.put("wiki/records/tasks.yaml", TASKS.replace("status: todo", "status: done"))
        self.put("wiki/records/questions.yaml", QUESTIONS)
        self.build()
        sh(["git", "add", "-A"], self.root)
        self.assertEqual(sh(["git", "commit", "-q", "-m", "update: x"], self.root).returncode, 0)
        os.remove(self.path("wiki/archive/tasks.yaml"))

    def test_all_refuses_and_plain_listing_works(self):
        for args in (("tasks", "--all"), ("tasks", "--all", "--id", "A2")):
            code, out = self.wiki(*args)
            self.assertEqual(code, 2, out)
            self.assertIn("git checkout HEAD -- wiki/archive/tasks.yaml", out)
            self.assertNotIn("skús --all", out)
        self.assertEqual(self.wiki("tasks")[0], 0)
        self.assertEqual(self.wiki("questions", "--all")[0], 0)     # jej archív sa nestratil
        os.remove(self.path("wiki/archive/questions.yaml"))
        code, out = self.wiki("questions", "--all")
        self.assertEqual(code, 2, out)
        self.assertIn("git checkout HEAD -- wiki/archive/questions.yaml", out)

    def test_blocks_and_find_name_the_lost_archive(self):
        code, out = self.wiki("questions", "--blocks", "A77")
        self.assertEqual(code, 2, out)
        self.assertIn("wiki/archive/tasks.yaml", out)
        code, out = self.wiki("find", "--all", "sklad")
        self.assertEqual(code, 0, out)
        self.assertIn("wiki/archive/tasks.yaml", out)
        self.assertNotIn("wiki/archive/tasks.yaml", self.wiki("find", "sklad")[1])

    def test_missing_id_is_not_advised_to_use_all_twice(self):
        sh(["git", "checkout", "HEAD", "--", "wiki/archive/tasks.yaml"], self.root)
        code, out = self.wiki("tasks", "--all", "--id", "A99")
        self.assertEqual(code, 0, out)
        self.assertIn("bez výsledku: A99", out)
        self.assertNotIn("--all", out)
        self.assertIn("skús --all", self.wiki("tasks", "--id", "A99")[1])


class AliasRegisterTest(OrgBase):
    """B-4: keď sa register s menami nedá použiť, `find` a `agenda` to povedia."""

    def test_find_names_register_without_aliases(self):
        self.build()
        self.assertNotIn("pozor", self.wiki("find", "Janka")[1])
        for name in ("people", "systems", "glossary"):
            rel = "wiki/records/%s.yaml" % name
            original = read(self.path(rel))
            self.put(rel, "a: [\n")
            code, out = self.wiki("find", "Janka")
            self.assertEqual(code, 0, out)
            self.assertIn("pozor: register %s sa nedá načítať" % rel, out)
            os.remove(self.path(rel))
            self.assertIn("pozor: register %s chýba" % rel, self.wiki("find", "Janka")[1])
            self.put(rel, original)

    def test_find_names_unusable_org_register(self):
        self.make_org()
        self.assertNotIn("pozor", self.wiki("find", "Janka")[1])
        write(os.path.join(self.org, "records", "people.yaml"), "a: [\n")
        self.assertIn(os.path.join(self.org, "records", "people.yaml"), self.wiki("find", "Janka")[1])
        os.rename(self.org, self.org + "-inde")
        self.assertIn("pozor: %s" % self.org, self.wiki("find", "Janka")[1])

    def test_agenda_names_missing_people_register(self):
        self.make_org()
        os.remove(self.path("wiki/records/people.yaml"))
        code, out = self.wiki("agenda", "eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("register wiki/records/people.yaml chýba", out)
        code, out = self.wiki("agenda", "Peťo")
        self.assertEqual(code, 2, out)
        self.assertIn("register wiki/records/people.yaml chýba", out)


if __name__ == "__main__":
    unittest.main()
