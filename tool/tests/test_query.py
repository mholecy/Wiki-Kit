# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: čítanie: `find`, `tasks`, `questions`, `id`, `drift`, `recent`, hodnoty filtrov.

Spustenie: cd tool/tests && python3 -m unittest test_query -v"""
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, TASK, TOPIC_HEAD, WORK_HEAD, Base, CloneBase, OrgBase, sh  # noqa: E402

from wikitool import config, query, util  # noqa: E402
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


TASKS = """\
- {id: A1, title: Zmluva, gate: brana-a, priority: 1, status: in_progress, owner: jana-novakova,
   waiting_on: [peter-kral], updated: 2026-01-02}
- {id: A2, title: Server, priority: 2, status: todo, owner: it-tim, with: [peter-kral], updated: 2026-01-02}
"""
QUESTIONS = """\
- {id: Q-001, ask: [peter-kral], owner: jana-novakova, question: 'Kedy príde server?',
   blocks: [A2, brana-a], status: open, raised: 2026-01-03}
"""
OLD = "- {id: Z7, title: Stará, priority: 2, status: done, owner: it-tim, updated: 2026-01-02}\n"
PERSON_FILTERS = (("tasks", "--owner"), ("tasks", "--person"), ("tasks", "--waiting-on"),
                  ("questions", "--ask"), ("questions", "--owner"))


class RegistersMixin(object):
    def setUp(self):
        super(RegistersMixin, self).setUp()
        self.put("wiki/records/tasks.yaml", TASKS)
        self.put("wiki/records/questions.yaml", QUESTIONS)

    def ok(self, *args):
        code, out = self.wiki(*args)
        self.assertEqual(code, 0, (args, out))
        return out

    def refused(self, *args):
        code, out = self.wiki(*args)
        self.assertEqual(code, 2, (args, out))
        self.assertNotIn("Traceback", out)
        self.assertNotIn("-- ", out)
        return out


class RegisterNoteTest(RegistersMixin, Base):
    """Audit 0.1.10, B3: výpis z registra s chybami to povie."""

    def test_clean_registers_have_no_note(self):
        for command in ("tasks", "questions"):
            self.assertNotIn("pozor", self.ok(command))
            self.assertNotIn("pozor", self.ok(command, "--all"))

    def test_tasks_and_questions_name_the_register_with_errors(self):
        self.put("wiki/records/tasks.yaml", TASKS + "- {id: A2, title: Druhá, priority: 2, status: todo, "
                                                    "owner: it-tim, updated: 2026-01-02}\n- bez mapy\n")
        out = self.ok("tasks", "--open")
        self.assertIn("-- 2 úlohy", out)
        self.assertIn("pozor: register wiki/records/tasks.yaml má chyby (2)", out)
        self.put("wiki/records/questions.yaml", QUESTIONS.replace("status: open", "status: otvorena"))
        out = self.ok("questions")
        self.assertIn("pozor: register wiki/records/questions.yaml má chyby (1)", out)
        self.assertIn("wiki check", out)

    def test_archive_errors_only_with_all(self):
        self.put("wiki/archive/tasks.yaml", OLD + "- bez mapy\n")
        self.assertNotIn("pozor", self.ok("tasks"))
        self.assertIn("pozor: register wiki/archive/tasks.yaml má chyby (1)", self.ok("tasks", "--all"))

    def test_tasks_say_when_holding_questions_are_not_known(self):
        self.put("wiki/records/questions.yaml", "a: [\n")
        out = self.ok("tasks")
        self.assertIn("-- 2 úlohy", out)
        self.assertIn("wiki/records/questions.yaml sa nedá načítať", out)


class FilterValueTest(RegistersMixin, Base):
    """Audit 0.1.10, B4: neznáma hodnota filtra je chyba, nie prázdny výpis."""

    def test_unknown_person_is_error_with_hint(self):
        for command, option in PERSON_FILTERS:
            out = self.refused(command, option, "jana-novakov")
            self.assertIn("`%s jana-novakov`: osobu nepoznám; podobné: jana-novakova" % option, out)
            out = self.refused(command, option, "zzzzzz")
            self.assertIn("nepoznám", out)
            self.assertNotIn("jana-novakova", out)

    def test_hint_ignores_diacritics_and_uses_names(self):
        self.assertIn("peter-kral", self.refused("tasks", "--owner", "Petr Kral"))

    def test_empty_values_are_errors(self):
        for command, option in PERSON_FILTERS + (("tasks", "--gate"), ("questions", "--blocks")):
            for value in ("", "  "):
                self.assertIn("`%s`" % option, self.refused(command, option, value))

    def test_unknown_gate(self):
        out = self.refused("tasks", "--gate", "brana-b")
        self.assertIn("`--gate brana-b`: bránu (wiki/wiki.yaml) nepoznám; podobné: brana-a", out)
        self.assertIn("-- 1 úloha", self.ok("tasks", "--gate", "brana-a"))

    def test_gate_still_used_by_a_task_can_be_listed(self):
        self.put("wiki/records/tasks.yaml", TASKS.replace("gate: brana-a", "gate: stara-brana"))
        self.assertIn("-- 1 úloha", self.ok("tasks", "--gate", "stara-brana"))
        self.assertIn("-- 0 úloh", self.ok("tasks", "--gate", "brana-a"))

    def test_unknown_blocks_target(self):
        out = self.refused("questions", "--blocks", "A22")
        self.assertIn("`--blocks A22`: bránu ani ID nepoznám; podobné: A2", out)
        for target, count in (("A2", 1), ("brana-a", 1), ("A1", 0), ("Q-001", 0)):
            self.assertIn("-- %d otáz" % count, self.ok("questions", "--blocks", target))

    def test_blocks_target_may_be_a_decision_or_archived_task(self):
        self.put("wiki/decisions/D-001-sklad.md", "---\ntitle: Sklad\n---\n")
        self.put("wiki/archive/tasks.yaml", OLD)
        self.assertIn("-- 0 otázok", self.ok("questions", "--blocks", "D-001"))
        self.assertIn("-- 0 otázok", self.ok("questions", "--blocks", "Z7"))
        self.refused("questions", "--blocks", "D-002")

    def test_blocks_target_is_not_called_unknown_when_archive_is_broken(self):
        self.put("wiki/archive/tasks.yaml", "a: [\n")
        out = self.refused("questions", "--blocks", "Z7")
        self.assertIn("wiki/archive/tasks.yaml", out)
        self.assertNotIn("nepoznám", out)
        self.assertIn("-- 1 otázka", self.ok("questions", "--blocks", "A2"))

    def test_blocks_target_is_not_called_unknown_when_live_register_has_errors(self):
        self.put("wiki/records/tasks.yaml", TASKS + "- {id: 7, title: x}\n")
        out = self.refused("questions", "--blocks", "Z7")
        self.assertIn("wiki/records/tasks.yaml", out)
        self.assertNotIn("nepoznám", out)

    def test_id_keeps_its_note(self):
        self.assertIn("-- 0 úloh; bez výsledku: Z7", self.ok("tasks", "--id", "Z7"))

    def test_unreadable_people_register_is_named(self):
        self.put("wiki/records/people.yaml", "a: [\n")
        out = self.refused("tasks", "--owner", "Janka")
        self.assertIn("wiki/records/people.yaml", out)
        self.assertNotIn("nepoznám", out)
        self.assertIn("-- 1 úloha", self.ok("tasks", "--owner", "jana-novakova"))    # slug je priamo v úlohe
        os.remove(self.path("wiki/records/people.yaml"))
        self.assertIn("wiki/records/people.yaml chýba", self.refused("tasks", "--owner", "Janka"))

    def test_people_register_with_a_broken_item_is_named(self):
        self.put("wiki/records/people.yaml", read(self.path("wiki/records/people.yaml")) + "\n- {slug: 5, name: X}\n")
        out = self.refused("tasks", "--owner", "zzzzzz")
        self.assertIn("wiki/records/people.yaml", out)
        self.assertNotIn("nepoznám", out)


class OrgFilterTest(RegistersMixin, OrgBase):
    """Audit 0.1.10, B4: hodnoty filtrov z org vrstvy."""

    def setUp(self):
        super(OrgFilterTest, self).setUp()
        self.make_org()

    def test_org_slug_and_name_are_known(self):
        self.assertIn("-- 0 úloh", self.ok("tasks", "--owner", "eva-mala"))
        self.assertIn("-- 0 otázok", self.ok("questions", "--ask", "Evka"))

    def test_unreadable_org_people_are_named(self):
        path = os.path.join(self.org, "records", "people.yaml")
        write(path, "a: [\n")
        out = self.refused("tasks", "--owner", "eva-mala")
        self.assertIn(path, out)
        self.assertNotIn("nepoznám", out)

    def test_rejected_org_item_is_named(self):
        path = os.path.join(self.org, "records", "people.yaml")
        write(path, read(path).replace("name: Eva Malá", "name: Eva Malá\n  vek: 5"))
        out = self.refused("tasks", "--owner", "eva-mala")
        self.assertIn(path, out)
        self.assertNotIn("nepoznám", out)


ROW = "- {id: %s, title: T, priority: 2, status: %s, owner: it-tim, updated: 2026-01-02}\n"
ASK = ("- {id: %s, ask: [it-tim], question: 'Kedy?', status: %s, answer: zajtra, raised: 2026-01-03}\n")
CODE = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: {paths: [src/a.py], verified_at: \"%s\"}\n")


class DriftBrokenHeaderTest(Base):
    """Audit 0.1.10, B6: `drift` nad témou s chybnou hlavičkou."""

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
    """Audit 0.1.10, B7: `find P1` nenájde P10."""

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
    """Audit 0.1.10, B7: presné meno má prednosť."""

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
    """Audit 0.1.10, B7: zavretý stav vo filtri poradí `--all`."""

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
    """Audit 0.1.10, B7: `id` drží veľkosť písmen predpony."""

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
    """Audit 0.1.10, B7: po prerušenom builde je položka v records/ aj v archive/; výpis ju ukáže raz."""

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
    """Audit 0.1.10, B7: poradie ID a verzií, výstup gitu mimo UTF-8."""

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


class RecentTest(Base):
    """Audit WS-R2, P5: `recent` nechá obmedzenie počtu na git, kde je to to isté."""

    def test_recent_with_work_asks_git_for_n_commits(self):
        for n in range(4):
            self.put("wiki/topics/t%d.md" % n, TOPIC_HEAD + "# T\n")
            self.build()
            sh(["git", "add", "-A"], self.root)
            res = sh(["git", "commit", "-q", "-m", "work: krok %d" % n], self.root)
            self.assertEqual(res.returncode, 0, res.stdout)
        seen = []
        real = query.git

        def spy(args, cwd, check=True):
            seen.append(args)
            return real(args, cwd, check=check)
        with mock.patch.object(query, "git", spy):
            out = query.recent(config.load(self.root), count=2, include_work=True)
        self.assertIn("-n", seen[0])
        self.assertEqual(len(out.split("\n")), 2, out)
        self.assertIn("work: krok 3", out)
        out = query.recent(config.load(self.root), count=2)
        self.assertNotIn("work:", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
