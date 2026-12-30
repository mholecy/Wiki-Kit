# -*- coding: utf-8 -*-
"""Hooky `pre-commit` a `commit-msg` stráže, kontrola správy vo wiki a pravidlá spoločné s `pre-push`:
verdikt, vzory, výpis.

Skripty sa púšťajú priamo nad pripraveným indexom, do klonu sa nič nenasadzuje a nič sa nepushuje.

Spustenie: cd tool/tests && python3 -m unittest test_guard_commit -v
"""
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import test_guard_push as push  # noqa: E402
from support import EMAIL, Base  # noqa: E402

from wikitool import config, hooks  # noqa: E402
from wikitool.util import read, write  # noqa: E402

LEAK, WORKSPACE = push.LEAK, push.WORKSPACE
SCISSORS = "# ------------------------ >8 ------------------------\n"
VERBOSE = ("%s# Do not modify or remove the line above.\n# Everything below it will be ignored.\n"
           "diff --git a/x b/x\n+pozri wiki/topics/auth.md\n+Generated with x\n") % SCISSORS


class PreCommitTest(push.ScriptBase):
    """Audit 0.1.10, C4: názvy, binárne súbory a merge v `pre-commit` stráže."""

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
    """Audit 0.1.10, C6: správa pod značkou scissors a komentáre v `commit-msg`."""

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
    """Audit 0.1.10, C6: to isté v kontrole správy vo wiki."""

    def problems(self, text):
        return hooks.check_commit_message(config.load(self.root), text)

    def test_text_below_scissors_is_ignored(self):
        self.assertEqual(self.problems("update: a\n" + VERBOSE), [])
        self.assertEqual(len(self.problems("ingest: a\n%s- x\n- y\n" % SCISSORS)), 1)

    def test_commented_trailer_is_found(self):
        self.assertEqual(len(self.problems("update: a\n# Generated with x\n")), 1)
        self.assertEqual(self.problems("# komentár\nupdate: a\n# stav\n"), [])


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
    """Audit 0.1.10, review C, F1: o zastavení rozhoduje grep; keď zlyhá až výpis nálezov, hook neprejde."""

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
    """Audit 0.1.10, review C, F2, F4, F5: čo grep dostane a aké vzory platia bez `guard.block`."""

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
    """Audit 0.1.10, review C, F6: upozornenia nečítajú binárne súbory a do terminálu nejdú riadiace znaky."""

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
    """Audit 0.1.10, review C, F8: podpísané commity a `git replace` nemenia, čo hook vidí."""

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


if __name__ == "__main__":
    unittest.main()
