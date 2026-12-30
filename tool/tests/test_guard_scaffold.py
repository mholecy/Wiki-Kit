# -*- coding: utf-8 -*-
"""WS-C: stráž vnoreného repa, konfigurácia a založenie projektu (audit, kolo 1).

Spustenie: cd tool/tests && python3 -m unittest test_guard_scaffold -v"""
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, KIT, TOPIC_HEAD, Base, CloneBase, sh  # noqa: E402

import yaml  # noqa: E402

from wikitool import config, hooks, scaffold  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402

BAD_ERE = "[[.nope.]]"      # Python `re` ho prijme, grep (GNU, BSD, ugrep) ho odmietne kódom 2


class GuardFailClosedTest(CloneBase):
    """S2: chybný vzor nesmie stráž vypnúť; grep s kódom > 1 commit aj push zastaví."""

    def test_bad_ere_in_block_refuses_commit(self):
        self.set_guard("{email: %s, block: ['%s', 'raw/']}" % (EMAIL, BAD_ERE))
        self.install()
        res = self.commit("a.md", "úplne nevinný riadok\n", "fix: a")
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("guard: chybný vzor", res.stdout)

    def test_bad_ere_in_message_patterns_refuses_commit_msg_and_push(self):
        self.set_guard("{email: %s, block: [], warn: [], trailers: ['%s']}" % (EMAIL, BAD_ERE))
        self.install()
        res = self.commit("a.md", "a\n", "fix: a")
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("guard: chybný vzor", res.stdout)
        remote = os.path.join(self.tmp, "remote.git")
        sh(["git", "init", "-q", "--bare", remote], self.tmp)
        sh(["git", "remote", "add", "origin", remote], self.clone)
        write(os.path.join(self.clone, "b.md"), "b\n")
        sh(["git", "add", "-A"], self.clone)
        self.assertEqual(sh(["git", "commit", "--no-verify", "-m", "fix: b"], self.clone).returncode, 0)
        res = sh(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], self.clone)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("guard: chybný vzor", res.stdout)

    def test_added_line_starting_with_plus_plus_is_checked(self):
        self.install()
        res = self.commit("a.md", "++ pozri wiki/topics/auth.md\n")
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("súkromný pracovný priestor", res.stdout)

    def test_non_utf8_staged_file_does_not_hide_other_files(self):
        # macOS awk v UTF-8 locale na bajte mimo UTF-8 skončí chybou; hook nesmie pustiť zvyšok diffu
        self.install()
        with open(os.path.join(self.clone, "01_cp1250.txt"), "wb") as f:
            f.write(b"slovensk\xfd text\n")
        write(os.path.join(self.clone, "02_leak.md"), "pozri wiki/topics/secret.md\n")
        sh(["git", "add", "-A"], self.clone)
        res = subprocess.run(["git", "commit", "-m", "add file"], cwd=self.clone, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)       # výstup môže niesť bajt mimo UTF-8
        self.assertNotEqual(res.returncode, 0, res.stdout)

    def test_scripts_are_posix_sh(self):
        for name, text in hooks.guard_scripts(config.load(self.root)).items():
            path = os.path.join(self.tmp, name)
            write(path, text)
            res = sh(["sh", "-n", path], self.tmp)
            self.assertEqual(res.returncode, 0, "%s: %s" % (name, res.stdout))
            self.assertNotIn("|| true)\nif [ -n \"$hit\"", text)

    def test_old_guard_version_is_reported_with_clone_path(self):
        self.install()
        path = self.hook("pre-commit")
        write(path, read(path).replace("%s %d" % (hooks.MARKER, hooks.GUARD_VERSION), "%s 2" % hooks.MARKER))
        self.assertGreater(hooks.GUARD_VERSION, 2)
        code, out = self.wiki("guard-repo", self.clone)
        self.assertEqual(code, 1, out)
        self.assertIn("`wiki guard-repo %s --install`" % shlex.quote(os.path.abspath(self.clone)), out)


class GuardOddPathTest(CloneBase):
    """CLI2: cesta s medzerou je v rade citovaná."""

    def setUp(self):
        super(GuardOddPathTest, self).setUp()
        odd = self.path("app klon")
        os.rename(self.clone, odd)
        self.clone = odd

    def test_hint_quotes_path(self):
        code, out = self.wiki("guard-repo", self.clone)
        self.assertEqual(code, 1, out)
        self.install()
        write(self.hook("commit-msg"), read(self.hook("commit-msg")) + "# zmena\n")
        code, out = self.wiki("guard-repo", self.clone)
        self.assertIn("wiki guard-repo '%s' --install" % os.path.abspath(self.clone), out)


class GuardCustomPatternsTest(CloneBase):
    """T2, B10, N3: vlastné vzory platia; `trailers: []` vypne predvolené; prázdny zoznam = bez grepu."""

    def test_custom_block_and_trailers(self):
        self.set_guard("{email: %s, block: ['TAJNE'], warn: [], trailers: ['Made-by-bot']}" % EMAIL)
        self.install()
        res = self.commit("a.md", "toto je TAJNE\n")
        self.assertNotEqual(res.returncode, 0, res.stdout)
        sh(["git", "reset", "-q", "--hard"], self.clone)
        self.assertEqual(self.commit("a.md", "pozri wiki/topics/auth.md\n", "fix: a").returncode, 0)
        res = self.commit("b.md", "b\n", "fix: b\n\nMade-by-bot")
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("AI atribúciu", res.stdout)

    def test_empty_trailers_disable_defaults(self):
        self.set_guard("{email: %s, trailers: []}" % EMAIL)
        self.assertEqual(hooks.trailers(config.load(self.root)), [])
        self.install()
        res = self.commit("a.md", "a\n", "fix: a\n\nGenerated with a tool")
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_all_lists_empty_emit_no_grep(self):
        self.set_guard("{email: %s, block: [], warn: [], trailers: []}" % EMAIL)
        scripts = hooks.guard_scripts(config.load(self.root))
        self.assertNotIn("grep -niE", scripts["commit-msg"])
        self.assertNotIn("grep -niE", scripts["pre-push"])
        self.assertNotIn("grep -nE", scripts["pre-commit"])
        self.install()
        self.assertEqual(self.commit("a.md", "a\n", "fix: a\n\nGenerated with x").returncode, 0)

    def test_own_commit_msg_hook_honours_empty_trailers(self):
        self.set_guard("{trailers: []}")
        self.assertEqual(hooks.check_commit_message(config.load(self.root), "update: x\n\nGenerated with x\n"), [])


class GuardConfigTest(CloneBase):
    """Chybné `guard` vo wiki.yaml: check ho nahlási, guard-repo skončí vetou, nie tracebackom."""

    def assertGuardRefused(self, guard, needle):
        self.set_guard(guard)
        problems = config.load(self.root).problems()
        self.assertTrue(any(needle in p for p in problems), problems)
        code, out = self.wiki("guard-repo", self.clone, "--install")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("guard", out)
        self.assertFalse(os.path.exists(self.hook("pre-commit")))

    def test_number_in_block(self):
        self.assertGuardRefused("{block: [1]}", "guard.block")

    def test_string_instead_of_list(self):
        self.assertGuardRefused("{block: 'raw/'}", "guard.block")

    def test_empty_pattern(self):
        self.assertGuardRefused("{warn: ['']}", "guard.warn")

    def test_newline_in_pattern(self):
        self.assertGuardRefused("{trailers: [\"a\\nb\"]}", "guard.trailers")

    def test_python_invalid_regex(self):
        self.assertGuardRefused("{block: ['secret(', 'raw/']}", "secret(")

    def test_email_must_be_text(self):
        self.assertGuardRefused("{email: [a]}", "guard.email")

    def test_unknown_key(self):
        self.assertGuardRefused("{blok: ['x']}", "guard.blok")

    def test_guard_not_a_mapping(self):
        for guard in ("['raw/']", "'raw/'"):
            self.assertGuardRefused(guard, "`guard` musí byť mapa")
            with self.assertRaises(WikiError):
                hooks.check_commit_message(config.load(self.root), "update: x\n")

    def test_check_reports_config_error(self):
        self.set_guard("{block: [1]}")
        self.assertIn("config", self.codes("error"))

    def test_own_commit_msg_hook_knows_posix_classes(self):
        """0.1.12, B-7: vzor s `[[:space:]]` platil v stráži (grep), hook wiki (Python) ho potichu neuplatnil."""
        for pattern, bad, good in (("Made-by[[:space:]]*:", "Made-by :", "Made-by-x:"),
                                   ("bot[^[:alnum:]_]x", "bot-x", "bot1x"),
                                   ("v[[:digit:][:punct:]]z", "v]z", "vaz")):
            self.set_guard("{trailers: ['%s']}" % pattern)
            cfg = config.load(self.root)
            self.assertEqual(len(hooks.check_commit_message(cfg, "update: x\n\n%s\n" % bad)), 1, pattern)
            self.assertEqual(hooks.check_commit_message(cfg, "update: x\n\n%s\n" % good), [], pattern)

    def test_own_commit_msg_hook_agrees_with_grep(self):
        """0.1.12, B-7: hook wiki nájde to isté ako `grep -i -E` v stráži: triedy, diakritika, kotvy, po riadkoch."""
        env = dict(os.environ, LC_ALL="C.UTF-8" if sys.platform.startswith("linux") else "en_US.UTF-8")
        for pattern, line in (("bot[[:print:]]x", "bot-x"), ("a[[:graph:]]b", "a b"), ("a[[:cntrl:]]b", "a\tb"),
                              ("^[[:alpha:]]+$", "Čaj"), ("a[^[:alpha:]]b", "ačb"), ("a[[:alnum:]_]b", "ažb"),
                              ("^Made-by", "Made-by: bot"), ("bot$", "Made-by: bot"), ("^bot", "Made-by: bot"),
                              ("koniec[[:space:]]*zaciatok", "koniec\nzaciatok"), ("x[[:upper:]]x", "xax"),
                              ("^[[:graph:]] bot", "🤖 bot"), ("^[[:print:]]{2}bot", "🤖 bot"), ("^[^[:alnum:]] b", "🤖 b"),
                              ("a[-[:space:]]b", "a-b"), ("a[[:space:]-]b", "a-b"), ("a[]_[:digit:]]b", "a]b"),
                              (r"a\[:space:]b", "a[:space:]b"), ("a[^]]b", "a]b"), (r"a[\[:space:]]b", "a\\b"),
                              (r"a[\.]b", "a\\b"), ("a[:[]b", "a[b"), (r"a[x\\]b", "a\\b"), (r"a[^\\s]b", "asb")):
            self.set_guard("{trailers: ['%s']}" % pattern)
            grep = subprocess.run(["grep", "-a", "-i", "-E", "-e", pattern], input=(line + "\n").encode("utf-8"),
                                  env=env, stdout=subprocess.PIPE).returncode
            found = hooks.check_commit_message(config.load(self.root), "update: x\n\n%s\n" % line)
            self.assertEqual(len(found), 1 - grep, (pattern, line, found))

    def test_own_commit_msg_hook_sees_no_line_after_the_last(self):
        """Správa končí novým riadkom, prázdny riadok za ním grep v stráži nevidí."""
        self.set_guard("{trailers: ['^$']}")
        cfg = config.load(self.root)
        self.assertEqual(hooks.check_commit_message(cfg, "update: x\n"), [])
        self.assertEqual(len(hooks.check_commit_message(cfg, "update: x\n\ntelo\n")), 1)

    def test_trailers_that_python_cannot_use_are_config_errors(self):
        """Vzor, ktorý hook wiki nevie použiť, ohlási `check` aj hook vetou, nie tracebackom ani tichom."""
        for pattern in ("a[[:space:]-z]b", "[%-[:space:]]", "[%-[:alpha:]]", "a[[:nope:]]b", "a[[:^space:]]b", "a[[:space :]]b",
                        "a[a-z-[:digit:]]b", "a[:space:]b", "a[[:space:]*b", "a[[:space]b", "a[x[:]b",
                        r"Generated[\s]+by", r"[\w.-]+@x", r"\[[^\]]*\]", r"a[\\\d]b", r"Co-Authored[ \-_]By", r"a[\-a-z]b"):
            self.assertGuardRefused("{trailers: ['%s']}" % pattern, "guard.trailers")
            write(self.path("msg"), "update: x\n")
            code, out = self.wiki("hook", "commit-msg", self.path("msg"))
            self.assertNotEqual(code, 0, out)
            self.assertIn("guard.trailers", out)

    def test_own_commit_msg_hook_fails_closed_on_bad_trailers(self):
        self.set_guard("{trailers: ['x(']}")
        with self.assertRaises(WikiError):
            hooks.check_commit_message(config.load(self.root), "update: x\n")


class HooksForceTest(CloneBase):
    """T2: --force naozaj prepíše cudzí hook; odkaz (symlink) je cudzí hook a cez neho sa nezapisuje."""

    def test_guard_force_overwrites_foreign_hook(self):
        write(self.hook("pre-commit"), "#!/bin/sh\necho cudzí\n")
        self.install("--force")
        self.assertIn(hooks.MARKER, read(self.hook("pre-commit")))

    def test_own_hooks_force_overwrites_foreign_hook(self):
        foreign = self.path(".git/hooks/pre-commit")
        write(foreign, "#!/bin/sh\necho cudzí\n")
        code, out = self.wiki("hooks")
        self.assertEqual(code, 2, out)
        code, out = self.wiki("hooks", "--force")
        self.assertEqual(code, 0, out)
        self.assertIn(hooks.OWN_MARKER, read(foreign))

    def test_symlinked_hook_is_not_written_through(self):
        outside = os.path.join(self.tmp, "shared-hook")
        write(outside, "#!/bin/sh\n# %s 1\nexit 0\n" % hooks.MARKER)
        os.makedirs(os.path.dirname(self.hook("pre-commit")), exist_ok=True)
        os.symlink(outside, self.hook("pre-commit"))
        code, out = self.wiki("guard-repo", self.clone, "--install")
        self.assertEqual(code, 2, out)
        self.assertIn("odkaz", out)
        self.install("--force")
        self.assertEqual(read(outside), "#!/bin/sh\n# %s 1\nexit 0\n" % hooks.MARKER)
        self.assertFalse(os.path.islink(self.hook("pre-commit")))
        self.assertIn(hooks.MARKER, read(self.hook("pre-commit")))


class HooksDirTest(Base):
    """T2: `core.hooksPath` zastaví nasadenie."""

    def test_hooks_path_is_refused(self):
        sh(["git", "config", "core.hooksPath", ".githooks"], self.root)
        with self.assertRaises(WikiError) as ctx:
            hooks._hooks_dir(self.root)
        self.assertIn("core.hooksPath", str(ctx.exception))


class RepoConfigTest(Base):
    """S5, B14e: `repo` je priečinok vnútri projektu; hodnota sa normalizuje raz."""

    def set_repo(self, value):
        text = read(self.path("wiki/wiki.yaml")).replace("repo: null", "repo: %s" % value)
        write(self.path("wiki/wiki.yaml"), text)
        return config.load(self.root)

    def test_check_repo_rejects_paths(self):
        for bad in ("../x", "/abs", "a/../../b", "a\\b", "a\nb", ".", "./", "   "):
            with self.assertRaises(WikiError, msg=repr(bad)):
                scaffold._check_repo(bad)
        scaffold._check_repo("app")
        scaffold._check_repo("src/app")

    def test_problems_reject_outside_repo(self):
        for bad in ("../x", "/abs/app", "'a\\b'", "[a]"):
            cfg = self.set_repo(bad)
            self.assertTrue(any("`repo`" in p for p in cfg.problems()), bad)
            self.assertIsNone(cfg.repo, bad)
            self.put("wiki/wiki.yaml", read(self.path("wiki/wiki.yaml")).replace("repo: %s" % bad, "repo: null"))

    def test_repo_is_normalized(self):
        self.assertEqual(self.set_repo("./app/").repo, "app")
        self.assertEqual(config.load(self.root).problems(), [])

    def test_repo_link_rule_with_dot_slash(self):
        self.set_repo("./app")
        os.makedirs(self.path("app"))
        write(self.path("app/x.md"), "x\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n[kód](../../app/x.md)\n")
        self.build()
        self.assertIn("repo-link", self.codes("warning"))

    def test_init_normalizes_repo(self):
        target = os.path.join(self.tmp, "druhy")
        scaffold.init(target, "Druhý", repo="./kod/", email=EMAIL, commit=False)
        self.assertIn("\n/kod/\n", read(os.path.join(target, ".gitignore")))
        self.assertEqual(config.load(target).repo, "kod")


class ConfigLoadTest(unittest.TestCase):
    """N2: nečitateľný wiki.yaml je jedna veta, nie traceback; C4: mŕtvy `kit_version` atribút je preč."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "wiki"))
        self.yaml = os.path.join(self.tmp, "wiki", "wiki.yaml")

    def test_not_utf8(self):
        with open(self.yaml, "wb") as fh:
            fh.write(b"project: \xff\xfe\n")
        with self.assertRaises(WikiError) as ctx:
            config.load(self.tmp)
        self.assertIn("UTF-8", str(ctx.exception))

    def test_no_permission(self):
        write(self.yaml, "project: X\n")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root číta aj súbor bez práva čítania")
        os.chmod(self.yaml, 0)
        self.addCleanup(os.chmod, self.yaml, 0o644)
        with self.assertRaises(WikiError) as ctx:
            config.load(self.tmp)
        self.assertIn("wiki.yaml", str(ctx.exception))

    def test_no_dead_kit_version(self):
        write(self.yaml, "project: X\nkit_version: \"1.0\"\n")
        self.assertFalse(hasattr(config.load(self.tmp), "kit_version"))


class InitEmailTest(unittest.TestCase):
    """S3: e-mail sa overí skôr, než sa zapíše do wiki.yaml, CLAUDE.md a git config; domény sú YAML skaláry."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.target = os.path.join(self.tmp, "novy")

    def test_bad_explicit_email_is_refused_before_any_write(self):
        for bad in ("nie-je-email", "a@b", "a b@c.d", "a@b.c\nrepo: x", "a@@b.c"):
            with self.assertRaises(WikiError, msg=repr(bad)):
                scaffold.init(self.target, "Nový", email=bad, commit=False)
            self.assertFalse(os.path.exists(os.path.join(self.target, "wiki", "wiki.yaml")), bad)

    def test_bad_email_from_git_config_is_refused(self):
        os.makedirs(self.target)
        sh(["git", "init", "-q"], self.target)
        sh(["git", "config", "user.email", "nie je email"], self.target)
        with self.assertRaises(WikiError) as ctx:
            scaffold.init(self.target, "Nový", commit=False)
        self.assertIn("--email", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.target, "wiki", "wiki.yaml")))

    def test_bad_email_in_adopt_is_refused(self):
        os.makedirs(self.target)
        with self.assertRaises(WikiError):
            scaffold.init(self.target, "Nový", email="zly", adopt=True)
        self.assertFalse(os.path.exists(os.path.join(self.target, "wiki", "wiki.yaml")))

    def test_domain_is_yaml_scalar(self):
        scaffold.init(self.target, "Nový", email="jan@firma.example,evil.example", commit=False)
        cfg = config.load(self.target)
        self.assertEqual(cfg.allowed_domains, ["example.com", "firma.example,evil.example"])


class RenderTest(unittest.TestCase):
    """B11: hodnota so `{{…}}` sa znova nenahrádza."""

    def test_single_pass(self):
        values = {"REPO": "", "EMAIL": "x@firma.example", "PROJECT": "P {{EMAIL}}"}
        self.assertEqual(scaffold._render("{{PROJECT}} / {{EMAIL}} / {{NEZNAME}}", values),
                         "P {{EMAIL}} / x@firma.example / {{NEZNAME}}")

    def test_no_envelope_value(self):
        values = scaffold._values(KIT, os.path.join(tempfile.gettempdir(), "x"), "P", None, None)
        self.assertNotIn("ENVELOPE", values)


class SetKeyTest(unittest.TestCase):
    """B5: `_set_key` nahradí aj viacriadkovú hodnotu a výsledok overí; keď overenie zlyhá, nič nezmení."""

    def check(self, text, expected_rest=None):
        new = scaffold._set_key(text, "kit", '"/nový/kit"')
        data = yaml.safe_load(new)
        self.assertEqual(data["kit"], "/nový/kit")
        self.assertEqual(data["project"], "P")
        self.assertEqual(data["repo"], None)
        return new

    def test_block_scalar(self):
        new = self.check("project: P\nkit: >-\n  /stary/\n  kit\n\nrepo: null\n")
        self.assertNotIn("stary", new)

    def test_literal_block_with_blank_line(self):
        self.check("project: P\nkit: |\n  a\n\n  b\nrepo: null\n")

    def test_value_on_next_line(self):
        new = self.check("project: P\nkit:\n  /stary/kit   # komentár\n# ďalší komentár\nrepo: null\n")
        self.assertIn("# ďalší komentár\n", new)

    def test_comment_kept_on_one_line(self):
        new = self.check("project: P\nkit: \"/a\"   # odkiaľ\nrepo: null\n")
        self.assertIn('kit: "/nový/kit"   # odkiaľ\n', new)

    def test_missing_key_appended(self):
        self.check("project: P\nrepo: null\n")

    def test_duplicate_key_is_refused(self):
        text = "project: P\nkit: \"/a\"\nrepo: null\nkit: \"/b\"\n"
        with self.assertRaises(scaffold.KeyNotSet):
            scaffold._set_key(text, "kit", '"/nový/kit"')

    def test_record_kit_warns_and_leaves_file(self):
        tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "wiki", "wiki.yaml")
        text = "project: P\nkit: \"/a\"\nrepo: null\nkit: \"/b\"\n"
        write(path, text)
        notes = scaffold._record_kit(tmp, KIT, None)
        self.assertEqual(read(path), text)
        self.assertTrue(any("kit" in n and "wiki.yaml" in n for n in notes), notes)


class SkillsSymlinkTest(Base):
    """S4: `install_skills` ani `upgrade --finish` nezapisujú cez odkaz mimo projektu."""

    def test_install_skills_replaces_link_and_keeps_it_as_backup(self):
        skill = self.path(".claude/skills/wiki-check/SKILL.md")
        outside = os.path.join(self.tmp, "cudzi.md")
        write(outside, "cudzí obsah\n")
        os.remove(skill)
        os.symlink(outside, skill)
        notes = scaffold.install_skills(KIT, self.root)
        self.assertEqual(read(outside), "cudzí obsah\n")
        self.assertFalse(os.path.islink(skill))
        self.assertEqual(read(skill), read(os.path.join(KIT, "skills", "wiki-check", "SKILL.md")))
        self.assertTrue(os.path.islink(skill + ".orig"))
        self.assertTrue(any("SKILL.md.orig" in n for n in notes), notes)

    def test_free_backup_skips_dangling_link(self):
        skill = self.path(".claude/skills/wiki-check/SKILL.md")
        os.symlink(os.path.join(self.tmp, "nie-je"), skill + ".orig")
        self.assertEqual(scaffold._free_backup(skill), skill + ".orig.2")

    def test_finish_does_not_write_through_linked_schema(self):
        schema = self.path("wiki/SCHEMA.md")
        outside = os.path.join(self.tmp, "SCHEMA-zdielana.md")
        write(outside, "zdieľaná\n")
        os.remove(schema)
        os.symlink(outside, schema)
        template = self.path("wiki/templates/topic.md")
        outside_tpl = os.path.join(self.tmp, "topic-zdielana.md")
        write(outside_tpl, "zdieľaná\n")
        if os.path.exists(template):
            os.remove(template)
        os.symlink(outside_tpl, template)
        scaffold._finish(config.load(self.root), KIT)
        self.assertEqual(read(outside), "zdieľaná\n")
        self.assertEqual(read(outside_tpl), "zdieľaná\n")
        self.assertFalse(os.path.islink(schema))
        self.assertEqual(read(schema), read(os.path.join(KIT, "SCHEMA.md")))


class RepoReasonTest(unittest.TestCase):
    """Audit 0.1.10, review C: odmietnuté `repo` povie presný dôvod."""

    def test_exact_reason(self):
        for repo in ("wiki", "tools/wiki", "../x"):
            with self.assertRaises(WikiError) as ctx:
                scaffold._check_repo(repo)
            self.assertIn(config.repo_problem(repo), str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
