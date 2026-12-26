# -*- coding: utf-8 -*-
"""Audit 0.1.10, B8: archív sa číta, len keď treba, a text registra sa skenuje najviac raz; nálezy sa nemenia.

Časy sa nemerajú (závisia od stroja): počíta sa, čo sa načítalo a koľkokrát bežal YAML scanner.
Spustenie: cd tool/tests && python3 -m unittest test_audit_b_perf -v
"""
import os
import random
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Base, OrgBase, yaml  # noqa: E402

from wikitool import config, records  # noqa: E402

TASKS, ARCHIVE = "wiki/records/tasks.yaml", "wiki/archive/tasks.yaml"
ROW = "- {id: %s, title: T, priority: 2, status: %s, owner: it-tim, updated: 2026-01-02}\n"
HASH = ROW.replace("title: T", "title: 'PR #2'")
SCANNER = yaml.scanner.Scanner


class LazyArchiveTest(OrgBase):
    def setUp(self):
        super(LazyArchiveTest, self).setUp()
        self.put(TASKS, ROW % ("A1", "todo"))
        self.put(ARCHIVE, ROW % ("A7", "done"))
        self.make_org()
        self.build()

    def loaded(self, *args):
        """(kód, výstup, načítané archívy) príkazu."""
        seen = []
        real = records.Register.__init__

        def init(reg, name, path, relpath):
            seen.append(relpath)
            real(reg, name, path, relpath)
        with mock.patch.object(records.Register, "__init__", init):
            code, out = self.wiki(*args)
        return code, out, [rel for rel in seen if rel.startswith("wiki/archive/")]

    READERS = (["tasks"], ["tasks", "--open"], ["tasks", "--status", "done"], ["tasks", "--id", "A7"],
               ["tasks", "--owner", "it-tim"], ["questions"], ["questions", "--blocks", "A1"], ["find", "A7"],
               ["find", "A7", "--all"], ["agenda", "it-tim"])
    NEED_ARCHIVE = (["id", "A"], ["tasks", "--all"], ["check"], ["build"], ["questions", "--blocks", "A7"])

    def test_readers_do_not_load_the_archive(self):
        for args in self.READERS:
            code, out, archives = self.loaded(*args)
            self.assertEqual((code, archives), (0, []), (args, out))

    def test_commands_that_depend_on_the_archive_load_it(self):
        for args in self.NEED_ARCHIVE:
            code, out, archives = self.loaded(*args)
            self.assertEqual(code, 0, (args, out))
            self.assertIn(ARCHIVE, archives, args)

    def test_archive_is_loaded_once_and_not_again_for_views(self):
        self.put(TASKS, ROW % ("A1", "todo") + ROW % ("A2", "done"))
        self.assertEqual(self.loaded("build")[2].count(ARCHIVE), 1)
        self.assertEqual(self.loaded("check")[2].count(ARCHIVE), 1)

    def test_archive_error_is_not_hidden(self):
        for text in ("a: [\n", "- bez mapy\n"):
            self.put(ARCHIVE, text)
            self.assertEqual(self.wiki("tasks", "--open")[0], 0)
            for args, code in ((["check"], 1), (["build"], 2)):
                got, out = self.wiki(*args)
                self.assertEqual(got, code, (args, out))
                self.assertIn(ARCHIVE, out)
        self.put(ARCHIVE, "a: [\n")
        for args in (["id", "A"], ["tasks", "--all"]):
            code, out = self.wiki(*args)
            self.assertEqual(code, 2, (args, out))
            self.assertIn(ARCHIVE, out)

    def test_missing_id_points_to_the_archive(self):
        out = self.wiki("tasks", "--id", "A7")[1]
        self.assertIn("bez výsledku: A7 (neexistuje, je v archíve — skús --all", out)

    def test_records_archive_behaves_like_a_dict(self):
        recs = records.Records(config.load(self.root))
        with mock.patch.object(records, "Register", wraps=records.Register) as made:
            self.assertEqual(list(recs.archive), ["tasks", "questions"])
            self.assertEqual(len(recs.archive), 2)
            self.assertIn("tasks", recs.archive)
            self.assertNotIn("people", recs.archive)
            self.assertIsNone(recs.archive.get("people"))
            self.assertEqual(made.call_count, 0)
            self.assertIs(recs.archive["tasks"], recs.archive.get("tasks"))
            self.assertEqual([reg.relpath for reg in recs.archive.values()],
                             [ARCHIVE, "wiki/archive/questions.yaml"])
            self.assertEqual([name for name, _reg in recs.archive.items()], ["tasks", "questions"])
            self.assertEqual(made.call_count, 2)
        with self.assertRaises(KeyError):
            recs.archive["people"]
        self.assertEqual([it["id"] for it in recs.archive["tasks"].items], ["A7"])
        self.assertEqual(len(recs.all_registers()), 7)


class ScanOnceTest(Base):
    def scans(self, func):
        """Texty, nad ktorými sa spustil YAML scanner."""
        seen = []
        real = SCANNER.fetch_stream_start

        def start(scanner):
            seen.append(scanner.buffer.rstrip("\0"))
            real(scanner)
        with mock.patch.object(SCANNER, "fetch_stream_start", start):
            func()
        return seen

    def test_register_text_is_scanned_once(self):
        for text in ("# hlavička\n\n" + ROW % ("A1", "todo"), HASH % ("A1", "todo"),
                     ROW % ("A1", "todo") + "# komentár mimo\n", HASH.replace("'", "") % ("A1", "todo")):
            self.put(TASKS, text)
            seen = self.scans(lambda: records.Register("tasks", self.path(TASKS), TASKS))
            self.assertEqual(len(seen), 1, text)

    def test_unchanged_registers_are_scanned_once_in_check_and_build(self):
        self.put(TASKS, "# hlavička\n\n" + HASH % ("A1", "todo") + ROW % ("A2", "done"))
        self.build()
        with open(self.path(TASKS), encoding="utf-8") as handle:
            text = handle.read()
        for command in ("check", "build"):
            seen = self.scans(lambda: self.assertEqual(self.wiki(command)[0], 0))
            self.assertEqual(seen.count(text), 1, command)

    def test_page_header_without_hash_is_not_scanned_again(self):
        self.assertEqual(self.scans(lambda: records.cut_by_hash("title: a\nupdated: 2026-01-01\n")), [])


class RoundTripGuardTest(Base):
    """Kontrola vernosti kanonického zápisu ostáva, aj keď sa zhodný text nečíta druhý raz."""

    def register(self, text):
        self.put(TASKS, text)
        return records.Register("tasks", self.path(TASKS), TASKS)

    def test_unfaithful_text_is_refused(self):
        reg = self.register(ROW % ("A1", "todo") + ROW % ("A2", "todo"))
        text = reg.canonical()
        with mock.patch.object(records, "_emit_field", lambda name, value, kind, pad: ["%s%s: x" % (pad, name)]):
            with self.assertRaises(AssertionError):
                reg.canonical()
        reg = self.register(text)
        self.assertEqual(reg.canonical(), text)
        changed = [dict(reg.items[0], title="iná"), reg.items[1]]
        real = records._emit_field

        def lose_change(name, value, kind, pad):        # zápis zahodí zmenu a vyrobí text zhodný so súborom
            return real(name, "T" if name == "title" else value, kind, pad)
        with mock.patch.object(records, "_emit_field", lose_change):
            with self.assertRaises(AssertionError):
                reg.canonical(changed)

    def test_scalars_with_equal_hash_are_not_mixed_up(self):
        self.assertEqual([records._scalar(v) for v in (1, True, 1.0, "1", [1], ["1"], [True])],
                         ["1", "true", "1.0", "'1'", "[1]", "['1']", "[true]"])


def reference(text):
    """(riadky komentárov za hodnotou, vety o komentároch mimo hlavičky), spočítané nezávisle od `records`:
    vlastný sken a prechod znak po znaku. Kľúč, hodnotu a druh nálezu overuje `test_cut_details`."""
    lines = text.split("\n")
    first = 0
    while first < len(lines) and (lines[first].startswith("#") or not lines[first].strip()):
        first += 1
    tokens = list(yaml.scan(text, Loader=yaml.SafeLoader))
    spans = [(t.start_mark.index, t.end_mark.index) for t in tokens if isinstance(t, yaml.ScalarToken)]
    breaks = "\n\r\x85\u2028\u2029"
    cut, stray, offset = [], [], 0
    for token in tokens:        # komentár za `|` či `>` je súčasťou skalára
        if isinstance(token, yaml.ScalarToken) and token.style in ("|", ">"):
            start = end = token.start_mark.index
            while end < len(text) and text[end] not in breaks:
                end += 1
            if "#" in text[start:end]:
                cut.append(text[:start].count("\n") + 1)
    for number, line in enumerate(lines):
        for piece in re.split("[%s]" % breaks, line):
            for col, char in enumerate(piece):
                if char != "#" or (col and piece[col - 1] not in " \t"):
                    continue
                if any(start <= offset + col < end for start, end in spans):
                    continue
                if piece[:col].strip(" \t"):
                    cut.append(number + 1)
                elif number >= first and number not in stray:
                    stray.append(number)
                break
            offset += len(piece) + 1
    return sorted(cut), ["komentár mimo hlavičky súboru by sa pri zápise stratil: %s" % lines[n].strip()[:60]
                         for n in stray]


class SameFindingsTest(Base):
    PIECES = ["- id: A1\n", "  title: x\n", "  note: a # b\n", "  note: 'a # b'\n",
              "  note: \"a # b\\\n    c\" # d\n",
              "  note: |-\n    # x\n    y\n", "  note: | # z\n    x\n", "# hore\n", "  # dnu\n", "\n",
              "  links: [a#b, c] # e\n", "  title: #22 x\n", "  title: x\u2028# y\n", "# h\u2028x: 1\n", "\u00a0\n",
              "- id: A2\n",
              "  note: >\n    a\n    # b\n",
              "#\n", "  with:\n  - a # b\n", "\t# tab\n", "  note: a#b\n", "  note: a#b # c\n",
              "  title: x\x85  # y\n", "# h\x85# i\n",
              "---\n", "...\n"]

    def check_text(self, text):
        path = os.path.join(self.tmp, "r.yaml")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        reg = records.Register("tasks", path, TASKS)
        try:
            records.strict_load(reg.text)
        except yaml.YAMLError:
            return False
        cut, stray = reference(reg.text)
        self.assertEqual([found[0] for found in reg.cut], cut, repr(text))
        if reg.loaded:
            self.assertEqual([m for m in reg.fatal if m.startswith("komentár mimo")], stray, repr(text))
        return reg.loaded

    def test_cut_details(self):
        for line, expected in (
                ('links: ["x#y"] # dôležité', ("links", None, "comment")),
                ("links: [a#b, 'c # d'] # e", ("links", None, "comment")),
                ("note: a#b #c", ("note", "a#b", "cut")),
                ("note: 'a # b' # c", ("note", None, "comment")),
                ("note: #22 x", ("note", None, "empty")),
                ("note: | # z\n    a # b", ("note", None, "comment")),
                ("note: https://x.sk/#a", None), ("note: 'a # b'", None)):
            self.put(TASKS, "# hlavička #1\n- id: A1\n  %s\n" % line)
            reg = records.Register("tasks", self.path(TASKS), TASKS)
            self.assertEqual(reg.cut, [(3,) + expected] if expected else [], line)

    def test_handcrafted(self):
        for text in ("", "#\n", "# a\n# b\n", "# a\u2028- id: A1 # x\n", "# a\n\n- id: A1\n  title: 'x'\n",
                     "[]\n# koniec\n",
                     "- id: A1\n  title: a#b\n", "- id: A1\n  note: |\n    a\n# von\n", "\u00a0\n# a\n",
                     "# a\n - id: A1 #\n"):
            self.check_text(text)

    def test_random(self):
        rnd = random.Random(8)
        loaded = sum(self.check_text("".join(rnd.choice(self.PIECES) for _ in range(rnd.randint(1, 8))))
                     for _ in range(3000))
        self.assertGreater(loaded, 200)


if __name__ == "__main__":
    unittest.main()
