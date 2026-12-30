# -*- coding: utf-8 -*-
"""`wiki check` a `wiki build`: chýbajúci register, čo smie do baseline, wiki.yaml, neznáme priečinky,
rozhodnutia, `code` v hlavičke témy.

Spustenie: cd tool/tests && python3 -m unittest test_check_rules -v
"""
import os
import re
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, TOPIC_HEAD, Base, sh, snapshot  # noqa: E402

from wikitool import build, check, config, invariants, pages, query  # noqa: E402
from wikitool.pages import Page  # noqa: E402
from wikitool.util import WikiError, plural, read, write  # noqa: E402

TASK = "- {id: %s, title: x, priority: 3, status: %s, owner: it-tim, updated: 2026-01-02}\n"
NEVER = ("generated-stale", "not-canonical", "raw-dirs", "staged", "unreadable", "unscanned")


def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0


class RuleBase(Base):
    def by_code(self, code, staged=False):
        return [f for f in check.Checker(config.load(self.root), today=TODAY).run(staged=staged) if f.code == code]

    def git(self, *args):
        return sh(["git"] + list(args), self.root)

    def commit(self):
        self.build()
        self.git("add", "-A")
        res = self.git("commit", "-q", "-m", "update: x")
        self.assertEqual(res.returncode, 0, res.stdout)


class MissingRegisterTest(RuleBase):
    """Audit 0.1.10, A1: chýbajúci register a stratený archív."""

    def test_build_refuses_and_writes_nothing(self):
        self.commit()
        for name in ("tasks", "people", "glossary"):
            rel = "wiki/records/%s.yaml" % name
            text = read(self.path(rel))
            os.remove(self.path(rel))
            self.put("wiki/topics/nova-%s.md" % name, TOPIC_HEAD + "# N\n")        # inak by build nemal čo zapísať
            before = snapshot(self.root)
            code, out = self.wiki("build")
            self.assertEqual(code, 2, out)
            self.assertIn(rel, out)
            self.assertIn("git checkout HEAD -- %s" % rel, out)
            self.assertIn("`[]`", out)
            self.assertEqual(snapshot(self.root), before)
            found = [f for f in self.findings() if f.path == rel]
            self.assertEqual([f.level for f in found], ["error"], [f.render() for f in found])
            self.assertIn("git checkout HEAD -- %s" % rel, found[0].msg)
            self.assertIn("`[]`", found[0].msg)
            self.assertNotIn("spusti `wiki build`", found[0].msg)
            self.assertEqual(self.by_code("generated-stale"), [])      # prehľady sa bez registra porovnať nedajú
            # baseline ho neskryje
            self.wiki("check", "--update-baseline")
            self.assertEqual(self.wiki("check")[0], 1)
            os.remove(self.path(check.BASELINE))
            self.put(rel, text)
            self.build()

    def test_check_does_not_advise_build_that_would_refuse(self):
        """0.1.12, B-3: rada `wiki build` len vtedy, keď ju build neodmietne."""
        advice = "spusti `wiki build`"
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done") + TASK % ("A2", "todo"))
        self.commit()
        self.put("wiki/records/tasks.yaml", TASK % ("A2", "done"))
        self.assertIn(advice, " ".join(f.msg for f in self.findings()))
        archive, glossary = self.path("wiki/archive/tasks.yaml"), self.path("wiki/records/glossary.yaml")
        whole, words = read(archive), read(glossary)

        def refused():
            found = self.findings()
            code, out = self.wiki("build")
            self.assertEqual(code, 2, out)
            self.assertNotIn(advice, " ".join(f.msg for f in found))
            self.assertIn("not-canonical", [f.code for f in found if f.path == "wiki/records/tasks.yaml"])
            self.assertEqual(self.wiki("check")[0], 1)
        os.remove(archive)                                          # stratený archív
        refused()
        self.assertEqual([f.level for f in self.findings() if f.path == "wiki/archive/tasks.yaml"], ["warning"])
        write(archive, whole)
        os.remove(glossary)                                         # chýba iný živý register
        refused()
        write(glossary, words)
        self.put("wiki/records/tasks.yaml", (TASK % ("A1", "done")).replace("title: x", "title: y")
                 + TASK % ("A2", "done"))                           # A1 je v archíve s iným obsahom
        refused()
        if is_root():
            return
        self.put("wiki/records/tasks.yaml", TASK % ("A2", "done"))
        os.chmod(self.path("wiki/topics"), 0)                       # priečinok, ktorý build nevie prečítať
        self.addCleanup(os.chmod, self.path("wiki/topics"), 0o755)
        refused()

    def test_archive_that_is_not_a_file_is_an_error(self):
        """Priečinok či odkaz do prázdna na mieste archívu: build padal na chybe systému a `check` ho aj tak radil."""
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done"))
        archive = self.path("wiki/archive/tasks.yaml")
        for make, remove in ((os.mkdir, os.rmdir), (lambda path: os.symlink("nikde", path), os.remove)):
            make(archive)
            code, out = self.wiki("build")
            self.assertEqual(code, 2, out)
            self.assertIn("wiki/archive/tasks.yaml: na mieste registra nie je súbor", out)
            found = self.findings()
            self.assertEqual([(f.level, f.msg) for f in found if f.path == "wiki/archive/tasks.yaml"],
                             [("error", "na mieste registra nie je súbor")])
            self.assertNotIn("spusti `wiki build`", " ".join(f.msg for f in found))
            code, out = self.wiki("tasks", "--all")
            self.assertEqual(code, 2, out)
            code, out = self.wiki("questions", "--blocks", "A99")
            self.assertEqual(code, 2, out)
            self.assertIn("neviem overiť: register wiki/archive/tasks.yaml sa nedá načítať", out)
            code, out = self.wiki("find", "--all", "nic-take")
            self.assertRegex(out, r"nedá prečítať.*wiki/archive/tasks\.yaml")
            remove(archive)
        self.assertEqual(self.wiki("build")[0], 0)

    def test_known_copy_stays_known_when_build_would_refuse(self):
        """Rada v náleze sa mení podľa stavu, jeho kľúč v baseline nie."""
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done"))
        self.commit()
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done"))
        copy = [f for f in self.by_code("register") if "zhodná kópia" in f.msg]
        self.assertIn("spusti `wiki build`, ten ich zlúči", copy[0].msg)
        self.assertEqual(copy[0].key, "register|wiki/records/tasks.yaml|" + copy[0].msg)     # ako v 0.1.11
        os.remove(self.path("wiki/records/glossary.yaml"))
        later = [f for f in self.by_code("register") if "zhodná kópia" in f.msg]
        self.assertNotIn("spusti `wiki build`", later[0].msg)
        self.assertEqual([f.key for f in later], [f.key for f in copy])

    def test_empty_list_register_is_fine(self):
        self.put("wiki/records/glossary.yaml", "[]\n")
        self.build()
        self.assertClean()

    def test_records_folder_without_permission_is_not_missing(self):
        if is_root():
            self.skipTest("root vojde aj do priečinka bez práva")
        self.commit()
        os.chmod(self.path("wiki/records"), 0)
        self.addCleanup(os.chmod, self.path("wiki/records"), 0o755)
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("Permission denied", out)
        self.assertNotIn("git checkout", out)

    def test_lost_archive_is_a_warning(self):
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done"))
        self.commit()
        rel = "wiki/archive/tasks.yaml"
        self.assertTrue(os.path.isfile(self.path(rel)))
        self.assertClean()
        os.remove(self.path(rel))
        found = [f for f in self.findings() if f.path == rel]
        self.assertEqual([f.level for f in found], ["warning"])
        self.assertIn("git checkout HEAD -- %s" % rel, found[0].msg)
        self.git("rm", "-q", "--cached", rel)
        self.git("commit", "-q", "-m", "update: bez archívu")
        self.assertEqual([f for f in self.findings() if f.path == rel], [])

    def refused(self, rel, *args):
        before = snapshot(self.root)
        code, out = self.wiki(*args)
        self.assertEqual(code, 2, (args, out))
        self.assertIn("git checkout HEAD -- %s" % rel, out)
        self.assertIn("`[]`", out)
        self.assertEqual(snapshot(self.root), before)

    def test_build_and_id_refuse_when_archive_is_lost(self):
        """Nový archív len s dnešnou úlohou by stratu zakryl a `id` by dal staré ID druhýkrát."""
        self.put("wiki/records/tasks.yaml", TASK % ("A7", "done"))
        self.commit()
        rel = "wiki/archive/tasks.yaml"
        old = read(self.path(rel))
        os.remove(self.path(rel))
        for status in ("todo", "done"):         # aj build, ktorý by do archívu nič nezapísal
            self.put("wiki/records/tasks.yaml", TASK % ("A2", status))
            self.refused(rel, "build")
            self.refused(rel, "id", "A")
        self.assertEqual(self.wiki("id", "Q")[0], 0)        # archív otázok nikdy nebol
        self.put(rel, old)
        self.assertEqual(self.wiki("id", "A"), (0, "A8\n"))
        self.build()
        self.put(rel, "[]\n")                   # vlastník archív naozaj nechce
        self.build()
        self.assertClean()

    def test_id_q_refuses_when_archive_is_lost(self):
        rel = "wiki/archive/questions.yaml"
        self.put(rel, "[]\n")
        self.commit()
        os.remove(self.path(rel))
        self.refused(rel, "id", "Q")
        self.assertEqual(self.wiki("id", "A")[0], 0)

    def test_lost_archive_without_commit_is_as_before(self):
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done"))
        self.build()
        os.remove(self.path("wiki/archive/tasks.yaml"))
        self.assertEqual(self.wiki("id", "A"), (0, "A1\n"))
        self.build()
        shutil.rmtree(self.path(".git"))
        self.assertEqual(self.wiki("id", "A"), (0, "A1\n"))
        self.build()


class BaselineTest(RuleBase):
    """Audit 0.1.10, A5: čo smie do baseline."""

    def test_never_stored_and_counted(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[zlý](nie.md)\n")
        self.put("raw/x.pdf", "%PDF")
        code, out = self.wiki("check", "--update-baseline")
        self.assertEqual(code, 0, out)
        stored = read(self.path(check.BASELINE))
        self.assertIn("broken-link|", stored)
        for code_ in NEVER:
            self.assertNotIn(code_ + "|", stored)
        skipped = len([f for f in self.findings() if f.code in NEVER])
        self.assertGreater(skipped, 2)
        self.assertIn("%s som nezapísal" % plural(skipped, "nález", "nálezy", "nálezov"), out)
        self.assertIn("generated-stale", out)
        self.assertEqual(self.wiki("check")[0], 1)
        self.build()
        self.assertEqual(self.wiki("check")[0], 0)

    def test_nothing_skipped_says_nothing(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[zlý](nie.md)\n")
        self.build()
        self.assertNotIn("nezapísal", self.wiki("check", "--update-baseline")[1])

    def test_old_baseline_keys_do_not_hide(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        keys = [f.key for f in self.findings()]
        self.assertTrue(any(key.startswith("generated-stale|") for key in keys), keys)
        self.assertTrue(any(key.startswith("not-canonical|") for key in keys), keys)
        self.put(check.BASELINE, "\n".join(keys) + "\n")
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        self.assertIn("[generated-stale]", out)
        self.assertIn("[not-canonical]", out)


class ConfigTest(RuleBase):
    """Audit 0.1.10, A6: preklepy a neplatné hodnoty vo wiki.yaml."""

    def problems(self, text):
        base = "project: P\n"
        write(self.path("wiki/wiki.yaml"), base + text)
        return config.load(self.root).problems()

    def test_unknown_key_with_hint(self):
        out = self.problems("scan_rav: false\nallowed_domains: []\n1: x\nqqqq: 1\n")
        self.assertEqual(len(out), 4, out)
        self.assertIn("`scan_rav`", out[0])
        self.assertIn("`scan_raw`", out[0])
        self.assertIn("`allowed_email_domains`", out[1])
        self.assertNotIn("mal si na mysli", out[3])
        self.assertIn("config", self.codes("error"))

    def test_template_and_all_known_keys_are_fine(self):
        self.assertEqual(self.problems("kit: null\nkit_version: 1\nrepo: app\ncommit_email: a@example.com\nskills: true\n"
                                       "org: null\ngates: []\nallowed_email_domains: [example.com]\nscan_raw: true\n"
                                       "allow_sensitive: ['0905 123 456']\nlimits: {}\nguard: {}\n"), [])
        self.assertEqual(self.problems("commit_email: null\nallow_sensitive: null\n"), [])
        self.assertEqual(self.problems("commit_email: ''\n"), [])

    def test_values_that_would_silently_do_nothing(self):
        for text, needle in (("commit_email: 123\n", "`commit_email`"), ("commit_email: [a@x.sk]\n", "`commit_email`"),
                             ("allow_sensitive: [+421905123456]\n", "úvodzoviek"),
                             ("allow_sensitive: [2026-12-15]\n", "úvodzoviek"),
                             ("allowed_email_domains: [1]\n", "`allowed_email_domains`"),
                             ("allowed_email_domains: ['@firma.sk']\n", "napíš `firma.sk`"),
                             ("allowed_email_domains: ['*.firma.sk']\n", "napíš `firma.sk`"),
                             ("allowed_email_domains: ['.firma.sk']\n", "napíš `firma.sk`"),
                             ("allowed_email_domains: ['jana@firma.sk']\n", "`allow_sensitive`")):
            out = self.problems(text)
            self.assertEqual(len(out), 1, (text, out))
            self.assertIn(needle, out[0], text)

    def test_repo_must_not_be_a_wiki_folder(self):
        for repo in ("wiki", "raw", "outbox", "tools", "./wiki/", "raw/x", "wiki/app", "tools/wiki"):
            out = self.problems("repo: %s\n" % repo)
            self.assertEqual(len(out), 1, (repo, out))
            self.assertIsNone(config.load(self.root).repo, repo)
        for repo in ("app", "tools-app", "tools/app", "wikipedia", "src/raw"):
            self.assertEqual(self.problems("repo: %s\n" % repo), [], repo)

    def test_kit_relative_and_home(self):
        self.problems("kit: ../wiki-kit\n")
        self.assertEqual(config.load(self.root).kit, os.path.join(self.tmp, "wiki-kit"))
        self.problems("kit: ~/wiki-kit\n")
        self.assertEqual(config.load(self.root).kit, os.path.join(os.path.expanduser("~"), "wiki-kit"))
        self.problems("kit: null\n")
        self.assertIsNone(config.load(self.root).kit)


class UnknownDirTest(RuleBase):
    """Audit 0.1.10, A7: stránky mimo priečinkov wiki."""

    def test_one_warning_per_folder(self):
        self.put("wiki/poznamky/a.md", "# A\n")
        self.put("wiki/poznamky/hlbsie/b.md", "# B\n")
        self.put("wiki/meetings/c.md", "# C\n")
        self.put("wiki/volne.md", "# V\n")
        self.put("wiki/README.md", "# R\n")
        self.put("wiki/obrazky/x.txt", "x\n")
        self.build()
        found = self.by_code("unknown-dir")
        self.assertEqual([(f.level, f.path) for f in found],
                         [("warning", "wiki"), ("warning", "wiki/meetings"), ("warning", "wiki/poznamky")])
        self.assertIn("2 stránky", found[0].msg)
        self.assertIn("2 stránky", found[2].msg)
        self.assertNotIn("SCHEMA", found[0].msg)

    def test_known_folders_are_silent(self):
        for rel in ("wiki/topics/sklad/a.md", "wiki/archive/work/b.md", "wiki/templates/moj.md", "wiki/checks/c.md"):
            self.put(rel, TOPIC_HEAD + "# A\n")
        self.build()
        self.assertEqual(self.by_code("unknown-dir"), [])


class SmallThingsTest(RuleBase):
    """Audit 0.1.10, A12: drobnosti v `check` a `build`."""

    def test_mixed_keys_in_invariants(self):
        item = "- id: I-1\n  question: Q\n  must_contain: [a]\n  reviewed: 2026-01-01\n  %s: x\n"
        for keys in ("1: a\n  zly", "null: a\n  zly", "2026-01-01: a\n  1.5", "[a, b]: a\n  zly", "true: a\n  1"):
            _items, problems = invariants.parse(item % keys)
            self.assertTrue(any("neznáme pole" in p for p in problems) or "YAML" in problems[0], problems)
        for text in ("- 1\n- [a]\n- {1: 2}\n- null\n", "{1: 2}",
                     "- {id: I-1, must_contain: 5, depends: 1, question: [a]}",
                     "- {id: I-1, must_contain: {a: 1}, must_not_contain: null, reviewed: 5}"):
            self.assertTrue(invariants.parse(text)[1], text)

    def test_superseded_by_itself(self):
        self.put("wiki/decisions/D-001-a.md", "---\ntitle: A\ntype: decision\nstatus: superseded\ndate: 2026-01-01\n"
                 "superseded_by: D-001\n---\n# A\n")
        self.build()
        found = [f for f in self.findings() if f.level == "error"]
        self.assertEqual(len(found), 1, [f.render() for f in found])
        self.assertIn("samo seba", found[0].msg)

    def summary(self, bullets):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n\n## V skratke\n%s\n## Príjem\nText.\n" % bullets)
        self.build()
        return [f for f in self.findings() if f.code.startswith("shape")]

    def test_wrapped_bullets(self):
        good = "- **Beží** prvá časť\n  a pokračuje [detail](#príjem)\n" * 3
        self.assertEqual([f.render() for f in self.summary(good)], [])
        lazy = "- **Beží** prvá časť\na pokračuje [detail](#príjem)\n" * 3
        self.assertEqual([f.render() for f in self.summary(lazy)], [])
        long = "- a [d](#príjem)\n- b [d](#príjem)\n- c [d](#príjem) %s\n  %s\n" % ("slovo " * 25, "slovo " * 25)
        self.assertEqual([f.code for f in self.summary(long)], ["shape-long"])
        # odsek za prázdnym riadkom a vnorená odrážka k odrážke nepatria
        nested = "- a [d](#príjem)\n- b [d](#príjem)\n- c bez odkazu\n  - [d](#príjem)\n\n[d](#príjem)\n"
        self.assertEqual([f.code for f in self.summary(nested)], ["shape-nolink"])

    def test_catalog_href_percent_and_hash(self):
        for name in ("c#.md", "100%25.md", "a%20b.md", "50% zľava.md"):
            self.put("wiki/topics/%s" % name, TOPIC_HEAD + "# A\n")
        self.build()
        page = pages.Page(self.root, "wiki/catalog.md")
        targets = sorted(path for _t, path, _a, _p in page.link_targets())
        self.assertEqual(targets, sorted("topics/" + n for n in ("c#.md", "100%25.md", "a%20b.md", "50% zľava.md")))

    def test_clash_message_for_reopened_item(self):
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "done"))
        self.build()
        self.put("wiki/records/tasks.yaml", TASK % ("A1", "todo"))
        with self.assertRaises(WikiError) as caught:
            build.run(config.load(self.root))
        self.assertIn("zmaž", str(caught.exception))
        self.assertIn("wiki/archive/tasks.yaml", str(caught.exception))
        self.assertIn("premenuj", str(caught.exception))

    def test_unreadable_folder_is_never_empty(self):
        if is_root():
            self.skipTest("root prečíta aj priečinok bez práva")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        self.build()
        os.chmod(self.path("wiki/topics"), 0)
        self.addCleanup(os.chmod, self.path("wiki/topics"), 0o755)
        catalog = read(self.path("wiki/catalog.md"))
        with self.assertRaises(WikiError) as caught:
            pages.list_pages(config.load(self.root))
        self.assertIn("wiki/topics", str(caught.exception))
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertEqual(read(self.path("wiki/catalog.md")), catalog)
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        self.assertEqual(len(re.findall(r"\[unreadable\] wiki/topics:", out)), 1, out)
        self.assertNotIn("generated-stale", out)
        out = self.wiki("agenda", "it-tim")[1]
        self.assertIn("rozhodnutia sa nedajú prečítať (wiki/topics", out)       # zvyšok projektu v agende ostane


class HookAndBuildTest(Base):
    """Audit 0.1.10, review A8: `immutable` v hooku je jeden riadok, build s nečitateľným priečinkom nič nezmení."""

    def git(self, *args):
        return sh(["git"] + list(args), self.root)

    def test_immutable_is_one_line_in_the_hook(self):
        for name in ("a", "b"):
            self.put("raw/%s.txt" % name, "zápis\n")
        self.build()
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "-m", "update: x").returncode, 0)
        self.assertEqual(self.wiki("check", "--staged", "--quiet"), (0, ""))
        self.put("raw/a.txt", "iné\n")
        self.git("rm", "-q", "raw/b.txt")
        self.git("add", "-A")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.strip().split("\n")), 1, out)
        self.assertIn("raw/a.txt", out)
        self.assertIn("raw/b.txt", out)
        self.assertIn("neblokuje", out)
        res = self.git("commit", "-m", "update: y")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("raw/a.txt", res.stdout)

    def test_build_with_unreadable_folder_leaves_registers(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root prečíta aj priečinok bez práva")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        self.build()
        self.put("wiki/records/tasks.yaml", "- {id: A1, title: x, priority: 3, status: done, owner: it-tim, "
                 "updated: 2026-01-02}\n")
        before = snapshot(os.path.join(self.root, "wiki"))
        os.chmod(self.path("wiki/topics"), 0)
        self.addCleanup(os.chmod, self.path("wiki/topics"), 0o755)
        self.assertEqual(self.wiki("build")[0], 2)
        os.chmod(self.path("wiki/topics"), 0o755)
        self.assertEqual(snapshot(os.path.join(self.root, "wiki")), before)


DECISION = ("---\ntitle: Zálohy raz denne\ntype: decision\nstatus: %s\ndate: 2026-01-02\n%s---\n# D-001\n")


class DecisionPeopleCheckTest(Base):
    """Audit WS-R2, C3: kto rozhodnutie navrhol a kto rozhoduje."""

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


TASK_DONE = "- {id: A1, title: x, priority: 2, status: done, owner: it-tim, updated: 2026-01-05}\n"


class CheckFollowupTest(Base):
    """Audit WS-R2: zhodná kópia v archíve, chybné `code` v hlavičke témy."""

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
    """Audit WS-R2: odkaz do repa je upozornenie."""

    repo = "app"

    def test_repo_link_still_warns(self):
        os.makedirs(self.path("app/src"))
        write(self.path("app/src/a.py"), "a = 1\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n[kód](../../app/src/a.py)\n")
        self.assertIn("repo-link", self.codes())


class EmptyCodeSpecTest(Base):
    """Audit WS-R2, review: prázdne `code` hlási `check` vtedy, keď ho odmietne `drift`."""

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


if __name__ == "__main__":
    unittest.main()
