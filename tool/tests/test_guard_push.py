# -*- coding: utf-8 -*-
"""Hook `pre-push` stráže.

Vygenerovaný skript sa púšťa priamo: riadky refov dostane na stdin, vzdialené refy robí `git update-ref`.
Do klonu sa nič nenasadzuje a nič sa nepushuje.

Spustenie: cd tool/tests && python3 -m unittest test_guard_push -v
"""
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, CloneBase, set_yaml  # noqa: E402

from wikitool import config, hooks  # noqa: E402
from wikitool.util import write  # noqa: E402

ZERO = "0" * 40
UNKNOWN = "1234567890" * 4
URL = "https://git.example.com/tim/app.git"
LEAK = "pozri wiki/topics/auth.md\n"
WORKSPACE = "súkromný pracovný priestor"


class ScriptBase(CloneBase):
    """Klon s dejinami a vygenerované skripty stráže mimo neho."""

    def setUp(self):
        super(ScriptBase, self).setUp()
        self.git("checkout", "-q", "-b", "main")
        self.git("remote", "add", "origin", URL)

    def git(self, *args, **kwargs):
        env = dict(os.environ, **kwargs.pop("env", {}))
        res = subprocess.run(["git"] + list(args), cwd=self.clone, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
        out = res.stdout.decode("utf-8", "replace")
        if kwargs.pop("ok", True):
            self.assertEqual(res.returncode, 0, out)
        return out.strip()

    def file(self, name, data):
        path = os.path.join(self.clone, name)
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with open(path, "wb") as handle:
            handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def save(self, name, data, message="feat: zmena", email=EMAIL):
        """Súbor a commit s daným autorom aj committerom; vráti sha."""
        self.file(name, data)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, env={"GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_EMAIL": email})
        return self.git("rev-parse", "HEAD")

    def remote_ref(self, name, sha):
        self.git("update-ref", "refs/remotes/" + name, sha)

    def script(self, name, shell="sh", args=(), stdin="", env=None, path=None):
        target = os.path.join(self.tmp, "vygenerovane-" + name)
        write(target, hooks.guard_scripts(config.load(self.root))[name])
        res = subprocess.run([shell, target] + list(args), cwd=self.clone, input=stdin.encode("utf-8"),
                             env=dict(os.environ, **(env or {})), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return res.returncode, res.stdout.decode("utf-8", "replace")

    def hostile_config(self):
        """Nastavenia gitu, ktoré menia výstup `git diff` a `git log`."""
        write(os.path.join(self.clone, ".git", "info", "attributes"), "* -diff\n*.md diff=tajny\n")
        for key, value in (("color.ui", "always"), ("color.diff", "always"), ("diff.external", "true"),
                           ("diff.tajny.textconv", "true"), ("diff.tajny.command", "true"), ("diff.noprefix", "true"),
                           ("diff.mnemonicPrefix", "true"), ("core.quotePath", "true"), ("log.showRoot", "false"),
                           ("log.diffMerges", "off"), ("diff.interHunkContext", "50"), ("diff.renames", "copies"),
                           ("format.pretty", "oneline"), ("i18n.logOutputEncoding", "UTF-16"),
                           ("log.showSignature", "true"), ("diff.relative", "true")):
            self.git("config", key, value)

    def push(self, lsha, rsha=ZERO, remote="origin", ref="refs/heads/topic", **kwargs):
        return self.script("pre-push", args=(remote, URL), stdin="%s %s %s %s\n" % (ref, lsha, ref, rsha), **kwargs)

    def assertPushed(self, *args, **kwargs):
        code, out = self.push(*args, **kwargs)
        self.assertEqual((code, out), (0, ""))

    def assertStopped(self, needle, *args, **kwargs):
        code, out = self.push(*args, **kwargs)
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)
        return out


class PushRangeTest(ScriptBase):
    """Audit 0.1.10, C1, C2: odchádzajú commity, ktoré vzdialený repozitár ešte nemá; čo sa nedá zistiť, push
    zastaví."""

    def test_colleague_commits_from_merged_remote_branch_do_not_block(self):
        base = self.save("a.md", "a\n")
        theirs = self.save("b.md", LEAK, "feat: b\n\nGenerated with x", email="kolega@example.org")
        self.remote_ref("origin/main", theirs)
        self.git("checkout", "-q", "-b", "topic", base)
        mine = self.save("c.md", "c\n")
        self.remote_ref("origin/topic", mine)
        self.git("merge", "-q", "--no-ff", "-m", "feat: merge", "main")
        self.assertPushed(self.git("rev-parse", "HEAD"), mine)

    def test_commit_known_only_to_another_remote_is_outgoing(self):
        self.git("remote", "add", "zaloha", "https://git.example.org/x.git")
        self.remote_ref("origin/main", self.save("a.md", "a\n"))
        sha = self.save("b.md", "b\n", email="private@example.org")
        self.remote_ref("zaloha/main", sha)
        self.assertStopped("iným autorom", sha)
        self.remote_ref("origin/main", sha)
        self.assertPushed(sha)

    def test_push_to_url_excludes_only_the_remote_side(self):
        old = self.save("a.md", "a\n", email="private@example.org")
        sha = self.save("b.md", "b\n")
        self.remote_ref("origin/main", old)
        self.assertStopped("iným autorom", sha, remote=URL)
        self.assertPushed(sha, old, remote=URL)

    def test_unknown_remote_sha_is_checked_like_a_new_branch(self):
        base = self.save("a.md", "a\n")
        self.remote_ref("origin/main", base)
        good = self.save("b.md", "b\n")
        self.assertPushed(good, UNKNOWN)
        bad = self.save("c.md", "c\n", email="private@example.org")
        self.assertStopped("iným autorom", bad, UNKNOWN)

    def test_unknown_local_sha_stops_the_push(self):
        self.save("a.md", "a\n")
        self.assertStopped("zastavil", UNKNOWN)

    def test_missing_history_stops_the_push(self):
        # odchádzajúci commit, ktorého rodič v repe chýba: `git log` zlyhá uprostred
        self.save("a.md", "a\n")
        tree = self.git("rev-parse", "HEAD^{tree}")
        who = "Tester <%s> 1767225600 +0000" % EMAIL
        raw = "tree %s\nparent %s\nauthor %s\ncommitter %s\n\nfeat: x\n" % (tree, UNKNOWN, who, who)
        path = os.path.join(self.tmp, "commit")
        write(path, raw)
        sha = self.git("hash-object", "-t", "commit", "-w", "--literally", path)
        for guard in ("{email: %s}" % EMAIL, "{email: %s, block: [], warn: [], trailers: []}" % EMAIL):
            self.set_guard(guard)
            self.assertStopped("zastavil", sha)
        set_yaml(self, 'commit_email: "%s"' % EMAIL, 'commit_email: ""')
        for guard in ("{}", "{block: [], warn: [], trailers: []}"):
            self.set_guard(guard)
            self.assertStopped("zastavil", sha)

    def test_deleted_branch_passes_and_every_line_is_checked(self):
        good = self.save("a.md", "a\n")
        bad = self.save("b.md", LEAK)
        lines = ["(delete) %s refs/heads/x %s" % (ZERO, good), "refs/heads/a %s refs/heads/a %s" % (good, ZERO)]
        code, out = self.script("pre-push", args=("origin", URL), stdin="\n".join(lines) + "\n")
        self.assertEqual((code, out), (0, ""))
        lines.append("refs/heads/b %s refs/heads/b %s" % (bad, ZERO))
        for end in ("\n", ""):          # aj riadok bez konca
            code, out = self.script("pre-push", args=("origin", URL), stdin="\n".join(lines) + end)
            self.assertEqual(code, 1, out)


class PushContentTest(ScriptBase):
    """Audit 0.1.10, C3: obsah a názvy súborov v odchádzajúcich commitoch."""

    def setUp(self):
        super(PushContentTest, self).setUp()
        self.base = self.save("a.md", "a\nb\nc\n")
        self.remote_ref("origin/main", self.base)

    def test_added_line_names_the_commit_and_file(self):
        sha = self.save("docs/popis súboru.md", "ok\n" + LEAK)
        out = self.assertStopped(WORKSPACE, sha, self.base)
        self.assertIn(sha[:7] + " docs/popis súboru.md: pozri wiki/topics/auth.md", out)

    def test_line_removed_later_is_still_in_history(self):
        self.save("b.md", LEAK)
        self.assertStopped(WORKSPACE, self.save("b.md", "nič\n"), self.base)

    def test_first_commit_is_checked(self):
        self.git("checkout", "-q", "--orphan", "iny")
        sha = self.save("b.md", LEAK)
        self.assertStopped(WORKSPACE, sha)

    def test_leak_already_on_the_remote_does_not_block(self):
        old = self.save("b.md", LEAK + "x\n")
        self.assertPushed(self.save("b.md", LEAK + "y\n"), old)
        self.assertPushed(self.save("c.md", "c\n"), old)
        self.git("rm", "-q", "b.md")
        self.git("commit", "-q", "-m", "feat: bez b")
        self.assertPushed(self.git("rev-parse", "HEAD"), old)

    def test_file_names(self):
        for name in ("wiki/topics/auth.md", "raw/prepis.md", "wiki/work/poznámka „x“.txt",
                     "wiki/views/a\"b.md"):
            sha = self.save(name, "")
            self.assertIn(name, self.assertStopped(WORKSPACE, sha, self.base))
            self.git("reset", "-q", "--hard", self.base)
        os.makedirs(os.path.join(self.clone, "wiki", "topics"))
        self.git("mv", "a.md", "wiki/topics/a.md")
        self.git("commit", "-q", "-m", "feat: presun")
        self.assertStopped(WORKSPACE, self.git("rev-parse", "HEAD"), self.base)

    def test_binary_and_utf16_content(self):
        for data in (b"\x89PNG\x00\x01\xff\xfe wiki/topics/auth.md \x00\n", LEAK.encode("utf-16"),
                     b"slovensk\xfd text\nwiki/topics/auth.md\n"):
            sha = self.save("b.bin", data)
            for lang in ("C", "en_US.UTF-8"):
                self.assertStopped(WORKSPACE, sha, self.base, env={"LC_ALL": lang})
            self.git("reset", "-q", "--hard", self.base)
        sha = self.save("b.bin", bytes(bytearray(range(256))) * 40)
        for lang in ("C", "en_US.UTF-8"):
            self.assertPushed(sha, self.base, env={"LC_ALL": lang})

    def test_user_configuration_does_not_hide_the_content(self):
        self.hostile_config()
        sha = self.save("wiki poznámky/š.md", LEAK)
        self.assertIn(sha[:7] + " wiki poznámky/š.md: pozri", self.assertStopped(WORKSPACE, sha, self.base))
        self.git("reset", "-q", "--hard", self.base)
        self.assertStopped(WORKSPACE, self.save("raw/šá.md", "x\n"), self.base)
        self.git("reset", "-q", "--hard", self.base)
        self.assertStopped("AI atribúciu", self.save("b.md", "x\n", "feat: b\n\nGenerated with x"), self.base)
        self.git("reset", "-q", "--hard", self.base)
        sha, _ = self.merge("moje\nb\nproj/raw/hovor.txt\n")
        self.assertStopped(WORKSPACE, sha, self.base)
        self.git("checkout", "-q", "--orphan", "iny")
        self.assertStopped(WORKSPACE, self.save("b.md", LEAK))

    def merge(self, resolution, other=LEAK):
        """Merge vetvy s riadkom `other`; výsledok súboru určí `resolution`. Vráti (merge, kolegov commit)."""
        self.git("checkout", "-q", "-b", "kolega", self.base)
        theirs = self.save("a.md", "a\nb\n" + other)
        self.remote_ref("origin/kolega", theirs)
        self.git("checkout", "-q", "main")
        self.save("a.md", "moje\nb\nc\n")
        self.git("merge", "-q", "--no-commit", "--no-ff", "kolega", ok=False)
        return self.save("a.md", resolution, "feat: merge"), theirs

    def test_line_added_only_by_the_merge(self):
        sha, _ = self.merge("moje\nb\nproj/raw/hovor.txt\n")
        self.assertEqual(len(self.git("rev-list", "--parents", "-1", sha).split()), 3)
        self.assertStopped(WORKSPACE, sha, self.base)

    def test_binary_content_added_only_by_the_merge(self):
        sha, _ = self.merge(b"moje\x00\nb\nproj/raw/hovor.txt\n")
        self.assertStopped(WORKSPACE, sha, self.base)

    def test_line_of_the_other_parent_in_a_merge_does_not_block(self):
        sha, _ = self.merge("moje\nb\n" + LEAK)
        self.assertPushed(sha, self.base)
        self.assertPushed(sha)

    def test_file_added_only_by_the_merge(self):
        sha, _ = self.merge("moje\nb\n")
        self.file("wiki/topics/x.md", "x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "-m", "feat: merge")
        self.assertStopped(WORKSPACE, self.git("rev-parse", "HEAD"), self.base)

    def test_warn_patterns_are_silent(self):
        self.assertPushed(self.save("b.py", "from ..pkg import x  # ../pkg\n"), self.base)

    def test_bad_pattern_stops_the_push(self):
        self.set_guard("{email: %s, block: ['[[:nope:]]'], trailers: []}" % EMAIL)
        self.assertStopped("chybný vzor", self.save("b.md", "b\n"), self.base)


class PushTagTest(ScriptBase):
    """Audit 0.1.10, C7: správa anotovanej značky ide von rovnako ako správa commitu."""

    def tag(self, name, message, *extra):
        self.git("tag", "-a", name, "-m", message, *extra)
        return self.git("rev-parse", "refs/tags/" + name)

    def test_tag_message(self):
        sha = self.save("a.md", "a\n")
        self.remote_ref("origin/main", sha)
        self.assertPushed(self.tag("v1", "vydanie 1"), ref="refs/tags/v1")
        self.assertPushed(sha, ref="refs/tags/lahka")
        self.assertStopped("správa značky", self.tag("v2", "vydanie\n\npozri wiki/topics/auth.md"), ref="refs/tags/v2")
        self.assertStopped("správa značky", self.tag("v3", "vydanie\n\nGenerated with x"), ref="refs/tags/v3")
        self.assertStopped("správa značky", self.tag("v4", "obal", "v2"), ref="refs/tags/v4")

    def test_commits_behind_a_tag(self):
        self.save("a.md", LEAK)
        self.assertStopped(WORKSPACE, self.tag("v1", "vydanie 1"), ref="refs/tags/v1")

    def test_tag_of_a_blob_cannot_be_checked(self):
        self.save("a.md", LEAK)
        blob = self.git("rev-parse", "HEAD:a.md")
        self.assertStopped("zastavil", blob, ref="refs/tags/subor")
        self.assertStopped("zastavil", self.tag("v1", "x", blob), ref="refs/tags/v1")


class PosixTest(ScriptBase):
    """Audit 0.1.10, C13: skripty sú POSIX sh; rovnako dopadnú v `sh` aj v `dash`."""

    def test_same_result_in_every_shell(self):
        shells = [s for s in ("sh", "dash", "bash") if shutil.which(s)]
        base = self.save("a.md", "a\n")
        good = self.save("b.md", "b\n")
        bad = self.save("c c.md", LEAK)
        for shell in shells:
            for name, text in hooks.guard_scripts(config.load(self.root)).items():
                path = os.path.join(self.tmp, "s-" + name)
                write(path, text)
                res = subprocess.run([shell, "-n", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(res.returncode, 0, res.stdout)
                self.assertIsNone(re.search(r"\[\[ |\blocal \b|<<<|<\(|\bfunction \w+ *\{|[ =(]\$'", text))
            self.assertPushed(good, base, shell=shell)
            out = self.assertStopped(WORKSPACE, bad, good, shell=shell)
            self.assertIn("c c.md: pozri wiki/topics/auth.md", out)


if __name__ == "__main__":
    unittest.main()
