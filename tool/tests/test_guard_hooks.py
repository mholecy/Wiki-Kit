# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: hooky projektu a stráž vnoreného repa (`wiki hooks`, `wiki guard-repo`).

Spustenie: cd tool/tests && python3 -m unittest test_guard_hooks -v"""
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, KIT, TOPIC_HEAD, Base, CloneBase, lock, printed_command, sh  # noqa: E402

from wikitool import config, hooks, scaffold  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402


class ReviewGuardTest(CloneBase):
    def test_guard_blocks_envelope_files_and_env_author(self):
        self.assertEqual(self.wiki("guard-repo", self.clone, "--install")[0], 0)
        for body in ("Pozri proj/CLAUDE.md\n", "stav je vo wiki/brief.md\n", "pozri wiki/views/tracker.md\n",
                     "wiki/archive/tasks.yaml\n", "outbox/list.md v ../outbox/list.md\n"):
            res = self.commit("b.md", body)
            self.assertNotEqual(res.returncode, 0, body)
            sh(["git", "reset", "-q", "--hard"], self.clone)
        res = self.commit("docs.md", "pozri ../CLAUDE.md a https://sk.wikipedia.org/wiki/Sklad\n")
        self.assertEqual(res.returncode, 0, res.stdout)
        env = dict(os.environ, GIT_AUTHOR_EMAIL="private@example.org")
        res = self.commit("c.md", "ok\n", "fix: c", env)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("private@example.org", res.stdout)
        env = dict(os.environ, GIT_COMMITTER_EMAIL="private@example.org")
        self.assertNotEqual(self.commit("c.md", "ok\n", "fix: c", env).returncode, 0)

    def test_drift_with_unreadable_global_git_config(self):
        self.assertEqual(self.commit("src/a.py", "a = 1\n", "feat: a").returncode, 0)
        first = sh(["git", "rev-parse", "--short", "HEAD"], self.clone).stdout.strip()
        head = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: {paths: [%s], verified_at: \"%s\"}\n")
        self.put("wiki/topics/sklad.md", head % ("src/a.py", first) + "# Sklad\n")
        bad = os.path.join(self.tmp, "broken-gitconfig")
        write(bad, "toto nie je [platna konfiguracia\n")
        env = dict(os.environ, GIT_CONFIG_GLOBAL=bad)
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "drift"], self.root, env)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("ok wiki/topics/sklad.md", res.stdout)
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "guard-repo", self.clone, "--install"], self.root, env)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertIn("konfigurácia gitu sa nedá prečítať", res.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.clone, ".git", "hooks", "pre-commit")))

    def test_drift_reports_paths_that_never_existed(self):
        self.assertEqual(self.commit("src/a.py", "a = 1\n", "feat: a").returncode, 0)
        first = sh(["git", "rev-parse", "--short", "HEAD"], self.clone).stdout.strip()
        head = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: {paths: [%s], verified_at: \"%s\"}\n")
        self.put("wiki/topics/preklep.md", head % ("src/nie.py", first) + "# P\n")
        self.put("wiki/topics/priecinok.md", head % ("src", first) + "# P\n")
        code, out = self.wiki("drift")
        self.assertEqual(code, 2, out)
        self.assertIn("NEOVERENÉ wiki/topics/preklep.md: cesta `src/nie.py` v repe nie je", out)
        self.assertIn("ok wiki/topics/priecinok.md", out)


class CommitHookTest(Base):
    def test_message_rules(self):
        cfg = config.load(self.root)
        ok = hooks.check_commit_message
        self.assertEqual(ok(cfg, "update: drobnosť\n"), [])
        self.assertEqual(ok(cfg, "ingest: call\n\n- nové úlohy A1, A2\n- otázka Q-001 na Janu\n# komentár\n"), [])
        self.assertIn("telo", ok(cfg, "ingest: call\n")[0])
        self.assertIn("telo", ok(cfg, "decision: D-001\n\n- jedna odrážka\n")[0])
        self.assertIn("tvar", ok(cfg, "Oprava preklepu\n")[0])
        bad = ok(cfg, "update: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
        self.assertEqual(len(bad), 2)
        self.assertIn("autor je", ok(cfg, "update: x\n", author_email="iny@example.org")[0])

    def test_git_commit_goes_through_hooks(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "update: téma"], self.root)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("generated-stale", res.stdout)
        self.build()
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "ingest: bez tela"], self.root)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("commit odmietnutý", res.stdout)
        res = sh(["git", "commit", "-m", "update: téma A"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)


class GuardTest(CloneBase):
    def test_guard_blocks_references_attribution_and_wrong_author(self):
        code, out = self.wiki("guard-repo", self.clone)
        self.assertEqual(code, 1)
        self.assertIn("pre-commit: chýba", out)
        self.assertEqual(self.wiki("guard-repo", self.clone, "--install")[0], 0)
        self.assertEqual(self.wiki("guard-repo", self.clone)[0], 0)
        res = self.commit("a.py", "import os\nfrom ..pkg import x  # ../pkg\n")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("neblokuje", res.stdout)
        for body in ("see ../wiki/topics/auth.md\n", "path proj/raw/2026-01-01-call.md\n",
                     "podľa wiki/decisions/D-001-x.md\n"):
            res = self.commit("b.md", body)
            self.assertNotEqual(res.returncode, 0, body)
            self.assertIn("súkromný pracovný priestor", res.stdout)
            sh(["git", "reset", "-q", "--hard"], self.clone)
        res = self.commit("c.md", "ok\n", "fix: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("AI atribúciu", res.stdout)
        res = self.commit("c.md", "ok\n", "fix: see wiki/topics/auth.md")
        self.assertNotEqual(res.returncode, 0)
        sh(["git", "config", "user.email", "private@example.org"], self.clone)
        res = self.commit("c.md", "ok\n", "fix: c")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("má e-mail 'private@example.org'", res.stdout)

    def test_pre_push_checks_history(self):
        self.wiki("guard-repo", self.clone, "--install")
        remote = os.path.join(self.tmp, "remote.git")
        sh(["git", "init", "-q", "--bare", remote], self.tmp)
        sh(["git", "remote", "add", "origin", remote], self.clone)
        self.assertEqual(self.commit("a.md", "a\n").returncode, 0)
        res = sh(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], self.clone)
        self.assertEqual(res.returncode, 0, res.stdout)
        write(os.path.join(self.clone, "b.md"), "b\n")
        sh(["git", "add", "-A"], self.clone)
        env = dict(os.environ, GIT_AUTHOR_EMAIL="private@example.org")
        res = sh(["git", "commit", "--no-verify", "-m", "fix: b"], self.clone, env)
        self.assertEqual(res.returncode, 0, res.stdout)
        res = sh(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], self.clone)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("iným autorom", res.stdout)
        sh(["git", "commit", "-q", "--amend", "--no-verify", "--reset-author", "-m",
            "fix: b\n\nGenerated with a tool"], self.clone)
        res = sh(["git", "push", "-q", "origin", "HEAD:refs/heads/topic"], self.clone)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("AI atribúciu", res.stdout)

    def test_guard_does_not_overwrite_foreign_hook(self):
        foreign = os.path.join(self.clone, ".git", "hooks", "pre-commit")
        write(foreign, "#!/bin/sh\necho cudzí\n")
        code, out = self.wiki("guard-repo", self.clone, "--install")
        self.assertEqual(code, 2)
        self.assertIn("nie je od tohto nástroja", out)
        self.assertEqual(read(foreign), "#!/bin/sh\necho cudzí\n")

    def test_hook_text_does_not_name_the_project_path(self):
        cfg = config.load(self.root)
        for text in hooks.guard_scripts(cfg).values():
            self.assertNotIn(self.tmp, text)
            self.assertNotIn("tools/wiki", text)

    def test_drift(self):
        topic = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: {paths: [src/a.py], verified_at: \"%s\"}\n")
        self.assertEqual(self.commit("src/a.py", "a = 1\n", "feat: a").returncode, 0)
        first = sh(["git", "rev-parse", "--short", "HEAD"], self.clone).stdout.strip()
        self.put("wiki/topics/sklad.md", topic % first + "# Sklad\n")
        code, out = self.wiki("drift")
        self.assertEqual(code, 0, out)
        self.assertIn("ok wiki/topics/sklad.md", out)
        self.assertEqual(self.commit("src/b.py", "b = 1\n", "feat: b").returncode, 0)
        self.assertEqual(self.wiki("drift")[0], 0)
        self.assertEqual(self.commit("src/a.py", "a = 2\n", "feat: a2").returncode, 0)
        code, out = self.wiki("drift")
        self.assertEqual(code, 1)
        self.assertIn("DRIFT wiki/topics/sklad.md: od %s sa zmenilo src/a.py" % first, out)
        self.put("wiki/topics/sklad.md", topic % "0123456789abcdef0123456789abcdef01234567" + "# Sklad\n")
        code, out = self.wiki("drift")
        self.assertEqual(code, 2)
        self.assertIn("NEOVERENÉ", out)
        self.assertIn("dorovnaj klon", out)


class HooksWithoutWriteAccessTest(Base):
    """0.1.7, bod 5: zápis do `.git/hooks` zamietnutý: jedna veta, príkaz pre vlastníka, kód 1, bez tracebacku."""
    repo = "app"

    def test_hooks_print_command_and_exit_1(self):
        folder = self.path(".git/hooks")
        for name in ("commit-msg", "pre-commit"):
            os.remove(os.path.join(folder, name))
        lock(self, folder)
        code, out = self.wiki("hooks")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("PermissionError", out)
        self.assertIn("v termináli", out)
        command = printed_command(self, out, " hooks")
        os.chmod(folder, 0o755)
        res = sh(["sh", "-c", command], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("wiki-hook", read(os.path.join(folder, "commit-msg")))

    def test_hooks_force_is_kept_in_the_command(self):
        folder = self.path(".git/hooks")
        os.remove(os.path.join(folder, "commit-msg"))
        lock(self, folder)
        code, out = self.wiki("hooks", "--force")
        self.assertEqual(code, 1, out)
        self.assertIn("--force", printed_command(self, out, " hooks"))

    def test_guard_install_prints_command_and_exit_1(self):
        clone = self.path("app")
        os.makedirs(clone)
        sh(["git", "init", "-q"], clone)
        folder = os.path.join(clone, ".git", "hooks")
        if not os.path.isdir(folder):
            os.makedirs(folder)
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        lock(self, folder)
        code, out = self.wiki("guard-repo", clone, "--install")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("v termináli", out)
        command = printed_command(self, out, "guard-repo")
        self.assertIn("--install", command)
        os.chmod(folder, 0o755)
        res = sh(["sh", "-c", command], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(self.wiki("guard-repo", clone)[0], 0)

    def test_hooks_dir_is_a_file(self):
        # chybný vstup: na mieste priečinka hookov je súbor
        folder = self.path(".git/hooks")
        shutil.rmtree(folder)
        write(folder, "nie som priečinok\n")
        code, out = self.wiki("hooks")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)


EDITED = "#!/bin/sh\n# %s: moja úprava\necho moje\n" % hooks.OWN_MARKER


class TargetTest(CloneBase):
    """Audit 0.1.10, C5: hooky patria do koreňa vlastného gitu cieľa, nie do repa, ktoré ho len obsahuje."""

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
    """Audit 0.1.10, C8: stav nad hookom mimo UTF-8; lokálna úprava vlastného hooku sa pred výmenou odloží."""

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
    """Audit 0.1.10, C10: priečinok hookov, ktorý je odkaz mimo repozitára, je spoločný; nezapisuje sa doň."""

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


class GuardBackupTest(CloneBase):
    """Audit 0.1.10, review C, F7: `guard-repo --install` odloží hook, o ktorom nevie, že ho vygeneroval kit bez
    úprav."""

    def backups(self):
        return sorted(n for n in os.listdir(os.path.dirname(self.hook("x"))) if ".orig" in n)

    def test_unmodified_hook_needs_no_backup(self):
        self.install()
        self.set_guard("{email: %s, block: ['INE']}" % EMAIL)
        out = self.install()
        self.assertIn("pre-push", out)
        self.assertNotIn(".orig", out)
        self.assertEqual(self.backups(), [])

    def test_modified_and_old_hooks_are_backed_up(self):
        self.install()
        edited = read(self.hook("pre-commit")) + "# moja úprava\n"
        old = "#!/bin/sh\n# %s 3: lokálna stráž, nie je súčasťou repozitára\nexit 0\n" % hooks.MARKER
        write(self.hook("pre-commit"), edited)
        write(self.hook("commit-msg"), old)
        out = self.install()
        self.assertIn("pre-commit.orig", out)
        self.assertIn("commit-msg.orig", out)
        self.assertEqual(self.backups(), ["commit-msg.orig", "pre-commit.orig"])
        self.assertEqual(read(self.hook("pre-commit.orig")), edited)
        self.assertEqual(read(self.hook("commit-msg.orig")), old)
        self.assertEqual(self.wiki("guard-repo", self.clone)[0], 0)
        self.assertNotIn(".orig", self.install())


class OwnRepoTest(CloneBase):
    """Audit 0.1.10, review C: repo samotnej wiki nie je klon tímu."""

    def test_wiki_project_is_not_a_team_clone(self):
        folder = os.path.join(self.root, ".git", "hooks")
        before = sorted((name, read(os.path.join(folder, name))) for name in os.listdir(folder))
        for args in ((), ("--install",), ("--install", "--force")):
            code, out = self.wiki("guard-repo", self.root, *args)
            self.assertEqual(code, 2, (args, out))
            self.assertIn("repozitár samotnej wiki", out)
            self.assertIn("wiki hooks", out)
            self.assertNotIn("--install", out)
        after = sorted((name, read(os.path.join(folder, name))) for name in os.listdir(folder))
        self.assertEqual(after, before)
        self.install()


if __name__ == "__main__":
    unittest.main(verbosity=1)
