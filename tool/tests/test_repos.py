# -*- coding: utf-8 -*-
"""0.1.13: `wiki drift` nad viacerými repozitármi: `repos` vo wiki.yaml, zoznamový `code` v hlavičke témy.

Spustenie: cd tool/tests && python3 -m unittest test_repos -v
"""
import json
import os
import re
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, TOPIC_HEAD, Base, sh  # noqa: E402

from wikitool import config, pages, query, util  # noqa: E402
from wikitool.util import read, write  # noqa: E402

LEGAL_NAMES = ("s\u00a0medzerou", "cafe\u0301", "t\u00edm-\U0001f469\u200d\U0001f4bb")
CODE_HEAD = TOPIC_HEAD.replace("sources: []\n", "sources: []\ncode: %s\n")


def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0


class ReposBase(Base):
    repo = "app"

    def set_repos(self, repos=None, repo=None):
        """Prepíše `repo` a `repos` vo wiki.yaml; hodnoty sú text YAML, None riadok nemení či vynechá."""
        text = re.sub(r"(?m)^repos:.*\n", "", read(self.path("wiki/wiki.yaml")))
        if repo is not None:
            text = re.sub(r"(?m)^repo:.*$", lambda _m: "repo: " + repo, text)
        if repos is not None:
            text = re.sub(r"(?m)^(repo:.*\n)", lambda m: m.group(1) + "repos: " + repos + "\n", text)
        self.put("wiki/wiki.yaml", text)

    def config_errors(self):
        return [f.msg for f in self.findings() if f.code == "config"]

    def make_clone(self, name):
        path = self.path(name)
        os.makedirs(path)
        for args in (["init", "-q"], ["config", "user.email", EMAIL], ["config", "user.name", "Tester"]):
            sh(["git"] + args, path)
        return path

    def commit(self, repo, name, body):
        """Zapíše súbor do repa a commitne len ten; vráti krátke SHA."""
        path = self.root if repo == "." else self.path(repo)
        write(os.path.join(path, name), body)
        self.assertEqual(sh(["git", "add", "-f", "--", name], path).returncode, 0)
        res = sh(["git", "commit", "-q", "--no-verify", "-m", "update: zmena", "--", name], path)
        self.assertEqual(res.returncode, 0, res.stdout)
        return self.head(repo)

    def head(self, repo):
        path = self.root if repo == "." else self.path(repo)
        return sh(["git", "rev-parse", "--short", "HEAD"], path).stdout.strip()

    def topic(self, code, name="sklad"):
        self.put("wiki/topics/%s.md" % name, CODE_HEAD % code + "# Sklad\n")

    def drift(self):
        code, out = self.wiki("drift")
        self.assertNotIn("Traceback", out)
        return code, out.rstrip("\n").split("\n")

    def topic_findings(self, *codes):
        return [f for f in self.findings() if f.path.startswith("wiki/topics/") and f.code in codes]


class ReposConfigTest(ReposBase):
    def test_empty_values_mean_none(self):
        for value in (None, "null", "[]"):
            self.set_repos(value)
            self.assertEqual(self.config_errors(), [], value)
            self.assertEqual(config.load(self.root).repos, [], value)

    def test_valid_items_are_cleaned_and_keep_order(self):
        self.set_repos('[sluzba, ".", " ./kniznice/spolocne/ "]')
        self.assertEqual(self.config_errors(), [])
        self.assertEqual(config.load(self.root).repos, ["sluzba", ".", "kniznice/spolocne"])

    def test_each_bad_value_is_one_error_naming_repos(self):
        for value in ("sluzba", "{a: b}", "5", "[5]", "[null]", "['']", "[[a]]", "['../x']", "['/abs']", "['./']",
                      "['a\\b']", "[wiki]", "[raw]", "[tools/wiki]", "[sluzba, sluzba]", "[sluzba, ./Sluzba/]",
                      "['.', '.']", "[app]", "[./App/]", '["a\\0b"]', '["a\\x7fb"]', '["a\\u2028b"]', '["a\\u2029b"]',
                      "['./ /']", "['./ a']", "['a /']", '["a\\u00a0/"]'):
            self.set_repos(value)
            errors = self.config_errors()
            self.assertEqual(len(errors), 1, (value, errors))
            self.assertIn("`repos", errors[0], value)
            self.assertNotIn("alebo null", errors[0], value)
            self.assertTrue(errors[0].isprintable(), (value, errors))

    def test_message_shows_the_value_as_written_and_allows_dot(self):
        for value, shown in (("[null]", "`null`"), ("[2026-01-02]", "`2026-01-02`"), ("['']", '`""`'),
                             ("[true]", "`true`"), ('["a\\0b"]', "`a\\x00b`"), ("[wiki]", "`repos: wiki`")):
            self.set_repos(value)
            self.assertIn(shown, self.config_errors()[0], value)
            self.assertIn("`.`", self.config_errors()[0], value)

    def test_unusual_but_legal_names_are_accepted(self):
        for name in LEGAL_NAMES:
            self.set_repos('["%s"]' % name)
            self.assertEqual(self.config_errors(), [], ascii(name))
            self.assertEqual(config.load(self.root).repos, [name], ascii(name))

    def test_old_key_repo_accepts_what_it_did(self):
        for value in ("a\u2028b", "a\tb", "a\0b"):
            self.assertIsNone(config.repo_problem(value), ascii(value))
            self.assertIsNotNone(config.repo_problem(value, "repos"), ascii(value))

    def test_bad_item_does_not_hide_the_good_one(self):
        self.set_repos("['../x', sluzba]")
        self.assertEqual(config.load(self.root).repos, ["sluzba"])

    def test_dot_is_only_for_repos(self):
        self.set_repos(repo='"."')
        self.assertEqual(len(self.config_errors()), 1)
        self.assertIsNone(config.load(self.root).repo)

    def test_repo_message_is_unchanged(self):
        self.assertEqual(config.repo_problem("../x"), "`repo` musí byť priečinok vnútri projektu (bez `..`, nie "
                         "absolútna cesta), alebo null")
        self.assertEqual(config.repo_problem("wiki"), "`repo: wiki` je priečinok samotnej wiki; repo tímu patrí do "
                         "vlastného priečinka (nie `wiki/`, `raw/`, `outbox/`, `tools/`)")
        self.assertIsNone(config.repo_problem("app"))

    def test_typo_suggests_repos(self):
        self.put("wiki/wiki.yaml", read(self.path("wiki/wiki.yaml")) + "\nreops: [sluzba]\n")
        self.assertEqual(self.config_errors(), ["neznámy kľúč `reops`; mal si na mysli `repos`?"])


class CodeShapeTest(ReposBase):
    """Tvar `code`: hlavička (`frontmatter`), `topic-code` a `drift` sa zhodnú a `drift` nikdy nespadne."""

    def test_valid_list_has_no_finding(self):
        self.set_repos('["."]')
        self.topic('[{paths: [src/], verified_at: "abc1234"}, {repo: ".", paths: [a.mjs], verified_at: "abc1234"}]')
        self.assertEqual([f.render() for f in self.topic_findings("frontmatter", "topic-code")], [])
        self.topic('{repo: app, paths: [src/], verified_at: "abc1234"}')
        self.assertEqual([f.render() for f in self.topic_findings("frontmatter", "topic-code")], [])

    def test_empty_code_is_not_a_header_error(self):
        for spec in ("[]", "{}"):
            self.topic(spec)
            self.assertEqual(self.topic_findings("frontmatter"), [], spec)
            self.assertEqual(len(self.topic_findings("topic-code")), 1, spec)

    def test_bad_shape_is_a_header_error_and_unverified(self):
        good = 'paths: [src/], verified_at: "abc1234"'
        for spec in ("[src/]", "[{%s}, 5]" % good, "[[{%s}]]" % good, "{rep: sluzba, %s}" % good,
                     "{repo: null, %s}" % good, "{repo: '  ', %s}" % good, "{repo: 5, %s}" % good,
                     "{repo: [x], %s}" % good, "{repo: {a: b}, %s}" % good,
                     '{repo: "sluzba\\nx", %s}' % good, '{repo: "a\\0b", %s}' % good, '{repo: "a\\u2028b", %s}' % good,
                     '{paths: [src/, "a\\0b"], verified_at: "abc1234"}', '{paths: [src/], verified_at: "abc\\x001"}',
                     '[{%s}, {repo: ".", paths: ["\\0"], verified_at: "abc1234"}]' % good, "[{%s}, {repo: '.'}]" % good):
            self.topic(spec)
            self.assertEqual(len(self.topic_findings("frontmatter")), 1, spec)
            self.assertIsInstance(query._code_spec(pages.Page(self.root, "wiki/topics/sklad.md").meta["code"]), str,
                                  spec)
            self.assertEqual(len(self.topic_findings("topic-code")), 1, spec)
            code, out = self.drift()
            self.assertEqual(code, 2, spec)
            self.assertTrue("\n".join(out).replace("\n", "").isprintable(), (spec, out))
        self.assertIn("`repo: ", self.topic_findings("frontmatter")[0].msg)

    def test_one_line_text(self):
        for text in ("a\ud800b", "a\0b", "a\tb", "a\u2029b", " ", "", None, 5):
            self.assertFalse(util.one_line(text), ascii(text))
        for text in LEGAL_NAMES + (" a ",):
            self.assertTrue(util.one_line(text), ascii(text))

    def test_unknown_and_duplicate_repo_warn_once(self):
        self.set_repos('["."]')
        good = 'paths: [src/], verified_at: "abc1234"'
        for spec, needles in (
                ("{repo: sluzba, %s}" % good, ("sluzba`", "`app`", "`.`", "túto položku")),
                ("{repo: ./app/, %s}" % good, ("./app/`", "`app`")),
                ("[{repo: x, %s}, {repo: y, %s}, {%s}]" % (good, good, good), ("repo: x`", "repo: y`", "tieto položky")),
                ("[{%s}, {repo: app, %s}]" % (good, good), ("`app`", "viackrát", "túto tému")),
                ("[{%s}, {%s}]" % (good, good), ("`app`", "viackrát"))):
            self.topic(spec)
            self.assertEqual(self.topic_findings("frontmatter"), [], spec)
            found = self.topic_findings("topic-code")
            self.assertEqual([(f.level, f.detail) for f in found], [("warning", "topic-code")], spec)
            for needle in needles:
                self.assertIn(needle, found[0].msg, spec)

    def test_without_default_repo(self):
        self.set_repos(repo="null")
        self.topic('{paths: [src/], verified_at: "abc1234"}')
        self.assertEqual(self.topic_findings("topic-code"), [])
        self.assertEqual(self.drift(), (2, ["vo wiki.yaml nie je `repo`, témy s `code` sa nedajú overiť"]))
        self.set_repos("[sluzba]")
        found = self.topic_findings("topic-code")
        self.assertEqual(len(found), 1)
        self.assertIn("doplň `code.repo`", found[0].msg)
        self.assertEqual(self.drift(), (2, ["NEOVERENÉ wiki/topics/sklad.md: vo wiki.yaml nie je `repo`, doplň "
                                            "`code.repo` (povolené: `sluzba`)"]))

    def test_messages_never_show_none_or_an_empty_list(self):
        self.set_repos(repo="null")
        good = 'paths: [src/], verified_at: "abc1234"'
        for spec in ("{repo: x, %s}" % good, "[{%s}, {%s}]" % (good, good), "[{repo: x, %s}, {%s}]" % (good, good)):
            self.topic(spec)
            text = "\n".join(self.drift()[1] + [f.msg for f in self.topic_findings("topic-code")])
            self.assertNotIn("None", text, spec)
            self.assertNotIn("povolené: )", text, spec)
            self.assertNotRegex(text, r"povolené: *(\n|;|$)")

    def test_schema_shows_repo_and_list(self):
        out = self.wiki("schema", "topic")[1]
        line = [ln for ln in out.split("\n") if "verified_at" in ln][0]
        self.assertIn("`repos`", line)
        self.assertIn("zoznam", line)


class RepoLinkTest(ReposBase):
    def test_links_to_other_repos_but_not_through_dot(self):
        self.set_repos('[".", sluzba]')
        self.put("sluzba/a.py", "a\n")
        self.put("app/a.py", "a\n")
        self.put("tools-app/a.mjs", "a\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[s](../../sluzba/a.py) [n](../../tools-app/a.mjs) "
                 "[r](../../app/a.py)\n")
        self.assertEqual(sorted(f.detail for f in self.topic_findings("repo-link")),
                         ["../../app/a.py", "../../sluzba/a.py"])


class ReposDriftTest(ReposBase):
    def setUp(self):
        super(ReposDriftTest, self).setUp()
        self.make_clone("app")
        self.app = self.commit("app", "src/a.py", "a = 1\n")

    def test_whole_output_over_three_repos(self):
        self.set_repos('[sluzba, "."]')
        first = self.commit(".", "tools-app/export.mjs", "1\n")
        self.commit(".", "tools-app/export.mjs", "2\n")
        dot = self.commit(".", "tools-app/import.mjs", "1\n")
        self.topic('[{repo: ".", paths: [tools-app/export.mjs], verified_at: "%s"}, '
                   '{paths: [src/], verified_at: "%s"}]' % (first, self.app), "export")
        self.topic('{repo: ".", paths: [tools-app/import.mjs], verified_at: "%s"}' % dot, "import")
        self.topic('{repo: sluzba, paths: [a.py], verified_at: "abc"}', "platby")
        self.topic('{repo: nic, paths: [a.py], verified_at: "abc"}', "q")
        self.topic("src/a.py", "r")
        self.topic('{repo: app, paths: [src/a.py], verified_at: "%s"}' % self.app, "sklad")
        code, out = self.drift()
        bad = [ln for ln in out if " wiki/topics/r.md" in ln]
        self.assertEqual(len(bad), 1)
        self.assertTrue(bad[0].startswith("NEOVERENÉ wiki/topics/r.md: `code` musí byť"), bad)
        self.assertEqual((code, [ln for ln in out if ln not in bad]), (2, [
            "repo app @ %s" % self.app,
            "repo . @ %s" % self.head("."),
            "DRIFT wiki/topics/export.md [.]: od %s sa zmenilo tools-app/export.mjs" % first,
            "ok wiki/topics/export.md (od %s bez zmeny)" % self.app,
            "ok wiki/topics/import.md [.] (od %s bez zmeny)" % dot,
            "NEOVERENÉ wiki/topics/platby.md [sluzba]: repo `sluzba` tu nie je",
            "NEOVERENÉ wiki/topics/q.md [nic]: `code.repo: nic` nie je vo wiki.yaml; povolené: `app`, `sluzba`, `.`",
            "ok wiki/topics/sklad.md (od %s bez zmeny)" % self.app]))

    def test_unknown_key_is_shown_printable(self):
        self.topic('{"bad\\0\\x1bkey": 1, paths: [src/], verified_at: "abc1234"}')
        for text in (self.drift()[1][-1], self.topic_findings("topic-code")[0].msg):
            self.assertIn("neznámy kľúč `bad\\x00\\x1bkey`", text)

    def test_nul_in_code_does_not_stop_the_others(self):
        for spec, why in (('{paths: [src/, "a\\0b"], verified_at: "%s"}' % self.app,
                           "`code.paths` má cestu s nulovým znakom"),
                          ('{paths: [src/], verified_at: "%s\\0"}' % self.app, "`code.verified_at` musí byť commit")):
            self.topic(spec, "a")
            self.topic('{paths: [src/], verified_at: "%s"}' % self.app, "b")
            code, out = self.drift()
            self.assertEqual((code, out[0], out[2:]), (2, "repo app @ %s" % self.app,
                                                       ["ok wiki/topics/b.md (od %s bez zmeny)" % self.app]), spec)
            self.assertTrue(out[1].startswith("NEOVERENÉ wiki/topics/a.md: " + why), out)
            self.assertEqual([(f.level, f.code) for f in self.topic_findings("frontmatter", "topic-code")],
                             [("error", "frontmatter"), ("warning", "topic-code")], spec)

    def test_control_characters_do_not_reach_the_output(self):
        """Každý riadok je jedna téma; ESC ani nový riadok z hlavičky, wiki.yaml, názvu stránky či gitu ho nezmení."""
        red = "\x1b[31m"
        sh(["git", "config", "core.quotepath", "false"], self.path("app"))
        self.commit("app", "src/m\u00fa\x9b1m\u2028.py", "1\n")       # také znaky git neuvedie v úvodzovkách
        needles = ["repo app @ "]
        for num, (paths, at, needle) in enumerate((
                (["src/"], "x%s\ny" % red, "commit x\\x1b[31m\\ny v klone nie je"),
                (["nie%s" % red, "b\nc"], self.app, "vzoru `nie\\x1b[31m` v repe nič nezodpovedá; cesta `b\\nc` v repe"),
                (["src/"], self.app, "zmenilo src/m\u00fa\\x9b1m\\u2028.py"))):
            self.topic("{paths: %s, verified_at: %s}" % (json.dumps(paths), json.dumps(at)), "t%d" % num)
            needles.append(needle)
        self.topic('{paths: [src/a.py], verified_at: "%s"}' % self.app, "z%s\nz" % red)
        self.put("wiki/topics/zz.md", '---\n"a\\e[31m": 1\n"a\\e[31m": 2\n---\n')
        needles += ["ok wiki/topics/z\\x1b[31m\\nz.md (od ", "NEOVERENÉ wiki/topics/zz.md: "]
        out = self.drift()[1]
        self.assertEqual(len(out), len(needles), out)
        for line, needle in zip(out, needles):
            self.assertIn(needle, line)
            self.assertTrue(line.isprintable(), ascii(line))
        self.assertIn("kľúč `a\\x1b[31m` je v položke dvakrát", out[-1])
        self.set_repos(repo='"nie\\e[31m"')
        self.assertEqual(self.drift()[1][0], "repo `nie\\x1b[31m` tu nie je; NEOVERENÉ")

    def test_verified_at_with_a_control_character_may_be_valid(self):
        """Git nájde commit aj podľa textu správy s tabulátorom; taká téma sa overila v 0.1.12 a nie je to chyba."""
        self.assertEqual(sh(["git", "commit", "-q", "--allow-empty", "-m", "a\tb"], self.path("app")).returncode, 0)
        self.topic('{paths: [src/], verified_at: "HEAD^{/a\\tb}"}')
        self.assertEqual(self.drift()[1][1:], ["ok wiki/topics/sklad.md (od HEAD^{/a\\tb} bez zmeny)"])
        self.assertEqual(self.topic_findings("frontmatter", "topic-code"), [])

    def test_harmless_invisible_characters_stay_readable(self):
        self.topic("{paths: %s, verified_at: HEAD}" % json.dumps(["ma\u00adk", "\ufeffx"] + list(LEGAL_NAMES)))
        line = self.drift()[1][1]
        for name in ("ma\u00adk", "\ufeffx") + LEGAL_NAMES:
            self.assertIn("cesta `%s` v repe nie je" % name, line)

    def test_other_odd_characters_in_a_path_are_still_verified(self):
        """Názov súboru smie mať aj tabulátor či nový riadok; taká téma sa overuje ako v 0.1.12."""
        for char in "\t\n\x7f\x85\u2028\u00a0":
            name = "src/x%sy.py" % char
            old = self.commit("app", name, "1\n")
            self.topic('{paths: [%s], verified_at: "%s"}' % (json.dumps(name), old))
            self.assertEqual(self.drift()[0], 0, ascii(char))
            self.assertEqual(self.topic_findings("frontmatter", "topic-code"), [], ascii(char))
            self.commit("app", name, "2\n")
            self.assertEqual(self.drift()[0], 1, ascii(char))

    def test_one_ok_one_drift_is_code_1(self):
        self.set_repos("[sluzba]")
        self.make_clone("sluzba")
        first = self.commit("sluzba", "src/a.py", "a = 1\n")
        self.commit("sluzba", "src/a.py", "a = 2\n")
        self.topic('[{paths: [src/a.py], verified_at: "%s"}, {repo: sluzba, paths: [src/a.py], verified_at: "%s"}]'
                   % (self.app, first))
        self.assertEqual(self.drift(), (1, [
            "repo app @ %s" % self.app, "repo sluzba @ %s" % self.head("sluzba"),
            "ok wiki/topics/sklad.md (od %s bez zmeny)" % self.app,
            "DRIFT wiki/topics/sklad.md [sluzba]: od %s sa zmenilo src/a.py" % first]))

    def test_tree_cache_is_per_repo(self):
        """Rovnaký výraz `HEAD~1` a vzor `*.new` v dvoch repách: súbor je len v `HEAD` prvého z nich, takže strom
        pod kľúčom `HEAD` sa číta v oboch."""
        self.set_repos("[sluzba]")
        self.commit("app", "b.new", "x\n")
        self.make_clone("sluzba")
        self.commit("sluzba", "a.txt", "1\n")
        self.commit("sluzba", "a.txt", "2\n")
        self.topic('[{paths: ["*.new"], verified_at: "HEAD~1"}, {repo: sluzba, paths: ["*.new"], verified_at: "HEAD~1"}]')
        code, out = self.drift()
        self.assertEqual(code, 2, out)
        self.assertEqual(out[2], "DRIFT wiki/topics/sklad.md: od HEAD~1 sa zmenilo b.new")
        self.assertIn("NEOVERENÉ wiki/topics/sklad.md [sluzba]: vzoru `*.new` v repe nič nezodpovedá", out[3])

    def test_missing_or_unreadable_clone_does_not_stop_the_others(self):
        self.set_repos("[sluzba]")
        self.make_clone("sluzba")
        other = self.commit("sluzba", "a.py", "1\n")
        self.topic('[{paths: [src/a.py], verified_at: "%s"}, {repo: sluzba, paths: [a.py], verified_at: "%s"}]'
                   % (self.app, other))
        self.assertEqual(self.drift()[0], 0)
        os.rename(self.path("app"), self.path("app2"))
        self.assertEqual(self.drift(), (2, ["repo sluzba @ %s" % other,
                                            "NEOVERENÉ wiki/topics/sklad.md: repo `app` tu nie je",
                                            "ok wiki/topics/sklad.md [sluzba] (od %s bez zmeny)" % other]))
        os.makedirs(self.path("app"))           # priečinok bez vlastného .git
        self.assertEqual(self.drift()[1][1],
                         "NEOVERENÉ wiki/topics/sklad.md: `app` nie je git repozitár alebo sa nedá čítať")
        if not is_root():
            os.rmdir(self.path("app"))
            os.rename(self.path("app2"), self.path("app"))
            os.chmod(self.path("sluzba"), 0)
            self.addCleanup(os.chmod, self.path("sluzba"), 0o755)
            code, out = self.drift()
            self.assertEqual((code, out[:2]), (2, ["repo app @ %s" % self.app,
                                                   "ok wiki/topics/sklad.md (od %s bez zmeny)" % self.app]))
            self.assertIn("NEOVERENÉ wiki/topics/sklad.md [sluzba]: `sluzba` nie je git repozitár alebo sa nedá čítať",
                          out[2])

    def test_clone_with_a_missing_worktree_does_not_stop_the_others(self):
        """`core.worktree` ukazuje na priečinok, ktorý nie je: git odpovie, porovnanie ciest zlyhá."""
        self.set_repos("[sluzba]")
        self.make_clone("sluzba")
        other = self.commit("sluzba", "a.py", "1\n")
        sh(["git", "config", "core.worktree", self.path("nie-je")], self.path("sluzba"))
        self.topic('[{paths: [src/a.py], verified_at: "%s"}, {repo: sluzba, paths: [a.py], verified_at: "%s"}]'
                   % (self.app, other))
        self.assertEqual(self.drift(), (2, [
            "repo app @ %s" % self.app, "ok wiki/topics/sklad.md (od %s bez zmeny)" % self.app,
            "NEOVERENÉ wiki/topics/sklad.md [sluzba]: `sluzba` nie je git repozitár alebo sa nedá čítať"]))

    def test_unused_repos_do_not_change_the_output(self):
        def outputs():
            out = []
            self.topic('{paths: [src/a.py], verified_at: "%s"}' % self.app)
            out.append(self.wiki("drift"))
            self.topic("src/a.py", "zla")
            out.append(self.wiki("drift"))
            os.rename(self.path("app"), self.path("prec"))
            out.append(self.wiki("drift"))
            os.makedirs(self.path("app"))
            out.append(self.wiki("drift"))
            os.rmdir(self.path("app"))
            os.rename(self.path("prec"), self.path("app"))
            os.remove(self.path("wiki/topics/zla.md"))
            return out
        before = outputs()
        self.assertEqual(before[2], (2, "repo `app` tu nie je; NEOVERENÉ\n"))
        self.assertEqual(before[3], (2, "`app` nie je git repozitár alebo sa nedá čítať; NEOVERENÉ\n"))
        self.set_repos('[".", sluzba]')
        self.assertEqual(outputs(), before)

    def test_explicit_repo_without_default(self):
        self.set_repos("[sluzba]", repo="null")
        self.make_clone("sluzba")
        sha = self.commit("sluzba", "a.py", "1\n")
        self.topic('{repo: sluzba, paths: [a.py], verified_at: "%s"}' % sha)
        self.topic('{paths: [a.py], verified_at: "%s"}' % sha, "bez")
        self.assertEqual(self.drift(), (2, [
            "repo sluzba @ %s" % sha,
            "NEOVERENÉ wiki/topics/bez.md: vo wiki.yaml nie je `repo`, doplň `code.repo` (povolené: `sluzba`)",
            "ok wiki/topics/sklad.md [sluzba] (od %s bez zmeny)" % sha]))

    def test_unknown_repo_beside_a_valid_one(self):
        self.topic('[{repo: nic, paths: [a.py], verified_at: "abc"}, {paths: [src/a.py], verified_at: "%s"}]' % self.app)
        code, out = self.drift()
        self.assertEqual(code, 2)
        self.assertIn("NEOVERENÉ wiki/topics/sklad.md [nic]: ", out[1])
        self.assertEqual(out[2], "ok wiki/topics/sklad.md (od %s bez zmeny)" % self.app)

    def test_duplicate_repo_is_one_line_per_topic(self):
        self.set_repos('["."]')
        self.topic('[{paths: [src/], verified_at: "%s"}, {repo: app, paths: [src/a.py], verified_at: "%s"}, '
                   '{repo: ".", paths: [wiki/], verified_at: "HEAD"}]' % (self.app, self.app))
        code, out = self.drift()
        self.assertEqual((code, len(out)), (2, 1), out)
        self.assertTrue(out[0].startswith("NEOVERENÉ wiki/topics/sklad.md: "), out)

    @unittest.skipUnless(sys.platform == "darwin", "disk, ktorý nerozlišuje veľkosť písmen")
    def test_repo_written_in_other_case_is_read(self):
        self.set_repos(repo="App")
        if not os.path.isdir(self.path("App")):
            self.skipTest("disk rozlišuje veľkosť písmen")
        self.topic('{paths: [src/a.py], verified_at: "%s"}' % self.app)
        self.assertEqual(self.drift()[0], 0)


class DotRepoTest(ReposBase):
    """`.`: repo samotného projektu."""

    def setUp(self):
        super(DotRepoTest, self).setUp()
        self.set_repos('["."]')

    def dot(self, sha, path="tools-app/export.mjs"):
        self.topic('{repo: ".", paths: [%s], verified_at: "%s"}' % (path, sha))
        code, out = self.drift()
        return code, out[-1]

    def test_ok_drift_and_change_outside_paths(self):
        first = self.commit(".", "tools-app/export.mjs", "1\n")
        self.commit(".", "tools-app/ine.mjs", "1\n")
        self.assertEqual(self.dot(first), (0, "ok wiki/topics/sklad.md [.] (od %s bez zmeny)" % first))
        self.put("tools-app/export.mjs", "rozrobené\n")         # porovnávajú sa commity
        self.assertEqual(self.dot(first)[0], 0)
        self.commit(".", "tools-app/export.mjs", "2\n")
        self.assertEqual(self.dot(first)[0], 1)

    def test_path_in_ignored_clone_is_not_in_the_repo(self):
        self.make_clone("app")
        self.commit("app", "src/a.py", "1\n")
        code, line = self.dot(self.head("."), "app/src/a.py")
        self.assertEqual(code, 2)
        self.assertIn("cesta `app/src/a.py` v repe nie je", line)

    def test_lost_commit_does_not_advise_to_update_a_clone(self):
        self.commit(".", "tools-app/export.mjs", "1\n")
        sh(["git", "checkout", "-q", "-b", "bokom"], self.root)
        side = self.commit(".", "tools-app/export.mjs", "2\n")
        sh(["git", "checkout", "-q", "-"], self.root)
        for sha in (side, "abcdef1"):
            code, line = self.dot(sha)
            self.assertEqual(code, 2, line)
            self.assertIn("NEOVERENÉ wiki/topics/sklad.md [.]: commit %s" % sha, line)
            self.assertIn("nový `verified_at`", line)
            self.assertNotIn("klon", line)

    def test_project_must_be_the_repo_root_with_a_commit(self):
        shutil.rmtree(self.path(".git"))
        want = "koreň projektu nie je koreň git repozitára s aspoň jedným commitom"
        for where in (None, self.tmp, self.root):       # bez gitu, podpriečinok väčšieho repa, repo bez commitu
            if where:
                sh(["git", "init", "-q"], where)
            if where == self.tmp:
                sh(["git", "add", "-A"], where)
                sh(["git", "-c", "user.name=T", "-c", "user.email=" + EMAIL, "commit", "-q", "-m", "x"], where)
            self.assertEqual(self.dot("HEAD"), (2, "NEOVERENÉ wiki/topics/sklad.md [.]: " + want), where)


if __name__ == "__main__":
    unittest.main()
