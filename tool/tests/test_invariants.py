# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: invarianty a audit (`wiki/invariants.yaml`, `last_audit`).

Spustenie: cd tool/tests && python3 -m unittest test_invariants -v"""
import datetime
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import KIT, Base, put_bytes, sh, yaml  # noqa: E402

from wikitool import config, invariants  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402


INVARIANTS = """\
# Invarianty
- id: I-01
  question: Kto schvaľuje zmeny pred zlúčením?
  must_contain: [vedúc]
  must_not_contain: [každý člen]
  reviewed: 2026-01-05
- id: I-02
  question: Kde beží sklad?
  must_contain: [cloud, záloh]
  reviewed: 2026-01-05
- id: I-03
  question: Kto podpisuje zmluvu?
  must_contain: [riaditeľ]
  must_not_contain: [Jana]
  reviewed: 2026-01-05
- id: I-04
  question: Aký formát má export?
  must_contain: [csv]
  reviewed: 2026-01-05
"""


ANSWERS = """\
I-01: Zmeny schvaľuje VEDUCI
  tímu po review.
I-02: Sklad beží v Cloude.
I-03: Podpisuje riaditel, predtým Jána.
I-99: Navyše.
"""


class InvariantsTest(Base):
    """0.1.6, bod 4: `wiki invariants` vypíše otázky a `--grade` vyhodnotí odpovede."""

    def setUp(self):
        super(InvariantsTest, self).setUp()
        self.put("wiki/checks/invariants.yaml", INVARIANTS)
        self.build()
        sh(["git", "add", "-A"], self.root)
        sh(["git", "commit", "-q", "--no-verify", "-m", "update: invarianty"], self.root)
        self.head = sh(["git", "rev-parse", "--short", "HEAD"], self.root).stdout.strip()

    def answers(self, text, name="odpovede.yaml"):
        path = os.path.join(self.tmp, name)
        write(path, text)
        return path

    def audit(self):
        return yaml.safe_load(read(self.path("wiki/checks/last-audit.yaml")))

    def test_list_shows_questions_without_stems(self):
        code, out = self.wiki("invariants")
        self.assertEqual(code, 0, out)
        for needle in ("I-01", "Kto schvaľuje zmeny pred zlúčením?", "I-04", "Aký formát má export?"):
            self.assertIn(needle, out)
        for stem in ("vedúc", "každý člen", "záloh", "riaditeľ", "Jana", "csv", "must_"):
            self.assertNotIn(stem, out)

    def test_grade_reports_each_invariant_and_writes_last_audit(self):
        code, out = self.wiki("invariants", "--grade", self.answers(ANSWERS), "--today", "2026-01-10")
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"(?m)^ok +I-01")
        self.assertRegex(out, r"(?m)^NEPREŠIEL I-02: .*chýba .*`záloh`")
        self.assertRegex(out, r"(?m)^NEPREŠIEL I-03: .*zakázan.*`Jana`")
        self.assertRegex(out, r"(?m)^NEPREŠIEL I-04: .*chýba odpoveď")
        self.assertRegex(out, r"(?m)^pozor: .*I-99")
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.audit(), {"date": datetime.date(2026, 1, 10), "commit": self.head,
                                        "previous_commit": None,
                                        "passed": ["I-01"], "failed": ["I-02", "I-03", "I-04"]})
        self.build()
        self.assertClean()

    def commit(self, message):
        sh(["git", "add", "-A"], self.root)
        sh(["git", "commit", "-q", "--no-verify", "--allow-empty", "-m", message], self.root)
        return sh(["git", "rev-parse", "--short", "HEAD"], self.root).stdout.strip()

    def test_grade_keeps_the_commit_of_the_previous_audit(self):
        # Review 1, M2: po `--grade` musí byť commit predošlého auditu stále zistiteľný.
        answers = self.answers(ANSWERS)
        self.wiki("invariants", "--grade", answers, "--today", "2026-01-10")
        self.assertEqual(self.audit()["commit"], self.head)
        self.commit("lint: audit 1")
        second = self.commit("update: medzitým")
        self.wiki("invariants", "--grade", answers, "--today", "2026-02-10")
        self.assertEqual((self.audit()["commit"], self.audit()["previous_commit"]), (second, self.head))
        # ďalší --grade v ten istý deň patrí k tomu istému auditu: predošlý audit sa nestratí
        third = self.commit("lint: oprava po audite")
        self.wiki("invariants", "--grade", answers, "--today", "2026-02-10")
        self.assertEqual((self.audit()["commit"], self.audit()["previous_commit"]), (third, self.head))
        self.assertEqual(self.codes("error"), [])
        # rozbitý predošlý súbor nezhodí --grade; predošlý commit potom nie je známy
        self.put("wiki/checks/last-audit.yaml", "date: [zlá\n")
        code, out = self.wiki("invariants", "--grade", answers, "--today", "2026-03-10")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertIsNone(self.audit()["previous_commit"])
        # review 2, N6: prepis rozbitého súboru nie je tichý
        warned = [line for line in out.split("\n") if line.startswith("pozor:") and "last-audit.yaml" in line]
        self.assertEqual(len(warned), 1, out)
        self.assertIn("previous_commit", warned[0])
        self.assertIn("nedal prečítať", warned[0])

    def test_grade_with_date_before_last_audit_keeps_previous_commit(self):
        # Review 2, N6: `--today` starší ako dátum v súbore je ten istý audit, nie nový.
        answers = self.answers(ANSWERS)
        self.wiki("invariants", "--grade", answers, "--today", "2026-01-10")
        self.commit("lint: audit 1")
        second = self.commit("update: medzitým")
        self.wiki("invariants", "--grade", answers, "--today", "2026-02-10")
        self.assertEqual(self.audit()["previous_commit"], self.head)
        code, out = self.wiki("invariants", "--grade", answers, "--today", "2026-02-09")
        self.assertEqual(code, 1, out)
        self.assertEqual((self.audit()["commit"], self.audit()["previous_commit"]), (second, self.head))
        self.assertNotIn("pozor: predošlý", out)

    def test_all_passing_returns_zero(self):
        text = ANSWERS.replace("v Cloude.", "v cloude so zálohou.").replace(", predtým Jána", "") + "I-04: CSV.\n"
        code, out = self.wiki("invariants", "--grade", self.answers(text), "--today", "2026-01-11")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.audit()["failed"], [])
        self.assertEqual(self.audit()["passed"], ["I-01", "I-02", "I-03", "I-04"])

    def test_commit_is_null_without_git(self):
        shutil.move(self.path(".git"), self.path("git-preč"))
        code, out = self.wiki("invariants", "--grade", self.answers(ANSWERS), "--today", "2026-01-10")
        self.assertEqual(code, 1, out)
        self.assertIsNone(self.audit()["commit"])

    def test_stem_matches_only_from_the_start_of_a_word(self):
        # Review 1, M1: kmeň `ano` nesmie nájsť „odporúčanom“, `nie` nesmie nájsť „riešenie“.
        from wikitool import invariants
        item = {"must_contain": ["Jakub", "nie je"], "must_not_contain": ["ano", "nie"]}
        self.assertEqual(invariants.judge({"must_contain": ["Jakub"], "must_not_contain": ["ano"]},
                                          "Jakub podľa odporúčanom postupu; plánovaný, Jano"), [])
        self.assertEqual(invariants.judge({"must_contain": ["Jakub"], "must_not_contain": ["ano"]},
                                          "ÁNO, Jakub."), ["obsahuje zakázané `ano`"])
        self.assertEqual(invariants.judge({"must_contain": ["nie"]}, "Áno, riešenie je hotové."), ["chýba `nie`"])
        self.assertEqual(invariants.judge({"must_contain": ["nie je"]}, "To NIE  JE pravda."), [])
        self.assertEqual(invariants.judge({"must_contain": ["nie je"]}, "riešenie je hotové"), ["chýba `nie je`"])
        self.assertEqual(invariants.judge({"must_contain": ["vedúc"]}, "(Vedúci) tímu"), [])
        self.assertEqual(invariants.judge(item, "Jakub: nie je to tak."), ["obsahuje zakázané `nie`"])
        # review 2, N8: kmeň, ktorý nezačína písmenom ani číslicou, platí aj hneď za slovom
        self.assertEqual(invariants.judge({"must_contain": ["#57", "-ový"]}, "Hotové v PR#57, farebný-ový."), [])
        self.assertEqual(invariants.judge({"must_contain": ["57"]}, "Hotové v PR#57."), [])
        self.assertEqual(invariants.judge({"must_contain": ["R#57"]}, "Hotové v PR#57."), ["chýba `R#57`"])

    def test_bad_answer_files_are_clear_errors(self):
        cases = {"neexistuje": None, "prázdny": "", "rozbitý YAML": "I-01: [nezavretá\n",
                 "zoznam": "- I-01\n- I-02\n", "číslo": "I-01: 42\n", "prázdna hodnota": "I-01:\n",
                 "mapa": "I-01: {a: b}\n", "dvakrát": "I-01: a\nI-01: b\n", "text": "len text\n",
                 "číselný kľúč": "1: odpoveď\n"}
        for name, text in sorted(cases.items()):
            path = os.path.join(self.tmp, "nie.yaml") if text is None else self.answers(text, "zle.yaml")
            code, out = self.wiki("invariants", "--grade", path)
            self.assertEqual(code, 2, (name, out))
            self.assertNotIn("Traceback", out, name)
            self.assertTrue(out.startswith("wiki: "), (name, out))
            self.assertFalse(os.path.exists(self.path("wiki/checks/last-audit.yaml")), name)
        code, out = self.wiki("invariants", "--grade", self.answers(ANSWERS), "--today", "zajtra")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        code, out = self.wiki("invariants", "--grade", self.tmp)
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)

    def test_broken_invariants_file_is_an_error_not_a_crash(self):
        for text in ("- id: I-01\n  question: [nezavretá\n", "nie je zoznam\n", "- question: Bez id?\n"
                     "  must_contain: [x]\n  reviewed: 2026-01-05\n", "- id: I-01\n  question: Q?\n"
                     "  must_contain: x\n  reviewed: 2026-01-05\n"):
            self.put("wiki/checks/invariants.yaml", text)
            for args in (["invariants"], ["invariants", "--grade", self.answers(ANSWERS)]):
                code, out = self.wiki(*args)
                self.assertEqual(code, 2, (text, args, out))
                self.assertIn("invariants.yaml", out)
                self.assertNotIn("Traceback", out)
        os.remove(self.path("wiki/checks/invariants.yaml"))
        code, out = self.wiki("invariants")
        self.assertEqual(code, 0, out)
        self.assertIn("žiadne invarianty", out)
        self.assertEqual(self.wiki("invariants", "--grade", self.answers(ANSWERS))[0], 2)

    def test_empty_stem_is_an_error(self):
        # Review 1, m6: prázdny kmeň sa zhoduje s každou odpoveďou.
        for field, value in (("must_contain", "[\"\"]"), ("must_contain", "[vedúc, \"  \"]"),
                             ("must_not_contain", "[\" \"]"), ("must_not_contain", "[\"\\u0301\"]")):
            must = "" if field == "must_contain" else "  must_contain: [vedúc]\n"    # bez duplicitného kľúča
            self.put("wiki/checks/invariants.yaml", "- id: I-01\n  question: Kto?\n%s"
                     "  reviewed: 2026-01-05\n  %s: %s\n" % (must, field, value))
            self.assertEqual(self.codes("error"), ["invariants"], (field, value))
            code, out = self.wiki("invariants", "--grade", self.answers(ANSWERS))
            self.assertEqual(code, 2, out)
            self.assertIn("prázdny kmeň", out)
            self.assertNotIn("Traceback", out)

    def test_answer_cut_by_hash_is_an_error(self):
        # Review 1, n6: odpoveď bez úvodzoviek s ` #` YAML odreže a kmeň potom „chýba“.
        for text in ("I-01: Jakub schvaľuje #1 vedúci\n", "I-02: ok\nI-01: #1 vedúci\n"):
            code, out = self.wiki("invariants", "--grade", self.answers(text))
            self.assertEqual(code, 2, (text, out))
            self.assertIn("I-01", out)
            self.assertIn("úvodzoviek", out)
            self.assertNotIn("Traceback", out)
            self.assertFalse(os.path.exists(self.path("wiki/checks/last-audit.yaml")))
        code, out = self.wiki("invariants", "--grade", self.answers("I-01: \"vedúci #1\" # poznámka\n"))
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"(?m)^ok +I-01")

    def test_invariant_cut_by_hash_is_an_error(self):
        # Review 2, N7: `question: Kto schvaľuje PR #22?` sa vypísalo skrátené, kmeň `- PR #22` ticho zoslabol.
        base = "# Invarianty #1\n- id: I-01\n  question: \"Kto schvaľuje PR #22?\" # poznámka\n" \
               "  must_contain:\n    - vedúc\n  reviewed: 2026-01-05\n"
        cases = {base.replace("\"Kto schvaľuje PR #22?\" # poznámka", "Kto schvaľuje PR #22?"): (3, "`question`"),
                 base.replace("    - vedúc\n", "    - vedúc\n    - PR #22\n"): (6, "PR")}
        self.put("wiki/checks/invariants.yaml", base)
        self.assertEqual(self.codes("error"), [])
        self.assertIn("Kto schvaľuje PR #22?", self.wiki("invariants")[1])
        for text, (line, needle) in sorted(cases.items()):
            self.put("wiki/checks/invariants.yaml", text)
            found = [f for f in self.findings() if f.level == "error"]
            self.assertEqual([f.code for f in found], ["invariants"], text)
            self.assertIn("riadok %d" % line, found[0].msg)
            self.assertIn(needle, found[0].msg)
            self.assertIn("do úvodzoviek", found[0].msg)
            for args in (["invariants"], ["invariants", "--grade", self.answers(ANSWERS)]):
                code, out = self.wiki(*args)
                self.assertEqual(code, 2, (text, args, out))
                self.assertIn("riadok %d" % line, out)
                self.assertNotIn("Traceback", out)

    def test_check_validates_last_audit_shape(self):
        good = "date: 2026-01-10\ncommit: 'abc1234'\npassed: [I-01]\nfailed: []\n"
        self.put("wiki/checks/last-audit.yaml", good)
        self.assertEqual(self.codes("error"), [])
        self.put("wiki/checks/last-audit.yaml", good.replace("'abc1234'", "null"))
        self.assertEqual(self.codes("error"), [])
        for previous in ("'0123abc'", "null"):     # pole z review 1, M2; starý tvar bez neho ostáva platný
            self.put("wiki/checks/last-audit.yaml", good + "previous_commit: %s\n" % previous)
            self.assertEqual(self.codes("error"), [], previous)
        for text in (good + "previous_commit: [a]\n", good + "previous_commit: ''\n", good + "previous_commit: 12\n"):
            self.put("wiki/checks/last-audit.yaml", text)
            self.assertEqual(self.codes("error"), ["last-audit"], text)
        for text in ("nie je mapa\n", "date: [zlá\n", "", good.replace("2026-01-10", "zajtra"),
                     good.replace("passed: [I-01]", "passed: I-01"), good.replace("failed: []", "failed: [1]"),
                     good + "navyše: 1\n", good.replace("commit: 'abc1234'\n", ""),
                     good.replace("'abc1234'", "[a]")):
            self.put("wiki/checks/last-audit.yaml", text)
            self.assertEqual(self.codes("error"), ["last-audit"], text)


class MustContainTest(unittest.TestCase):
    """0.1.13: v odpovedi musia byť všetky kmene z `must_contain`; šablóna to hovorí rovnako ako kód."""

    def test_judge_needs_every_stem(self):
        item = {"id": "I-01", "must_contain": ["cloud", "záloh"]}
        self.assertEqual(invariants.judge(item, "Sklad beží v cloude."), ["chýba `záloh`"])
        self.assertEqual(invariants.judge(item, "Beží v cloude, zálohy sú inde."), [])

    def test_template_says_all(self):
        text = read(os.path.join(KIT, "template", "wiki", "checks", "invariants.yaml"))
        self.assertNotIn("must_contain (aspoň jeden)", text)
        self.assertIn("must_contain (v odpovedi musia byť všetky; uveď aspoň jeden)",
                      " ".join(text.replace("\n#", " ").split()))


INVARIANT = ("- id: I-001\n  question: \"Kde beží sklad?\"\n  must_contain: [cloud]\n"
             "  reviewed: 2026-01-01\n")


class InvariantsUnreadableTest(Base):
    """Audit WS-R2, B7: nečitateľné súbory invariantov bez tracebacku."""

    def test_invariants_not_utf8_is_a_wiki_error(self):
        put_bytes(self, invariants.INVARIANTS, b"- id: I-001\n  question: \"\xff\xfe\"\n")
        with self.assertRaises(WikiError):
            invariants.load(config.load(self.root))
        code, out = self.wiki("invariants")
        self.assertEqual(code, 2, out)
        self.assertIn(invariants.INVARIANTS, out)
        self.assertNotIn("Traceback", out)

    def test_previous_audit_is_read_once(self):
        self.put(invariants.INVARIANTS, INVARIANT)
        answers = os.path.join(self.tmp, "odpovede.yaml")
        write(answers, "I-001: \"v cloude\"\n")
        cfg = config.load(self.root)
        with mock.patch.object(invariants, "_head", return_value="abc1234"):
            invariants.grade(cfg, answers, datetime.date(2026, 1, 10))
        calls = []
        real = invariants.read

        def counting(path):
            calls.append(path)
            return real(path)
        with mock.patch.object(invariants, "read", counting):
            previous, warning = invariants._previous_commit(cfg, datetime.date(2026, 1, 11))
        self.assertEqual((previous, warning), ("abc1234", None))
        self.assertEqual(len([c for c in calls if c.endswith("last-audit.yaml")]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
