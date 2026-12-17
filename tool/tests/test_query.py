# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: čítanie: `find`, `tasks`, `questions`, `id`, `drift`.

Spustenie: cd tool/tests && python3 -m unittest test_query -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import TASK, TOPIC_HEAD, WORK_HEAD, Base, CloneBase, sh  # noqa: E402

from wikitool.util import read, write  # noqa: E402


class QueryTest(Base):
    def setUp(self):
        super(QueryTest, self).setUp()
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Zmluva, gate: brana-a, priority: 1, status: in_progress, owner: jana-novakova,"
                 " waiting_on: [peter-kral], updated: 2026-01-02, note: Čaká sa na podpis.}\n"
                 "- {id: A2, title: Server, priority: 2, status: todo, owner: it-tim, with: [peter-kral], updated: 2026-01-02}\n"
                 "- {id: A3, title: Stará, priority: 2, status: done, owner: peter-kral, updated: 2026-01-02}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-007, ask: [peter-kral], question: 'Kedy príde server?', blocks: [A2], status: open, raised: 2026-01-03}\n")
        self.put("wiki/records/glossary.yaml", "- {term: redakcia, meaning: Odstránenie osobných údajov, aliases: [redakc, redact]}\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\nJanke to potvrdil Peťov tím. S Novákovou sa dohodlo, "
                 "že redaction beží v noci a redakciu nikto nevypína.\n")
        self.build()

    def test_find_uses_aliases_and_inflection(self):
        code, out = self.wiki("find", "Janka")
        self.assertIn("slug jana-novakova", out)
        self.assertIn("wiki/topics/sklad.md (1)", out)
        self.assertIn("wiki/records/tasks.yaml (1)", out)
        self.assertNotIn("archive", out)
        self.assertIn("wiki/archive/tasks.yaml", self.wiki("find", "peter-kral", "--all", "--files")[1])
        out = self.wiki("find", "redakcia")[1]
        self.assertIn("redaction beží v noci a redakciu", out)
        self.assertIn("nič;", self.wiki("find", "neexistuje")[1])
        self.assertIn("wiki/SCHEMA.md", self.wiki("find", "neexistuje", "--all")[1])

    def test_task_and_question_filters(self):
        out = self.wiki("tasks", "--open", "--person", "peter-kral")[1]
        self.assertIn("A1  P1  in_progress  jana-novakova  [brana-a]  Zmluva", out)
        self.assertIn("A2", out)
        self.assertIn("-- 2 úlohy", out)
        self.assertIn("-- 1 úloha", self.wiki("tasks", "--owner", "peter-kral", "--all")[1])
        self.assertIn("-- 0 úloh", self.wiki("tasks", "--owner", "peter-kral")[1])
        self.assertIn("poznámka (2026-01-02): Čaká sa na podpis.", self.wiki("tasks", "--id", "A1")[1])
        out = self.wiki("questions", "--open", "--ask", "peter-kral")[1]
        self.assertIn("Q-007  open  → peter-kral  Kedy príde server?", out)
        self.assertEqual(self.wiki("id", "Q")[1].strip(), "Q-008")
        self.assertEqual(self.wiki("id", "D")[1].strip(), "D-001")

    def test_recent_hides_work_commits(self):
        sh(["git", "add", "-A"], self.root)
        sh(["git", "commit", "-q", "-m", "update: úlohy a otázky"], self.root)
        self.put("wiki/work/x.md", WORK_HEAD % "2026-01-05")
        self.build()
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-q", "-m", "work: poznámky"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        out = self.wiki("recent")[1]
        self.assertIn("update: úlohy a otázky", out)
        self.assertNotIn("work: poznámky", out)
        self.assertIn("work: poznámky", self.wiki("recent", "--work")[1])


class Review2DriftTest(CloneBase):
    guard = None

    def commit(self, name, body):
        write(os.path.join(self.clone, name), body)
        sh(["git", "add", "-A"], self.clone)
        self.assertEqual(sh(["git", "commit", "-m", "zmena " + name], self.clone).returncode, 0)

    def test_drift_understands_globs(self):
        self.commit("src/a.py", "a = 1\n")
        self.commit("src/poznamka.txt", "text\n")
        first = sh(["git", "rev-parse", "--short", "HEAD"], self.clone).stdout.strip()
        head = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: {paths: [\"%s\"], verified_at: \"%s\"}\n")
        self.put("wiki/topics/sklad.md", head % ("src/*.py", first) + "# Sklad\n")
        code, out = self.wiki("drift")
        self.assertEqual(code, 0, out)
        self.assertIn("ok wiki/topics/sklad.md", out)
        self.commit("src/poznamka.txt", "iný text\n")
        self.assertEqual(self.wiki("drift")[0], 0)
        self.commit("src/a.py", "a = 2\n")
        code, out = self.wiki("drift")
        self.assertEqual(code, 1, out)
        self.assertIn("DRIFT wiki/topics/sklad.md: od %s sa zmenilo src/a.py" % first, out)
        self.put("wiki/topics/sklad.md", head % ("src/*.rs", first) + "# Sklad\n")
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("vzoru `src/*.rs` v repe nič nezodpovedá", out)


class QueryIdsTest(Base):
    """0.1.6, bod 2: `wiki questions -v` a viac ID za `--id`."""

    def setUp(self):
        super(QueryIdsTest, self).setUp()
        self.put("wiki/sources/2026-01-05-call.md", "---\ntitle: Call\ntype: source\ndate: 2026-01-05\nactors: []\n"
                 "---\n# Call\n")
        self.put("wiki/records/tasks.yaml", "".join(
            "- {id: A%d, title: Úloha %d, priority: 2, status: todo, owner: it-tim, updated: 2026-01-05}\n" % (n, n)
            for n in range(1, 4)))
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [peter-kral], owner: jana-novakova, question: 'Kedy?', status: open,"
                 " raised: 2026-01-05, sources: [sources/2026-01-05-call.md]}\n"
                 "- {id: Q-002, ask: [peter-kral], question: 'Kto?', status: open, raised: 2026-01-05}\n"
                 "- {id: Q-019, ask: [it-tim], question: 'Kde?', status: open, raised: 2026-01-05}\n")
        self.build()

    def ids(self, out, prefix):
        return sorted(line.split()[0] for line in out.split("\n") if line.startswith(prefix))

    def test_questions_verbose_shows_sources_owner_and_answer(self):
        code, out = self.wiki("questions", "--id", "Q-001", "-v")
        self.assertEqual(code, 0, out)
        self.assertIn("zdroje: sources/2026-01-05-call.md", out)
        self.assertIn("zháňa: jana-novakova", out)
        self.assertNotIn("zdroje:", self.wiki("questions", "--id", "Q-001")[1])
        code, out = self.wiki("questions", "--verbose", "--id", "Q-002")
        self.assertEqual(code, 0, out)
        self.assertNotIn("zdroje:", out)

    def test_many_ids_in_every_form(self):
        for args in (["--id", "Q-001", "Q-019"], ["--id", "Q-001,Q-019"], ["--id", "Q-001", "--id", "Q-019"],
                     ["--id", "Q-001, Q-019,"], ["--id", "Q-001", "--open", "--id", "Q-019"]):
            code, out = self.wiki("questions", *args)
            self.assertEqual(code, 0, (args, out))
            self.assertEqual(self.ids(out, "Q-"), ["Q-001", "Q-019"], args)
        for args in (["--id", "A1", "A3"], ["--id", "A1,A3"], ["--id", "A1", "--id", "A3", "-v"]):
            code, out = self.wiki("tasks", *args)
            self.assertEqual(code, 0, (args, out))
            self.assertEqual(self.ids(out, "A"), ["A1", "A3"], args)

    def test_unknown_id_is_reported_without_crash(self):
        code, out = self.wiki("questions", "--id", "Q-001", "Q-999")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.ids(out, "Q-"), ["Q-001"])
        self.assertRegex(out, r"(?m)^-- .*Q-999")
        code, out = self.wiki("tasks", "--id", "ZZ9,A2")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^-- .*ZZ9")

    def test_id_without_any_id_is_a_clear_error(self):
        # Review 1, m2: `--id ''` vracal „0 otázok“ bez vysvetlenia.
        for command in ("tasks", "questions"):
            for args in (["--id", ""], ["--id", ","], ["--id", " , "], ["--id", "", ""]):
                code, out = self.wiki(command, *args)
                self.assertEqual(code, 2, (command, args, out))
                self.assertNotIn("Traceback", out)
                self.assertIn("--id", out)
                self.assertIn("žiadne ID", out)


class FindRobustTest(Base):
    """Recenzia 1 m6: `wiki find` nespadne na súbore, ktorý nie je UTF-8 alebo sa nedá prečítať."""

    def test_find_skips_unreadable_files_with_note(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\nSklad beží.\n")
        with open(self.path("wiki/topics/bin.md"), "wb") as handle:
            handle.write(b"\xff\xfe\x00Sklad")
        self.put("wiki/topics/zamknuta.md", "# Sklad\n")
        os.chmod(self.path("wiki/topics/zamknuta.md"), 0)
        self.addCleanup(os.chmod, self.path("wiki/topics/zamknuta.md"), 0o644)
        code, out = self.wiki("find", "Sklad")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("wiki/topics/sklad.md (", out)
        skipped = [line for line in out.split("\n") if "preskočil" in line]
        self.assertEqual(len(skipped), 1, out)
        self.assertIn("wiki/topics/bin.md", skipped[0])
        if not os.access(self.path("wiki/topics/zamknuta.md"), os.R_OK):
            self.assertIn("wiki/topics/zamknuta.md", skipped[0])

    def test_find_names_unreadable_folder(self):
        """Recenzia 2 N7: priečinok, ktorý sa nedá prečítať, `wiki find` nepreskočí potichu."""
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\nSklad beží.\n")
        self.put("wiki/work/tajne/x.md", "Sklad\n")
        os.chmod(self.path("wiki/work/tajne"), 0)
        self.addCleanup(os.chmod, self.path("wiki/work/tajne"), 0o755)
        if os.access(self.path("wiki/work/tajne"), os.R_OK):
            self.skipTest("root číta aj priečinok bez práv")
        code, out = self.wiki("find", "Sklad")
        self.assertEqual(code, 0, out)
        self.assertIn("wiki/topics/sklad.md (", out)
        skipped = [line for line in out.split("\n") if "preskočil" in line]
        self.assertEqual(len(skipped), 1, out)
        self.assertIn("wiki/work/tajne", skipped[0])


class QueryUnreadableRegisterTest(Base):
    """Recenzia 2 N2: `tasks` a `questions` nad registrom, ktorý sa nedá načítať, nepovedia „0 úloh“."""

    def test_unloadable_register_is_an_error_not_empty_list(self):
        self.put("wiki/records/tasks.yaml", TASK % "jana-novakova")
        self.put("wiki/records/questions.yaml", "- id: Q-001\n  ask: [jana-novakova]\n"
                 "  question: Kedy?\n  status: open\n  raised: 2026-01-02\n")
        self.build()
        self.assertEqual(self.wiki("tasks")[0], 0)
        tasks_text = read(self.path("wiki/records/tasks.yaml"))
        cases = [("tasks", "wiki/records/tasks.yaml", b"\xff\xfe"),            # nie je UTF-8
                 ("tasks", "wiki/records/tasks.yaml", b"a: [\n"),              # rozbitý YAML
                 ("tasks", "wiki/records/tasks.yaml", b"id: A1\n"),            # nie je zoznam
                 ("questions", "wiki/records/questions.yaml", b"a: [\n")]
        for command, rel, data in cases:
            original = read(self.path(rel))
            with open(self.path(rel), "wb") as handle:
                handle.write(data)
            for extra in ((), ("--id", "A1" if command == "tasks" else "Q-001")):
                code, out = self.wiki(command, *extra)
                self.assertNotEqual(code, 0, out)
                self.assertNotIn("Traceback", out)
                self.assertNotIn("-- 0 ", out)
                self.assertIn(rel, out)
                self.assertIn("wiki check", out)
            os.remove(self.path(rel))           # `write` porovnáva so starým obsahom, ten nemusí byť UTF-8
            self.put(rel, original)
        # register v archíve sa číta len s --all
        self.put("wiki/archive/tasks.yaml", "a: [\n")
        self.assertEqual(self.wiki("tasks")[0], 0)
        code, out = self.wiki("tasks", "--all")
        self.assertNotEqual(code, 0, out)
        self.assertIn("wiki/archive/tasks.yaml", out)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), tasks_text)

if __name__ == "__main__":
    unittest.main(verbosity=1)
