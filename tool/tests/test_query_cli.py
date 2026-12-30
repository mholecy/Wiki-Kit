# -*- coding: utf-8 -*-
"""Audit WS-D: dotazy (find, tasks, questions, id, recent, drift), príkazový riadok a agenda.

Spustenie: cd tool/tests && python3 -m unittest test_query_cli -v
"""
import contextlib
import io
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, TASK, TOOL, TOPIC_HEAD, Base, OrgBase, lock, run_split, sh  # noqa: E402

from wikitool import build, cli, config, hooks, query, scaffold, schema  # noqa: E402
from wikitool.pages import Page  # noqa: E402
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


class ControlCharactersTest(CliBase):
    """Riadiaci znak z registra, stránky či správy commitu neovláda terminál a položka ostane na riadku (B-20)."""
    RED = "\x1b[31m"

    def assertLine(self, out, line):
        self.assertTrue(out.replace("\n", "").isprintable(), ascii(out))
        self.assertIn(line, out.split("\n"), ascii(out))

    def test_listings(self):
        self.put("wiki/records/tasks.yaml", TASKS.replace("title: Zmluva", 'title: "Zml\\e[31muva\\nA9  P1"'))
        self.put("wiki/records/questions.yaml", QUESTIONS.replace("'Kedy príde server?'", '"Kedy\\e[31m\\nserver?"'))
        head = "A1  P1  in_progress  jana-novakova  [brana-a]  Zml\\x1b[31muva\\nA9  P1"
        self.assertLine(self.wiki("tasks")[1], head)
        self.assertLine(self.wiki("questions")[1], "Q-001  open  → peter-kral  Kedy\\x1b[31m\\nserver?")
        out = self.wiki("agenda", "--today", "2026-01-10", "jana-novakova")[1]
        self.assertTrue(out.replace("\n", "").isprintable(), ascii(out))
        self.assertEqual(len([line for line in out.split("\n") if "Zml\\x1b[31muva\\nA9  P1" in line]), 1, out)

    def test_find_and_recent(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\nzásoby %sčervené\n" % self.RED)
        self.assertLine(self.wiki("find", "zásoby")[1], "  9: zásoby \\x1b[31mčervené")
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-q", "--no-verify", "-m", "update: %sa\n\ntelo %sb" % (self.RED, self.RED)], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        out = self.wiki("recent")[1]
        self.assertLine(out, "    telo \\x1b[31mb")
        self.assertIn(" update: \\x1b[31ma\n", out)

    def test_invariants(self):
        self.put("wiki/checks/invariants.yaml", '- {id: I1, question: "Kto\\e[31m?", must_contain: ["ja\\e[31mna"], reviewed: 2026-01-02}\n')
        self.assertLine(self.wiki("invariants")[1], "I1: Kto\\x1b[31m?")
        self.put("odpovede.yaml", '"I1": nik\n"I\\e[31m2\\n": x\n')
        out = self.wiki("invariants", "--grade", self.path("odpovede.yaml"))[1]
        self.assertTrue(out.replace("\n", "").isprintable(), ascii(out))
        self.assertIn("pozor: I\\x1b[31m2\\n nie je v ", out)

    def test_error_and_refused_commit(self):
        self.assertLine(self.wiki("tasks", "--gate", "x%s" % self.RED)[1],
                        "wiki: `--gate x\\x1b[31m`: bránu (wiki/wiki.yaml) nepoznám")
        write(self.path("msg.txt"), "zle%s\n" % self.RED)
        code, out = self.wiki("hook", "commit-msg", self.path("msg.txt"))
        self.assertEqual(code, 1, out)
        self.assertTrue(out.replace("\n", "").isprintable(), ascii(out))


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


class TerminalOutputTest(CliBase):
    """B-20: znak z cesty, argumentu či chyby systému neovláda terminál ani v príkazoch, ktoré nič nevypisujú z wiki."""
    ESC = "\x1b[31m"

    def assertClean(self, result, code, *texts):
        self.assertEqual(result[0], code, result)
        self.assertTrue(result[1].replace("\n", "").isprintable(), ascii(result[1]))
        for text in ("\\x1b[31m",) + texts:
            self.assertIn(text, result[1])

    def test_new_project_and_org(self):
        for name, args in (("novy", ["init", "--name", "P"]), ("prevzaty", ["init", "--name", "P", "--adopt"]),
                           ("org", ["init-org"])):
            path = os.path.join(self.tmp, name + self.ESC)
            if name == "prevzaty":
                sh(["git", "init", "-q", path], self.tmp)
            self.assertClean(run_cli(args + [path, "--email", EMAIL]), 0, name)

    def test_guard_and_refused_hooks(self):
        clone = os.path.join(self.tmp, "klon" + self.ESC)
        sh(["git", "init", "-q", clone], self.tmp)
        self.assertClean(self.wiki("guard-repo", clone, "--install"), 0, "stráž nasadená")
        error = hooks.HookWriteError("/x" + self.ESC, OSError(13, "nie"))
        with mock.patch.object(hooks, "install_own", side_effect=error):
            self.assertClean(self.wiki("hooks"), 1, "spusti sám v termináli", "\n    ")

    def test_upgrade(self):
        with mock.patch.object(scaffold, "upgrade", return_value=["kit " + self.ESC]):
            self.assertClean(self.wiki("upgrade"), 0, "- kit ")

    def test_system_error(self):
        error = PermissionError(13, "Permission denied", "/x" + self.ESC)
        with mock.patch.object(build, "run", side_effect=error), mock.patch.object(cli, "_drop_output"):
            self.assertClean(self.wiki("build"), 2, "príkaz som nedokončil")

    def test_line_break_in_a_path(self):
        path = os.path.join(self.tmp, "a\nb")
        for args in (["init", path, "--name", "P"], ["init-org", path + "2"]):
            out = run_cli(args + ["--email", EMAIL])[1]
            self.assertIn("a\\nb", out.split("\n")[0])
        for number in "34":
            sh(["git", "init", "-q", path + number], self.tmp)
        self.assertIn("a\\nb4\n", run_cli(["init", path + "4", "--name", "P", "--adopt", "--email", EMAIL])[1])
        self.assertIn("a\\nb3 (zmenené", self.wiki("guard-repo", path + "3", "--install")[1])
        with mock.patch.object(build, "run", side_effect=PermissionError(13, "nie", "/a\nb")), \
                mock.patch.object(cli, "_drop_output"):
            self.assertEqual(self.wiki("build"), (2, "wiki: /a\\nb: nie; príkaz som nedokončil\n"))

    def test_wrong_argument(self):
        self.assertClean(self.wiki("recent", "-n", "x" + self.ESC), 2, "nie je celé číslo", "usage: wiki recent")
        self.assertClean(self.wiki("tasks", "--x" + self.ESC), 2, "unrecognized arguments")

    def test_every_output_goes_through_one_place(self):
        """Nový `print` mimo `say` by dieru otvoril znova."""
        folder = os.path.dirname(cli.__file__)
        found = [(name, line.strip()) for name in sorted(os.listdir(folder)) if name.endswith(".py")
                 for line in read(os.path.join(folder, name)).split("\n")
                 if re.search(r"\bprint\(|std(out|err)\.write", line)]
        self.assertEqual(found, [("cli.py", "print(output_text(text.split(\"\\n\")), file=file)")])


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

    def test_git_spells_the_folder_in_other_letters(self):
        """B-22: v gite je `Wiki/archive/…`; build by stratu zakryl novým archívom."""
        sh(["git", "reset", "-q", "--hard"], self.root)
        if not os.path.exists(self.path("WIKI")):
            self.skipTest("disk rozlišuje veľkosť písmen: je to iný priečinok")
        os.rename(self.path("wiki"), self.path("docasny"))
        os.rename(self.path("docasny"), self.path("Wiki"))
        for args in (["rm", "-r", "-q", "--cached", "."], ["add", "-A"], ["commit", "-q", "--no-verify", "-m", "x"]):
            self.assertEqual(sh(["git"] + args, self.root).returncode, 0)
        os.remove(self.path("wiki/archive/tasks.yaml"))
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertFalse(os.path.exists(self.path("wiki/archive/tasks.yaml")))
        advice = "git checkout HEAD -- Wiki/archive/tasks.yaml"
        self.assertIn("wiki/archive/tasks.yaml: archív", out)
        self.assertIn(advice, out)
        self.assertIn(advice, self.wiki("tasks", "--all")[1])
        self.assertEqual(sh(advice.split(), self.root).returncode, 0)
        os.remove(self.path("wiki/records/tasks.yaml"))         # B-24: živý register radí rovnako
        advice = "git checkout HEAD -- Wiki/records/tasks.yaml"
        for command in ("build", "check"):
            self.assertIn(advice, self.wiki(command)[1])
        self.assertEqual(sh(advice.split(), self.root).returncode, 0)
        self.assertEqual(self.wiki("build")[0], 0)

    def test_other_folder_on_a_case_sensitive_disk(self):
        """Keď sú `Wiki/` a `wiki/` naozaj dva priečinky, archív z jedného druhému nechýba."""
        for path in ("Wiki/archive/tasks.yaml", "wiki/Archive/tasks.yaml", "wiki/archive/Tasks.yaml"):
            listed = mock.Mock(returncode=0, stdout=path + "\0")
            with mock.patch.object(build, "git", return_value=listed):
                for folds in (False, True):
                    with mock.patch.object(os.path, "samefile", side_effect=lambda one, two: one == two or folds):
                        self.assertEqual(self.wiki("tasks", "--all")[0], 2 if folds else 0, (path, folds))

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


class MainErrorsTest(Base):
    """Audit 0.1.10, B5: chyba systému je jedna veta s kódom 2, zavretá rúra je ticho, prerušenie je kód 130."""

    def test_os_error_is_one_sentence(self):
        self.put("wiki/records/glossary.yaml", "- {term: sklad, meaning: Budova}\n")
        lock(self, self.path("wiki/records"))
        res = run_split(self.root, "build")
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(len(res.stderr.strip().split("\n")), 1, res.stderr)
        self.assertIn("wiki/records", res.stderr)
        self.assertIn("Permission denied", res.stderr)

    def test_os_error_without_file_name(self):
        with mock.patch.object(query, "tasks", side_effect=OSError("disk je preč")):
            code, out = self.wiki("tasks")
        self.assertEqual(code, 2, out)
        self.assertEqual(out, "wiki: disk je preč; príkaz som nedokončil\n")

    def test_keyboard_interrupt_is_130(self):
        with mock.patch.object(query, "tasks", side_effect=KeyboardInterrupt):
            code, out = self.wiki("tasks")
        self.assertEqual(code, 130)
        self.assertNotIn("Traceback", out)

    def test_programming_error_is_not_hidden(self):
        with mock.patch.object(query, "tasks", side_effect=RuntimeError("chyba nástroja")):
            with self.assertRaises(RuntimeError):
                self.wiki("tasks")

    def closed_pipe(self, unbuffered, *args):
        """Nástroj so stdout do rúry, ktorú už nikto nečíta (ako `wiki … | head -0`)."""
        reader, writer = os.pipe()
        os.close(reader)
        try:
            return subprocess.run([sys.executable, os.path.join(TOOL, "wiki"), "--root", self.root] + list(args),
                                  env=dict(os.environ, PYTHONUNBUFFERED=unbuffered), stdout=writer,
                                  stderr=subprocess.PIPE, universal_newlines=True)
        finally:
            os.close(writer)

    def test_broken_pipe_is_quiet(self):
        self.put("wiki/work/dlha.md", "slovo\n" * 20000)
        for args in (("version",), ("schema", "tasks"), ("find", "slovo", "--limit", "20000"), ("--help",),
                     ("tasks", "--help"), ()):
            for unbuffered in ("", "1"):        # s PYTHONUNBUFFERED zlyhá už zápis, nie až flush na konci
                res = self.closed_pipe(unbuffered, *args)
                self.assertEqual(res.stderr, "", (args, unbuffered))
                self.assertEqual(res.returncode, 141, (args, unbuffered))

    def test_closed_stdout_and_failed_write_do_not_crash(self):
        tool = [sys.executable, os.path.join(TOOL, "wiki"), "version"]
        res = subprocess.run(["sh", "-c", '"$@" >&-', "sh"] + tool, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        for closed in (">&-", ">&- 2>&-"):          # nápoveda ide na stderr, alebo nemá kam
            res = subprocess.run(["sh", "-c", '"$@" ' + closed, "sh"] + tool[:2] + ["--help"], stderr=subprocess.PIPE,
                                 universal_newlines=True)
            self.assertEqual((res.returncode, "usage: wiki" in res.stderr), (0, "2" not in closed), res.stderr)
        for command in ("version", "--help"):
            for unbuffered in ("", "1"):
                with open(os.devnull) as only_read:         # zápis zlyhá ako na plnom disku
                    res = subprocess.run(tool[:2] + [command], env=dict(os.environ, PYTHONUNBUFFERED=unbuffered),
                                         stdout=only_read, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(res.returncode, 2, (command, unbuffered, res.stderr))
                self.assertEqual(len(res.stderr.strip().split("\n")), 1, res.stderr)
                self.assertIn("príkaz som nedokončil", res.stderr)


DECISION = ("---\ntitle: Zálohy raz denne\ntype: decision\nstatus: %s\ndate: 2026-01-02\n%s---\n# D-001\n")


class DecisionPeopleOrgTest(OrgBase):
    """Audit WS-R2, C3: kto rozhoduje, v org vrstve a v agende."""

    def test_org_slug_is_known(self):
        self.make_org()
        self.put("wiki/decisions/D-001-zalohy.md", DECISION % ("proposed", "decided_by: eva-mala\n"))
        self.assertNotIn("unknown-person", self.codes())

    def test_agenda_lists_open_decisions(self):
        self.make_org()
        self.put("wiki/decisions/D-001-zalohy.md", DECISION % ("proposed", "proposed_by: jana-novakova\n"
                                                                "decided_by: eva-mala\n"))
        for ident, title, status, people in (
                ("D-002-sklad", "Sklad", "proposed", "proposed_by: eva-mala\n"),
                ("D-003-hotove", "Hotové", "decided", "decided_by: eva-mala\n"),
                ("D-004-ine", "Iné", "proposed", "proposed_by: eva-mala\ndecided_by: jana-novakova\n")):
            self.put("wiki/decisions/%s.md" % ident, DECISION.replace("D-001", ident[:5]).replace(
                "Zálohy raz denne", title) % (status, people))
        code, out = self.wiki("agenda", "--today", "2026-01-10", "eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("\nRozhoduje\n", out)
        section = out.split("\nRozhoduje\n")[1].split("\n\n")[0]
        self.assertIn("D-001  Zálohy raz denne", section)
        self.assertIn("Test", section)
        self.assertIn("D-002  Sklad", section)
        self.assertIn("`proposed_by`", section.split("D-002")[1].split("\n")[0])  # kto rozhodne, nik neurčil
        for absent in ("D-003", "D-004"):
            self.assertNotIn(absent, out)
        self.assertIn("rozhoduje 2", out.strip().split("\n")[-1])
        code, out = self.wiki("agenda", "--today", "2026-01-10", "jana-novakova")
        self.assertIn("D-004", out)
        self.assertNotIn("D-001", out)


class OpenDecisionsLoadTest(Base):
    """Audit WS-R2, review: agenda číta len stránky rozhodnutí."""

    def test_only_decision_pages_are_loaded(self):
        from wikitool import agenda
        self.put("wiki/decisions/D-001-zalohy.md", DECISION % ("proposed", "proposed_by: jana-novakova\n"))
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n")
        seen = []
        real = Page.__init__

        def spy(page, root, relpath):
            seen.append(relpath)
            real(page, root, relpath)
        with mock.patch.object(Page, "__init__", spy):
            found, broken = agenda._open_decisions(config.load(self.root))
        self.assertEqual([ident for ident, _meta in found], ["D-001"])
        self.assertEqual(broken, [])
        self.assertEqual(seen, ["wiki/decisions/D-001-zalohy.md"])


if __name__ == "__main__":
    unittest.main()
