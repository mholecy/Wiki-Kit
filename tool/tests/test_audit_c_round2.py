# -*- coding: utf-8 -*-
"""Audit 0.1.10, stráž a `init` po nezávislom review (F1 až F9).

Skripty stráže sa púšťajú priamo (pozri test_audit_c_push), v klone sa nič nepushuje.
Spustenie: cd tool/tests && python3 -m unittest test_audit_c_round2 -v"""
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import test_audit_c_push as push  # noqa: E402
import test_audit_c_scaffold as folder  # noqa: E402
from support import EMAIL, CloneBase  # noqa: E402

from wikitool import config, hooks, scaffold  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402

LEAK, WORKSPACE = push.LEAK, push.WORKSPACE
LANGS = ("C", "en_US.UTF-8")


class GuardCase(push.ScriptBase):
    def pre_commit(self, **kwargs):
        self.git("add", "-A")
        return self.script("pre-commit", **kwargs)

    def message(self, data, **kwargs):
        path = os.path.join(self.tmp, "sprava")
        with open(path, "wb") as handle:
            handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return self.script("commit-msg", args=(path,), **kwargs)


class VerdictTest(GuardCase):
    """F1: o zastavení rozhoduje grep; keď zlyhá až výpis nálezov, hook neprejde."""

    def shim(self, name, body):
        path = os.path.join(self.tmp, "shim", name)
        write(path, "#!/bin/sh\n" + body)
        os.chmod(path, 0o755)
        return {"PATH": os.path.dirname(path) + os.pathsep + os.environ["PATH"]}

    def second_git_fails(self, match):
        """`git`, ktorý druhé volanie s `match` v argumentoch pokazí (prvé je hľadanie, druhé výpis)."""
        count = os.path.join(self.tmp, "volania")
        if os.path.exists(count):
            os.remove(count)
        return self.shim("git", 'case " $* " in *"%s"*)\n  echo x >>"%s"\n  [ "$(wc -l <"%s")" -lt 2 ] || exit 1 ;;\n'
                                'esac\nexec "%s" "$@"\n' % (match, count, count, shutil.which("git")))

    def test_failed_display_does_not_let_the_push_through(self):
        base = self.save("a.md", "a\n")
        self.remote_ref("origin/main", base)
        cases = [("--text", self.save("b.md", LEAK))]
        self.git("reset", "-q", "--hard", base)
        cases.append(("--name-only", self.save("wiki/topics/x.md", "x\n")))
        self.git("reset", "-q", "--hard", base)
        cases.append(("%B", self.save("c.md", "c\n", "feat: pozri wiki/topics/auth.md")))
        self.git("reset", "-q", "--hard", base)
        self.git("tag", "-a", "v1", "-m", "pozri wiki/topics/auth.md")
        cases.append(("cat-file tag", self.git("rev-parse", "refs/tags/v1")))
        for match, sha in cases:
            out = self.assertStopped("guard: ", sha, base, env=self.second_git_fails(match))
            self.assertIn("nálezy sa nepodarilo vypísať", out)

    def test_failed_display_does_not_let_the_commit_through(self):
        self.save("a.md", "a\n")
        for name, match in (("b.md", "--text"), ("wiki/topics/x.md", "--name-only")):
            self.file(name, LEAK if name == "b.md" else "x\n")
            self.git("add", "-A")
            code, out = self.script("pre-commit", env=self.second_git_fails(match))
            self.assertEqual(code, 1, out)
            self.assertIn("nálezy sa nepodarilo vypísať", out)
            self.git("reset", "-q", "--hard")

    def test_any_broken_tool_keeps_the_verdict(self):
        base = self.save("a.md", "a\n")
        sha = self.save("b.md", LEAK)
        self.git("reset", "-q", "--soft", base)
        for tool in ("cut", "tr", "sed", "awk", "grep"):
            env = self.shim(tool, "exit 3\n")
            self.assertEqual(self.push(sha, base, env=env)[0], 1, tool)
            self.assertEqual(self.script("pre-commit", env=env)[0], 1, tool)
            self.assertEqual(self.message("fix: pozri wiki/topics/a.md\n", env=env)[0], 1, tool)
            os.remove(os.path.join(self.tmp, "shim", tool))
        env = self.shim("sed", 'case "$*" in *"^#"*) exit 3 ;; esac\nexec "%s" "$@"\n' % shutil.which("sed"))
        self.assertEqual(self.message("fix: pozri wiki/topics/a.md\n", env=env)[0], 1)


class PatternTest(GuardCase):
    """F2, F4, F5: čo grep dostane a aké vzory platia bez `guard.block`."""

    def setUp(self):
        super(PatternTest, self).setUp()
        self.base = self.save("a.md", "a\n")

    def assertBoth(self, name, data, code, lang="C"):
        """Rovnaký verdikt v pre-commit aj v pre-push."""
        env = {"LC_ALL": lang}
        self.file(name, data)
        got, out = self.pre_commit(env=env)
        self.assertEqual(got, code, (name, data, out))
        self.git("commit", "-q", "-m", "feat: x")
        got, out = self.push(self.git("rev-parse", "HEAD"), self.base, env=env)
        self.assertEqual(got, code, (name, data, out))
        self.git("reset", "-q", "--hard", self.base)

    def test_anchored_pattern_matches_the_line_itself(self):
        self.set_guard("{email: %s, block: ['^TAJNE', 'koniec$'], warn: ['^MOZNO']}" % EMAIL)
        self.assertBoth("b.md", "ok\nTAJNE x\n", 1)
        self.assertBoth("b.md", "je koniec\n", 1)
        self.assertBoth("b.md", "nie TAJNE\n+TAJNE\n", 0)
        self.file("b.md", "MOZNO\n")
        self.assertIn("neblokuje", self.pre_commit()[1])

    def test_content_that_looks_like_a_header_or_a_mark(self):
        self.assertBoth("b.md", "++ pozri wiki/topics/auth.md\n", 1)
        self.assertBoth("b.md", "++ b/wiki/topics/auth.md\n", 0)
        self.assertBoth("b.bin", b"\x01\n\x01ok\n\x00\x01\n", 0)

    def test_bytes_that_are_not_utf8(self):
        for bad in (b"\xed\xa0\x80", b"\xe0\x80\x80", b"\xf0\x80\x80\x80", b"\xf4\x90\x80\x80", b"\xf5\x80\x80\x80",
                    b"\xc0\xaf", b"\xff"):
            for lang in LANGS:
                self.assertBoth("b.txt", b"x " + bad + b" wiki/topics/auth.md\n", 1, lang)
                code, out = self.message(b"fix: x " + bad + b" wiki/topics/auth.md\n", env={"LC_ALL": lang})
                self.assertEqual(code, 1, (bad, lang, out))
                code, out = self.message(b"fix: x\n\n" + bad + b" Generated with x\n", env={"LC_ALL": lang})
                self.assertEqual(code, 1, (bad, lang, out))
        name = u"pozri raw/príloha.md\n".encode("cp1250")       # bajt mimo UTF-8 nie je medzera, názov nekončí
        for lang in LANGS:
            self.assertBoth("b.txt", name, 1, lang)
            code, out = self.message(b"fix: x\n\n" + name, env={"LC_ALL": lang})
            self.assertEqual(code, 1, (lang, out))
            self.assertIn("raw/pr?loha.md", out)
        text = u"x \u0800 \ud7ff \ue000 \uffff \U00010000 \U0010ffff wiki/topics/auth.md\n"
        self.assertBoth("b.txt", text, 1, LANGS[1])

    def test_default_patterns_for_names(self):
        for name in ("raw/prepis hovoru.md", "Raw/Prepis.xlsx", "OUTBOX/ponuka v2.pptx", "raw/hovor.vtt",
                     "raw/a b.srt", "raw/Zmluva.PDF", "raw/2026-01-01-export dát.csv", "Outbox/2026-01-01-a.HTML",
                     "raw/2026-01-01-a.json"):
            self.assertBoth(name, "x\n", 1)
        for name in ("raw/logo.png", "raw/loader.py", "src/raw/data.json", "draw/a b.md", "raw/a.jsonl",
                     "raw/schema.json", "raw/export dát.csv", "outbox/a.html", "raw/2026-export.json"):
            self.assertBoth(name, "x\n", 0)

    def test_default_patterns_for_content(self):
        for text in ("raw/a.xlsx", "(outbox/a.pptx)", "raw/2026-01-01-prepis hovoru.md", "raw/2026-01-01-a b.vtt"):
            self.assertBoth("b.md", "pozri %s\n" % text, 1)
        for text in ("raw/data a potom x.md", "raw/data.json", "Raw/a b.md", "raw/2026 x.md"):
            self.assertBoth("b.md", "pozri %s\n" % text, 0)

    def test_own_block_is_used_as_given(self):
        self.set_guard("{email: %s, block: ['TAJNE']}" % EMAIL)
        self.assertBoth("raw/prepis hovoru.md", "raw/a.md\n", 0)
        self.assertBoth("TAJNE.md", "x\n", 1)


class OutputTest(GuardCase):
    """F6: upozornenia nečítajú binárne súbory a do terminálu nejdú riadiace znaky."""

    def raw(self, name, args=(), stdin=b""):
        path = os.path.join(self.tmp, "vypis-" + name)
        write(path, hooks.guard_scripts(config.load(self.root))[name])
        return subprocess.run(["sh", path] + list(args), cwd=self.clone, input=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)

    def assertPrintable(self, data):
        text = data.decode("utf-8")
        self.assertEqual([c for c in text if c != "\n" and not c.isprintable()], [], text)

    def test_warn_skips_binary_files(self):
        self.save("a.md", "a\n")
        self.file("b.bin", b"\x00 ../x\n")
        self.assertEqual(self.pre_commit(), (0, ""))
        self.file("c.md", "../x\n")
        code, out = self.pre_commit()
        self.assertEqual(code, 0)
        self.assertIn("c.md: ../x", out)
        self.assertNotIn("b.bin", out)

    def test_only_printable_text(self):
        base = self.save("a.md", "a\n")
        junk = b"\x00\x1b[31m\x9b\xff\x07\x7f\x08"
        lines = [junk + b" wiki/topics/a.md " + junk, u"\x9b31m \u061c\u202eš wiki/topics/a.md".encode("utf-8"),
                 u"wiki/topics/a.md ".encode("utf-8") + u"š".encode("utf-8") * 400,
                 u" wiki/topics/a.md ".encode("utf-8") + u"š".encode("utf-8") * 400]
        self.file("b.bin", b"\n".join(lines) + b"\n")
        self.git("add", "-A")
        res = self.raw("pre-commit")
        self.assertEqual(res.returncode, 1)
        self.assertPrintable(res.stdout)
        shown = [line for line in res.stdout.decode("utf-8").split("\n") if u"š" in line]
        self.assertEqual(len(shown), 3, shown)          # skrátenie dlhého riadku nerozsekne znak
        self.git("commit", "-q", "-m", "feat: x")
        ref = "refs/heads/x %s refs/heads/x %s\n" % (self.git("rev-parse", "HEAD"), base)
        res = self.raw("pre-push", ("origin", push.URL), ref.encode("utf-8"))
        self.assertEqual(res.returncode, 1)
        self.assertPrintable(res.stdout)
        path = os.path.join(self.tmp, "sprava")
        with open(path, "wb") as handle:
            handle.write(u"fix: \u061c wiki/topics/a.md ".encode("utf-8") + junk.replace(b"\x00", b"") + b"\n")
        res = self.raw("commit-msg", (path,))
        self.assertEqual(res.returncode, 1)
        self.assertPrintable(res.stdout)


class GitObjectsTest(GuardCase):
    """F8: podpísané commity a `git replace` nemenia, čo hook vidí."""

    def test_signed_commit_with_show_signature(self):
        if not shutil.which("ssh-keygen"):
            self.skipTest("ssh-keygen nie je")
        key = os.path.join(self.tmp, "kluc")
        made = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", key],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if made.returncode != 0:
            self.skipTest("ssh-keygen nevyrobil kľúč")
        write(os.path.join(self.tmp, "podpisujuci"), "%s %s" % (EMAIL, read(key + ".pub")))
        for name, value in (("gpg.format", "ssh"), ("user.signingKey", key), ("commit.gpgSign", "true"),
                            ("gpg.ssh.allowedSignersFile", os.path.join(self.tmp, "podpisujuci")),
                            ("log.showSignature", "true")):
            self.git("config", name, value)
        base = self.save("a.md", "a\n")
        self.assertIn("gpgsig", self.git("cat-file", "commit", base))
        self.assertIn("signature", self.git("log", "-1", "--format=%h"))
        self.assertPushed(self.save("b.md", "b\n"), base)
        self.assertStopped(WORKSPACE, self.save("c.md", LEAK), base)

    def test_replaced_commit_is_checked_as_it_goes_out(self):
        base = self.save("a.md", "a\n")
        bad = self.save("b.md", LEAK)
        self.git("reset", "-q", "--hard", base)
        good = self.save("b.md", "b\n")
        self.git("replace", bad, good)
        self.assertNotIn("auth.md", self.git("show", bad))
        self.assertStopped(WORKSPACE, bad, base)


class GuardBackupTest(CloneBase):
    """F7: `guard-repo --install` odloží hook, o ktorom nevie, že ho vygeneroval kit bez úprav."""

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


class InitCommitTest(folder.FolderBase):
    """F3, F9: prvý commit nikdy neberie to, čo pripravil používateľ."""

    def test_everything_ignored_means_no_commit(self):
        self.git("init", "-q")
        self.put("moje.txt", "moje\n")
        self.git("add", "moje.txt")
        self.put(".gitignore", "*\n")
        for email in (EMAIL, None):
            if email is None:
                shutil.rmtree(self.path("wiki"))
                shutil.rmtree(self.path("tools"))
                os.remove(self.path("CLAUDE.md"))
                self.git("config", "--unset", "user.email")
            result = self.init(email=email)
            self.assertFalse(result.ok)
            self.assertTrue(any("prvý commit som nerobil" in n for n in result.notes), result.notes)
            self.assertFalse(any("commit -q" in n for n in result.notes), result.notes)
            self.assertEqual(self.git("status", "--porcelain"), "A  moje.txt\n")

    def start(self, committed, now=None, staged=False):
        self.git("init", "-q")
        self.git("config", "user.email", EMAIL)
        self.git("config", "user.name", "Tester")
        self.put("a.txt", "a\n")
        if committed:
            self.put(".gitignore", committed)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "prvý")
        if now:
            self.put(".gitignore", now)
        if staged:
            self.git("add", ".gitignore")

    def test_user_edits_in_gitignore_stay_out(self):
        for number, (committed, staged) in enumerate(((None, False), ("*.log\n", False), ("*.log\n", True))):
            self.target = os.path.join(self.tmp, "p%d" % number)
            os.makedirs(self.target)
            self.start(committed, "*.log\nmoje-tajne/\n", staged)
            result = self.init()
            self.assertTrue(result.ok, result.notes)
            self.assertNotIn(".gitignore", self.git("show", "--name-only", "--format=", "HEAD").split("\n"))
            self.assertIn("moje-tajne/", read(self.path(".gitignore")))
            self.assertIn("/tools/wiki.tmp-*/", read(self.path(".gitignore")))
            self.assertTrue(any(".gitignore" in n and "commitni ho sám" in n for n in result.notes), result.notes)

    def test_linked_gitignore_has_one_note(self):
        """Do odkazu sa nezapisuje; o necommitnutých zmenách používateľa to nič nehovorí."""
        self.start(None)
        write(os.path.join(self.tmp, "spolocny"), "*.log\n")
        os.symlink(os.path.join(self.tmp, "spolocny"), self.path(".gitignore"))
        result = self.init()
        self.assertTrue(result.ok, result.notes)
        self.assertNotIn(".gitignore", self.git("show", "--name-only", "--format=", "HEAD").split("\n"))
        about = [n for n in result.notes if ".gitignore" in n]
        self.assertEqual(len(about), 1, about)
        self.assertIn("odkaz", about[0])

    def test_init_after_removed_wiki_finishes(self):
        """Posledný commit má archív wiki, ktorú vlastník zmazal: nová wiki ho nehľadá."""
        self.start(None)
        self.put("wiki/archive/tasks.yaml", "[]\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "stará wiki")
        shutil.rmtree(self.path("wiki"))
        self.assertTrue(self.init().ok)

    def test_clean_gitignore_is_committed(self):
        self.start("*.log\n")
        self.assertTrue(self.init().ok)
        self.assertIn(".gitignore", self.git("show", "--name-only", "--format=", "HEAD").split("\n"))
        self.assertEqual(self.git("status", "--porcelain"), "")


class RepoReasonTest(unittest.TestCase):
    def test_exact_reason(self):
        for repo in ("wiki", "tools/wiki", "../x"):
            with self.assertRaises(WikiError) as ctx:
                scaffold._check_repo(repo)
            self.assertIn(config.repo_problem(repo), str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
