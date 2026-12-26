# -*- coding: utf-8 -*-
"""Audit 0.1.10, C12: CI púšťa ruff v pevnej verzii a akcie berie podľa SHA, nie podľa značky.

Spustenie: cd tool/tests && python3 -m unittest test_audit_c_ci -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import KIT, yaml  # noqa: E402

from wikitool.util import read  # noqa: E402


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = read(os.path.join(KIT, ".github", "workflows", "ci.yml"))
        self.jobs = yaml.safe_load(self.text)["jobs"]

    def test_actions_are_pinned_to_a_sha_with_a_version(self):
        lines = [line.strip() for line in self.text.split("\n") if "uses:" in line]
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line, r"^- uses: [\w.-]+/[\w.-]+@[0-9a-f]{40}  # v\d+\.\d+\.\d+$")

    def test_ruff_has_a_pinned_version(self):
        runs = " ; ".join(step.get("run", "") for job in self.jobs.values() for step in job["steps"])
        self.assertRegex(runs, r"ruff==\d+\.\d+\.\d+")
        self.assertIn("ruff check .", runs)


if __name__ == "__main__":
    unittest.main()
