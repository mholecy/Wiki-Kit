# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: `wiki check`: stránky, citlivé údaje, brief, nálezy recenzií.

Spustenie: cd tool/tests && python3 -m unittest test_check -v"""
import datetime
import os
import re
import shutil
import sys
import unicodedata
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, GATES, KIT, PEOPLE, TODAY, TOOL, TOPIC_HEAD, WORK_HEAD, Base, sh  # noqa: E402

from wikitool import build, check, config, hooks, scaffold  # noqa: E402
from wikitool.pages import anchor_of  # noqa: E402
from wikitool.util import Finding, read, write  # noqa: E402


class PageTest(Base):
    def long_body(self, extra=""):
        filler = " ".join(["slovo"] * 320)
        return "# Sklad\n\n%s\n\n## Príjem\n%s\n\n## Výdaj\nText.\n" % (extra, filler)

    def test_long_topic_needs_summary_section(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + self.long_body())
        self.build()
        self.assertEqual(self.codes("error"), ["shape-missing"])

    def test_good_shape_is_silent_and_bad_shape_warns(self):
        good = ("## V skratke\n- **Príjem beží** (rozhodnuté, D-001). [Detail](#príjem)\n"
                "- **Výdaj čaká** (navrhnuté). [Detail](#výdaj)\n- **Otvorené:** kto podpíše. [Detail](#výdaj)\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + self.long_body(good))
        self.build()
        self.assertEqual([f.render() for f in self.findings()], [])
        bad = ("## V skratke\n- **Príjem beží.** [Detail](#príjem)\n- Bez odkazu a veľmi dlhá odrážka " +
               "slovo " * 45 + "\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + self.long_body(bad) + "\n## História\n- staré\n\n"
                 "## 2026-01-05 aktualizácia\nZmena `’` → `’` na commite `a1b2c3d4`.\n")
        self.assertEqual(self.codes("error"), [])
        self.assertEqual(sorted(set(self.codes("warning"))),
                         ["dated-section", "hash-in-topic", "history-section", "same-sides", "shape-count",
                          "shape-long", "shape-nolink", "shape-uncovered"])

    def test_short_topic_needs_no_summary_section(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\nKrátka téma s jedným faktom.\n")
        self.build()
        self.assertClean()

    def test_anchor_of_handles_diacritics_and_markup(self):
        self.assertEqual(anchor_of("Príjem a výdaj"), "príjem-a-výdaj")
        self.assertEqual(anchor_of("Stav `build` (2. kolo)"), "stav-build-2-kolo")

    def test_frontmatter_links_and_anchors(self):
        self.put("wiki/topics/sklad.md", "# Bez hlavičky\n")
        self.put("wiki/topics/auth.md", "---\ntitle: Auth\ntype: source\nupdated: zajtra\nsources: [sources/nie.md]\n---\n"
                 "# Auth\n[zlý](nie.md) [mimo](../../../x.md) [kotva](#nie) [dobrý](sklad.md) [web](https://example.com)\n"
                 "`[v kóde](nie2.md)` [[wikilink]]\n\n```\n[v bloku](nie3.md)\n```\n[inde](../decisions/D-001-a.md#nie)\n")
        self.put("wiki/topics/datum.md", "---\ntitle: D\ntype: topic\nsummary: s\nupdated: 2026-13-01\n---\n# D\n")
        self.put("wiki/decisions/D-001-a.md", "---\ntitle: A\ntype: decision\nstatus: superseded\ndate: 2026-01-01\n---\n# A\n")
        self.put("wiki/decisions/zle-meno.md", "---\ntitle: B\ntype: decision\nstatus: decided\ndate: 2026-01-01\n---\n")
        self.put("wiki/sources/2026-01-01-call.md", "---\ntitle: Call\ntype: source\ndate: 2026-01-01\nactors: [nikto]\n"
                 "raw: [raw/nie.md]\n---\n# Call\n")
        self.build()
        msgs = "\n".join(f.render() for f in self.findings())
        for needle in ("sklad.md: chýba hlavička", "`type: source` nie je z [topic | hub]", "chýba povinné pole `summary`",
                       "`updated: zajtra` nie je dátum", "datum.md: hlavička sa nedá prečítať (YAML): month must be in 1..12", "odkaz `nie.md` nikam nevedie", "vedie mimo projektu",
                       "kotva `#nie` na stránke nie je", "kotva `#nie` v `../decisions/D-001-a.md` nie je",
                       "[[…]] nikam nevedie", "musí mať `superseded_by: D-NNN`", "musí volať D-NNN-<slug>.md",
                       "`actors: nikto` nie je v people.yaml", "`raw: raw/nie.md` neexistuje",
                       "`sources: sources/nie.md` neexistuje"):
            self.assertIn(needle, msgs)
        self.assertEqual(msgs.count("datum.md"), 1)
        for absent in ("nie2.md", "nie3.md", "example.com", "sklad.md` nikam"):
            self.assertNotIn(absent, msgs)

    def test_work_header_requires_verification_fields(self):
        self.put("wiki/work/a.md", "---\ntitle: A\ntype: work\nstatus: open\nupdated: 2026-01-01\n---\n# A\n")
        self.put("wiki/work/b.md", "---\ntitle: B\ntype: work\nstatus: open\nupdated: 2026-01-01\ntasks: [X1]\n"
                 "review: {state: approved}\nverified: []\nnot_verified: []\n---\n# B\n")
        self.put("wiki/work/c.md", "---\ntitle: C\ntype: work\nstatus: closed\nupdated: 2026-01-01\n"
                 "review: {state: approved, by: externé review}\nverified: [{what: pytest 120 passed, at: abc1234}]\n"
                 "not_verified: [testy web]\n---\n# C\n")
        self.put("wiki/work/d.md", "---\ntitle: D\ntype: work\nstatus: open\nupdated: 2026-01-01\n"
                 "review: {state: approved, by: interné review kolo 2}\nverified: []\nnot_verified: []\n---\n# D\n")
        self.build()
        found = self.findings(today=datetime.date(2026, 1, 10))
        errors = sorted("%s %s" % (f.path[-4:], f.msg) for f in found if f.level == "error")
        self.assertEqual(len(errors), 5, errors)
        text = "\n".join(errors)
        for needle in ("a.md chýba povinné pole `review`", "a.md chýba povinné pole `verified`",
                       "a.md chýba povinné pole `not_verified`", "b.md `review.by` je povinné",
                       "b.md `tasks: X1`"):
            self.assertIn(needle, text)
        warnings = sorted((f.path[-4:], f.code) for f in found if f.level == "warning")
        self.assertEqual(warnings, [("d.md", "approved-unverified")])
        later = self.findings(today=datetime.date(2026, 1, 16))
        stale = sorted(f.path[-4:] for f in later if f.code == "work-stale")
        self.assertEqual(stale, ["a.md", "b.md", "d.md"])


class SensitiveTest(Base):
    def test_emails_and_phones(self):
        self.put("wiki/topics/kontakty.md", TOPIC_HEAD +
                 "# K\nPíš na jana@example.com alebo sub@mail.example.com.\n"
                 "Cudzí: klient@banka.sk\nTel.: 0903 123 456\nMobil +421 903 123 456\n"
                 "Rozpočet 12 500 000 EUR, nárast +15 % a 3 585 passed, ticket P20009448-7926.\n"
                 "Povolené: +421 2 1111 2222 a info@partner.sk\n")
        self.put("wiki/records/systems.yaml", "- {slug: crm, name: CRM, what: Evidencia, facts: ['správca: admin@crm.io']}\n")
        text = read(self.path("wiki/wiki.yaml")).replace("allow_sensitive: []", "allow_sensitive: ['+421 2 1111 2222', info@partner.sk]")
        write(self.path("wiki/wiki.yaml"), text)
        self.build()
        found = [f for f in self.findings() if f.level == "error"]
        got = sorted((f.code, f.path.split("/")[-1], f.line) for f in found)
        self.assertEqual(got, [("email", "kontakty.md", 10), ("email", "systems.yaml", 5),
                               ("phone", "kontakty.md", 11), ("phone", "kontakty.md", 12)])
        for f in found:
            self.assertNotIn("banka.sk", f.key)
            self.assertNotIn("903", f.key)

    def test_baseline_hides_known_findings_only(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[zlý](nie.md)\n")
        self.build()
        self.assertEqual(self.wiki("check")[0], 1)
        code, out = self.wiki("check", "--update-baseline")
        self.assertEqual(code, 0)
        code, out = self.wiki("check")
        self.assertEqual(code, 0, out)
        self.assertIn("známych z baseline skrytých: 1", out)
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n\nnový riadok\n[zlý](nie.md)\n[druhý](tiez-nie.md)\n")
        code, out = self.wiki("check")
        self.assertEqual(code, 1)
        self.assertIn("tiez-nie.md", out)
        self.assertNotIn("`nie.md`", out)


class V011Test(Base):
    """Doplnky po prvej skúške ingestu: termín, kto otázku zháňa, ID úloh, raw/, počet stránok."""

    def test_due_date_and_question_owner(self):
        self.put("wiki/records/tasks.yaml",
                 "- {id: P1, title: Import, gate: brana-a, priority: 1, status: todo, due: 2026-01-20,"
                 " owner: peter-kral, updated: 2026-01-12}\n"
                 "- {id: P2, title: Bez termínu, priority: 1, status: todo, owner: peter-kral, updated: 2026-01-12}\n"
                 "- {id: P3, title: Zlý termín, priority: 1, status: todo, due: čoskoro, owner: peter-kral,"
                 " updated: 2026-01-12}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [it-tim], owner: jana-novakova, question: 'Kto podpíše?', blocks: [brana-a],"
                 " status: open, raised: 2026-01-12}\n"
                 "- {id: Q-002, ask: [it-tim], owner: nikto, question: 'Kedy?', status: open, raised: 2026-01-12}\n")
        msgs = "\n".join(f.render() for f in self.findings() if f.level == "error")
        self.assertIn("P3: `due: čoskoro` nie je dátum", msgs)
        self.assertIn("Q-002: `owner: nikto` nie je v people.yaml", msgs)
        text = read(self.path("wiki/records/tasks.yaml")).replace(" due: čoskoro,", "")
        self.put("wiki/records/tasks.yaml", text)
        self.put("wiki/records/questions.yaml", read(self.path("wiki/records/questions.yaml")).replace("nikto", "peter-kral"))
        self.build()
        self.assertClean()
        brief = read(self.path("wiki/brief.md"))
        self.assertIn("- `P1` Import — čaká · vlastník peter-kral · termín 2026-01-20", brief)
        self.assertIn("(drží brana-a; zháňa jana-novakova)", brief)
        self.assertIn("| P1 | 1 | Import | peter-kral | čaká | 2026-01-20 |", read(self.path("wiki/views/tracker.md")))
        self.assertIn("zháňa jana-novakova", read(self.path("wiki/views/open-questions.md")))
        out = self.wiki("tasks", "--overdue")[1]
        self.assertIn("P1  P1  todo", out)
        self.assertIn("-- 1 úloha", out)
        out = self.wiki("questions", "--owner", "jana-novakova")[1]
        self.assertIn("Q-001", out)
        self.assertIn("-- 1 otázka", out)

    def test_next_task_id_follows_existing_style(self):
        self.put("wiki/records/tasks.yaml", "".join(
            "- {id: %s, title: x, priority: 3, status: %s, owner: it-tim, updated: 2026-01-12}\n" % pair
            for pair in (("P1", "todo"), ("P9", "done"), ("BUG-016", "todo"), ("X-2", "todo"))))
        self.build()
        self.assertEqual(self.wiki("id", "P")[1].strip(), "P10")
        self.assertEqual(self.wiki("id", "BUG")[1].strip(), "BUG-017")
        self.assertEqual(self.wiki("id", "X-")[1].strip(), "X-3")
        self.assertEqual(self.wiki("id", "T")[1].strip(), "T1")
        self.assertEqual(self.wiki("id", "7")[0], 2)

    def test_raw_snapshots_are_scanned_unless_switched_off(self):
        self.put("raw/2026-01-12-call.md", "Kontakt: obchod@firma.example, mobil +421 905 123 456\n")
        self.put("raw/2026-01-12-obrazok.png", "nie je text")
        self.build()
        found = [f for f in self.findings() if f.level == "error"]
        self.assertEqual(sorted((f.code, f.path) for f in found),
                         [("email", "raw/2026-01-12-call.md"), ("phone", "raw/2026-01-12-call.md")])
        self.assertIn("miesto v snímke označ", found[0].msg)
        text = read(self.path("wiki/wiki.yaml"))
        write(self.path("wiki/wiki.yaml"), text.replace("scan_raw: true", "scan_raw: false"))
        self.assertEqual(self.codes("error"), [])

    def test_many_files_counts_only_modified_existing_pages(self):
        for n in range(8):
            self.put("wiki/topics/t%d.md" % n, TOPIC_HEAD + "# T\n")
        self.put("wiki/decisions/D-001-a.md", "---\ntitle: A\ntype: decision\nstatus: proposed\ndate: 2026-01-01\n"
                 "proposed_by: Jana\ndecided_by: riaditeľ\n---\n# A\n")
        self.put("wiki/records/tasks.yaml",
                 "- {id: P1, title: x, priority: 3, status: todo, owner: it-tim, updated: 2026-01-12}\n")
        self.build()
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "ingest: veľa nových súborov\n\n- osem tém\n- jedno rozhodnutie"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("many-files", self.wiki("check", "--staged")[1])
        for n in range(7):
            self.put("wiki/topics/t%d.md" % n, TOPIC_HEAD + "# T\n\nten istý fakt\n")
        sh(["git", "add", "-A"], self.root)
        out = self.wiki("check", "--staged")[1]
        self.assertIn("commit mení 7 existujúcich stránok wiki (hranica 6)", out)


class ReviewTest(Base):
    """Regresné testy k nálezom nezávislej recenzie verzie 0.1.2."""

    def test_build_refuses_items_with_invalid_fields(self):
        text = ("- id: C7\n  title: Zadanie\n  priority: 1\n  status: in_progress\n  owner: jana-novakova\n"
                "  with: peter-kral\n  due: 15.12.2026\n  note: 12345\n  updated: 2026-12-15\n")
        self.put("wiki/records/tasks.yaml", text)
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), text)
        for needle in ("`with` musí byť zoznam", "`due: 15.12.2026` nie je dátum", "`note` musí byť text"):
            self.assertIn(needle, out)
        twice = ("- id: C8\n  title: x\n  priority: 1\n  status: todo\n  owner: it-tim\n  note: prvá\n"
                 "  updated: 2026-12-15\n  note: druhá\n")
        self.put("wiki/records/tasks.yaml", twice)
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("kľúč `note` je v položke dvakrát", out)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), twice)

    def test_init_with_company_email_makes_first_commit(self):
        target = os.path.join(self.tmp, "firma")
        code, out = self.wiki("init", target, "--name", 'Projekt "X": test', "--email", "jan@firma.example",
                              "--repo", "123")
        self.assertEqual(code, 0, out)
        log = sh(["git", "log", "--format=%ae %s"], target).stdout
        self.assertIn("jan@firma.example kit: založenie wiki", log)
        cfg = config.load(target)
        self.assertEqual(cfg.project, 'Projekt "X": test')
        self.assertEqual(cfg.repo, "123")
        self.assertIn("firma.example", cfg.allowed_domains)
        self.assertEqual([f.render() for f in check.Checker(cfg, today=TODAY).run()], [])

    def test_init_reports_failure_when_first_commit_fails(self):
        target = os.path.join(self.tmp, "bezmailu")
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        env.pop("GIT_AUTHOR_EMAIL", None)
        env["EMAIL"] = ""
        res = sh([sys.executable, os.path.join(TOOL, "wiki"), "init", target, "--name", "X"], self.tmp, env)
        if "prvý commit hotový" in res.stdout:
            self.skipTest("git si e-mail odvodil sám")
        self.assertNotEqual(res.returncode, 0, res.stdout)

    def test_init_copies_no_hidden_or_cache_folders(self):
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        write(os.path.join(kit, "tool", ".ruff_cache", "x"), "cache")
        write(os.path.join(kit, "tool", ".skryte"), "x")
        target = os.path.join(self.tmp, "cisty")
        scaffold.init(target, "Čistý", email=EMAIL, kit=kit)
        self.assertEqual(sorted(n for n in os.listdir(os.path.join(target, "tools", "wiki")) if n.startswith(".")), [])
        self.assertFalse(os.path.exists(os.path.join(KIT, "tool", ".ruff_cache")))

    def test_broken_config_values_are_reported_not_crashed(self):
        self.build()
        good = read(self.path("wiki/wiki.yaml"))
        write(self.path("wiki/wiki.yaml"), good.replace(GATES, "gates:\n  - id: g1\n  - nie-je-mapa\n")
              .replace("limits: {}", "limits: {page_words: \"1500\", brief_words: true, neznamy: 3}")
              .replace("repo: null", "repo: 123"))
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[x](../../123/foo)\n")
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        for needle in ("brána musí mať `id` a `title`", "limit `page_words` musí byť číslo",
                       "limit `brief_words` musí byť číslo", "neznámy limit `neznamy`"):
            self.assertIn(needle, out)
        self.assertEqual(self.wiki("build")[0], 0)
        write(self.path("wiki/wiki.yaml"), "- zoznam\n")
        self.assertEqual(self.wiki("check")[0], 2)

    def test_changed_mode_keeps_global_findings_and_unicode_paths(self):
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Pôvodný, priority: 1, status: todo, owner: it-tim, updated: 2026-01-02}\n")
        self.build()
        sh(["git", "add", "-A"], self.root)
        self.assertEqual(sh(["git", "commit", "-q", "-m", "update: základ"], self.root).returncode, 0)
        text = read(self.path("wiki/records/tasks.yaml")).replace("Pôvodný", "Zmenený")
        self.put("wiki/records/tasks.yaml", text)
        code, out = self.wiki("check", "--changed")
        self.assertEqual(code, 1, out)
        self.assertIn("generated-stale", out)
        self.build()
        self.put("wiki/topics/účtovníctvo.md", TOPIC_HEAD + "# Ú\n[zlý](nie.md)\n")
        self.build()
        code, out = self.wiki("check", "--changed")
        self.assertEqual(code, 1, out)
        self.assertIn("účtovníctvo.md:9: odkaz `nie.md` nikam nevedie", out)

    def test_many_files_counts_pages_with_unicode_names(self):
        for n in range(7):
            self.put("wiki/topics/téma%d.md" % n, TOPIC_HEAD + "# T\n")
        self.build()
        sh(["git", "add", "-A"], self.root)
        self.assertEqual(sh(["git", "commit", "-q", "-m", "update: témy"], self.root).returncode, 0)
        for n in range(7):
            self.put("wiki/topics/téma%d.md" % n, TOPIC_HEAD + "# T\n\nfakt\n")
        sh(["git", "add", "-A"], self.root)
        self.assertIn("commit mení 7 existujúcich stránok", self.wiki("check", "--staged")[1])

    def test_commit_author_unknown_is_a_problem_not_a_pass(self):
        cfg = config.load(self.root)
        self.assertEqual(cfg.commit_email, EMAIL)
        problems = hooks.check_commit_message(cfg, "update: x\n", author_email=None)
        self.assertEqual(len(problems), 1)
        self.assertIn("neviem zistiť autora", problems[0])
        self.assertEqual(hooks.check_commit_message(cfg, "update: x\n", author_email=EMAIL), [])

    def test_recent_survives_many_work_commits(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        self.build()
        sh(["git", "add", "-A"], self.root)
        sh(["git", "commit", "-q", "--no-verify", "-m", "ingest: dôležitý call\n\n- bod 1\n- bod 2"], self.root)
        for n in range(50):
            write(self.path("wiki/work/w.md"), "v%d\n" % n)
            sh(["git", "add", "-A"], self.root)
            sh(["git", "commit", "-q", "--no-verify", "-m", "work: kolo %d" % n], self.root)
        out = self.wiki("recent", "-n", "5")[1]
        self.assertIn("ingest: dôležitý call", out)
        self.assertNotIn("work:", out)

    def test_find_resolves_inflected_alias_and_ignores_shared_first_names(self):
        self.put("wiki/records/people.yaml", PEOPLE +
                 "\n- {slug: jan-dodak, kind: person, name: Ján Dodák, aliases: [Dody]}\n"
                 "\n- {slug: jan-nezbeda, kind: person, name: Ján Nezbeda}\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\nJán Nezbeda testuje UAT.\nDodymu to stačí.\n")
        self.build()
        out = self.wiki("find", "Dodyho")[1]
        self.assertIn("slug jan-dodak", out)
        self.assertIn("Dodymu to stačí", out)
        out = self.wiki("find", "Dody")[1]
        self.assertNotIn("Nezbeda testuje", out)
        out = self.wiki("find", "Ján")[1]
        self.assertIn("Nezbeda testuje", out)
        self.assertIn("name: Ján Dodák", out)

    def test_register_links_with_anchor_and_folders(self):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n## Príjem\nText.\n")
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: x, priority: 3, status: todo, owner: it-tim, updated: 2026-01-02,"
                 " links: ['topics/sklad.md#príjem', 'topics/sklad.md#nie', topics], sources: [sources/]}\n")
        self.build()
        msgs = "\n".join(f.render() for f in self.findings() if f.level == "error")
        self.assertNotIn("sklad.md#príjem", msgs)
        self.assertIn("kotva `#nie`", msgs)
        self.assertIn("`links: topics` neexistuje", msgs)
        self.assertIn("`sources: sources/` neexistuje", msgs)

    def test_dated_heading_anywhere_and_date_is_not_a_phone(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n\n## Call 2026-11-20\nNárast +1 (2026-12-14), verzia +12 2026-01-02.\n")
        self.build()
        found = self.findings()
        self.assertEqual([f.code for f in found if f.level == "error"], [])
        self.assertIn("dated-section", [f.code for f in found])

    def test_reopened_archive_item_returns_to_records(self):
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: x, priority: 3, status: done, owner: it-tim, updated: 2026-01-02}\n")
        self.build()
        path = self.path("wiki/archive/tasks.yaml")
        self.put("wiki/archive/tasks.yaml", read(path).replace("status: done", "status: in_progress"))
        self.assertIn("not-canonical", self.codes("error"))
        self.build()
        self.assertIn("id: A1", read(self.path("wiki/records/tasks.yaml")))
        self.assertNotIn("id: A1", read(path))
        self.assertClean()

    def test_brief_fits_the_budget_at_project_scale(self):
        text = read(self.path("wiki/wiki.yaml")).replace(GATES, "gates:\n" + "".join(
            "  - {id: g%d, title: \"Brána číslo %d s dlhším názvom a popisom\", status: open}\n" % (n, n)
            for n in range(4)))
        write(self.path("wiki/wiki.yaml"), text)
        self.put("wiki/records/tasks.yaml", "".join(
            "- {id: C%d, title: Pripraviť podklady a schválenie pre externú firmu bod číslo %d, gate: g2, priority: 1,"
            " status: in_progress, owner: jana-novakova, due: 2026-12-20, waiting_on: [peter-kral],"
            " blocked_by: [Q-%03d], updated: 2026-12-15}\n" % (n, n, n) for n in range(1, 15)))
        self.put("wiki/records/questions.yaml", "".join(
            "- {id: Q-%03d, ask: [peter-kral], owner: jana-novakova, question: 'Kto formálne prijíma výstupy firmy"
            " a podpisuje bránu, bod %d?', blocks: [C%d, g2], status: open, raised: 2026-12-14}\n" % (n, n, n)
            for n in range(1, 15)))
        for n in range(1, 10):
            self.put("wiki/decisions/D-%03d-navrh.md" % n, "---\ntitle: Návrh rozhodnutia číslo %d o bezpečnostnom "
                     "postupe a architektúre\ntype: decision\nstatus: proposed\ndate: 2026-12-15\n---\n# D\n" % n)
            self.put("wiki/work/vlna-%d.md" % n, (WORK_HEAD % "2026-01-05").replace("title: Práca", "title: Vlna PR %d" % n))
        self.build()
        words = build.brief_words(config.load(self.root))
        self.assertLessEqual(words, 800)
        self.assertNotIn("brief-long", self.codes())
        brief = read(self.path("wiki/brief.md"))
        self.assertIn("## Úlohy s prioritou 1 (14)", brief)
        self.assertIn("- a ďalš", brief)


class Review2Test(Base):
    """Druhé kolo nezávislej recenzie (nad verziou 0.1.3; opravy v 0.1.4)."""

    def test_find_resolves_inflected_four_letter_names(self):
        self.put("wiki/records/people.yaml", PEOPLE
                 + "\n- {slug: bela-mucs, kind: person, name: Béla Mucs, aliases: [Béla]}\n"
                 "- {slug: sara-hanniker, kind: person, name: Sára Hanniker, aliases: [Sára]}\n"
                 "- {slug: kata-vrana, kind: person, name: Kata Vrana, aliases: [Kata]}\n"
                 "- {slug: dody-sef, kind: person, name: Daniel Šéf, aliases: [Dody]}\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\nBélovi to poslala Sára.\nSo Sárou sa dohodol Dody.\n"
                 "Kate patrí sklad.\nKatalóg aj kataster sú inde.\nDodyho súhlas stačí.\n")
        self.build()
        out = self.wiki("find", "Bélovi")[1]
        self.assertIn("slug bela-mucs", out)
        self.assertIn("wiki/topics/sklad.md (1)", out)
        out = self.wiki("find", "Sáre")[1]
        self.assertIn("slug sara-hanniker", out)
        self.assertIn("wiki/topics/sklad.md (2)", out)
        out = self.wiki("find", "Kata")[1]
        self.assertIn("slug kata-vrana", out)
        self.assertIn("Kate patrí", out)
        self.assertIn("wiki/topics/sklad.md (1)", out, "katalóg a kataster nie sú tvary mena Kata")
        out = self.wiki("find", "Dodyho")[1]
        self.assertIn("slug dody-sef", out)
        self.assertIn("wiki/topics/sklad.md (2)", out)

    def test_register_paths_cannot_leave_their_folder(self):
        self.put("wiki/sources/zdroj.md", "---\ntitle: Zdroj\ntype: source\ndate: 2026-01-05\nactors: []\nraw: null\n---\n# Zdroj\n")
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Únik, priority: 1, status: todo, owner: it-tim, updated: 2026-01-05,"
                 " links: [../CLAUDE.md, topics/../wiki.yaml], sources: [sources/../wiki.yaml],"
                 " work: [work/../sources/zdroj.md]}\n"
                 "- {id: A2, title: V poriadku, priority: 1, status: todo, owner: it-tim, updated: 2026-01-05,"
                 " links: [sources/zdroj.md], sources: [sources/zdroj.md]}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [it-tim], question: 'Kam?', status: open, raised: 2026-01-05,"
                 " sources: [sources/../records/tasks.yaml]}\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD.replace("sources: []", "sources: [sources/../wiki.yaml]") + "# Sklad\n")
        self.put("wiki/sources/unik.md", "---\ntitle: Únik\ntype: source\ndate: 2026-01-05\nactors: []\n"
                 "raw: [raw/../CLAUDE.md, CLAUDE.md]\n---\n# Únik\n")
        self.build()
        broken = sorted(f.detail for f in self.findings() if f.code == "broken-ref")
        self.assertEqual(broken, ["A1 links ../CLAUDE.md", "A1 links topics/../wiki.yaml",
                                  "A1 sources sources/../wiki.yaml", "A1 work work/../sources/zdroj.md",
                                  "Q-001 sources sources/../records/tasks.yaml", "raw CLAUDE.md", "raw raw/../CLAUDE.md",
                                  "sources sources/../wiki.yaml"])

    def test_open_question_blocking_something_closed_is_reported(self):
        text = read(self.path("wiki/wiki.yaml")).replace(
            GATES, GATES + "  - {id: brana-b, title: \"Druhé nasadenie\", status: closed}\n")
        write(self.path("wiki/wiki.yaml"), text)
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Otvorená, priority: 1, status: todo, owner: it-tim, updated: 2026-01-05}\n"
                 "- {id: A2, title: Hotová, priority: 1, status: done, owner: it-tim, updated: 2026-01-05}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [it-tim], question: 'Prvá?', status: open, raised: 2026-01-05, blocks: [A1, brana-a]}\n"
                 "- {id: Q-002, ask: [it-tim], question: 'Druhá?', status: open, raised: 2026-01-05, blocks: [A2, brana-b]}\n"
                 "- {id: Q-003, ask: [it-tim], question: 'Tretia?', status: answered, raised: 2026-01-05,"
                 " answer: 'Áno.', blocks: [A2]}\n")
        self.build()
        found = sorted(f.detail for f in self.findings() if f.code == "blocks-closed")
        self.assertEqual(found, ["Q-002 A2", "Q-002 brana-b"])
        self.assertEqual(self.codes("error"), [])


class BriefGateTest(Base):
    """0.1.6, bod 3: riadok brány v brief.md ráta aj otázky, ktoré držia jej otvorené úlohy."""

    def test_gate_line_counts_direct_and_task_holding_questions_once(self):
        text = read(self.path("wiki/wiki.yaml")).replace(
            GATES, GATES + "  - {id: brana-b, title: \"Druhé nasadenie\", status: open}\n")
        write(self.path("wiki/wiki.yaml"), text)
        task = "- {id: %s, title: %s, gate: %s, priority: %d, status: %s, owner: it-tim, updated: 2026-01-05}\n"
        self.put("wiki/records/tasks.yaml", "".join(task % row for row in (
            ("T1", "Prvá", "brana-a", 1, "blocked"), ("T2", "Druhá", "brana-a", 2, "todo"),
            ("T3", "Hotová", "brana-a", 2, "done"), ("T4", "Inej brány", "brana-b", 2, "todo"))))
        q = "- {id: Q-%03d, ask: [it-tim], question: 'Otázka %d?', status: %s, raised: 2026-01-05, blocks: [%s]%s}\n"
        rows = [(1, "open", "brana-a", ""),          # priamo
                (2, "open", "T1", ""),               # cez úlohu
                (3, "open", "brana-a, T1", ""),      # aj aj: ráta sa k bráne
                (4, "open", "T1, T2", ""),           # dve úlohy jednej brány: raz
                (5, "answered", "T1", ", answer: 'Áno.'"),   # uzavretá: nie
                (6, "open", "T4", ""),               # iná brána
                (7, "open", "brana-b, T2", "")]      # priamo brana-b, cez úlohu brana-a
        self.put("wiki/records/questions.yaml", "".join(q % (n, n, st, bl, extra) for n, st, bl, extra in rows))
        self.build()
        self.assertEqual(self.codes("error"), [])
        brief = read(self.path("wiki/brief.md"))
        self.assertIn("- **brana-a** Prvé nasadenie — otvorené · otvorené úlohy 2 (s prioritou 1: 1) · "
                      "otázky, ktoré ju držia: priamo 2, cez úlohy 3\n", brief)
        self.assertIn("- **brana-b** Druhé nasadenie — otvorené · otvorené úlohy 1 (s prioritou 1: 0) · "
                      "otázky, ktoré ju držia: priamo 1, cez úlohy 1\n", brief)


class ChangedTest(Base):
    """`--changed` skryje len nález na stránke, o ktorej git vie, že sa od posledného commitu nezmenila (B-18)."""
    GOOD = TOPIC_HEAD + "# A\n"
    BAD = GOOD + "[zlý](nie.md)\n"

    def git(self, *args):
        res = sh(["git"] + list(args), self.root)
        self.assertEqual(res.returncode, 0, res.stdout)

    def commit(self):
        self.build()
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "update: základ")

    def shown(self):
        """Stránky, ktorých zlý odkaz `check --changed` ukázal."""
        lines = self.wiki("check", "--changed")[1].split("\n")
        return sorted(line.split("] ")[1].split(":")[0] for line in lines if "`nie.md` nikam nevedie" in line)

    def test_page_name_written_differently_on_disk_and_in_git(self):
        nfc = "wiki/topics/účtovníctvo.md"
        nfd = unicodedata.normalize("NFD", nfc)
        folder = unicodedata.normalize("NFD", "wiki/topics/nová téma/\"a\".md")
        for precompose in ("true", "false"):
            self.git("config", "core.precomposeunicode", precompose)
            self.put(nfd, self.GOOD)
            self.put("wiki/topics/Sklad.md", self.GOOD)
            self.commit()
            self.put(nfd, self.BAD)
            os.rename(self.path("wiki/topics/Sklad.md"), self.path("wiki/topics/sklad.md"))
            self.put("wiki/topics/sklad.md", self.BAD)
            self.put(folder, self.BAD)
            self.assertEqual(self.shown(), sorted(["wiki/topics/sklad.md", nfd, folder]), precompose)
            self.commit()
            self.assertEqual(self.shown(), [], precompose)      # nezmenená stránka ostane skrytá
            for rel in (nfd, "wiki/topics/sklad.md", folder):
                os.remove(self.path(rel))
            self.commit()

    def test_page_git_does_not_compare_is_shown(self):
        self.put("ine.md", self.GOOD)
        os.symlink("../../ine.md", self.path("wiki/topics/odkaz.md"))
        for name in ("rovnaka", "prehliadana", "vynechana"):
            self.put("wiki/topics/%s.md" % name, self.BAD if name == "rovnaka" else self.GOOD)
        self.commit()
        self.assertEqual(self.shown(), [])
        self.put("ine.md", self.BAD)
        self.git("update-index", "--assume-unchanged", "wiki/topics/prehliadana.md")
        self.put("wiki/topics/prehliadana.md", self.BAD)
        self.git("update-index", "--skip-worktree", "wiki/topics/vynechana.md")
        self.put("wiki/topics/vynechana.md", self.BAD)
        self.put(".git/info/exclude", "/wiki/topics/ignorovana.md\n")
        self.put("wiki/topics/ignorovana.md", self.BAD)
        self.put("wiki/topics/vnorene/a.md", self.BAD)
        self.git("init", "-q", "wiki/topics/vnorene")
        self.assertEqual(self.shown(), ["wiki/topics/%s.md" % name for name in (
            "ignorovana", "odkaz", "prehliadana", "vnorene/a", "vynechana")])

    def test_rename_in_the_worktree_does_not_swallow_the_next_entry(self):
        """` R RAZ.md -> nove.md` (po `git add -N`) sa čítalo ako dva záznamy a druhý začína na `R`."""
        self.put("RAZ.md", "riadok\n" * 30)
        self.put("wiki/topics/a.md", self.GOOD)
        self.commit()
        os.rename(self.path("RAZ.md"), self.path("nove.md"))
        self.git("add", "-N", "nove.md")
        self.put("wiki/topics/a.md", self.BAD)
        self.assertEqual(self.shown(), ["wiki/topics/a.md"])

    def test_twin_that_differs_only_in_case(self):
        """Kde disk veľkosť písmen rozlišuje, je to nová stránka vedľa nezmenenej; inak tá istá, zmenená."""
        self.put("wiki/topics/Dvojica.md", self.GOOD)
        self.commit()
        self.put("wiki/topics/dvojica.md", self.BAD)
        self.assertEqual([rel.lower() for rel in self.shown()], ["wiki/topics/dvojica.md"])

    def test_ignored_twin_is_not_the_unchanged_page(self):
        """`git status` o ignorovanej stránke mlčí; nezmenená je len tá druhá, ktorá sa líši veľkosťou písmen."""
        self.put("wiki/topics/Dvojica.md", self.GOOD)
        self.commit()
        self.put(".git/info/exclude", "/wiki/topics/dvojica.md\n")
        self.put("wiki/topics/dvojica.md", self.BAD)
        self.assertEqual([rel.lower() for rel in self.shown()], ["wiki/topics/dvojica.md"])

    def test_other_spelling_counts_only_for_the_same_file(self):
        self.put("wiki/topics/dvojica.md", self.BAD)
        self.commit()
        real = check.git

        def other_case(*args, **kw):
            res = real(*args, **kw)
            res.stdout = res.stdout.replace("dvojica", "Dvojica")
            return res

        def without_status(run):
            """Ignorovanú stránku `git status` nevypíše."""
            def fake(args, *rest, **kw):
                res = run(args, *rest, **kw)
                res.stdout = "" if args[0] == "status" else res.stdout
                return res
            return fake
        with mock.patch.object(check, "git", other_case):
            with mock.patch.object(os.path, "samestat", return_value=False):        # disk rozlišuje veľkosť písmen
                self.assertEqual(self.shown(), ["wiki/topics/dvojica.md"])
            with mock.patch.object(os, "lstat", side_effect=lambda path, real=os.lstat: real(
                    str(path).replace("Dvojica", "dvojica"))):                      # nerozlišuje
                self.assertEqual(self.shown(), [])
            os.rename(self.path("wiki/topics/dvojica.md"), self.path("ciel.md"))    # symlink na tú nezmenenú
            os.symlink("../../ciel.md", self.path("wiki/topics/dvojica.md"))
            with mock.patch.object(os, "lstat", side_effect=lambda path, real=os.lstat: real(
                    str(path).replace("wiki/topics/Dvojica", "ciel"))), \
                    mock.patch.object(check, "git", without_status(other_case)):
                self.assertEqual(self.shown(), ["wiki/topics/dvojica.md"])

    def test_failed_git_shows_everything(self):
        self.put("wiki/topics/a.md", self.BAD)
        self.commit()
        real = check.git
        for command in ("ls-files", "status", "rev-parse"):
            def fail(args, cwd, check=True, command=command):
                return real(["rev-parse", "--verify", "-q", "nie/je"] if args[0] == command else args, cwd, check)
            with mock.patch.object(check, "git", fail):
                self.assertEqual(self.shown(), ["wiki/topics/a.md"], command)
                self.assertIn("pozor: git status zlyhal, kontrolujem všetko", self.wiki("check", "--changed")[1])


class ControlCharactersTest(Base):
    """Riadiaci znak z wiki nesmie ovládať terminál ani zlomiť nález na dva riadky (B-19)."""

    def assertPrintable(self, out):
        self.assertTrue(out.replace("\n", "").isprintable(), ascii(out))

    def test_finding_is_one_printable_line(self):
        self.put("wiki/wiki.yaml", read(self.path("wiki/wiki.yaml")).replace("repo: null", 'repo: "wiki/\\e[31m"'))
        self.put("wiki/topics/a\x1b[31m\nb.md", TOPIC_HEAD + "# A\n[x](nie%0Aje.md)\n")
        self.build()
        code, out = self.wiki("check")
        self.assertPrintable(out)
        self.assertIn("CHYBA [config] wiki/wiki.yaml: `repo: wiki/\\x1b[31m` je priečinok", out)
        self.assertIn("CHYBA [broken-link] wiki/topics/a\\x1b[31m\\nb.md:9: odkaz `nie\\nje.md` nikam nevedie", out)

    def test_quiet_summary_is_one_printable_line(self):
        self.put("raw/a\x1b[31mb.txt", "x\n")
        self.build()
        for args in (["add", "-A"], ["commit", "-q", "--no-verify", "-m", "x"]):
            self.assertEqual(sh(["git"] + args, self.root).returncode, 0)
        self.put("raw/a\x1b[31mb.txt", "y\n")
        sh(["git", "add", "-A"], self.root)
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertPrintable(out)
        self.assertIn("(raw/a\\x1b[31mb.txt)", out)

    def test_baseline_hides_a_finding_with_a_line_break(self):
        """Kľúč nálezu je jeden riadok súboru: odkaz s `%0A` či `%0D` sa zapísal na dva a neskryl sa nikdy (B-21)."""
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[x](nie%0Aje.md) [y](nie%0Dje.md) [z](nie%0D%0Aje.md)\n")
        self.build()
        self.assertEqual(self.wiki("check")[1].count("[broken-link]"), 3)
        self.wiki("check", "--update-baseline")
        lines = [line for line in read(self.path(check.BASELINE)).split("\n") if line and line[0] != "#"]
        self.assertEqual([line.split("|")[0] for line in lines], ["broken-link"] * 3, lines)
        code, out = self.wiki("check")
        self.assertEqual((code, out.count("[broken-link]")), (0, 0), out)

    def test_baseline_does_not_mix_a_line_break_with_a_backslash(self):
        for known, new in (("nie%0Aje.md", "nie%5Cnje.md"), ("nie%5Cnje.md", "nie%0Aje.md"),
                           ("a%0Ab%5Cnc.md", "a%0Ab%0Ac.md")):
            self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[x](%s)\n" % known)
            self.build()
            self.wiki("check", "--update-baseline")
            self.assertEqual(self.wiki("check")[0], 0, known)
            self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[x](%s)\n" % new)
            self.assertEqual(self.wiki("check")[0], 1, (known, new))

    def test_keys_of_different_findings_differ(self):
        found = [Finding("error", "email", path, "", detail=detail) for path, detail in (
            ("raw/a\nb.txt", "x"), ("raw/a\\nb.txt", "x"), ("|raw/a\nb.txt", "x"), ("|raw/a\\nb.txt", "x"),
            ("raw/a\rb.txt", "x"), ("raw/a", "\0"), ("raw/a", "%00"), ("raw/a", "\\x00"))]
        keys = [f.key for f in found]
        self.assertEqual(len(set(keys)), len(keys), keys)
        self.assertTrue(all(key.split("|")[0] == "email" and not re.search("[\0\r\n]", key) for key in keys), keys)
        self.assertEqual(keys[1], "email|raw/a\\nb.txt|x")       # bežný kľúč ostáva ako v starších baseline


if __name__ == "__main__":
    unittest.main(verbosity=1)
