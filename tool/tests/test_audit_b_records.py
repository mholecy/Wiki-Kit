# -*- coding: utf-8 -*-
"""Audit 0.1.10, B1 a B2: prísny YAML bez tracebackov, náhradné znaky (surrogates), ID s medzerou navyše.

Spustenie: cd tool/tests && python3 -m unittest test_audit_b_records -v
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TASK, Base, OrgBase, json_str, new_project, read, write, yaml  # noqa: E402

from wikitool import agenda, records  # noqa: E402

TASKS = "wiki/records/tasks.yaml"
# Značky a escape sekvencie, na ktorých konštruktor alebo scanner PyYAML padne inou výnimkou než YAMLError.
BAD_VALUES = ("!!timestamp nie-je-datum", "!!bool mozno", "!!int ''", "!!float ''", "!!int nula", "2026-13-45",
              '"\\UFFFFFFFF"', "!!timestamp {a: b}")


class StrictLoadErrorsTest(unittest.TestCase):
    def test_every_constructor_exception_is_yaml_error(self):
        for value in BAD_VALUES:
            for text in ("a: %s\n" % value, "- [%s]\n" % value, "%s: a\n" % value):
                with self.assertRaises(yaml.YAMLError, msg=text):
                    records.strict_load(text)

    def test_message_has_no_python_internals(self):
        for value, needle in (("!!timestamp nie", "hodnota nesedí so svojou značkou"),
                              ("!!bool mozno", "hodnota nesedí so svojou značkou"),
                              ("!!int ''", "hodnota nesedí so svojou značkou"),
                              ('"\\UFFFFFFFF"', "hodnota je mimo rozsahu"), ("2026-13-45", "month must be in 1..12")):
            with self.assertRaises(yaml.YAMLError) as caught:
                records.strict_load("a: %s\n" % value)
            self.assertIn(needle, str(caught.exception))
            self.assertNotRegex(str(caught.exception), "Error|NoneType|index|C int")

    def test_cut_by_hash_survives_the_same_texts(self):
        for value in BAD_VALUES:
            self.assertIsInstance(records.cut_by_hash("a: %s # x\n" % value), list, value)

    def test_lone_surrogate_is_yaml_error_with_line(self):
        for text in ('b: 1\na: "x\\ud83d"\n', 'b: 1\na: "\\ude00\\ud83d"\n', 'b: 1\n"\\ud83d": a\n'):
            with self.assertRaises(yaml.YAMLError) as caught:
                records.strict_load(text)
            self.assertIn("line 2", str(caught.exception))

    def test_surrogate_pair_is_joined(self):
        self.assertEqual(records.strict_load('{"a": "x\\ud83d\\ude00y", "\\ud83d\\ude00": ["\\uD83D\\uDE00"]}'),
                         {"a": "x\U0001F600y", "\U0001F600": ["\U0001F600"]})

    def test_joined_key_twice_is_still_an_error(self):
        with self.assertRaises(yaml.YAMLError):
            records.strict_load('{"\\ud83d\\ude00": 1, "\U0001F600": 2}')


class BadYamlCommandsTest(Base):
    def test_register_with_bad_tag_is_an_ordinary_error(self):
        for value in BAD_VALUES + ('"\\ud83d"',):
            self.put(TASKS, TASK % "it-tim" + "  note: %s\n" % value)
            before = read(self.path(TASKS))
            for command in (["tasks"], ["build"], ["id", "A"]):
                code, out = self.wiki(*command)
                self.assertEqual(code, 2, (value, command, out))
                self.assertIn(TASKS, out)
            code, out = self.wiki("check")
            self.assertEqual(code, 1, (value, out))
            self.assertIn("YAML sa nedá prečítať", out)
            self.assertEqual(read(self.path(TASKS)), before)

    def test_surrogate_pair_survives_build(self):
        self.put(TASKS, TASK % "it-tim" + '  note: "hotovo \\ud83d\\ude00"\n')
        self.build()
        self.assertIn("hotovo \U0001F600", read(self.path(TASKS)))
        self.assertClean()


class BadProjectAgendaTest(OrgBase):
    def setUp(self):
        super(BadProjectAgendaTest, self).setUp()
        self.put(TASKS, TASK % "eva-mala")
        self.beta = os.path.join(self.tmp, "beta")
        new_project(self.beta, "Beta")
        self.make_org()
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Beta, path: %s}\n  - {name: Test, path: %s}\n"
              % (json_str(self.beta), json_str(self.root)))

    def test_one_bad_project_does_not_kill_agenda(self):
        original = read(os.path.join(self.beta, "wiki/wiki.yaml"))
        for rel, text in (("wiki/wiki.yaml", original + "zle: !!timestamp x\n"),
                          (TASKS, "- !!bool mozno\n"), (TASKS, '- "\\ud83d"\n')):
            path = os.path.join(self.beta, rel)
            keep = read(path)
            write(path, text)
            code, out = self.wiki("agenda", "eva-mala")
            self.assertEqual(code, 0, (text, out))
            self.assertIn("nedostupné: Beta (", out)
            self.assertIn("A1  P1", out)
            write(path, keep)

    def test_unreadable_decisions_do_not_kill_agenda(self):
        real = agenda.list_pages

        def failing(cfg):
            if os.path.realpath(cfg.root) == os.path.realpath(self.beta):
                raise PermissionError(13, "Permission denied", os.path.join(cfg.wiki, "decisions"))
            return real(cfg)
        with mock.patch.object(agenda, "list_pages", failing):
            code, out = self.wiki("agenda", "eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("A1  P1", out)
        self.assertIn("poznámka: Beta: rozhodnutia sa nedajú prečítať", out)

    def test_bad_org_layer_is_a_warning(self):
        for rel in ("org.yaml", "records/people.yaml"):
            path = os.path.join(self.org, rel)
            keep = read(path)
            for value in ("!!timestamp x", '"\\ud83d"'):
                write(path, "a: %s\n" % value)
                found = self.org_findings()
                self.assertTrue([f for f in found if f.path.endswith(rel)], (rel, value))
                self.assertEqual([f.render() for f in found if f.level == "error"], [])
            write(path, keep)


class PaddedIdTest(Base):
    def test_padded_id_is_a_duplicate(self):
        for second in ('"A1 "', "' A1'"):
            self.put(TASKS, TASK % "it-tim" + "\n" + (TASK % "peter-kral").replace("id: A1", "id: " + second))
            before = read(self.path(TASKS))
            code, out = self.wiki("check")
            self.assertEqual(code, 1, out)
            self.assertIn("`A1` je v súbore dvakrát", out)
            self.assertEqual(self.wiki("build")[0], 2)
            self.assertEqual(read(self.path(TASKS)), before)

    def test_padded_id_alone_is_cleaned_by_build(self):
        self.put(TASKS, (TASK % "it-tim").replace("id: A1", 'id: "A1 "'))
        self.build()
        self.assertIn("- id: A1\n", read(self.path(TASKS)))


class PaddedOrgSlugTest(OrgBase):
    def test_padded_slug_twice_in_org_is_not_used(self):
        self.make_org()
        path = os.path.join(self.org, "records", "people.yaml")
        write(path, read(path) + "\n- {slug: 'eva-mala ', kind: person, name: Iná}\n")
        warned = [f.msg for f in self.org_findings() if "eva-mala" in f.msg]
        self.assertTrue([m for m in warned if "ani jednu z týchto položiek nepoužívam" in m], warned)


if __name__ == "__main__":
    unittest.main()
