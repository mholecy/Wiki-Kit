# -*- coding: utf-8 -*-
"""Audit 0.1.10, C5, C8: kam sa hooky nasadia a čo sa stane s tými, ktoré tam už sú.

Spustenie: cd tool/tests && python3 -m unittest test_audit_c_hooks -v"""
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, KIT, Base, CloneBase, sh  # noqa: E402

from wikitool import config, hooks, scaffold  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402

EDITED = "#!/bin/sh\n# %s: moja úprava\necho moje\n" % hooks.OWN_MARKER


class TargetTest(CloneBase):
    """C5: hooky patria do koreňa vlastného gitu cieľa, nie do repa, ktoré ho len obsahuje."""

    def assertNotRoot(self, target, *args):
        code, out = self.wiki("guard-repo", target, *args)
        self.assertEqual(code, 2, out)
        self.assertNotIn("--force", out)
        self.assertNotIn("Traceback", out)
        return out

    def test_folder_of_the_wiki_is_not_a_clone(self):
        before = dict((n, read(self.path(".git/hooks/" + n))) for n in ("pre-commit", "commit-msg"))
        os.makedirs(self.path("nie-klon"))
        for args in ((), ("--install",)):
            out = self.assertNotRoot(self.path("nie-klon"), *args)
            self.assertIn("nie je koreň vlastného git repozitára", out)
            self.assertIn(os.path.realpath(self.root), out)
        for name, text in before.items():
            self.assertEqual(read(self.path(".git/hooks/" + name)), text)
        self.assertFalse(os.path.exists(self.path(".git/hooks/pre-push")))

    def test_subfolder_of_a_clone_missing_folder_and_bare_repo(self):
        os.makedirs(os.path.join(self.clone, "src"))
        self.assertNotRoot(os.path.join(self.clone, "src"), "--install")
        self.assertFalse(os.path.exists(self.hook("pre-push")))
        self.assertIn("neexistuje", self.assertNotRoot(self.path("nikde"), "--install"))
        bare = os.path.join(self.tmp, "bare.git")
        sh(["git", "init", "-q", "--bare", bare], self.tmp)
        self.assertNotRoot(bare, "--install")

    def test_worktree_and_linked_path(self):
        self.assertEqual(self.commit("a.md", "a\n").returncode, 0)
        tree = os.path.join(self.tmp, "strom")
        self.assertEqual(sh(["git", "worktree", "add", "-q", tree], self.clone).returncode, 0)
        link = os.path.join(self.tmp, "odkaz")
        os.symlink(self.clone, link)
        for target in (tree, link):
            code, out = self.wiki("guard-repo", target, "--install")
            self.assertEqual(code, 0, out)
            self.assertEqual(self.wiki("guard-repo", target)[0], 0)

    def test_wiki_inside_a_bigger_repo(self):
        top = os.path.join(self.tmp, "velke")
        os.makedirs(top)
        sh(["git", "init", "-q"], top)
        inner = os.path.join(top, "proj")
        shutil.copytree(self.root, inner, ignore=shutil.ignore_patterns(".git", "app"))
        with self.assertRaises(WikiError) as ctx:
            hooks.install_own(config.load(inner))
        self.assertIn("nie je koreň vlastného git repozitára", str(ctx.exception))
        self.assertNotIn("--force", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(top, ".git", "hooks", "commit-msg")))


class ExistingHookTest(CloneBase):
    """C8: stav nad hookom mimo UTF-8; lokálna úprava vlastného hooku sa pred výmenou odloží."""

    def test_status_of_a_hook_that_is_not_utf8(self):
        self.install()
        with open(self.hook("pre-commit"), "ab") as handle:
            handle.write(b"# \xe1\xff\n")
        code, out = self.wiki("guard-repo", self.clone)
        self.assertEqual(code, 1, out)
        self.assertIn("pre-commit: iná verzia", out)

    def test_own_modified_hook_is_backed_up(self):
        path = self.path(".git/hooks/pre-commit")
        write(path, EDITED)
        code, out = self.wiki("hooks")
        self.assertEqual(code, 0, out)
        self.assertIn("pre-commit.orig", out)
        self.assertEqual(read(path + ".orig"), EDITED)
        self.assertEqual(read(path), hooks.OWN_HOOKS["pre-commit"])
        self.assertFalse(os.path.exists(self.path(".git/hooks/commit-msg.orig")))
        write(path, EDITED + "# druhá\n")
        self.assertIn("pre-commit.orig.2", self.wiki("hooks")[1])
        self.assertEqual(read(path + ".orig"), EDITED)
        self.assertNotIn(".orig", self.wiki("hooks")[1])

    def test_upgrade_says_where_the_modified_hook_is(self):
        path = self.path(".git/hooks/commit-msg")
        write(path, EDITED)
        notes = scaffold._finish(config.load(self.root), KIT)
        self.assertTrue(any("commit-msg.orig" in n for n in notes), notes)
        self.assertEqual(read(path + ".orig"), EDITED)
        self.assertFalse(any(".orig" in n for n in scaffold._finish(config.load(self.root), KIT)))

    def test_hook_from_an_older_kit_needs_no_backup(self):
        path = self.path(".git/hooks/pre-commit")
        old = "#!/bin/sh\n# %s: stará verzia z kitu\n" % hooks.OWN_MARKER
        write(path, old)
        known = hooks.OLD_OWN_HOOKS
        hooks.OLD_OWN_HOOKS = known + (old,)
        self.addCleanup(setattr, hooks, "OLD_OWN_HOOKS", known)
        self.assertNotIn(".orig", self.wiki("hooks")[1])
        self.assertFalse(os.path.exists(path + ".orig"))


class HooksFolderTest(Base):
    """C10: priečinok hookov, ktorý je odkaz mimo repozitára, je spoločný; nezapisuje sa doň."""

    def test_linked_hooks_folder_is_refused(self):
        root = os.path.join(self.tmp, "novy")
        os.makedirs(root)
        sh(["git", "init", "-q", "--template="], root)
        shared = os.path.join(self.tmp, "spolocne")
        os.makedirs(shared)
        os.symlink(shared, os.path.join(root, ".git", "hooks"))
        with self.assertRaises(WikiError) as ctx:
            hooks._hooks_dir(root)
        self.assertIn(os.path.realpath(shared), str(ctx.exception))
        result = scaffold.init(root, "Nový", email=EMAIL, commit=False)
        self.assertTrue(any("hooky" in n and "spolocne" in n for n in result.notes), result.notes)
        self.assertEqual(os.listdir(shared), [])


if __name__ == "__main__":
    unittest.main()
