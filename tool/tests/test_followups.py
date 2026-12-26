# -*- coding: utf-8 -*-
"""Audit WS-R2: prierezové doplnky po prvom kole (prísne YAML všade, nečitateľné súbory, kto rozhoduje,
odkazy v `<…>`, kontroly v `check`, drobnosti výkonu, e-mail v init-org, dokumentácia).

Spustenie: cd tool/tests && python3 -m unittest test_followups -v
"""
import contextlib
import datetime
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, KIT, TOPIC_HEAD, Base, OrgBase, put_bytes, sh  # noqa: E402

from wikitool import check, cli, config, invariants, org, query  # noqa: E402
from wikitool.pages import Page  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402

INVARIANT = ("- id: I-001\n  question: \"Kde beží sklad?\"\n  must_contain: [cloud]\n"
             "  reviewed: 2026-01-01\n")
DECISION = ("---\ntitle: Zálohy raz denne\ntype: decision\nstatus: %s\ndate: 2026-01-02\n%s---\n# D-001\n")


# -- B9: prísne YAML (dvakrát uvedený kľúč, kotvy, hlboké vnorenie) aj mimo registrov ---------------
class StrictYamlTest(Base):
    def test_template_project_still_loads(self):
        cfg = config.load(self.root)
        self.assertEqual(cfg.project, "Test")
        self.assertEqual(cfg.problems(), [])

    def test_duplicate_key_in_wiki_yaml_is_a_clear_error(self):
        text = read(self.path("wiki/wiki.yaml"))
        write(self.path("wiki/wiki.yaml"), text + "project: Iný\n")
        with self.assertRaises(WikiError) as ctx:
            config.load(self.root)
        self.assertIn("`project`", str(ctx.exception))
        self.assertIn("dvakrát", str(ctx.exception))
        code, out = self.wiki("check")
        self.assertEqual(code, 2, out)
        self.assertIn("wiki/wiki.yaml", out)
        self.assertNotIn("Traceback", out)

    def test_anchor_and_deep_nesting_in_wiki_yaml_are_errors(self):
        text = read(self.path("wiki/wiki.yaml"))
        for extra in ("x: &a [1]\ny: *a\n", "deep: " + "[" * 5000 + "]" * 5000 + "\n"):
            write(self.path("wiki/wiki.yaml"), text + extra)
            with self.assertRaises(WikiError):
                config.load(self.root)

    def test_duplicate_key_in_page_header_is_a_frontmatter_error(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("type: topic\n", "type: topic\ntitle: Druhý\n")
                 + "# Sklad\n")
        page = Page(self.root, "wiki/topics/sklad.md")
        self.assertTrue(any("dvakrát" in p for p in page.meta_problems), page.meta_problems)
        found = [f for f in self.findings() if f.path == "wiki/topics/sklad.md"]
        self.assertIn("frontmatter", [f.code for f in found])

    def test_deep_nesting_in_page_header_is_not_a_traceback(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", "sources: " + "[" * 5000 + "]" * 5000)
                 + "# Sklad\n")
        page = Page(self.root, "wiki/topics/sklad.md")
        self.assertTrue(page.meta_problems)

    def test_duplicate_key_in_org_yaml_is_an_org_problem(self):
        layer = os.path.join(self.tmp, "org")
        self.assertEqual(self.wiki("init-org", layer, "--email", EMAIL)[0], 0)
        write(os.path.join(layer, "org.yaml"), "projects: []\nprojects: []\n")
        loaded = org.Org(layer)
        self.assertFalse(loaded.readable)
        self.assertTrue(any(rel == "org.yaml" and "dvakrát" in msg for rel, msg in loaded.problems), loaded.problems)

    def test_duplicate_key_in_invariants_and_last_audit(self):
        items, problems = invariants.parse(INVARIANT + "  question: \"Iná\"\n")
        self.assertTrue(any("dvakrát" in p for p in problems), problems)
        problems = invariants.audit_problems("date: 2026-01-01\ncommit: abc\ncommit: def\npassed: []\nfailed: []\n")
        self.assertTrue(any("dvakrát" in p for p in problems), problems)
        problems = invariants.audit_problems("date: 2026-01-01\ncommit: &c abc\nprevious_commit: *c\n"
                                             "passed: []\nfailed: []\n")
        self.assertTrue(problems)


# -- B7: nečitateľné súbory invariantov bez tracebacku -----------------------------------------------
class InvariantsUnreadableTest(Base):
    def test_invariants_not_utf8_is_a_wiki_error(self):
        put_bytes(self, invariants.INVARIANTS, b"- id: I-001\n  question: \"\xff\xfe\"\n")
        with self.assertRaises(WikiError):
            invariants.load(config.load(self.root))
        code, out = self.wiki("invariants")
        self.assertEqual(code, 2, out)
        self.assertIn(invariants.INVARIANTS, out)
        self.assertNotIn("Traceback", out)

    def test_previous_audit_is_read_once(self):
        self.put(invariants.INVARIANTS, INVARIANT)
        answers = os.path.join(self.tmp, "odpovede.yaml")
        write(answers, "I-001: \"v cloude\"\n")
        cfg = config.load(self.root)
        with mock.patch.object(invariants, "_head", return_value="abc1234"):
            invariants.grade(cfg, answers, datetime.date(2026, 1, 10))
        calls = []
        real = invariants.read

        def counting(path):
            calls.append(path)
            return real(path)
        with mock.patch.object(invariants, "read", counting):
            previous, warning = invariants._previous_commit(cfg, datetime.date(2026, 1, 11))
        self.assertEqual((previous, warning), ("abc1234", None))
        self.assertEqual(len([c for c in calls if c.endswith("last-audit.yaml")]), 1)


# -- C3: kto navrhol a kto rozhoduje ---------------------------------------------------------------
class DecisionPeopleCheckTest(Base):
    def test_unknown_person_in_decision_is_a_warning(self):
        self.put("wiki/decisions/D-001-zalohy.md",
                 DECISION % ("proposed", "proposed_by: Janka\ndecided_by: riaditeľ\n"))
        found = [f for f in self.findings() if f.code == "unknown-person"]
        self.assertEqual(sorted(f.level for f in found), ["warning", "warning"], [f.render() for f in found])
        self.assertTrue(all(f.path == "wiki/decisions/D-001-zalohy.md" for f in found))
        janka = [f for f in found if "Janka" in f.msg][0]
        self.assertIn("jana-novakova", janka.msg)      # meno či alias osoby: navrhne slug
        self.assertNotIn("unknown-person", self.codes("error"))

    def test_known_slugs_are_silent(self):
        self.put("wiki/decisions/D-001-zalohy.md",
                 DECISION % ("decided", "proposed_by: jana-novakova\ndecided_by: it-tim\n"))
        self.assertNotIn("unknown-person", self.codes())


class DecisionPeopleOrgTest(OrgBase):
    def test_org_slug_is_known(self):
        self.make_org()
        self.put("wiki/decisions/D-001-zalohy.md", DECISION % ("proposed", "decided_by: eva-mala\n"))
        self.assertNotIn("unknown-person", self.codes())

    def test_agenda_lists_open_decisions(self):
        self.make_org()
        self.put("wiki/decisions/D-001-zalohy.md", DECISION % ("proposed", "proposed_by: jana-novakova\n"
                                                                "decided_by: eva-mala\n"))
        for ident, title, status, people in (
                ("D-002-sklad", "Sklad", "proposed", "proposed_by: eva-mala\n"),
                ("D-003-hotove", "Hotové", "decided", "decided_by: eva-mala\n"),
                ("D-004-ine", "Iné", "proposed", "proposed_by: eva-mala\ndecided_by: jana-novakova\n")):
            self.put("wiki/decisions/%s.md" % ident, DECISION.replace("D-001", ident[:5]).replace(
                "Zálohy raz denne", title) % (status, people))
        code, out = self.wiki("agenda", "--today", "2026-01-10", "eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("\nRozhoduje\n", out)
        section = out.split("\nRozhoduje\n")[1].split("\n\n")[0]
        self.assertIn("D-001  Zálohy raz denne", section)
        self.assertIn("Test", section)
        self.assertIn("D-002  Sklad", section)
        self.assertIn("`proposed_by`", section.split("D-002")[1].split("\n")[0])  # kto rozhodne, nik neurčil
        for absent in ("D-003", "D-004"):
            self.assertNotIn(absent, out)
        self.assertIn("rozhoduje 2", out.strip().split("\n")[-1])
        code, out = self.wiki("agenda", "--today", "2026-01-10", "jana-novakova")
        self.assertIn("D-004", out)
        self.assertNotIn("D-001", out)


# -- odkazy v `<…>`, zátvorky v ceste, %XX -----------------------------------------------------------
class LinkTargetTest(Base):
    def links_of(self, body):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n" + body)
        return [t for t, _pos in Page(self.root, "wiki/topics/sklad.md").links()]

    def broken(self, body):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n" + body)
        return sorted(f.detail for f in self.findings() if f.code in ("broken-link", "broken-anchor"))

    def test_targets_are_parsed_like_commonmark(self):
        self.assertEqual(self.links_of("[a](<moja stránka.md>) [b](x_(y).md) [c](z.md \"titulok\") "
                                       "[d](<w (1).md#kotva>) [e](a%20b.md) [f](<p%3Cq%3E.md>) [g](h.md 'tit')\n"),
                         ["moja stránka.md", "x_(y).md", "z.md", "w (1).md#kotva", "a b.md", "p<q>.md", "h.md"])

    def test_existing_targets_with_spaces_and_parentheses_are_valid(self):
        for name in ("moja stránka.md", "x_(y).md", "a b.md", "w (1).md"):
            self.put("wiki/topics/" + name, TOPIC_HEAD + "# Kotva\n")
        body = ("[a](<moja stránka.md>) [b](x_(y).md) [c](a%20b.md) [d](<w (1).md#kotva>) [e](<w (1).md>)\n")
        self.assertEqual(self.broken(body), [])
        self.assertEqual(self.broken("[a](<chýba mi.md>)\n"), ["chýba mi.md"])
        self.assertEqual(self.broken("[a](<w (1).md#nie>)\n"), ["w (1).md#nie"])

    def test_build_links_with_spaces_pass_check(self):
        self.put("wiki/topics/moja téma.md", TOPIC_HEAD + "# Téma\n")
        self.build()
        self.assertNotIn("broken-link", self.codes())


# -- check: archív, repo, code.paths -------------------------------------------------------------------
TASK_DONE = "- {id: A1, title: x, priority: 2, status: done, owner: it-tim, updated: 2026-01-05}\n"


class CheckFollowupTest(Base):
    def test_identical_copy_in_archive_says_run_build(self):
        self.put("wiki/records/tasks.yaml", TASK_DONE)
        self.put("wiki/archive/tasks.yaml", TASK_DONE)
        found = [f for f in self.findings() if "aj v archive/" in f.msg]
        self.assertEqual(len(found), 1, [f.render() for f in self.findings()])
        self.assertIn("wiki build", found[0].msg)

    def test_different_copy_in_archive_does_not_say_build(self):
        self.put("wiki/records/tasks.yaml", TASK_DONE.replace("status: done", "status: todo"))
        self.put("wiki/archive/tasks.yaml", TASK_DONE)
        found = [f.msg for f in self.findings() if "aj v archive/" in f.msg]
        self.assertEqual(found, ["A1 je v records/ aj v archive/"])

    def test_invalid_code_spec_warns_like_drift(self):
        for spec, code in (('{paths: ["  "], verified_at: "abc1234"}', "topic-code"),
                           ('{paths: [src/], verified_at: "--all"}', "topic-code"),
                           ('{paths: [], verified_at: "abc1234"}', "frontmatter"),
                           ('{paths: src/, verified_at: "abc1234"}', "frontmatter"),
                           ('{paths: [1], verified_at: "abc1234"}', "frontmatter")):
            self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", "sources: []\ncode: " + spec)
                     + "# Sklad\n")
            found = [f for f in self.findings() if f.path == "wiki/topics/sklad.md" and f.code == code]
            self.assertTrue(found, spec)
            if code == "topic-code":
                self.assertEqual(found[0].level, "warning")
                spec_msg = query._code_spec(Page(self.root, "wiki/topics/sklad.md").meta["code"])
                self.assertIn(spec_msg, found[0].msg)
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", 'sources: []\ncode: {paths: [src/], '
                                                            'verified_at: "abc1234"}') + "# Sklad\n")
        self.assertNotIn("topic-code", self.codes())


class RepoLinkTest(Base):
    repo = "app"

    def test_repo_link_still_warns(self):
        os.makedirs(self.path("app/src"))
        write(self.path("app/src/a.py"), "a = 1\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n[kód](../../app/src/a.py)\n")
        self.assertIn("repo-link", self.codes())


# -- P5: stránky sa na citlivé údaje nečítajú druhý raz --------------------------------------------
class SensitiveReuseTest(Base):
    def test_loaded_pages_are_not_reopened(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\nkontakt: klient@banka.sk\n")
        checker = check.Checker(config.load(self.root))
        opened = []
        real = open

        def spy(path, *args, **kw):
            opened.append(str(path))
            return real(path, *args, **kw)
        with mock.patch("builtins.open", spy):
            checker.sensitive()
        self.assertNotIn(self.path("wiki/topics/sklad.md"), opened)
        found = [f for f in checker.out if f.code == "email"]
        self.assertEqual([(f.path, f.line) for f in found], [("wiki/topics/sklad.md", 10)])

    def test_unreadable_page_is_still_scanned_from_bytes(self):
        put_bytes(self, "wiki/topics/sklad.md", TOPIC_HEAD.encode("utf-8") + b"\xff klient@banka.sk\n")
        found = [f for f in self.findings() if f.code == "email"]
        self.assertEqual(len(found), 1)


# -- P5: recent nechá obmedzenie počtu na git, kde je to to isté ------------------------------------
class RecentTest(Base):
    def test_recent_with_work_asks_git_for_n_commits(self):
        for n in range(4):
            self.put("wiki/topics/t%d.md" % n, TOPIC_HEAD + "# T\n")
            self.build()
            sh(["git", "add", "-A"], self.root)
            res = sh(["git", "commit", "-q", "-m", "work: krok %d" % n], self.root)
            self.assertEqual(res.returncode, 0, res.stdout)
        seen = []
        real = query.git

        def spy(args, cwd, check=True):
            seen.append(args)
            return real(args, cwd, check=check)
        with mock.patch.object(query, "git", spy):
            out = query.recent(config.load(self.root), count=2, include_work=True)
        self.assertIn("-n", seen[0])
        self.assertEqual(len(out.split("\n")), 2, out)
        self.assertIn("work: krok 3", out)
        out = query.recent(config.load(self.root), count=2)
        self.assertNotIn("work:", out)


# -- P4: Counter v org vrstve, dvakrát uvedený slug ---------------------------------------------------
class OrgTwiceTest(OrgBase):
    def test_duplicate_slug_in_org_people_is_rejected(self):
        self.make_org()
        text = read(os.path.join(self.org, "records", "people.yaml"))
        write(os.path.join(self.org, "records", "people.yaml"),
              text + "\n- slug: eva-mala\n  kind: person\n  name: Eva Malá\n")
        loaded = org.Org(self.org)
        self.assertIn("eva-mala", loaded.rejected["people"])
        self.assertNotIn("jana-novakova", loaded.rejected["people"])


# -- init-org: e-mail ako pri init --------------------------------------------------------------------
class InitOrgEmailTest(Base):
    def test_invalid_email_is_refused_before_writing(self):
        target = os.path.join(self.tmp, "org")
        for bad in ("nie-je-email", "a@b.sk\nx: 1", "a b@c.sk"):
            code, out = self.wiki("init-org", target, "--email", bad)
            self.assertEqual(code, 2, out)
            self.assertIn("--email", out)
            self.assertNotIn("Traceback", out)
            self.assertFalse(os.path.exists(target), bad)


# -- records._comments: YAML láme riadok aj na \x85, \u2028, \u2029 ------------------------------------
class UnicodeLineBreakTest(Base):
    def test_comment_after_unicode_line_break_in_register_is_reported(self):
        for brk in ("\x85", "\u2028", "\u2029"):
            self.put("wiki/records/tasks.yaml", "- id: A1\n  title: Úloha%s# poznámka by sa stratila\n"
                     "  priority: 2\n  status: todo\n  owner: it-tim\n  updated: 2026-01-05\n" % brk)
            found = [f for f in self.findings() if f.path == "wiki/records/tasks.yaml" and "komentár" in f.msg]
            self.assertTrue(found, repr(brk))
            self.assertNotEqual(self.wiki("build")[0], 0)
            self.assertIn("poznámka", read(self.path("wiki/records/tasks.yaml")))

    def test_value_after_unicode_break_is_checked_on_the_newline_line(self):
        from wikitool import records
        # čísla riadkov ostávajú podľa `\n` (ako ich ukáže editor či grep), pozri HashCommentTest
        cut = records.cut_by_hash("a: 1\u2028b: PR #22\n")
        self.assertEqual([(line, key, kind) for line, key, _value, kind in cut], [(1, "b", "cut")])
        cut = records.cut_by_hash("a: 1\u2028# komentár na vlastnom riadku\n", comments=True)
        self.assertEqual(cut, [])


# -- dokumentácia a drobnosti -------------------------------------------------------------------------
class DocsFollowupTest(unittest.TestCase):
    def test_staged_help_mentions_index_scan(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["check", "--help"])
        self.assertIn("navyše prehľadá verziu pripravenú na commit (e-maily, telefóny) a posúdi počet súborov "
                      "pripravených na commit", " ".join(out.getvalue().split()))

    def test_readme_describes_staged_find_and_filters(self):
        readme = read(os.path.join(KIT, "README.md"))
        row = [line for line in readme.split("\n") if line.startswith("| `check` |")][0]
        self.assertIn("verziu pripravenú na commit", row)
        find_row = [line for line in readme.split("\n") if line.startswith("| `find <pojem>` |")][0]
        self.assertIn("diakritik", find_row)
        self.assertIn("všetky", find_row)
        missing = readme.split("## Čo v0.1 nemá")[1]
        self.assertNotIn("aliasy z org vrstvy vo filtroch", missing)
        self.assertIn("Rozhoduje", [line for line in readme.split("\n") if line.startswith("| `agenda <slug>` |")][0])

    def test_wiki_yaml_explains_empty_trailers(self):
        text = read(os.path.join(KIT, "template", "wiki", "wiki.yaml"))
        self.assertIn("`trailers: []`", text)

    def test_agenda_has_no_unused_os_import(self):
        self.assertNotIn("\nimport os\n", read(os.path.join(KIT, "tool", "wikitool", "agenda.py")))



# -- R2: kolo opráv po review commitu 07546ef ---------------------------------------------------------
class UnicodeBreakSublineTest(unittest.TestCase):
    """Každý kúsok riadku medzi `\x85`, `\u2028`, `\u2029` YAML číta ako samostatný riadok."""

    def cuts(self, text, **kw):
        from wikitool import records
        return [(line, key, value, kind) for line, key, value, kind in records.cut_by_hash(text, **kw)]

    def test_value_after_comment_on_earlier_subline_is_still_checked(self):
        for brk in ("\x85", "\u2028", "\u2029"):
            self.assertEqual(self.cuts("# ok%stitle: PR #22\n" % brk), [(1, "title", "PR", "cut")], repr(brk))

    def test_every_subline_is_checked(self):
        for brk in ("\x85", "\u2028", "\u2029"):
            cut = self.cuts("a: foo #1%sb: bar #2\n" % brk)
            self.assertEqual([(line, key, value) for line, key, value, _kind in cut],
                             [(1, "a", "foo"), (1, "b", "bar")], repr(brk))

    def test_line_numbers_follow_newlines(self):
        cut = self.cuts("x: 1\n# ok\u2028title: PR #22\u2029b: c #3\n")
        self.assertEqual([(line, key) for line, key, _value, _kind in cut], [(2, "title"), (2, "b")])



class StrayCommentSublineTest(Base):
    def test_two_comments_on_one_newline_line_are_reported_once(self):
        self.put("wiki/records/tasks.yaml", TASK_DONE.replace("done", "todo") + "# a\u2028# b\n")
        found = [f for f in self.findings() if "mimo hlavičky" in f.msg]
        self.assertEqual(len(found), 1, [f.render() for f in self.findings()])

class EmptyCodeSpecTest(Base):
    def test_empty_code_warns_exactly_when_drift_rejects(self):
        for spec in ("{}", "[]", '"   "'):
            self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", "sources: []\ncode: " + spec)
                     + "# Sklad\n")
            raw = Page(self.root, "wiki/topics/sklad.md").meta["code"]
            self.assertIsInstance(query._code_spec(raw), str, spec)      # drift ju odmietne (NEOVERENÉ)
            found = [f for f in self.findings() if f.path == "wiki/topics/sklad.md" and f.code == "topic-code"]
            self.assertEqual(len(found), 1, spec)
            self.assertEqual(found[0].level, "warning")
            self.assertIn(query._code_spec(raw), found[0].msg)

    def test_null_code_is_silent_like_drift(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", "sources: []\ncode:") + "# Sklad\n")
        self.assertNotIn("topic-code", self.codes())


class LinkTargetR2Test(Base):
    links_of = LinkTargetTest.links_of
    broken = LinkTargetTest.broken

    def test_percent_encoded_hash_and_colon_are_part_of_the_path(self):
        for name in ("c#.md", "a:b.md"):
            self.put("wiki/topics/" + name, TOPIC_HEAD + "# Kotva\n")
        self.assertEqual(self.broken("[C#](c%23.md) [x](a%3Ab.md) [y](c%23.md#kotva)\n"), [])
        self.assertEqual(self.broken("[x](a%3Ac.md)\n"), ["a:c.md"])
        self.assertEqual(self.broken("[y](c%23.md#nie)\n"), ["c#.md#nie"])
        self.assertEqual(self.broken("[z](d%23.md)\n"), ["d#.md"])

    def test_scheme_is_detected_before_decoding(self):
        self.assertEqual(self.broken("[w](https://example.org/a%23b) [m](mailto:x)\n"), [])

    def test_angle_target_allows_backslash_escapes(self):
        self.assertEqual(self.links_of("[a](<foo\\>bar.md>) [b](<x\\<y.md>)\n"), ["foo>bar.md", "x<y.md"])

    def test_unclosed_angle_is_not_a_plain_target(self):
        self.assertEqual(self.links_of("[a](<foo) [b](bar.md)\n"), ["bar.md"])

    def test_spaces_inside_angle_are_kept(self):
        self.assertEqual(self.links_of("[a](< x.md >)\n"), [" x.md "])

    def test_titles_with_escaped_delimiters_and_nested_parentheses(self):
        self.assertEqual(self.links_of('[a](x.md "tit \\" ulok") [b](y.md \'a\\\'b\') [c](z.md (p\\)q)) '
                                       "[d](f_((1)).md)\n"),
                         ["x.md", "y.md", "z.md", "f_((1)).md"])

    def test_pathological_lines_stay_linear(self):
        import time
        bodies = ["[" * 20000, "[a](" + "x" * 20000, "[a](x" * 5000, "[a](<" * 5000, "[a](" + "(" * 10000,
                  "[a](x \"" * 5000, "![a](x" * 5000, "[a](<" + "\\>" * 10000, "[a](x \"" + "\\\"" * 10000,
                  "[a](" + "((x)" * 5000]
        start = time.perf_counter()
        for body in bodies:
            self.links_of(body + "\n")
        self.assertLess(time.perf_counter() - start, 1.0)


class OpenDecisionsLoadTest(Base):
    def test_only_decision_pages_are_loaded(self):
        from wikitool import agenda
        self.put("wiki/decisions/D-001-zalohy.md", DECISION % ("proposed", "proposed_by: jana-novakova\n"))
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n")
        seen = []
        real = Page.__init__

        def spy(page, root, relpath):
            seen.append(relpath)
            real(page, root, relpath)
        with mock.patch.object(Page, "__init__", spy):
            found, broken = agenda._open_decisions(config.load(self.root))
        self.assertEqual([ident for ident, _meta in found], ["D-001"])
        self.assertEqual(broken, [])
        self.assertEqual(seen, ["wiki/decisions/D-001-zalohy.md"])


class ReadmeR2Test(unittest.TestCase):
    def test_agenda_row_has_comma_after_with(self):
        readme = read(os.path.join(KIT, "README.md"))
        row = [line for line in readme.split("\n") if line.startswith("| `agenda <slug>` |")][0]
        self.assertIn("(`with`), čo zháňa", row)

    def test_org_section_mentions_person_filters(self):
        readme = read(os.path.join(KIT, "README.md"))
        line = [row for row in readme.split("\n") if row.startswith("- Slug z org vrstvy platí")][0]
        self.assertIn("`wiki tasks`", line)
        self.assertIn("`wiki questions`", line)

if __name__ == "__main__":
    unittest.main()


class BlockCommentUnicodeBreakTest(unittest.TestCase):
    """Komentár za `|` po Unicode zlome riadku: nájdený, s riadkom podľa \\n, bez IndexError."""

    def test_block_comment_after_unicode_breaks(self):
        from wikitool import records
        self.assertIn((1, "a", None, "comment"),
                      records.cut_by_hash("# ok\u2028a: | # blk\n  hello\n", comments=True))
        self.assertIn((2, "y", None, "comment"), records.cut_by_hash("x: 1\ny: | # blk\n  hi\n", comments=True))
        found = records.cut_by_hash("# a\u2028# b\u2028# c\u2028x: | # blk\n  hi\n", comments=True)
        self.assertIn((1, "x", None, "comment"), found)
