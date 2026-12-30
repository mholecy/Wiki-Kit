# -*- coding: utf-8 -*-
"""Prísny YAML v registroch, stránkach, wiki.yaml, invariantoch a org vrstve: žiadny traceback, náhradné
znaky (surrogates), riadky a komentáre podľa Unicode.

Spustenie: cd tool/tests && python3 -m unittest test_yaml -v
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, TASK, TOPIC_HEAD, Base, OrgBase, json_str, new_project, read, write, yaml  # noqa: E402

from wikitool import agenda, config, invariants, org, records  # noqa: E402
from wikitool.pages import Page  # noqa: E402
from wikitool.util import WikiError  # noqa: E402

TASKS = "wiki/records/tasks.yaml"
# Značky a escape sekvencie, na ktorých konštruktor alebo scanner PyYAML padne inou výnimkou než YAMLError.
BAD_VALUES = ("!!timestamp nie-je-datum", "!!bool mozno", "!!int ''", "!!float ''", "!!int nula", "2026-13-45",
              '"\\UFFFFFFFF"', '"\\U00110000"', "!!timestamp {a: b}")


class StrictLoadErrorsTest(unittest.TestCase):
    """Audit 0.1.10, B1: každá chyba YAML je `YAMLError` s vetou, náhradné znaky."""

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

    def test_character_out_of_unicode_does_not_depend_on_python(self):
        """B-9: `chr()` nad rozsahom Unicode dá podľa verzie Pythonu a veľkosti čísla inú výnimku s iným textom."""
        for code in ("00110000", "7FFFFFFF", "80000000", "FFFFFFFF"):
            for text, column in (('b: 1\na: "x\\U%s"\n', 8), ('b: 1\n"\\U%s": a\n', 4)):
                for tokens in (None, []):
                    with self.assertRaises(yaml.YAMLError, msg=code) as caught:
                        records.strict_load(text % code, tokens)
                    message = str(caught.exception)
                    self.assertTrue(message.startswith("hodnota je mimo rozsahu\n"), message)
                    self.assertIn("line 2, column %d" % column, message)
        self.assertEqual(records.strict_load('a: "\\U0010FFFF"\n'), {"a": "\U0010FFFF"})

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
    """Audit 0.1.10, B1: chybná značka v registri nie je traceback."""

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
    """Audit 0.1.10, B1: zlý projekt ani org vrstva nezhodia agendu."""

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


INVARIANT = ("- id: I-001\n  question: \"Kde beží sklad?\"\n  must_contain: [cloud]\n"
             "  reviewed: 2026-01-01\n")


class StrictYamlTest(Base):
    """Audit WS-R2, B9: dvakrát uvedený kľúč, kotvy a hlboké vnorenie sú chyba aj mimo registrov."""

    def test_template_project_still_loads(self):
        cfg = config.load(self.root)
        self.assertEqual(cfg.project, "Test")
        self.assertEqual(cfg.problems(), [])

    def test_duplicate_key_in_wiki_yaml_is_a_clear_error(self):
        text = read(self.path("wiki/wiki.yaml"))
        write(self.path("wiki/wiki.yaml"), text + "project: Iný\n")
        with self.assertRaises(WikiError) as ctx:
            config.load(self.root)
        self.assertIn("`project`", str(ctx.exception))
        self.assertIn("dvakrát", str(ctx.exception))
        code, out = self.wiki("check")
        self.assertEqual(code, 2, out)
        self.assertIn("wiki/wiki.yaml", out)
        self.assertNotIn("Traceback", out)

    def test_anchor_and_deep_nesting_in_wiki_yaml_are_errors(self):
        text = read(self.path("wiki/wiki.yaml"))
        for extra in ("x: &a [1]\ny: *a\n", "deep: " + "[" * 5000 + "]" * 5000 + "\n"):
            write(self.path("wiki/wiki.yaml"), text + extra)
            with self.assertRaises(WikiError):
                config.load(self.root)

    def test_duplicate_key_in_page_header_is_a_frontmatter_error(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("type: topic\n", "type: topic\ntitle: Druhý\n")
                 + "# Sklad\n")
        page = Page(self.root, "wiki/topics/sklad.md")
        self.assertTrue(any("dvakrát" in p for p in page.meta_problems), page.meta_problems)
        found = [f for f in self.findings() if f.path == "wiki/topics/sklad.md"]
        self.assertIn("frontmatter", [f.code for f in found])

    def test_deep_nesting_in_page_header_is_not_a_traceback(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", "sources: " + "[" * 5000 + "]" * 5000)
                 + "# Sklad\n")
        page = Page(self.root, "wiki/topics/sklad.md")
        self.assertTrue(page.meta_problems)

    def test_duplicate_key_in_org_yaml_is_an_org_problem(self):
        layer = os.path.join(self.tmp, "org")
        self.assertEqual(self.wiki("init-org", layer, "--email", EMAIL)[0], 0)
        write(os.path.join(layer, "org.yaml"), "projects: []\nprojects: []\n")
        loaded = org.Org(layer)
        self.assertFalse(loaded.readable)
        self.assertTrue(any(rel == "org.yaml" and "dvakrát" in msg for rel, msg in loaded.problems), loaded.problems)

    def test_duplicate_key_in_invariants_and_last_audit(self):
        items, problems = invariants.parse(INVARIANT + "  question: \"Iná\"\n")
        self.assertTrue(any("dvakrát" in p for p in problems), problems)
        problems = invariants.audit_problems("date: 2026-01-01\ncommit: abc\ncommit: def\npassed: []\nfailed: []\n")
        self.assertTrue(any("dvakrát" in p for p in problems), problems)
        problems = invariants.audit_problems("date: 2026-01-01\ncommit: &c abc\nprevious_commit: *c\n"
                                             "passed: []\nfailed: []\n")
        self.assertTrue(problems)


TASK_DONE = "- {id: A1, title: x, priority: 2, status: done, owner: it-tim, updated: 2026-01-05}\n"


class UnicodeLineBreakTest(Base):
    """Audit WS-R2: YAML láme riadok aj na \\x85, \\u2028, \\u2029."""

    def test_comment_after_unicode_line_break_in_register_is_reported(self):
        for brk in ("\x85", "\u2028", "\u2029"):
            self.put("wiki/records/tasks.yaml", "- id: A1\n  title: Úloha%s# poznámka by sa stratila\n"
                     "  priority: 2\n  status: todo\n  owner: it-tim\n  updated: 2026-01-05\n" % brk)
            found = [f for f in self.findings() if f.path == "wiki/records/tasks.yaml" and "komentár" in f.msg]
            self.assertTrue(found, repr(brk))
            self.assertNotEqual(self.wiki("build")[0], 0)
            self.assertIn("poznámka", read(self.path("wiki/records/tasks.yaml")))

    def test_value_after_unicode_break_is_checked_on_the_newline_line(self):
        from wikitool import records
        # čísla riadkov ostávajú podľa `\n` (ako ich ukáže editor či grep), pozri HashCommentTest
        cut = records.cut_by_hash("a: 1\u2028b: PR #22\n")
        self.assertEqual([(line, key, kind) for line, key, _value, kind in cut], [(1, "b", "cut")])
        cut = records.cut_by_hash("a: 1\u2028# komentár na vlastnom riadku\n", comments=True)
        self.assertEqual(cut, [])


class UnicodeBreakSublineTest(unittest.TestCase):
    """Audit WS-R2, review: každý kúsok riadku medzi `\x85`, `\u2028`, `\u2029` YAML číta ako samostatný riadok."""

    def cuts(self, text, **kw):
        from wikitool import records
        return [(line, key, value, kind) for line, key, value, kind in records.cut_by_hash(text, **kw)]

    def test_value_after_comment_on_earlier_subline_is_still_checked(self):
        for brk in ("\x85", "\u2028", "\u2029"):
            self.assertEqual(self.cuts("# ok%stitle: PR #22\n" % brk), [(1, "title", "PR", "cut")], repr(brk))

    def test_every_subline_is_checked(self):
        for brk in ("\x85", "\u2028", "\u2029"):
            cut = self.cuts("a: foo #1%sb: bar #2\n" % brk)
            self.assertEqual([(line, key, value) for line, key, value, _kind in cut],
                             [(1, "a", "foo"), (1, "b", "bar")], repr(brk))

    def test_line_numbers_follow_newlines(self):
        cut = self.cuts("x: 1\n# ok\u2028title: PR #22\u2029b: c #3\n")
        self.assertEqual([(line, key) for line, key, _value, _kind in cut], [(2, "title"), (2, "b")])


class StrayCommentSublineTest(Base):
    """Audit WS-R2, review: dva komentáre na jednom riadku sú jeden nález."""

    def test_two_comments_on_one_newline_line_are_reported_once(self):
        self.put("wiki/records/tasks.yaml", TASK_DONE.replace("done", "todo") + "# a\u2028# b\n")
        found = [f for f in self.findings() if "mimo hlavičky" in f.msg]
        self.assertEqual(len(found), 1, [f.render() for f in self.findings()])


class BlockCommentUnicodeBreakTest(unittest.TestCase):
    """Audit WS-R2, review: komentár za `|` po Unicode zlome riadku: nájdený, s riadkom podľa \\n, bez IndexError."""

    def test_block_comment_after_unicode_breaks(self):
        from wikitool import records
        self.assertIn((1, "a", None, "comment"),
                      records.cut_by_hash("# ok\u2028a: | # blk\n  hello\n", comments=True))
        self.assertIn((2, "y", None, "comment"), records.cut_by_hash("x: 1\ny: | # blk\n  hi\n", comments=True))
        found = records.cut_by_hash("# a\u2028# b\u2028# c\u2028x: | # blk\n  hi\n", comments=True)
        self.assertIn((1, "x", None, "comment"), found)


if __name__ == "__main__":
    unittest.main()
