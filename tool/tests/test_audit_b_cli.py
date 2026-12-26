# -*- coding: utf-8 -*-
"""Audit 0.1.10, B5: chyba systému je jedna veta s kódom 2, zavretá rúra je ticho, prerušenie je kód 130.

Spustenie: cd tool/tests && python3 -m unittest test_audit_b_cli -v
"""
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TOOL, Base, lock, run_split  # noqa: E402

from wikitool import query  # noqa: E402


class MainErrorsTest(Base):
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

    def closed_pipe(self, *args):
        """Nástroj so stdout do rúry, ktorú už nikto nečíta (ako `wiki … | head -0`)."""
        reader, writer = os.pipe()
        os.close(reader)
        try:
            return subprocess.run([sys.executable, os.path.join(TOOL, "wiki"), "--root", self.root] + list(args),
                                  stdout=writer, stderr=subprocess.PIPE, universal_newlines=True)
        finally:
            os.close(writer)

    def test_broken_pipe_is_quiet(self):
        self.put("wiki/work/dlha.md", "slovo\n" * 20000)
        for args in (("version",), ("schema", "tasks"), ("find", "slovo", "--limit", "20000"), ("--help",)):
            res = self.closed_pipe(*args)
            self.assertEqual(res.stderr, "", args)
            self.assertEqual(res.returncode, 141, args)

    def test_closed_stdout_and_failed_write_do_not_crash(self):
        tool = [sys.executable, os.path.join(TOOL, "wiki"), "version"]
        res = subprocess.run(["sh", "-c", '"$@" >&-', "sh"] + tool, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        with open(os.devnull) as only_read:         # zápis zlyhá ako na plnom disku
            res = subprocess.run(tool, stdout=only_read, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertEqual(len(res.stderr.strip().split("\n")), 1, res.stderr)
        self.assertIn("príkaz som nedokončil", res.stderr)


if __name__ == "__main__":
    unittest.main()
