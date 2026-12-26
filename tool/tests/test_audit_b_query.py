# -*- coding: utf-8 -*-
"""Audit 0.1.10, B3 a B4: poznámka pri registri s chybami, neznáme a prázdne hodnoty filtrov.

Spustenie: cd tool/tests && python3 -m unittest test_audit_b_query -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Base, OrgBase, read, write  # noqa: E402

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
    """B3: výpis z registra s chybami to povie."""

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
    """B4: neznáma hodnota filtra je chyba, nie prázdny výpis."""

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


if __name__ == "__main__":
    unittest.main()
