# -*- coding: utf-8 -*-
"""Audit WS-B: `wiki check` (citlivé údaje, výkon, nečitateľné súbory, pravidlá),
hlavička a bloky kódu stránok.

Spustenie: cd tool/tests && python3 -m unittest test_check_pages -v
"""
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, TOPIC_HEAD, Base, assert_linear, put_bytes, set_yaml, sh  # noqa: E402

from wikitool import check, config  # noqa: E402
from wikitool.pages import Page  # noqa: E402
from wikitool.util import read, write  # noqa: E402

CLEAN = "Zápis\nkontakt: [vynechané]\n"
LEAK = "Zápis\nkontakt: klient@banka.sk\n"


# -- S1: telefón s popisom bez kubického spätného hľadania ---------------------------
class PhoneLabelTest(unittest.TestCase):
    def test_label_followed_by_many_spaces_is_fast(self):
        for text in ("phone    x", "tel.    č.    x", "mobil\t\t\t\t:    x"):
            small, large = (text.replace("    ", " " * size).replace("\t\t\t\t", "\t" * size) for size in (2500, 20000))
            self.assertIsNone(check._PHONE_LABEL.search(large))
            assert_linear(self, check._PHONE_LABEL.search, small, large, text)

    def test_existing_forms_still_match(self):
        cases = {
            "Tel.: 0903 123 456": "0903 123 456",
            "tel. č. 0903 123 456": "0903 123 456",
            "Telefón: +421 903 123 456": "+421 903 123 456",
            "Mobil +421 903 123 456": "+421 903 123 456",
            "mobilný 0903/123 456": "0903/123 456",
            "phone number = 0903 123 456": "0903 123 456",
            "phone no: 0903-123-456": "0903-123-456",
            "mob c. 0903 123 456": "0903 123 456",
            "tel : 0903 123 456": "0903 123 456",
        }
        for text, number in cases.items():
            match = check._PHONE_LABEL.search(text)
            self.assertIsNotNone(match, text)
            self.assertEqual(match.group(1), number, text)

    def test_label_does_not_reach_digits_on_a_later_line(self):
        self.assertIsNone(check._PHONE_LABEL.search("Telefón:\n\n\n0903 123 456"))


# -- P1: kotvy iných stránok bez kvadratického realpath ------------------------------
class AnchorLookupTest(Base):
    def test_realpath_is_not_quadratic_in_pages(self):
        count = 60
        for n in range(count):
            self.put("wiki/topics/t%02d.md" % n, TOPIC_HEAD + "# T\n\n## Časť\n[ďalšia](t%02d.md#časť)\n"
                     % ((n + 1) % count))
        self.build()
        cfg = config.load(self.root)
        real = os.path.realpath
        calls = []

        def counting(path):
            calls.append(path)
            return real(path)

        with mock.patch.object(check.os.path, "realpath", side_effect=counting):
            found = check.Checker(cfg, today=TODAY).run()
        self.assertEqual([f.render() for f in found if f.code == "broken-anchor"], [])
        self.assertLess(len(calls), count * 10, "realpath sa volá %d-krát" % len(calls))

    def test_missing_anchor_on_other_page_is_still_found(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[b](b.md#nie-je)\n")
        self.put("wiki/topics/b.md", TOPIC_HEAD + "# B\n")
        self.put("wiki/records/tasks.yaml", "- {id: A1, title: x, priority: 3, status: todo, owner: it-tim, "
                 "updated: 2026-01-02, links: ['topics/b.md#ani-tato']}\n")
        self.build()
        msgs = [f.render() for f in self.findings()]
        self.assertTrue([m for m in msgs if "kotva `#nie-je` v `b.md` nie je" in m], msgs)
        self.assertTrue([m for m in msgs if "kotva `#ani-tato` na stránke nie je" in m], msgs)


# -- B8: hlavička a bloky kódu -----------------------------------------------------
class FrontmatterFenceTest(Base):
    def page(self, text, rel="wiki/topics/a.md"):
        self.put(rel, text)
        return Page(self.root, rel)

    def test_empty_frontmatter_is_closed(self):
        page = self.page("---\n---\n# A\n")
        self.assertTrue(page.has_frontmatter)
        self.assertEqual(page.meta, {})
        self.assertNotIn("hlavička nie je ukončená riadkom ---", page.meta_problems)
        self.assertEqual(page.body, "# A\n")

    def test_only_a_plain_dash_line_closes(self):
        for closer in ("----", "---foo", "--- x"):
            page = self.page("---\ntitle: A\n%s\n# A\n" % closer)
            self.assertFalse(page.has_frontmatter, closer)
            self.assertIn("hlavička nie je ukončená riadkom ---", page.meta_problems, closer)
        page = self.page("---\ntitle: A\n---  \n# A\n")
        self.assertTrue(page.has_frontmatter)
        self.assertEqual(page.meta, {"title": "A"})
        self.assertEqual(page.body, "# A\n")

    def test_dash_inside_value_is_not_a_closer(self):
        page = self.page("---\ntitle: A\nsummary: |\n  riadok\n  ---\n---\n# A\n")
        self.assertTrue(page.has_frontmatter)
        self.assertEqual(page.meta["summary"], "riadok\n---\n")

    def headings(self, body):
        return [h[1] for h in self.page(TOPIC_HEAD + body).headings]

    def test_shorter_fence_does_not_close_longer(self):
        self.assertEqual(self.headings("````\n```\n# kód\n````\n# Skutočný\n"), ["Skutočný"])

    def test_other_fence_char_does_not_close(self):
        self.assertEqual(self.headings("~~~\n```\n# kód\n~~~\n# Skutočný\n"), ["Skutočný"])

    def test_closer_has_no_info_string(self):
        self.assertEqual(self.headings("```python\n# kód\n```python\n# stále kód\n```\n# Skutočný\n"),
                         ["Skutočný"])

    def test_backtick_in_info_string_is_not_a_fence(self):
        self.assertEqual(self.headings("``` a`b\n# Nadpis\n"), ["Nadpis"])

    def test_longer_closer_closes(self):
        self.assertEqual(self.headings("```\n# kód\n`````\n# Skutočný\n"), ["Skutočný"])


# -- B7: nečitateľné súbory sú nález, nie traceback ---------------------------------
class UnreadableTest(Base):
    def codes_for(self, rel):
        return sorted(set(f.code for f in self.findings() if f.path == rel))

    def test_non_utf8_claude_md(self):
        self.build()
        put_bytes(self, "CLAUDE.md", b"\xff\xfe pravidl\xe1\n")
        self.assertIn("unreadable", self.codes_for("CLAUDE.md"))
        code, out = self.wiki("check")
        self.assertNotIn("Traceback", out)

    def test_non_utf8_check_files(self):
        self.build()
        for rel in ("wiki/checks/invariants.yaml", "wiki/checks/last-audit.yaml", "wiki/brief.md"):
            put_bytes(self, rel, b"\xff\xfe x\n")
            found = [f for f in self.findings() if f.path == rel]
            self.assertTrue(found, rel)
            self.assertIn("unreadable" if rel != "wiki/brief.md" else "generated-stale",
                          [f.code for f in found], rel)
            if rel != "wiki/brief.md":      # invarianty / audit sa neoverili: chyba, nie len upozornenie
                self.assertEqual([f.level for f in found if f.code == "unreadable"], ["error"], rel)
            self.assertLessEqual([f.code for f in found].count("unreadable"), 1, rel)
            os.remove(self.path(rel))
        self.build()

    def test_unreadable_baseline(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[zlý](nie.md)\n")
        self.build()
        put_bytes(self, check.BASELINE, b"\xff\xfe\n")
        self.assertEqual(check.load_baseline(config.load(self.root)), set())
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("[unreadable] %s" % check.BASELINE, out)
        self.assertIn("nie.md", out)

    def test_unreadable_kit_version(self):
        self.build()
        kit = os.path.join(self.tmp, "kit")
        os.makedirs(os.path.join(kit, "tool"))
        with open(os.path.join(kit, "tool", "VERSION"), "wb") as handle:
            handle.write(b"\xff0.9\n")
        text = read(self.path("wiki/wiki.yaml"))
        line = [x for x in text.split("\n") if x.startswith("kit:")][0]
        write(self.path("wiki/wiki.yaml"), text.replace(line, "kit: %s" % kit))
        found = [f for f in self.findings() if f.code == "unreadable"]
        self.assertTrue(found)
        self.assertEqual(found[0].level, "warning")

    def test_non_utf8_raw_is_still_scanned(self):
        self.build()
        put_bytes(self, "raw/stary.eml", "Od: Ján\nklient@banka.sk\n".encode("cp1250"))
        found = [(f.code, f.level) for f in self.findings() if f.path == "raw/stary.eml"]
        self.assertIn(("email", "error"), found)
        self.assertIn(("unreadable", "warning"), found)

    def test_unreadable_raw_file_is_an_error(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root prečíta aj súbor bez práva čítania")
        self.build()
        self.put("raw/zamknuty.txt", "klient@banka.sk\n")
        os.chmod(self.path("raw/zamknuty.txt"), 0)
        self.addCleanup(os.chmod, self.path("raw/zamknuty.txt"), 0o644)
        found = [(f.code, f.level) for f in self.findings() if f.path == "raw/zamknuty.txt"]
        self.assertEqual(found, [("unreadable", "error")])

    def test_non_utf8_page_is_reported_once(self):
        self.build()
        put_bytes(self, "wiki/topics/latin.md", "# Téma\n".encode("latin-1"))
        found = [f for f in self.findings() if f.path == "wiki/topics/latin.md" and f.level == "error"]
        self.assertEqual(len(found), 1, [f.render() for f in found])


# -- S9: povolené hodnoty bez ohľadu na veľkosť písmen ------------------------------
class AllowCaseTest(Base):
    def test_allow_sensitive_and_commit_email_ignore_case(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\nklient@banka.sk a jana@firma.example\n")
        set_yaml(self, "allow_sensitive: []", "allow_sensitive: [Klient@Banka.SK]")
        text = read(self.path("wiki/wiki.yaml"))
        line = [x for x in text.split("\n") if x.startswith("commit_email:")][0]
        write(self.path("wiki/wiki.yaml"), text.replace(line, "commit_email: Jana@Firma.example"))
        self.build()
        self.assertEqual([f.render() for f in self.findings() if f.code == "email"], [])


# -- C5: anglické nadpisy --------------------------------------------------------------
class EnglishHeadingsTest(Base):
    def body(self, summary_title, extra=""):
        filler = " ".join(["word"] * 320)
        return ("# Store\n\n## %s\n- **Intake runs.** [Detail](#intake)\n- **Output waits.** [Detail](#output)\n"
                "- **Open:** who signs. [Detail](#output)\n\n## Intake\n%s\n\n## Output\nText.\n\n"
                "## Sources\n- call\n%s" % (summary_title, filler, extra))

    def test_summary_alias_and_free_sources(self):
        for title in ("Summary", "TL;DR", "V skratke"):
            self.put("wiki/topics/store.md", TOPIC_HEAD + self.body(title))
            self.build()
            self.assertEqual([f.render() for f in self.findings()], [], title)

    def test_history_heading_in_english_warns(self):
        self.put("wiki/topics/store.md", TOPIC_HEAD + self.body("Summary", "\n## History\n- old\n"))
        self.build()
        self.assertIn("history-section", self.codes("warning"))


# -- T3: jeden kladný test na pravidlo -------------------------------------------------
class RulesTest(Base):
    def test_invariant_stale_after_decision_changed(self):
        self.put("wiki/decisions/D-001-sklad.md", "---\ntitle: Sklad\ntype: decision\nstatus: decided\n"
                 "date: 2026-01-01\nupdated: 2026-01-08\n---\n# Sklad\n")
        self.put("wiki/checks/invariants.yaml", "- id: I-01\n  question: Kde beží sklad?\n  must_contain: [cloud]\n"
                 "  depends: [D-001]\n  reviewed: 2026-01-05\n")
        self.build()
        found = [f for f in self.findings() if f.code == "invariant-stale"]
        self.assertEqual(len(found), 1, [f.render() for f in self.findings()])
        self.assertIn("I-01: D-001 sa zmenilo 2026-01-08", found[0].msg)

    def test_blocked_without_reason(self):
        self.put("wiki/records/tasks.yaml", "- {id: A1, title: x, priority: 3, status: blocked, owner: it-tim, "
                 "updated: 2026-01-02}\n")
        self.build()
        self.assertIn("blocked-without-reason", self.codes("warning"))

    def test_outbox_link(self):
        self.put("outbox/list.md", "# List\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[list](../../outbox/list.md)\n")
        self.build()
        self.assertIn("outbox-link", self.codes("warning"))

    def test_repo_link(self):
        set_yaml(self, "repo: null", "repo: app")
        self.put("app/README.md", "# App\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[readme](../../app/README.md)\n")
        self.build()
        self.assertIn("repo-link", self.codes("warning"))

    def test_page_long_and_summary_long(self):
        set_yaml(self, "limits: {}", "limits: {page_words: 20, shape_min_words: 1000}")
        head = TOPIC_HEAD.replace("summary: Ako funguje sklad a čo je rozhodnuté.",
                                  "summary: %s" % " ".join(["slovo"] * 41))
        self.put("wiki/topics/a.md", head + "# A\n%s\n" % " ".join(["slovo"] * 30))
        self.build()
        warnings = self.codes("warning")
        self.assertIn("page-long", warnings)
        self.assertIn("summary-long", warnings)

    def test_shape_order(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n\n## Úvod\nText.\n\n## V skratke\n"
                 "- a [x](#úvod)\n- b [x](#úvod)\n- c [x](#úvod)\n")
        self.build()
        self.assertIn("shape-order", self.codes("warning"))

    def test_brief_long_and_l0_long(self):
        set_yaml(self, "limits: {}", "limits: {brief_words: 5, l0_words: 10}")
        self.build()
        warnings = self.codes("warning")
        self.assertIn("brief-long", warnings)
        self.assertIn("l0-long", warnings)

    def test_duplicate_decision_id(self):
        for slug in ("a", "b"):
            self.put("wiki/decisions/D-001-%s.md" % slug, "---\ntitle: %s\ntype: decision\nstatus: decided\n"
                     "date: 2026-01-01\n---\n# %s\n" % (slug, slug))
        self.build()
        found = [f.msg for f in self.findings() if f.code == "decision-name"]
        self.assertEqual(found, ["D-001 už existuje: wiki/decisions/D-001-a.md"])

    def test_id_in_records_and_archive(self):
        self.put("wiki/records/tasks.yaml", "- {id: A1, title: x, priority: 3, status: done, owner: it-tim, "
                 "updated: 2026-01-02}\n")
        self.build()
        self.assertIn("id: A1", read(self.path("wiki/archive/tasks.yaml")))
        self.put("wiki/records/tasks.yaml", "- {id: A1, title: y, priority: 3, status: todo, owner: it-tim, "
                 "updated: 2026-01-03}\n")
        msgs = [f.msg for f in self.findings() if f.code == "register"]
        self.assertIn("A1 je v records/ aj v archive/", msgs)


# -- NS1: `--staged` kontroluje aj obsah pripravený na commit -------------------------
class StagedIndexTest(Base):
    def setUp(self):
        super(StagedIndexTest, self).setUp()
        self.build()
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "-m", "update: základ").returncode, 0)

    def git(self, *args):
        return sh(["git"] + list(args), self.root)

    def stage_then_clean(self, rel, staged, on_disk=CLEAN):
        if isinstance(staged, bytes):
            put_bytes(self, rel, staged)
        else:
            self.put(rel, staged)
        self.assertEqual(self.git("add", "--", rel).returncode, 0)
        if on_disk is None:
            os.remove(self.path(rel))
        else:
            put_bytes(self, rel, on_disk.encode("utf-8"))    # write() by starý obsah čítal ako UTF-8

    def staged_findings(self, code=None):
        found = check.Checker(config.load(self.root), today=TODAY).run(staged=True)
        return [f for f in found if code in (None, f.code)]

    def test_staged_blob_is_scanned_when_worktree_was_cleaned(self):
        self.stage_then_clean("raw/call.txt", LEAK)
        self.assertEqual(self.wiki("check")[0], 0)
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("[email] raw/call.txt:2", out)
        self.assertIn("git add", out)
        self.assertNotIn("banka.sk", out)

    def test_commit_with_cleaned_worktree_is_blocked_by_hook(self):
        self.stage_then_clean("raw/call.txt", LEAK)
        res = self.git("commit", "-m", "update: snímka")
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("email", res.stdout)
        self.assertNotEqual(self.git("show", "HEAD:raw/call.txt").returncode, 0)

    def test_staged_file_deleted_from_worktree(self):
        self.stage_then_clean("raw/účet.txt", "tel: 0903 123 456\n", on_disk=None)
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("[phone] raw/účet.txt:1", out)

    def test_wiki_page_blob_is_scanned(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\nklient@banka.sk\n")
        self.build()
        self.git("add", "-A")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\nkontakt vynechaný\n")
        self.build()
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("[email] wiki/topics/a.md", out)

    def test_partial_staging_of_clean_content_passes(self):
        self.stage_then_clean("raw/call.txt", CLEAN, on_disk=CLEAN + "ďalší čistý riadok\n")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 0, out)
        res = self.git("commit", "-m", "update: snímka")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(self.git("show", "HEAD:raw/call.txt").stdout, CLEAN)

    def test_same_address_in_index_and_worktree_reported_once(self):
        self.stage_then_clean("raw/call.txt", LEAK, on_disk=LEAK + "ďalší riadok\n")
        found = [f for f in self.staged_findings("email") if f.path == "raw/call.txt"]
        self.assertEqual(len(found), 1, [f.render() for f in found])
        self.assertNotIn("git add", found[0].msg)

    def test_staged_deletion_and_rename(self):
        self.put("raw/call.txt", LEAK)
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "--no-verify", "-m", "update: snímka").returncode, 0)
        self.assertEqual(self.wiki("check", "--update-baseline")[0], 0)
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "-m", "update: baseline").returncode, 0)
        self.assertEqual(self.wiki("check", "--staged", "--quiet")[0], 0)
        # premenovanie: nová cesta je nový kľúč (nález z disku), práve jeden
        self.git("mv", "raw/call.txt", "raw/nove.txt")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        found = self.staged_findings("email")
        self.assertEqual([f.path for f in found], ["raw/nove.txt"])
        self.git("mv", "raw/nove.txt", "raw/call.txt")
        # zmazanie: nič na skenovanie
        self.git("rm", "-q", "raw/call.txt")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 0, out)

    def test_allowlist_baseline_and_scope_apply_to_blobs(self):
        self.stage_then_clean("raw/allowed.txt", "kontakt info@example.com\n")
        set_yaml(self, "allow_sensitive: []", "allow_sensitive: [vybavene@banka.sk]")
        self.git("add", "wiki/wiki.yaml")
        self.stage_then_clean("raw/listed.txt", "kontakt vybavene@banka.sk\n")
        self.stage_then_clean("raw/scan.pdf", "kontakt klient@banka.sk\n")
        self.stage_then_clean("outbox/list.md", "kontakt klient@banka.sk\n")
        self.assertEqual([f.render() for f in self.staged_findings() if f.level == "error"], [])
        # scan_raw: false
        self.stage_then_clean("raw/call.txt", LEAK)
        self.assertTrue(self.staged_findings("email"))
        set_yaml(self, "scan_raw: true", "scan_raw: false")
        self.assertEqual(self.staged_findings("email"), [])
        set_yaml(self, "scan_raw: false", "scan_raw: true")
        # baseline: kľúč nálezu z indexu je ten istý ako z disku
        self.put("raw/call.txt", LEAK)
        self.assertEqual(self.wiki("check", "--update-baseline")[0], 0)
        self.put("raw/call.txt", CLEAN)
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 0, out)

    def test_non_utf8_blob_and_symlink(self):
        self.stage_then_clean("raw/latin.txt", b"\xff kontakt klient@banka.sk\n")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("[email] raw/latin.txt", out)
        self.git("reset", "-q", "--", "raw/latin.txt")
        os.remove(self.path("raw/latin.txt"))
        if not hasattr(os, "symlink"):
            return
        self.put("raw/call.txt", CLEAN)
        os.symlink("call.txt", self.path("raw/link.txt"))
        self.git("add", "-A")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertNotIn("Traceback", out)
        self.assertNotIn("raw/link.txt", out)
        self.assertEqual(code, 0, out)

    def test_git_failure_is_an_error_not_a_pass(self):
        shutil.move(self.path(".git"), os.path.join(self.tmp, "git-odlozeny"))
        cfg = config.load(self.root)
        found = check.Checker(cfg, today=TODAY).run(staged=True)
        self.assertIn("staged", [f.code for f in found if f.level == "error"])
        found = check.Checker(cfg, today=TODAY).run()
        self.assertNotIn("staged", [f.code for f in found])

    def test_plain_check_makes_no_staged_scan(self):
        self.stage_then_clean("raw/call.txt", LEAK)
        with mock.patch.object(check, "git", side_effect=AssertionError("git pri obyčajnom check")):
            found = check.Checker(config.load(self.root), today=TODAY).run()
        self.assertEqual([f.render() for f in found if f.level == "error"], [])
        self.assertEqual(self.wiki("check")[0], 0)


if __name__ == "__main__":
    unittest.main()
