# -*- coding: utf-8 -*-
"""0.1.13: kde je projekt v git repozitári (`config.RepoPlace`): podpriečinok väčšieho repa, linkovaný worktree, oddelený
git priečinok, `--git-dir` s `--work-tree`. Omyl by znamenal, že `check --staged` nevidí nič a únik prejde.

Spustenie: cd tool/tests && python3 -m unittest test_repo_place -v
"""
import os
import re
import shutil
import sys
import unicodedata
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_staged as staged  # noqa: E402
from support import EMAIL, Base, sh  # noqa: E402
from test_staged import KNOWN, NEW, SOURCE, nfd  # noqa: E402

from wikitool import build, config  # noqa: E402
from wikitool.records import Records  # noqa: E402


class SubfolderTest(staged.StagedBase):
    """Projekt je priečinok väčšieho repa; hook si tam ľudia píšu sami."""
    top_args = []

    def git(self, *args, **kw):
        return super(SubfolderTest, self).git(*(self.top_args + list(args)), **kw)

    def hook(self, cwd=None):
        res = sh(["git"] + self.top_args + ["commit", "-q", "-m", "update: x"], cwd or self.root)
        return res.returncode, res.stdout

    def setUp(self):
        Base.setUp(self)
        shutil.rmtree(self.path(".git"))
        self.build()
        self.git("init", "-q", cwd=self.tmp)
        for key, value in (("user.email", EMAIL), ("user.name", "Tester"), ("core.precomposeunicode", "true")):
            self.git("config", key, value, cwd=self.tmp)
        hook = os.path.join(self.tmp, ".git", "hooks", "pre-commit")
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\ncd [Pp]roj 2>/dev/null || cd */proj; exec tools/wiki/wiki check --staged --quiet\n")
        os.chmod(hook, 0o755)
        self.git("add", "-A", cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)

    def stop(self, top, project):
        """Adresa je len v indexe projektu a vo vedľajšom priečinku, ktorý sa nekontroluje."""
        for rel in (project + "/raw/a.md", project + "2/raw/b.md", "raw/c.md"):
            path = os.path.join(top, rel)
            if not os.path.isdir(os.path.dirname(path)):
                os.makedirs(os.path.dirname(path))
            with open(path, "w") as handle:
                handle.write(NEW + "\n")
        self.git("add", "-A", cwd=top)
        with open(os.path.join(top, project, "raw", "a.md"), "w") as handle:
            handle.write("x\n")
        code, out = self.hook(top)
        self.assertEqual((code, re.findall(r"CHYBA \[email\] (\S+): ", out)), (1, ["raw/a.md:1"]), out)

    def test_hook(self):
        self.stop(self.tmp, "proj")

    def test_folder_two_levels_deep(self):
        os.mkdir(os.path.join(self.tmp, "timy"))
        shutil.move(self.root, os.path.join(self.tmp, "timy", "proj"))
        self.stop(self.tmp, "timy/proj")

    def test_root_typed_in_other_letter_case(self):
        """Git vráti koreň repa so skutočnými písmenami, cesta projektu z `--root` ním potom nezačína."""
        if not self.folds():
            self.skipTest("disk rozlišuje veľkosť písmen: taká cesta neexistuje")
        self.stage("raw/a.md", NEW + "\n")
        self.put("raw/a.md", "x\n")
        self.root = os.path.join(os.path.dirname(self.tmp), os.path.basename(self.tmp).upper(), "proj")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("[email] raw/a.md:1", out)

    def test_hook_in_a_linked_worktree(self):
        """Git tam hooku nastaví GIT_DIR a za koreň repa by vzal priečinok projektu."""
        top = os.path.join(self.tmp, "strom")
        self.git("worktree", "add", "-q", top, cwd=self.tmp)
        self.stop(top, "proj")
        with open(os.path.join(self.tmp, ".git", "worktrees", "strom", "gitdir"), "w") as handle:
            handle.write("../../../strom/.git\n")       # `worktree.useRelativePaths` (git 2.48)
        self.stop(top, "proj")

    def separate(self, worktree=False, relative=False):
        """Git priečinok je mimo repa. S `--work-tree` git v hooku nastaví `GIT_WORK_TREE=.`, inak len GIT_DIR;
        relatívny `--git-dir` v ňom ostane relatívny."""
        away = os.path.join(self.tmp, "inde.git")
        if worktree:
            shutil.move(os.path.join(self.tmp, ".git"), away)
            self.top_args = ["--git-dir", "inde.git" if relative else away, "--work-tree", self.tmp]
        else:
            self.git("init", "-q", "--separate-git-dir", away, cwd=self.tmp)

    def test_separate_git_dir(self):
        self.separate()
        self.stop(self.tmp, "proj")

    def test_git_dir_and_work_tree_given_by_hand(self):
        """B-23: v koreni repa nie je ani `.git`; kde je projekt, povie len index."""
        self.separate(worktree=True)
        self.stop(self.tmp, "proj")

    def test_relative_git_dir(self):
        """B-25: relatívny GIT_DIR platí od koreňa repa; z priečinka projektu git repo nenájde."""
        self.separate(worktree=True, relative=True)
        self.stop(self.tmp, "proj")
        self.git("reset", "-q", cwd=self.tmp)
        self.put("raw/d.md", "x\n")
        self.git("add", "proj/raw/d.md", cwd=self.tmp)
        self.assertEqual(self.hook(self.tmp)[0], 0)
        self.git("rm", "-r", "-q", "--cached", ".", cwd=self.tmp)       # prázdny index nie je chyba
        self.assertEqual(self.hook(self.tmp)[0], 0)

    def test_copy_of_the_root_wiki_does_not_win(self):
        """B-25: kópia wiki z koreňa má rovnaké názvy aj obsah a v koreni súbory chýbajú; koreň aj tak určia súbory,
        ktoré git naozaj sleduje."""
        for rel in ("wiki", "raw", "tools"):
            shutil.copytree(self.path(rel), os.path.join(self.tmp, rel), symlinks=True)
        self.git("rm", "-r", "-q", "--cached", "proj", cwd=self.tmp)
        self.git("add", "wiki", "raw", "tools", cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
        for relative in (False, True):
            if not relative:
                self.separate(worktree=True)
            self.top_args[1] = "inde.git" if relative else os.path.join(self.tmp, "inde.git")
            for rel in ("wiki/records/tasks.yaml", "wiki/records/people.yaml", "wiki/brief.md"):
                if os.path.exists(os.path.join(self.tmp, rel)):
                    os.remove(os.path.join(self.tmp, rel))
            self.put("raw/a.md", NEW + "\n")
            self.git("add", "proj/raw/a.md", cwd=self.tmp)
            self.put("raw/a.md", "x\n")
            code, out = self.hook(self.tmp)
            self.assertEqual((code, "[email] raw/a.md:1" in out), (1, True), (relative, out))

    def test_advice_for_an_unknown_place_works(self):
        """Príkaz z hlášky, zapísaný v hooku pred `cd`, miesto projektu určí."""
        self.git("rm", "-r", "-q", "--cached", ".", cwd=self.tmp)
        self.separate(worktree=True, relative=True)
        self.put("raw/a.md", NEW + "\n")
        self.git("add", "proj/raw/a.md", cwd=self.tmp)
        self.put("raw/a.md", "x\n")
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "[staged]" in out), (1, True), out)
        advice = re.search(r"`(export GIT_DIR=[^`]+)`", out)
        self.assertTrue(advice, out)
        hook = os.path.join(self.tmp, "inde.git", "hooks", "pre-commit")
        with open(hook) as handle:
            text = handle.read()
        with open(hook, "w") as handle:
            handle.write(text.replace("#!/bin/sh\n", "#!/bin/sh\n%s\n" % advice.group(1)))
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "[email] raw/a.md:1" in out), (1, True), out)

    def test_submodule_does_not_vote(self):
        """Submodul `git diff-files` nehlási z žiadneho priečinka; vyzeral ako nezmenený súbor zo všetkých."""
        head = self.git("rev-parse", "HEAD", cwd=self.tmp).strip()
        self.git("update-index", "--add", "--cacheinfo", "160000,%s,submodul" % head, cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
        self.separate(worktree=True)
        self.put("raw/d.md", "x\n")
        self.git("add", "proj/raw/d.md", cwd=self.tmp)
        self.assertEqual(self.hook(self.tmp), (0, ""))
        self.put("raw/a.md", NEW + "\n")
        self.git("add", "proj/raw/a.md", cwd=self.tmp)
        self.put("raw/a.md", "x\n")
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "[email] raw/a.md:1" in out), (1, True), out)

    def test_project_is_the_root_named_by_git(self):
        """Projekt je koreň repa bez `.git` a git koreň pozná (rada z hlášky, `core.worktree`, GIT_WORK_TREE): z každého
        priečinka potom vidí tie isté súbory. Platí to, aj keď v indexe nie je ani jeden nezmenený súbor."""
        shutil.rmtree(os.path.join(self.tmp, ".git"))
        away = os.path.join(self.tmp, "inde.git")
        self.git("init", "-q", "--separate-git-dir", away)
        os.remove(self.path(".git"))
        config_file = os.path.join(away, "config")
        with open(config_file) as handle:
            original = handle.read()
        hook = os.path.join(away, "hooks", "pre-commit")
        for tree, line, plain in ((self.root, config.RepoPlace.ADVICE.split("`")[-2], original), (None, "", original),
                                  (self.root, "", original)):
            self.top_args = ["--git-dir", away] + (["--work-tree", tree] if tree else [])
            with open(config_file, "w") as handle:
                handle.write(plain)
            for key, value in (("user.email", EMAIL), ("user.name", "Tester")) + (
                    () if tree else (("core.worktree", self.root),)):
                self.git("config", key, value)
            with open(hook, "w") as handle:
                handle.write("#!/bin/sh\n%s\nexec tools/wiki/wiki check --staged --quiet\n" % line)
            os.chmod(hook, 0o755)
            self.git("add", "-A")
            self.git("commit", "-q", "--no-verify", "--allow-empty", "-m", "x")
            self.put("raw/d.md", line + str(tree) + "\n")
            self.git("add", "raw/d.md")
            self.assertEqual(self.hook()[0], 0, (tree, line, self.hook()[1]))
            for only in (False, True):
                if only and tree and not line:
                    continue                # koreň tu určujú len nezmenené súbory
                self.git("rm", "-r", "-q", "-f", "--cached", ".") if only else None
                self.put("raw/a.md", NEW + "\n")
                self.git("add", "raw/a.md")
                self.put("raw/a.md", "x\n")
                code, out = self.hook()
                self.assertEqual((code, "[email] raw/a.md:1" in out), (1, True), (tree, line, only, out))

    def test_file_moved_into_the_project_does_not_win(self):
        """Presunutý súbor si nechá inode. Keď v koreni nič nezmenené neostalo, vyzeral projekt ako koreň repa."""
        self.git("rm", "-r", "-q", "--cached", ".", cwd=self.tmp)
        with open(os.path.join(self.tmp, "ine.txt"), "w") as handle:
            handle.write("x\n")
        self.git("add", "ine.txt", cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
        self.separate(worktree=True)
        shutil.move(os.path.join(self.tmp, "ine.txt"), self.path("ine.txt"))
        self.put("raw/a.md", NEW + "\n")
        self.git("add", "proj/raw/a.md", cwd=self.tmp)
        self.put("raw/a.md", "x\n")
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "[staged]" in out), (1, True), out)

    def test_config_is_not_tracked_yet(self):
        self.git("rm", "-q", "--cached", "proj/wiki/wiki.yaml", cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
        self.separate()
        self.put("raw/a.md", NEW + "\n")
        self.git("add", "proj/raw", cwd=self.tmp)
        self.put("raw/a.md", "x\n")
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "[email] raw/a.md:1" in out), (1, True), out)

    def test_files_that_lie_nowhere_are_an_error(self):
        """Index bez jediného súboru na disku miesto nepovie; mlčanie by vyzeralo ako čistý commit."""
        self.git("rm", "-r", "-q", "--cached", ".", cwd=self.tmp)
        self.put("raw/a.md", NEW + "\n")
        self.git("add", "proj/raw/a.md", cwd=self.tmp)
        os.remove(self.path("raw/a.md"))
        self.separate(worktree=True)
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "[staged]" in out, "koreň repa" in out), (1, True, True), out)

    def test_files_left_out_by_sparse_checkout_do_not_vote(self):
        """Vynechaný projekt `b/` na disku nie je; jeho názvy sa našli v `a/b/` a miesto vyšlo o úroveň vyššie."""
        top = os.path.join(self.tmp, "skúška", "a")
        shutil.copytree(self.root, os.path.join(top, "b"), symlinks=True)
        self.git("init", "-q", cwd=top)
        self.git("add", "-A", cwd=top)
        self.git("-c", "user.email=" + EMAIL, "-c", "user.name=Tester", "commit", "-q", "-m", "x", cwd=top)
        self.git("sparse-checkout", "set", "a/b", cwd=top)
        self.assertFalse(os.path.exists(os.path.join(top, "b", "wiki")))
        project = os.path.join(top, "a", "b")
        shutil.copytree(self.root, project, symlinks=True)
        self.git("add", "a/b/raw", cwd=top)
        away = os.path.join(self.tmp, "inde.git")
        shutil.move(os.path.join(top, ".git"), away)
        with mock.patch.dict(os.environ, GIT_DIR=away):
            place = config.RepoPlace(project)
        self.assertEqual((place.problem, place.project), (None, "a/b"))

    def test_two_equal_places_are_an_error(self):
        """Ten istý súbor (pevný odkaz) leží pod oboma priečinkami: ktorý je koreň, sa povedať nedá."""
        self.git("rm", "-r", "-q", "--cached", ".", cwd=self.tmp)
        self.put("ine.txt", "x\n")
        os.link(self.path("ine.txt"), os.path.join(self.tmp, "ine.txt"))
        self.git("add", "ine.txt", cwd=self.tmp)
        self.separate(worktree=True)
        code, out = self.hook(self.tmp)
        self.assertEqual((code, "koreň repa" in out), (1, True), out)

    def test_unknown_place_is_an_error(self):
        self.separate(worktree=True)
        real = config.git
        failed = mock.Mock(returncode=128, stdout="", stderr="fatal: index\n")
        with mock.patch.dict(os.environ, GIT_DIR=os.path.join(self.tmp, "inde.git")), mock.patch.object(
                config, "git", lambda args, *rest, **kw: failed if "ls-files" in args else real(args, *rest, **kw)):
            code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual((code, "[staged]" in out, "fatal: index" in out, "export GIT_DIR=" in out),
                         (1, True, True, True), out)

    def test_unreadable_global_config(self):
        """Sandbox agenta nedovolí čítať globálnu konfiguráciu gitu; otázka s `-c` sa zopakuje bez nej ako ostatné."""
        bad = os.path.join(self.tmp, "zla-konfiguracia")
        with open(bad, "w") as handle:
            handle.write("[user\n")
        self.separate(worktree=True)
        with mock.patch.dict(os.environ, GIT_DIR=os.path.join(self.tmp, "inde.git"), GIT_CONFIG_GLOBAL=bad):
            place = config.RepoPlace(self.root)
        self.assertEqual((place.problem, place.project), (None, "proj"))

    def leaks(self, top, project, tracked=()):
        """Zastaví hook commit s novou adresou, ktorá je len v indexe projektu `project`? `tracked`: čo sa pripraví."""
        with open(os.path.join(top, project, "raw", "a.md"), "w") as handle:
            handle.write(NEW + "\n")
        self.git("add", "-A", *tracked, cwd=top)
        with open(os.path.join(top, project, "raw", "a.md"), "w") as handle:
            handle.write("x\n")
        env = dict(os.environ, HOOK_PROJECT=project)
        res = sh(["git"] + self.top_args + ["commit", "-q", "-m", "update: x"], top, env)
        found = re.findall(r"CHYBA \[email\] (\S+): ", res.stdout)
        self.assertEqual((res.returncode, found), (1, ["raw/a.md:1"]), (top, project, res.stdout))
        self.git("reset", "-q", "--hard", cwd=top)

    def test_similar_projects_in_one_repository(self):
        """Miesto projektu sa nesmie hádať z názvov: `b/` a `a/b/` v repe `a`, projekt v projekte rovnakého mena,
        wiki v koreni repa aj pod ním, projekt, ktorého `wiki.yaml` git ešte nepozná."""
        for mode in ("strom", "oddelený", "ručne"):
            for start, others, project, tracked in (
                    ("a", ("b", "a/b"), "b", True), ("a", ("b", "a/b"), "a/b", True),
                    ("proj", ("proj", "proj/proj"), "proj", True), ("proj", ("proj", "proj/proj"), "proj/proj", True),
                    ("proj", (".", "proj"), ".", True), ("proj", (".", "proj"), "proj", True),
                    ("x", (".", "sub"), "sub", False), ("x", ("docs", "team/docs"), "team/docs", False)):
                if mode == "strom" and project == ".":
                    continue                    # worktree má v koreni `.git`
                self.top_args = []
                base = os.path.join(self.tmp, "skúška")
                top = os.path.join(base, start)
                for rel in others:
                    shutil.copytree(self.root, os.path.normpath(os.path.join(top, rel)), symlinks=True)
                away = os.path.join(base, "git")
                self.git("init", "-q", "--separate-git-dir", away, cwd=top)
                hook = os.path.join(away, "hooks", "pre-commit")
                with open(hook, "w") as handle:
                    handle.write("#!/bin/sh\ncd \"$HOOK_PROJECT\" && exec tools/wiki/wiki check --staged --quiet\n")
                os.chmod(hook, 0o755)
                for key, value in (("user.email", EMAIL), ("user.name", "Tester")):
                    self.git("config", key, value, cwd=top)
                self.git("add", "-A", cwd=top)
                if not tracked:
                    self.git("rm", "-r", "-q", "--cached", project, cwd=top)
                self.git("commit", "-q", "--no-verify", "-m", "x", cwd=top)
                if mode == "strom":
                    tree = os.path.join(base, "s", start)
                    self.git("worktree", "add", "-q", tree, cwd=top)
                    if not tracked:
                        shutil.copytree(self.root, os.path.join(tree, project), symlinks=True)
                    top = tree
                elif mode == "ručne":
                    os.remove(os.path.join(top, ".git"))
                    self.top_args = ["--git-dir", away, "--work-tree", top]
                self.leaks(top, project, () if tracked else (project + "/raw",))
                shutil.rmtree(base)

    def test_relative_index_file(self):
        """Relatívny GIT_INDEX_FILE platí od koreňa repa; z priečinka projektu by git videl prázdny index. Ten istý
        relatívny index, ktorý od žiadneho priečinka neexistuje, je chyba."""
        self.put("raw/a.md", NEW + "\n")
        self.git("add", "-A", cwd=self.tmp)
        self.put("raw/a.md", "x\n")
        env = dict(os.environ, GIT_DIR=os.path.join(self.tmp, ".git"), GIT_INDEX_FILE=".git/index")
        tool = [os.path.join("tools", "wiki", "wiki"), "check", "--staged", "--quiet"]
        res = sh(tool, self.root, env)
        self.assertEqual((res.returncode, "[email] raw/a.md:1" in res.stdout), (1, True), res.stdout)
        shutil.move(os.path.join(self.tmp, ".git"), os.path.join(self.tmp, "inde.git"))
        for index, found in (("inde.git/index", "[email] raw/a.md:1"), ("nikde/index", "[staged]")):
            res = sh(tool, self.root, dict(env, GIT_DIR=os.path.join(self.tmp, "inde.git"), GIT_INDEX_FILE=index))
            self.assertEqual((res.returncode, found in res.stdout), (1, True), res.stdout)

    def test_other_files_of_the_repository_are_not_the_project(self):
        """Projekt, ktorý git ešte nepozná, si neprivlastní `raw/` väčšieho repa."""
        self.git("rm", "-r", "-q", "--cached", "proj", cwd=self.tmp)
        with open(os.path.join(self.tmp, "ine.txt"), "w") as handle:
            handle.write("x\n")
        self.git("add", "ine.txt", cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
        self.separate(worktree=True)
        os.mkdir(os.path.join(self.tmp, "raw"))
        with open(os.path.join(self.tmp, "raw", "c.md"), "w") as handle:
            handle.write(NEW + "\n")
        self.git("add", "raw", cwd=self.tmp)
        self.assertEqual(self.hook(self.tmp), (0, ""))

    def advised(self, out, rel):
        """B-24: príkaz z hlášky, spustený v projekte, súbor naozaj obnoví, aj keď má git iné písmená než disk."""
        found = re.search(r"`(git (?:-c \S+ )?checkout HEAD -- [^`]+)`", out)
        self.assertTrue(found, out)
        res = sh(["sh", "-c", found.group(1)], self.root)
        self.assertEqual((res.returncode, os.path.isfile(self.path(rel))), (0, True), (out, res.stdout, res.stderr))

    def test_advice_with_a_folder_name_git_would_read_differently(self):
        """Názov v NFD by git na macOS zložil, `[a-z]` a `!` by vzal ako vzor a prepísal by aj susedný projekt."""
        near = os.path.join(self.tmp, "projx", "wiki", "records", "tasks.yaml")
        os.makedirs(os.path.dirname(near))
        with open(near, "w") as handle:
            handle.write("[]\n")
        for name in ("proj[a-z]", "!proj", "môj proj", nfd("skúška")):
            top = os.path.join(self.tmp, name)
            shutil.copytree(os.path.join(self.tmp, "proj"), top, symlinks=True)
            self.git("-c", "core.precomposeunicode=false", "add", "-A", cwd=self.tmp)
            self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
            with open(near, "a") as handle:
                handle.write("# rozpracované %s\n" % name)
            self.root = top
            os.remove(self.path("wiki/records/tasks.yaml"))
            self.advised(self.wiki("build")[1], "wiki/records/tasks.yaml")
            with open(near) as handle:
                self.assertIn(name, handle.read())

    def test_archive_of_a_project_in_other_letter_case(self):
        """Kde disk písmená rozlišuje, archív z `Proj/` projektu `proj/` nechýba."""
        self.assertFalse(os.path.exists(self.path("wiki/archive/tasks.yaml")))
        cfg = config.load(self.root)
        for folder, folds, lost in (("Proj", False, 0), ("Proj", True, 1), ("proj", False, 1)):
            listed = mock.Mock(returncode=0, stdout=folder + "/wiki/archive/tasks.yaml\0")
            with mock.patch.object(build, "git", return_value=listed), mock.patch.object(
                    build, "_folds_case", return_value=folds):
                self.assertEqual(len(build.lost_archives(cfg, Records(cfg))), lost, (folder, folds))

    def odd_places(self):
        """(koreň repa, priečinok projektu na disku) všetkých usporiadaní, v ktorých git cestu projektu nepozná."""
        yield self.tmp, "proj"
        top = os.path.join(self.tmp, "strom")
        self.git("worktree", "add", "-q", top, cwd=self.tmp)
        yield top, "proj"
        self.git("worktree", "remove", "--force", top, cwd=self.tmp)
        self.root = os.path.join(self.tmp, "proj")      # worktree už nie je a `folds` by v ňom vždy povedalo nie
        if self.folds():
            os.rename(self.root, os.path.join(self.tmp, "docasny"))
            os.rename(os.path.join(self.tmp, "docasny"), os.path.join(self.tmp, "Proj"))
            yield self.tmp, "Proj"

    def test_known_address_original_and_archive(self):
        """Každá otázka na git (nielen zoznam pripravených súborov) musí poznať to isté miesto projektu."""
        with open(self.path("wiki/wiki.yaml"), "a") as handle:
            handle.write("raw_dirs: [docs]\n")
        self.put("docs/a.md", "x\n")
        self.put("wiki/sources/2026-01-01-call.md", SOURCE % "[docs/a.md]")
        self.put("raw/c.md", KNOWN + "\n")
        self.put("raw/správa.pdf", "x")
        self.put("wiki/archive/tasks.yaml", "[]\n")
        self.build()
        self.git("add", "-A", cwd=self.tmp)
        if self.folds():
            os.rename(self.path("raw/c.md"), self.path("raw/C.md"))     # v gite ostane `c.md`, v baseline bude `C.md`
        self.wiki("check", "--update-baseline")
        self.git("add", "-A", cwd=self.tmp)
        self.git("commit", "-q", "--no-verify", "-m", "x", cwd=self.tmp)
        for top, project in self.odd_places():
            self.root = os.path.join(top, project)
            for rel, text in (("raw/c.md", "úprava\n%s\n" % KNOWN), ("docs/a.md", "zmena\n"),
                              ("raw/správa.pdf", "y")):
                self.put(rel, text)
            self.git("add", "-A", cwd=top)
            self.put("raw/c.md", "x\n")
            if self.folds():
                os.rename(self.path("raw"), self.path("docasny"))       # disk má iné písmená než git
                os.rename(self.path("docasny"), self.path("Raw"))
                os.rename(self.path("raw/c.md"), self.path("raw/C.md"))
            code, out = self.hook(top)
            self.assertEqual(code, 0, (top, project, out))
            self.assertIn("(docs/a.md, raw/c.md, raw/správa.pdf)", unicodedata.normalize("NFC", out), (top, project))
            self.git("reset", "-q", "--hard", "HEAD~1", cwd=top)
            os.remove(self.path("wiki/archive/tasks.yaml"))
            code, out = self.wiki("build")
            self.advised(out, "wiki/archive/tasks.yaml")
            os.remove(self.path("wiki/records/tasks.yaml"))
            self.advised(self.wiki("build")[1], "wiki/records/tasks.yaml")
            self.git("checkout", "-q", "--", ".", cwd=top)

    def test_folder_in_other_letter_case(self):
        if not self.folds():
            self.skipTest("disk rozlišuje veľkosť písmen: je to iný priečinok")
        os.rename(self.root, os.path.join(self.tmp, "docasny"))
        os.rename(os.path.join(self.tmp, "docasny"), os.path.join(self.tmp, "Proj"))
        self.stop(self.tmp, "Proj")
        self.assertIn("proj/raw/a.md", self.git("ls-files", cwd=self.tmp).split("\n"))

    def test_git_dir_of_another_repository(self):
        """GIT_DIR bez `gitdir` (repo mimo priečinka): koreň je projekt, aj keď je nad ním cudzie repo."""
        shutil.move(os.path.join(self.tmp, ".git"), os.path.join(self.tmp, "ine.git"))
        self.git("init", "-q", cwd=self.tmp)
        env = dict(os.environ, GIT_DIR=os.path.join(self.tmp, "ine.git"))
        self.put("raw/a.md", NEW + "\n")
        self.assertEqual(sh(["git", "add", "-A"], self.root, env).returncode, 0)
        self.put("raw/a.md", "x\n")
        res = sh([os.path.join("tools", "wiki", "wiki"), "check", "--staged", "--quiet"], self.root, env)
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("[email] raw/a.md:1", res.stdout)


if __name__ == "__main__":
    unittest.main()
