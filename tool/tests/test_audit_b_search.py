# -*- coding: utf-8 -*-
"""Audit 0.1.10, B6 a B7: drift nad témou s chybnou hlavičkou, presnosť find, mien, ID a počtov.

Spustenie: cd tool/tests && python3 -m unittest test_audit_b_search -v
"""
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, TASK, TOPIC_HEAD, Base, OrgBase, sh  # noqa: E402

from wikitool import util  # noqa: E402

ROW = "- {id: %s, title: T, priority: 2, status: %s, owner: it-tim, updated: 2026-01-02}\n"
ASK = ("- {id: %s, ask: [it-tim], question: 'Kedy?', status: %s, answer: zajtra, raised: 2026-01-03}\n")
CODE = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: {paths: [src/a.py], verified_at: \"%s\"}\n")


class DriftBrokenHeaderTest(Base):
    repo = "app"

    def drift(self):
        code, out = self.wiki("drift")
        self.assertNotIn("Traceback", out)
        return code, out

    def broken(self):
        self.put("wiki/topics/zla.md", TOPIC_HEAD.replace("title: Sklad", "title: a: b") + "# Zlá\n")
        self.put("wiki/topics/neukoncena.md", "---\ntitle: X\n# Zlá\n")
        with open(self.path("wiki/topics/binarna.md"), "wb") as handle:
            handle.write(b"---\ntitle: \xff\n---\n")

    def assertBroken(self, code, out):
        self.assertEqual(code, 2, out)
        for name in ("zla", "neukoncena", "binarna"):
            self.assertRegex(out, r"(?m)^NEOVERENÉ wiki/topics/%s\.md: .+" % name)

    def test_only_broken_topics(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n")
        self.assertEqual(self.drift(), (0, "žiadna téma nemá v hlavičke `code`\n"))
        self.broken()
        self.assertBroken(*self.drift())

    def test_broken_topics_without_repo(self):
        self.put("wiki/topics/sklad.md", CODE % "abc" + "# Sklad\n")
        self.broken()
        code, out = self.drift()
        self.assertBroken(code, out)
        self.assertIn("repo `app` tu nie je", out)

    def test_broken_topics_next_to_verified_ones(self):
        clone = self.path("app")
        os.makedirs(os.path.join(clone, "src"))
        with open(os.path.join(clone, "src", "a.py"), "w") as handle:
            handle.write("a = 1\n")
        for args in (["init", "-q"], ["config", "user.email", EMAIL], ["config", "user.name", "T"], ["add", "-A"],
                     ["commit", "-q", "-m", "x"]):
            self.assertEqual(sh(["git"] + args, clone).returncode, 0)
        sha = sh(["git", "rev-parse", "HEAD"], clone).stdout.strip()
        self.put("wiki/topics/sklad.md", CODE % sha + "# Sklad\n")
        self.assertEqual(self.drift()[0], 0)
        self.broken()
        code, out = self.drift()
        self.assertBroken(code, out)
        self.assertIn("ok wiki/topics/sklad.md", out)


class FindNumberTest(Base):
    def test_term_ending_with_digit_does_not_match_longer_number(self):
        self.put("wiki/records/tasks.yaml", ROW % ("P1", "todo") + ROW % ("P10", "todo"))
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\nP10 beží, verzia 0.1.10.\n")
        self.put("wiki/topics/b.md", TOPIC_HEAD + "# B\nP1-ku robí tím, p1. Verzia 0.1.1.\n")
        out = self.wiki("find", "P1")[1]
        self.assertIn("wiki/records/tasks.yaml (1)", out)
        self.assertIn("wiki/topics/b.md (1)", out)
        self.assertNotIn("a.md", out)
        self.assertIn("wiki/topics/a.md (1)", self.wiki("find", "P10")[1])
        out = self.wiki("find", "0.1.1", "--files")[1]
        self.assertIn("b.md", out)
        self.assertNotIn("a.md", out)
        self.assertIn("wiki/topics/a.md", self.wiki("find", "P")[1])        # bez číslice na konci ako doteraz


    def test_nothing_found_explains_the_number_rule(self):
        self.put("wiki/records/tasks.yaml", ROW % ("P10", "todo"))
        self.put("wiki/records/questions.yaml", ASK % ("Q-001", "open"))
        for term in ("P1", "Q-00", "2026-0", "úloha P1"):
            self.assertIn("číslo na konci slova hľadám celé (`P1` nenájde `P10`)", self.wiki("find", term)[1], term)
        for term in ("neexistuje", "P10"):
            self.assertNotIn("číslo na konci", self.wiki("find", term)[1], term)


class ExactNameTest(OrgBase):
    PEOPLE = ("- {slug: peter-novak, kind: person, name: Peter Novák}\n"
              "- {slug: eva-novakova, kind: person, name: Eva Nováková}\n"
              "- {slug: it-tim, kind: team, name: IT tím}\n")

    def setUp(self):
        super(ExactNameTest, self).setUp()
        self.put("wiki/records/people.yaml", self.PEOPLE)
        self.put("wiki/records/tasks.yaml", TASK % "eva-novakova"
                 + "\n" + (TASK % "peter-novak").replace("A1", "A2"))

    def test_filter_and_agenda_prefer_exact_form(self):
        for term, ident in (("Nováková", "A1"), ("novakova", "A1"), ("Novák", "A2"), ("Peter Novák", "A2")):
            code, out = self.wiki("tasks", "--owner", term)
            self.assertEqual(code, 0, (term, out))
            self.assertEqual(re.findall(r"(?m)^A\d", out), [ident], term)
            code, out = self.wiki("agenda", term)
            self.assertEqual(code, 0, (term, out))
            self.assertEqual(re.findall(r"(?m)^  (A\d)", out), [ident], term)

    def test_inflected_form_is_still_ambiguous(self):
        for command in (["tasks", "--owner", "Novákov"], ["agenda", "Novákov"]):
            code, out = self.wiki(*command)
            self.assertEqual(code, 2, out)
            self.assertIn("nejednoznačné", out)

    def test_two_exact_forms_are_ambiguous(self):
        self.put("wiki/records/people.yaml", self.PEOPLE + "- {slug: jan-novak, kind: person, name: Ján Novák}\n")
        for command in (["tasks", "--owner", "Novák"], ["agenda", "Novák"]):
            code, out = self.wiki(*command)
            self.assertEqual(code, 2, out)
            self.assertIn("jan-novak, peter-novak", out)


class ClosedStatusHintTest(Base):
    def setUp(self):
        super(ClosedStatusHintTest, self).setUp()
        self.put("wiki/records/tasks.yaml", ROW % ("A1", "todo") + ROW % ("A2", "done") + ROW % ("A3", "cancelled"))
        self.put("wiki/records/questions.yaml", ASK % ("Q-001", "open") + ASK % ("Q-002", "answered")
                 + ASK % ("Q-003", "obsolete"))
        self.build()

    def test_closed_status_without_all_points_to_all(self):
        for command, status in (("tasks", "done"), ("tasks", "cancelled"),
                                ("questions", "answered"), ("questions", "obsolete")):
            code, out = self.wiki(command, "--status", status)
            self.assertEqual(code, 0, out)
            self.assertIn("-- 0 ", out)
            self.assertIn("`--all`", out, (command, status))
            code, out = self.wiki(command, "--status", status, "--all")
            self.assertIn("-- 1 ", out)
            self.assertNotIn("`--all`", out)

    def test_open_filter_has_no_hint(self):
        for command, status in (("tasks", "done"), ("questions", "answered")):
            code, out = self.wiki(command, "--open", "--status", status)
            self.assertIn("-- 0 ", out)
            self.assertNotIn("--all", out)

    def test_open_status_has_no_hint(self):
        for command, status in (("tasks", "todo"), ("questions", "open")):
            code, out = self.wiki(command, "--status", status)
            self.assertIn("-- 1 ", out)
            self.assertNotIn("--all", out)


class NextIdCaseTest(Base):
    def test_existing_prefix_is_reused(self):
        self.put("wiki/records/tasks.yaml", ROW % ("P1", "todo") + ROW % ("web-07", "todo"))
        self.put("wiki/archive/tasks.yaml", ROW % ("P4", "done"))
        self.assertEqual(self.wiki("id", "p"), (0, "P5\n"))
        self.assertEqual(self.wiki("id", "P"), (0, "P5\n"))
        self.assertEqual(self.wiki("id", "WEB"), (0, "web-08\n"))
        self.assertEqual(self.wiki("id", "x"), (0, "x1\n"))

    def test_both_cases_exist(self):
        self.put("wiki/records/tasks.yaml", ROW % ("P1", "todo") + ROW % ("p6", "todo"))
        self.assertEqual(self.wiki("id", "p"), (0, "p7\n"))
        self.assertEqual(self.wiki("id", "P"), (0, "P7\n"))


class IdenticalCopyTest(Base):
    """Po prerušenom builde je položka v records/ aj v archive/; výpis ju ukáže raz."""

    def test_identical_copy_is_counted_once(self):
        self.put("wiki/records/tasks.yaml", ROW % ("A1", "done") + ROW % ("A2", "todo"))
        self.put("wiki/archive/tasks.yaml", ROW % ("A1", "done"))
        self.assertIn("-- 2 úlohy", self.wiki("tasks", "--all")[1])
        self.put("wiki/records/questions.yaml", ASK % ("Q-001", "answered"))
        self.put("wiki/archive/questions.yaml", ASK % ("Q-001", "answered"))
        self.assertIn("-- 1 otázka", self.wiki("questions", "--all")[1])

    def test_different_copy_is_shown_twice(self):
        self.put("wiki/records/tasks.yaml", ROW % ("A1", "todo"))
        self.put("wiki/archive/tasks.yaml", ROW % ("A1", "done"))
        self.assertIn("-- 2 úlohy", self.wiki("tasks", "--all")[1])


class SmallThingsTest(Base):
    def test_natural_key_and_version_key_survive_superscripts(self):
        self.assertEqual(sorted(["m²", "A10", "²", "A²", "A9"], key=util.natural_key),
                         ["A9", "A10", "A²", "m²", "²"])
        self.assertIsNone(util.version_key("0.1.²"))
        self.assertEqual(util.version_key("0.1.10"), (0, 1, 10))

    def test_git_output_that_is_not_utf8(self):
        res = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.root, stdout=subprocess.PIPE,
                             input=b"caf\xe9 v \xc4\x8dase\n")
        out = util.git(["cat-file", "blob", res.stdout.decode().strip()], self.root).stdout
        self.assertEqual(out, "caf\ufffd v čase\n")

    def test_git_output_does_not_depend_on_locale(self):
        self.put("wiki/work/x.txt", "x\n")
        self.build()
        sh(["git", "add", "-A"], self.root)
        self.assertEqual(sh(["git", "commit", "-q", "-m", "update: čas"], self.root).returncode, 0)
        env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
        res = sh([sys.executable, "-c", "import sys; sys.path[:0] = [%r]; from wikitool import util; "
                  "print(ascii(util.git(['log', '-1', '--format=%%s'], %r).stdout))"
                  % (os.path.dirname(os.path.dirname(util.__file__)), self.root)], self.root, env)
        self.assertEqual(res.stdout, "'update: \\u010das\\n'\n")


if __name__ == "__main__":
    unittest.main()
