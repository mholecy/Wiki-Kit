# -*- coding: utf-8 -*-
"""Audit 0.1.10, C4, C6: hooky `pre-commit` a `commit-msg` stráže a kontrola správy vo wiki.

Skripty sa púšťajú priamo nad pripraveným indexom, do klonu sa nič nenasadzuje.
Spustenie: cd tool/tests && python3 -m unittest test_audit_c_commit -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import test_audit_c_push as push  # noqa: E402
from support import Base  # noqa: E402

from wikitool import config, hooks  # noqa: E402
from wikitool.util import write  # noqa: E402

LEAK, WORKSPACE = push.LEAK, push.WORKSPACE
SCISSORS = "# ------------------------ >8 ------------------------\n"
VERBOSE = ("%s# Do not modify or remove the line above.\n# Everything below it will be ignored.\n"
           "diff --git a/x b/x\n+pozri wiki/topics/auth.md\n+Generated with x\n") % SCISSORS


class PreCommitTest(push.ScriptBase):
    def pre_commit(self, **kwargs):
        self.git("add", "-A")
        return self.script("pre-commit", **kwargs)

    def assertRefused(self, needle, **kwargs):
        code, out = self.pre_commit(**kwargs)
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)
        return out

    def test_names_of_added_and_renamed_files(self):
        self.file("wiki/topics/auth plán.md", "")         # prvý commit, prázdny súbor
        self.assertIn("wiki/topics/auth plán.md", self.assertRefused(WORKSPACE))
        self.git("rm", "-q", "-r", "--cached", ".")
        os.remove(os.path.join(self.clone, "wiki/topics/auth plán.md"))
        self.save("a.md", "a\n")
        self.git("mv", "a.md", "wiki/topics/b.md")
        self.assertRefused(WORKSPACE)

    def test_change_and_removal_of_an_existing_name_do_not_block(self):
        self.save("wiki/topics/a.md", "a\n")
        self.save("wiki/topics/b.md", "b\n")
        self.file("wiki/topics/a.md", "a2\n")
        os.remove(os.path.join(self.clone, "wiki/topics/b.md"))
        self.assertEqual(self.pre_commit(), (0, ""))

    def test_content_git_calls_binary(self):
        self.save("a.md", "a\n")
        write(os.path.join(self.clone, ".git", "info", "attributes"), "*.md -diff\n")
        self.git("config", "diff.interHunkContext", "50")
        for name, data in (("b.bin", b"\x00\x01 wiki/topics/auth.md\xff\n"), ("c.md", LEAK),
                           ("d.txt", LEAK.encode("utf-16"))):
            self.file(name, data)
            for lang in ("C", "en_US.UTF-8"):
                self.assertIn(name, self.assertRefused(WORKSPACE, env={"LC_ALL": lang}))
            os.remove(os.path.join(self.clone, name))
        self.file("e.bin", bytes(bytearray(range(256))) * 40)
        self.assertEqual(self.pre_commit()[0], 0)

    def test_user_configuration_does_not_hide_the_content(self):
        self.save("a.md", "a\n")
        self.hostile_config()
        self.file("b.md", LEAK)
        self.assertIn("\nb.md: pozri wiki/topics/auth.md", self.assertRefused(WORKSPACE))

    def start_merge(self, *branches):
        base = self.save("a.md", "a\nb\nc\n")
        for number, name in enumerate(branches):
            self.git("checkout", "-q", "-b", name, base)
            self.save("a.md" if number == 0 else name + ".md", "a\nb\n%s" % LEAK)
            self.save("raw/%s.md" % name, name + "\n")
        self.git("checkout", "-q", "main")
        self.save("a.md", "moje\nb\nc\n")
        self.git("merge", "-q", "--no-commit", "--no-ff", *branches, ok=False)

    def test_merge_does_not_block_lines_and_names_of_the_other_parent(self):
        self.start_merge("kolega")
        self.assertTrue(os.path.exists(os.path.join(self.clone, ".git", "MERGE_HEAD")))
        self.file("a.md", "moje\nb\n" + LEAK)
        code, out = self.pre_commit()
        self.assertEqual(code, 0, out)

    def test_merge_blocks_what_the_resolution_adds(self):
        self.start_merge("kolega")
        self.file("a.md", "moje\nproj/raw/hovor.txt\n" + LEAK)
        out = self.assertRefused(WORKSPACE)
        self.assertIn("proj/raw/hovor.txt", out)
        self.assertNotIn("auth.md", out)
        self.file("a.md", "moje\nb\n")
        self.file("wiki/work/nove.md", "x\n")
        self.assertIn("wiki/work/nove.md", self.assertRefused(WORKSPACE))

    def test_octopus_merge(self):
        self.save("nic.md", "nic\n")
        base = self.git("rev-parse", "HEAD")
        for name in ("b1", "b2"):
            self.git("checkout", "-q", "-b", name, base)
            self.save(name + ".md", LEAK)
        self.git("checkout", "-q", "main")
        self.save("c.md", "c\n")
        self.git("merge", "-q", "--no-commit", "--no-ff", "b1", "b2")
        self.assertEqual(self.pre_commit()[0], 0)
        self.file("b1.md", LEAK + "proj/raw/x.md\n")
        self.assertRefused("b1.md: proj/raw/x.md")

    def test_failed_git_stops_the_commit(self):
        self.save("a.md", "a\n")
        self.file("b.md", "b\n")
        self.git("add", "-A")
        sha = self.git("rev-parse", ":b.md")
        os.remove(os.path.join(self.clone, ".git", "objects", sha[:2], sha[2:]))
        self.file("b.md", "iné, aby git nečítal pracovný strom\n")
        code, out = self.script("pre-commit")
        self.assertEqual(code, 1, out)
        self.assertIn("commit som zastavil", out)


class GuardMessageTest(push.ScriptBase):
    def message(self, text):
        path = os.path.join(self.tmp, "sprava")
        write(path, text)
        return self.script("commit-msg", args=(path,))

    def test_text_below_scissors_is_ignored(self):
        self.assertEqual(self.message("fix: a\n\ntelo\n" + VERBOSE), (0, ""))
        self.assertEqual(self.message("fix: a\n" + VERBOSE.replace("#", ";"))[0], 0)
        self.assertEqual(self.message("fix: wiki/topics/a.md\n" + VERBOSE)[0], 1)

    def test_similar_line_is_not_scissors(self):
        for line in ("# --- >8 ---\n", "x " + SCISSORS, SCISSORS.replace("\n", " koniec\n")):
            self.assertEqual(self.message("fix: a\n" + line + LEAK)[0], 1, line)

    def test_commented_lines_are_checked_for_trailers_only(self):
        self.assertEqual(self.message("fix: a\n# On branch wiki/topics/auth\n#\tnew file: wiki/topics/a.md\n"), (0, ""))
        code, out = self.message("fix: a\n# Co-Authored-By: Claude <noreply@anthropic.com>\n")
        self.assertEqual(code, 1, out)
        self.assertIn("AI atribúciu", out)


class OwnMessageTest(Base):
    def problems(self, text):
        return hooks.check_commit_message(config.load(self.root), text)

    def test_text_below_scissors_is_ignored(self):
        self.assertEqual(self.problems("update: a\n" + VERBOSE), [])
        self.assertEqual(len(self.problems("ingest: a\n%s- x\n- y\n" % SCISSORS)), 1)

    def test_commented_trailer_is_found(self):
        self.assertEqual(len(self.problems("update: a\n# Generated with x\n")), 1)
        self.assertEqual(self.problems("# komentár\nupdate: a\n# stav\n"), [])


if __name__ == "__main__":
    unittest.main()
