# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: registre a generované súbory: `wiki build`, tvar položiek, mriežky, archív.

Spustenie: cd tool/tests && python3 -m unittest test_records -v"""
import datetime
import os
import re
import shutil
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import KIT, PEOPLE, TASK, TOOL, TOPIC_HEAD, WORK_HEAD, Base, run_split, sh, yaml  # noqa: E402

from wikitool import build, check, config, records, scaffold  # noqa: E402
from wikitool.util import read, write  # noqa: E402


class RegisterTest(Base):
    def test_build_makes_canonical_form_and_is_idempotent(self):
        self.put("wiki/records/tasks.yaml",
                 "# Úlohy\n- status: todo\n  title: Druhá\n  id: B10\n  owner: peter-kral\n  priority: 2\n"
                 "  updated: 2026-01-05\n- id: B2\n  owner: jana-novakova\n  with: [peter-kral]\n"
                 "  title: \"Prvá: s dvojbodkou # a mriežkou\"\n  priority: 1\n  status: in_progress\n"
                 "  gate: brana-a\n  updated: '2026-01-04'\n  note: \"riadok jeden\\nriadok dva\"\n")
        self.build()
        text = read(self.path("wiki/records/tasks.yaml"))
        self.assertTrue(text.startswith("# Úlohy\n\n- id: B2\n  title: 'Prvá: s dvojbodkou # a mriežkou'\n  gate: brana-a\n"))
        self.assertLess(text.index("id: B2"), text.index("id: B10"))
        self.assertIn("  note: |-\n    riadok jeden\n    riadok dva\n", text)
        self.assertIn("  updated: 2026-01-04\n", text)
        data = yaml.safe_load(text)
        self.assertEqual(data[0]["note"], "riadok jeden\nriadok dva")
        self.assertEqual(data[0]["updated"], datetime.date(2026, 1, 4))
        self.assertEqual(self.build().strip(), "build hotový, zmenených súborov: 0")
        self.assertClean()

    def test_every_problem_is_reported_once_and_counted(self):
        """R-1: neznáme pole bolo v registri dvakrát a kópie sa vyraďovali porovnaním vety; `tasks` hlási toľko chýb,
        koľko ich vypíše `check`, aj keď je ID v súbore trikrát."""
        row = "- {id: A1, title: x, priority: 9, status: todo, owner: it-tim, updated: 2026-01-01, farba: a, tvar: b}\n"
        for text, count in ((row, 3), (row * 3, 5)):
            self.put("wiki/records/tasks.yaml", text)
            found = [f.msg for f in self.findings() if f.code == "register"]
            self.assertEqual(len(found), count, found)
            for field in ("farba", "tvar"):
                self.assertEqual(len([msg for msg in found if "neznáme pole `%s`" % field in msg]), 1, found)
            self.assertIn("má chyby (%d)" % count, self.wiki("tasks")[1])
            code, out = self.wiki("build")
            self.assertEqual((code, out.count("neznáme pole `farba`")), (2, 1), out)

    def test_awkward_strings_survive_the_round_trip(self):
        values = ["- začína pomlčkou", "  medzery okolo  ", "'apostrof' a \"úvodzovky\"", "true", "2026-01-01",
                  "tab\tvnútri", "riadok\n\n  odsadený\nkoniec ", "#mriežka", "emoji ✓ a č š ž", "[zátvorka]", "a: b"]
        items = [{"id": "T%d" % n, "title": "x", "priority": 3, "status": "todo", "owner": "it-tim",
                  "updated": datetime.date(2026, 1, 1), "note": v} for n, v in enumerate(values)]
        text = records.canonical_text("tasks", ["# h"], items)
        back = yaml.safe_load(text)
        self.assertEqual([it["note"] for it in back], values)

    def test_closed_items_move_to_archive_and_ids_stay_known(self):
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Hotová, priority: 2, status: done, owner: it-tim, updated: 2026-01-02}\n"
                 "- {id: A2, title: Čaká, priority: 2, status: blocked, owner: it-tim, blocked_by: [A1, Q-001],"
                 " updated: 2026-01-02}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [jana-novakova], question: 'Kedy?', status: answered, raised: 2026-01-01,"
                 " answer: V marci (Jana)}\n")
        self.build()
        self.assertNotIn("id: A1", read(self.path("wiki/records/tasks.yaml")))
        self.assertIn("id: A1", read(self.path("wiki/archive/tasks.yaml")))
        self.assertIn("id: Q-001", read(self.path("wiki/archive/questions.yaml")))
        found = self.findings()
        self.assertEqual([f.code for f in found if f.level == "error"], [])
        self.assertEqual(sorted(f.detail for f in found if f.code == "blocked-by-closed"), ["A2 A1"])
        self.assertEqual(sorted(f.detail for f in found if f.code == "blocked-by-question"), ["A2 Q-001"])
        self.assertEqual(self.wiki("id", "Q")[1].strip(), "Q-002")

    def test_build_refuses_what_it_would_destroy(self):
        cases = {
            "komentár": "- id: A1\n  title: x\n  priority: 1\n  # dôležitá poznámka\n  status: todo\n  owner: it-tim\n"
                        "  updated: 2026-01-01\n",
            "neznáme pole": "- {id: A1, title: x, priority: 1, status: todo, owner: it-tim, updated: 2026-01-01,"
                            " assignee: jana}\n",
            "dvakrát": "- {id: A1, title: x, priority: 1, status: todo, owner: it-tim, updated: 2026-01-01}\n"
                       "- {id: A1, title: y, priority: 1, status: todo, owner: it-tim, updated: 2026-01-01}\n",
            "YAML": "- id: A1\n  title: [nezavretá\n",
        }
        for word, text in cases.items():
            self.put("wiki/records/tasks.yaml", text)
            code, out = self.wiki("build")
            self.assertEqual(code, 2, word)
            self.assertIn(word, out)
            self.assertEqual(read(self.path("wiki/records/tasks.yaml")), text, word)

    def test_schema_and_reference_errors_are_reported(self):
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: x, priority: 5, status: nejaky, owner: nikto, gate: brana-z, updated: zajtra,"
                 " blocked_by: [X9, 'ext: ticket 12'], links: [D-404, topics/nie.md], work: [work/nie.md]}\n"
                 "- {id: 16, title: číselné ID, priority: 1, status: todo, owner: it-tim, updated: 2026-01-01}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q1, ask: [], question: 'Čo?', status: answered, raised: 2026-01-01, blocks: [brana-a, ZZ]}\n")
        self.put("wiki/records/people.yaml", PEOPLE + "\n- {slug: Zlý Slug, kind: robot, name: X}\n")
        msgs = "\n".join(f.render() for f in self.findings() if f.level == "error")
        for needle in ("`priority: 5` nie je z", "`status: nejaky` nie je z", "`updated: zajtra` nie je dátum",
                       "`owner: nikto` nie je v people.yaml", "brána `brana-z`", "`blocked_by: X9`",
                       "rozhodnutie `D-404` neexistuje", "`links: topics/nie.md` neexistuje",
                       "`work: work/nie.md` neexistuje", "nemá textové `id`", "ID otázky musí mať tvar Q-NNN",
                       "chýba povinné pole `ask`", "musí mať `answer`", "`blocks: ZZ`", "`kind: robot` nie je z",
                       "nie je platné ID"):
            self.assertIn(needle, msgs)
        self.assertNotIn("ext: ticket 12", msgs)
        self.assertNotIn("blocks: brana-a", msgs)

    def test_stale_registers_and_views_block(self):
        self.build()
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Nová, priority: 1, status: todo, owner: it-tim, updated: 2026-01-02}\n")
        self.assertEqual(sorted(set(self.codes("error"))), ["generated-stale", "not-canonical"])
        self.build()
        self.assertClean()
        self.put("wiki/brief.md", read(self.path("wiki/brief.md")) + "ručná úprava\n")
        self.assertEqual(self.codes("error"), ["generated-stale"])


class GeneratedTest(Base):
    def fill(self):
        tasks = "".join(
            "- {id: T%d, title: Úloha %d, gate: brana-a, priority: 1, status: todo, owner: jana-novakova,"
            " waiting_on: [peter-kral], updated: 2026-01-02}\n" % (n, n) for n in range(1, 16))
        self.put("wiki/records/tasks.yaml", tasks +
                 "- {id: U1, title: Bez brány, priority: 3, status: in_progress, owner: it-tim, updated: 2026-01-02,"
                 " note: 'stav | so zvislou čiarou'}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [jana-novakova, peter-kral], question: 'Kto podpíše?', why: bez mena to stojí,"
                 " blocks: [brana-a, T1], status: open, raised: 2026-01-03}\n"
                 "- {id: Q-002, ask: [peter-kral], question: 'Aký formát?', status: open, raised: 2026-01-03}\n")
        self.put("wiki/decisions/D-001-sklad.md", "---\ntitle: Sklad beží v cloude\ntype: decision\nstatus: decided\n"
                 "date: 2026-01-01\n---\n# D-001\n")
        self.put("wiki/decisions/D-002-navrh.md", "---\ntitle: Zálohy raz denne\ntype: decision\nstatus: proposed\n"
                 "date: 2026-01-02\n---\n# D-002\n")
        self.put("wiki/decisions/D-003-stare.md", "---\ntitle: Staré\ntype: decision\nstatus: superseded\n"
                 "superseded_by: D-001\ndate: 2025-12-01\n---\n# D-003\n")
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\nKrátka téma.\n")
        self.put("wiki/work/migracia.md", WORK_HEAD % "2026-01-05")

    def test_brief_catalog_and_views_content(self):
        self.fill()
        self.build()
        self.assertClean()
        brief = read(self.path("wiki/brief.md"))
        self.assertIn("- **brana-a** Prvé nasadenie — otvorené · otvorené úlohy 15 (s prioritou 1: 15) · "
                      "otázky, ktoré ju držia: priamo 1, cez úlohy 0\n", brief)
        self.assertIn("## Úlohy s prioritou 1 (15)", brief)
        self.assertEqual(brief.count("\n- `T"), 12)
        self.assertIn("- a ďalšie 3: `wiki tasks --open --priority 1`", brief)
        self.assertIn("- `T1` Úloha 1 — čaká · vlastník jana-novakova · čaká na peter-kral", brief)
        self.assertLess(brief.index("`T2`"), brief.index("`T10`"))
        self.assertIn("- `Q-001` → jana-novakova, peter-kral: Kto podpíše? (drží brana-a, T1)", brief)
        self.assertNotIn("Q-002", brief)
        self.assertIn("- [D-002](decisions/D-002-navrh.md) Zálohy raz denne", brief)
        self.assertIn("- [migracia.md](work/migracia.md) Práca", brief)
        catalog = read(self.path("wiki/catalog.md"))
        self.assertIn("- [Sklad](topics/sklad.md) — Ako funguje sklad a čo je rozhodnuté.", catalog)
        self.assertIn("### Platné\n- [D-001](decisions/D-001-sklad.md) Sklad beží v cloude", catalog)
        self.assertIn("### Nahradené\n- D-003 → D-001", catalog)
        tracker = read(self.path("wiki/views/tracker.md"))
        self.assertIn("## brana-a — Prvé nasadenie (15)", tracker)
        self.assertIn("## Bez brány (1)", tracker)
        self.assertIn("stav \\| so zvislou čiarou", tracker)
        questions = read(self.path("wiki/views/open-questions.md"))
        self.assertIn("## peter-kral (2)", questions)
        self.assertIn("- `Q-001` Kto podpíše? (prečo: bez mena to stojí; drží brana-a, T1; od 2026-01-03)", questions)

    def test_generated_files_do_not_depend_on_date_or_git(self):
        self.fill()
        self.build()
        cfg = config.load(self.root)
        first = build.generate(cfg)
        sh(["git", "add", "-A"], self.root)
        sh(["git", "commit", "-q", "--no-verify", "-m", "update: x"], self.root)
        self.assertEqual(build.generate(config.load(self.root)), first)
        today = datetime.date.today().isoformat()
        for text in first.values():
            self.assertNotIn(today, text)
        self.assertEqual(self.codes("error", today=datetime.date(2030, 1, 1)), [])

    def test_brief_stays_within_budget_when_full(self):
        self.fill()
        self.build()
        self.assertLess(build.brief_words(config.load(self.root)), 800)
        self.assertNotIn("brief-long", self.codes())
        self.assertNotIn("l0-long", self.codes())


class HoldingQuestionsTest(Base):
    """Väzba otázka → úloha je len v poli `blocks` otázky; pri úlohe ju nástroj dopočíta."""

    def setUp(self):
        super(HoldingQuestionsTest, self).setUp()
        self.put("wiki/records/tasks.yaml",
                 "- {id: A1, title: Server, gate: brana-a, priority: 1, status: blocked, owner: it-tim, updated: 2026-01-05}\n"
                 "- {id: A2, title: Zmluva, priority: 1, status: todo, owner: it-tim, updated: 2026-01-05, blocked_by: [Q-002]}\n")
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [peter-kral], question: 'Kedy?', status: open, raised: 2026-01-05, blocks: [A1]}\n"
                 "- {id: Q-002, ask: [peter-kral], question: 'Kto?', status: open, raised: 2026-01-05, blocks: [A2]}\n"
                 "- {id: Q-003, ask: [peter-kral], question: 'Už vieme?', status: answered, answer: 'Áno.',"
                 " raised: 2026-01-05, blocks: [A1]}\n")
        self.build()

    def test_task_views_show_the_open_questions_that_hold_it(self):
        out = self.wiki("tasks", "--id", "A1")[1]
        self.assertIn("otázky: Q-001", out)
        self.assertNotIn("Q-003", out)
        self.assertIn("`A1` Server — blokované · vlastník it-tim · otázky Q-001", read(self.path("wiki/brief.md")))
        self.assertIn("otázky Q-001", read(self.path("wiki/views/tracker.md")))

    def test_question_in_blocked_by_is_reported_and_a_holding_question_is_a_reason(self):
        found = sorted((f.code, f.detail) for f in self.findings() if f.level == "warning")
        self.assertEqual(found, [("blocked-by-question", "A2 Q-002")])


class HashCommentTest(Base):
    """0.1.6, bod 1: hodnota bez úvodzoviek, ktorú YAML odrezal na ` #`, je chyba a build ju neprepíše."""

    TASK = ("# Úlohy # hlavička s mriežkou\n# druhý riadok hlavičky\n\n"
            "- id: A1\n  title: D-029 PR #22 sa dokončí\n  priority: 1\n  status: todo\n  owner: it-tim\n"
            "  updated: 2026-01-05\n")

    def cut(self):
        return [f for f in self.findings() if f.code == "hash-comment"]

    def test_truncated_register_value_is_an_error_and_build_refuses(self):
        self.put("wiki/records/tasks.yaml", self.TASK)
        found = self.cut()
        self.assertEqual([(f.level, f.path, f.line) for f in found], [("error", "wiki/records/tasks.yaml", 5)])
        self.assertIn("`title`", found[0].msg)
        self.assertIn("do úvodzoviek", found[0].msg)
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        self.assertIn("wiki/records/tasks.yaml:5", out)
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("riadok 5", out)
        self.assertIn("`title`", out)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), self.TASK)
        self.assertNotIn("Traceback", out)

    def test_truncated_values_anywhere_in_the_item(self):
        self.put("wiki/records/questions.yaml",
                 "- id: Q-001\n  ask:\n    - it-tim # a ešte niekto\n  question: Prečo\n    padá build #3 na CI?\n"
                 "  status: open\n  raised: 2026-01-05\n")
        self.put("wiki/archive/tasks.yaml",
                 "- {id: Z1, title: 'x', priority: 1, status: done, owner: it-tim, updated: 2026-01-05}\n"
                 "- id: Z2\n  title: Hotové\n  priority: 1\n  status: done # opravené\n  owner: it-tim\n"
                 "  updated: 2026-01-05\n")
        found = sorted((f.path, f.line) for f in self.cut())
        self.assertEqual(found, [("wiki/archive/tasks.yaml", 5), ("wiki/records/questions.yaml", 3),
                                 ("wiki/records/questions.yaml", 5)])
        self.assertEqual(self.wiki("build")[0], 2)

    def test_truncated_page_header_is_an_error(self):
        self.put("wiki/decisions/D-029-pr.md", "---\ntitle: D-029 PR #22 sa dokončí\ntype: decision\nstatus: decided\n"
                 "date: 2026-01-05\n---\n# D-029\n")
        self.build()
        found = self.cut()
        self.assertEqual([(f.level, f.path, f.line) for f in found], [("error", "wiki/decisions/D-029-pr.md", 2)])
        self.assertIn("`title`", found[0].msg)
        self.assertIn("do úvodzoviek", found[0].msg)

    def test_hash_that_is_not_cut_is_not_a_finding(self):
        self.put("wiki/records/tasks.yaml",
                 "# Úlohy #1 a #2\n\n- id: A1\n  title: \"D-029 PR #22 sa dokončí\"\n  priority: 1\n  status: todo\n"
                 "  owner: it-tim\n  note: |-\n    blok #3 # a ďalší\n    riadok\n  links: ['topics/a.md#kotva']\n"
                 "  updated: 2026-01-05\n- id: A2\n  title: 'PR #23'\n  priority: 2\n  status: todo\n  owner: it-tim\n"
                 "  note: >-\n    zložený # text\n  updated: 2026-01-05\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("title: Sklad", "title: \"Sklad #2\"")
                 .replace("summary: Ako", "summary: Podľa https://x.sk/a#b ako")
                 + "# A\n\n## Kotva\nText s mriežkou #22 a `# kód`.\n")
        self.put("wiki/sources/s.md", "---\ntitle: Zdroj\ntype: source\ndate: 2026-01-05\nactors: []\n"
                 "url: https://example.com/stranka#sekcia\n---\n# Zdroj\n")
        self.build()
        self.assertEqual(self.cut(), [])
        self.assertClean()
        self.assertIn("blok #3 # a ďalší", read(self.path("wiki/records/tasks.yaml")))

    def test_hash_right_after_colon_is_an_error_and_build_refuses(self):
        # Review 1, B1: `note: #22 …` YAML načíta ako prázdnu hodnotu a build by poznámku ticho zmazal.
        task = ("- id: A1\n  title: dokončiť\n  note: #22 je hotové, čaká sa na review\n  priority: 2\n"
                "  status: todo\n  owner: it-tim\n  updated: 2026-01-05\n")
        cases = {task: (3, "`note`"),
                 task.replace("  title: dokončiť\n", "  title: #22 dokončiť\n")
                     .replace("  note: #22 je hotové, čaká sa na review\n", ""): (2, "`title`"),
                 task.replace("  note: #22 je hotové, čaká sa na review\n", "  waiting_on: # doplniť neskôr\n"):
                     (3, "`waiting_on`")}
        for text, (line, key) in sorted(cases.items()):
            self.put("wiki/records/tasks.yaml", text)
            found = self.cut()
            self.assertEqual([(f.level, f.path, f.line) for f in found], [("error", "wiki/records/tasks.yaml", line)],
                             text)
            self.assertIn(key, found[0].msg)
            self.assertIn("do úvodzoviek", found[0].msg)
            code, out = self.wiki("build")
            self.assertEqual(code, 2, out)
            self.assertIn("riadok %d" % line, out)
            self.assertIn("do úvodzoviek", out)
            self.assertEqual(read(self.path("wiki/records/tasks.yaml")), text)

    def test_hash_right_after_colon_in_page_header_is_an_error(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("summary: Ako funguje sklad a čo je rozhodnuté.",
                                                        "summary: #3 je hlavná vec") + "# A\n")
        self.build()
        found = self.cut()
        self.assertEqual([(f.level, f.path, f.line) for f in found], [("error", "wiki/topics/a.md", 4)])
        self.assertIn("`summary`", found[0].msg)
        self.assertIn("do úvodzoviek", found[0].msg)

    def test_value_ending_with_bare_hash_is_an_error(self):
        # Review 1, m1: `title: PR #` YAML načíta ako `PR` a build by mriežku ticho zmazal.
        task = "- id: A1\n  title: PR #\n  priority: 2\n  status: todo\n  owner: it-tim\n  updated: 2026-01-05\n"
        for text in (task, task.replace("PR #", "dokončiť #  ")):
            self.put("wiki/records/tasks.yaml", text)
            found = self.cut()
            self.assertEqual([(f.level, f.line) for f in found], [("error", 2)], text)
            self.assertIn("`title`", found[0].msg)
            self.assertEqual(self.wiki("build")[0], 2)
            self.assertEqual(read(self.path("wiki/records/tasks.yaml")), text)
        self.put("wiki/records/tasks.yaml", "")
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("title: Sklad", "title: Sklad #") + "# A\n")
        self.build()
        self.assertEqual([(f.path, f.line) for f in self.cut()], [("wiki/topics/a.md", 2)])

    def test_comment_after_quoted_value_or_list_in_register_is_an_error(self):
        # Review 1, m3: build by komentár za `"x"` alebo za `[...]` ticho zahodil.
        task = ("- id: A1\n  title: \"PR #22\" # poznámka\n  priority: 2\n  status: todo\n  owner: it-tim\n"
                "  links: [topics/a.md] # doplniť\n  updated: 2026-01-05\n")
        self.put("wiki/records/tasks.yaml", task)
        found = self.cut()
        self.assertEqual([(f.level, f.line) for f in found], [("error", 2), ("error", 6)])
        self.assertIn("`title`", found[0].msg)
        self.assertIn("`links`", found[1].msg)
        for f in found:
            self.assertIn("komentár", f.msg)
            self.assertNotIn("končí pred", f.msg)     # nie je to odrezaná hodnota (review 1, m5: `token.plain`)
        self.assertEqual(self.wiki("build")[0], 2)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), task)

    def test_comment_after_block_indicator_in_register_is_an_error(self):
        # Pri oprave review 1, m3: komentár za `|-` build tiež ticho zahodil.
        task = ("- id: A1\n  title: dokončiť\n  note: |- # komentár\n    riadok #1\n    druhý\n  priority: 2\n"
                "  status: todo\n  owner: it-tim\n  updated: 2026-01-05\n")
        self.put("wiki/records/tasks.yaml", task)
        found = self.cut()
        self.assertEqual([(f.line, "`note`" in f.msg, "komentár" in f.msg) for f in found], [(3, True, True)])
        self.assertEqual(self.wiki("build")[0], 2)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), task)

    def test_comment_after_quoted_value_in_page_header_is_not_a_finding(self):
        # Review 1, m5: stránku nik neprepisuje, komentár za hodnotou v úvodzovkách sa nestratí.
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("title: Sklad", "title: \"PR #22\" # poznámka")
                 .replace("sources: []", "sources: [] # zatiaľ nič") + "# A\n")
        self.build()
        self.assertEqual(self.cut(), [])
        self.assertClean()

    def test_comment_after_key_with_nested_value_in_page_header_is_not_a_finding(self):
        # Review 2, N2: YAML načíta `code` aj `sources` celé, nič sa nestratilo a stránku nik neprepisuje.
        self.put("wiki/sources/x.md", "---\ntitle: Zdroj\ntype: source\ndate: 2026-01-05\nactors: []\n---\n# Zdroj\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("sources: []\n", "sources: # odkiaľ\n  - sources/x.md\n"
                                                        "code: # kód, o ktorom téma hovorí\n  paths: [tool/x.py]\n"
                                                        "  verified_at: abc1234\n") + "# A\n")
        self.build()
        self.assertEqual(self.cut(), [])
        self.assertEqual(self.codes("error"), [])

    def test_comment_after_key_with_nested_value_in_register_says_it_would_be_lost(self):
        # Review 2, N2: hodnota je celá, ale kanonický zápis by komentár zahodil; rada o úvodzovkách sem nepatrí.
        task = ("- # prvá úloha\n  id: A1\n  title: dokončiť\n  priority: 2\n  status: todo\n  owner: it-tim\n"
                "  links: # odkazy\n    - topics/a.md\n  updated: 2026-01-05\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        self.put("wiki/records/tasks.yaml", task)
        found = self.cut()
        self.assertEqual([(f.level, f.line) for f in found], [("error", 1), ("error", 7)])
        self.assertIn("`links`", found[1].msg)
        for f in found:
            self.assertIn("komentár", f.msg)
            self.assertIn("stratí", f.msg)
            self.assertIn("hlavičk", f.msg)
            self.assertIn("zmaž", f.msg)
            self.assertNotIn("úvodzov", f.msg)
            self.assertNotIn("prázdn", f.msg)
        self.assertEqual(self.wiki("build")[0], 2)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), task)

    def test_intentional_comment_in_register_gets_truthful_advice(self):
        # Review 2, N9: `priority: 2 # p` v úvodzovkách by zmenilo typ; rada musí ponúknuť aj zmazanie komentára.
        task = ("- id: A1 #prvá\n  title: dokončiť\n  priority: 2 # p\n  status: todo\n  owner: it-tim\n"
                "  updated: 2026-01-05 # dnes\n")
        self.put("wiki/records/tasks.yaml", task)
        found = self.cut()
        self.assertEqual([f.line for f in found], [1, 3, 6])
        for f in found:
            self.assertIn("komentár", f.msg)
            self.assertIn("zmaž", f.msg)
            self.assertIn("hlavičk", f.msg)
            self.assertIn("do úvodzoviek", f.msg)      # ak je text za mriežkou súčasťou hodnoty

    def test_comment_on_its_own_line_in_page_header_is_allowed(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("type: topic\n", "type: topic\n# poznámka #1 k hlavičke\n")
                 + "# A\n")
        self.build()
        self.assertEqual(self.cut(), [])

    def test_empty_list_entry_is_reported_as_empty_value(self):
        # Review 2, N8: `- #x` v zozname je prázdna položka; v hlavičke stránky nález, v registri správa o prázdnej hodnote.
        self.put("wiki/sources/x.md", "---\ntitle: Zdroj\ntype: source\ndate: 2026-01-05\nactors: []\n---\n# Zdroj\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD.replace("sources: []\n", "sources:\n  - sources/x.md\n  - #22 x\n")
                 + "# A\n")
        found = self.cut()
        self.assertEqual([(f.path, f.line) for f in found], [("wiki/topics/a.md", 8)])
        self.assertIn("začína ` #`", found[0].msg)
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
        self.put("wiki/records/tasks.yaml", "- id: A1\n  title: dokončiť\n  priority: 2\n  status: todo\n"
                 "  owner: it-tim\n  links:\n    - #A2 nová\n    - topics/a.md\n  updated: 2026-01-05\n")
        found = self.cut()
        self.assertEqual([f.line for f in found], [7])
        self.assertIn("`links` začína ` #`", found[0].msg)

    def test_value_with_other_yaml_line_break_is_still_checked(self):
        # Review 2, N8: YAML berie za koniec riadku aj `\r`, `\x85`, `\u2028`, `\u2029`; nástroj riadky delí len
        # podľa `\n` (samotné `\r` zmení na `\n` už čítanie súboru). Hodnota cez taký zlom, odrezaná na ` #`,
        # sa nesmie ticho stratiť.
        for brk, line in (("\r", 3), ("\x85", 2), ("\u2028", 2), ("\u2029", 2)):
            text = ("- id: A1\n  title: PR%s    hotové #22 x\n  priority: 2\n  status: todo\n  owner: it-tim\n"
                    "  updated: 2026-01-05\n" % brk)
            self.put("wiki/records/tasks.yaml", text)
            found = self.cut()
            self.assertEqual([(f.level, f.line) for f in found], [("error", line)], repr(brk))
            self.assertIn("`title`", found[0].msg)
            self.assertEqual(self.wiki("build")[0], 2, repr(brk))
            with open(self.path("wiki/records/tasks.yaml"), "rb") as handle:
                self.assertEqual(handle.read(), text.encode("utf-8"), repr(brk))

    def test_large_register_is_scanned_in_linear_time(self):
        # Review 2, N3: kontrola mriežky bola kvadratická (2000 položiek 2,7 s proti 0,13 s).
        # Hranica je násobok času samotného YAML scannera na tom istom texte, takže nezávisí od rýchlosti stroja:
        # lineárna kontrola trvá zhruba 2× scanner, kvadratická pri 3000 položkách vyše 8×.
        text = "# Úlohy #1\n" + "".join("- id: A%d\n  title: \"PR #%d hotové\"\n  note: 'x #1 y'\n  links: [a.md#b]\n"
                                         % (i, i) for i in range(3000))

        def best(func):
            times = []
            for _ in range(3):
                start = time.perf_counter()
                func()
                times.append(time.perf_counter() - start)
            return min(times)

        scan = best(lambda: list(yaml.scan(text, Loader=yaml.SafeLoader)))
        cut = best(lambda: records.cut_by_hash(text, comments=True))
        self.assertEqual(records.cut_by_hash(text, comments=True), [])
        self.assertLess(cut, 5 * scan, "cut_by_hash %.2f s, samotný scanner %.2f s" % (cut, scan))

    def test_broken_inputs_do_not_crash(self):
        cases = ["", "- id: A1\n  title: [nezavretá # x\n", "- title: bez id # komentár\n  priority: 1\n",
                 "- {id: A1, title: x # y}\n", "nie je zoznam # x\n"]
        for text in cases:
            self.put("wiki/records/tasks.yaml", text)
            code, out = self.wiki("check")
            self.assertNotIn("Traceback", out, text)
            self.assertIn(code, (0, 1), text)
        self.put("wiki/records/tasks.yaml", "")
        self.put("wiki/topics/a.md", "---\ntitle: [zlá # hlavička\n---\n# A\n")
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        self.assertIn("hlavička sa nedá prečítať", out)


class MissingRegister018Test(Base):
    """0.1.8, bod 4: chýbajúci register je pre `tasks` a `questions` chyba ako nenačítateľný; pri práve čítania
    správa nehovorí o UTF-8."""

    def test_missing_register_is_error_with_empty_stdout(self):
        self.build()
        for command, rel in (("tasks", "wiki/records/tasks.yaml"), ("questions", "wiki/records/questions.yaml")):
            original = read(self.path(rel))
            os.remove(self.path(rel))
            for extra in ((), ("--all",), ("--open",)):
                res = run_split(self.root, command, *extra)
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
                self.assertEqual(res.stdout, "")
                self.assertIn(rel, res.stderr)
                self.assertIn("chýba", res.stderr)
                self.assertNotIn("Traceback", res.stderr)
            self.put(rel, original)
            self.assertEqual(run_split(self.root, command).returncode, 0)

    def test_missing_archive_is_fine(self):
        self.assertFalse(os.path.exists(self.path("wiki/archive/tasks.yaml")))
        res = run_split(self.root, "tasks", "--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = run_split(self.root, "questions", "--all")
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_unreadable_register_names_permission_not_utf8(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root prečíta aj súbor bez práva čítania")
        rel = "wiki/records/questions.yaml"
        os.chmod(self.path(rel), 0)
        self.addCleanup(os.chmod, self.path(rel), 0o644)
        res = run_split(self.root, "questions")
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertIn(rel, res.stderr)
        self.assertNotIn("UTF-8", res.stderr)
        self.assertIn("Permission denied", res.stderr)
        found = [f.render() for f in self.findings() if f.path == rel]
        self.assertTrue(found)
        self.assertFalse([line for line in found if "UTF-8" in line], found)

    def test_unreadable_records_folder_names_permission_not_missing(self):
        """Recenzia 1, N5: do `wiki/records` sa nedá vojsť: ide o právo, nie o chýbajúci register."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root vojde aj do priečinka bez práva")
        os.chmod(self.path("wiki/records"), 0)
        self.addCleanup(os.chmod, self.path("wiki/records"), 0o755)
        for command in ("tasks", "questions"):
            res = run_split(self.root, command)
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertEqual(res.stdout, "")
            self.assertIn("wiki/records", res.stderr)
            self.assertNotIn("chýba", res.stderr)
            self.assertIn("Permission denied", res.stderr)

    def test_non_utf8_register_still_says_utf8(self):
        with open(self.path("wiki/records/tasks.yaml"), "wb") as handle:
            handle.write(b"\xff\xfe")
        res = run_split(self.root, "tasks")
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("UTF-8", res.stderr)


class Plural018Test(Base):
    """0.1.8, bod 5: tvar slova za číslom (1 upozornenie, 2–4 upozornenia, 0 a 5+ upozornení) z jednej funkcie."""

    def test_helper(self):
        from wikitool.util import plural
        forms = ("upozornenie", "upozornenia", "upozornení")
        self.assertEqual([plural(n, *forms) for n in (0, 1, 2, 3, 4, 5, 11, 22)],
                         ["0 upozornení", "1 upozornenie", "2 upozornenia", "3 upozornenia", "4 upozornenia",
                          "5 upozornení", "11 upozornení", "22 upozornení"])
        self.assertEqual(plural(1, "ďalšia %d chyba", "ďalšie %d chyby", "ďalších %d chýb"), "ďalšia 1 chyba")
        self.assertEqual(plural(5, "ďalšia %d chyba", "ďalšie %d chyby", "ďalších %d chýb"), "ďalších 5 chýb")

    def test_more_items_use_word_forms(self):
        """Recenzia 1, N1: „a ďalšia 1“, „a ďalšie 2“, „a ďalších 5“ v brief.md aj vo `find`."""
        task = "- {id: T%d, title: Úloha %d, priority: 1, status: todo, owner: jana-novakova, updated: 2026-01-02}\n"
        for count, more in ((13, "a ďalšia 1"), (14, "a ďalšie 2"), (17, "a ďalších 5")):
            self.put("wiki/records/tasks.yaml", "".join(task % (n, n) for n in range(1, count + 1)))
            self.build()
            self.assertIn("- %s: `wiki tasks --open --priority 1`" % more, read(self.path("wiki/brief.md")))
        for count, more in ((5, "a ďalší 1"), (6, "a ďalšie 2"), (9, "a ďalších 5")):     # + nadpis = 1 zhoda
            self.put("wiki/topics/zmluvy.md", TOPIC_HEAD + "# Zmluvy\n\n" + "".join(
                "Riadok %d o zmluve.\n\n" % n for n in range(count)))
            out = self.wiki("find", "zmluve")[1]
            self.assertIn("  … %s\n" % more, out)

    def test_tasks_and_questions_counts(self):
        self.put("wiki/records/tasks.yaml", TASK % "jana-novakova")
        self.build()
        self.assertIn("-- 1 úloha", self.wiki("tasks")[1])
        self.assertIn("-- 0 úloh", self.wiki("tasks", "--owner", "peter-kral")[1])
        self.assertIn("-- 0 otázok", self.wiki("questions")[1])

    def test_org_summary_counts(self):
        from wikitool.util import Finding

        def org(n):
            return [Finding("warning", "org", "org/x.yaml", "problém %d" % i) for i in range(n)]
        self.assertIn("org vrstva má 1 upozornenie ", check.org_summary(org(1)))
        self.assertIn("org vrstva má 2 upozornenia ", check.org_summary(org(2)))
        self.assertIn("org vrstva má 5 upozornení ", check.org_summary(org(5)))

        def unverified(n):
            return [Finding("warning", "org-unknown-slug", "wiki/x.md", "m", detail="x slug-%d" % i) for i in range(n)]
        self.assertIn(", 1 slug ostal neoverený ", check.org_summary(unverified(1)))
        self.assertIn(", 3 slugy ostali neoverené ", check.org_summary(unverified(3)))
        self.assertIn(", 7 slugov ostalo neoverených ", check.org_summary(unverified(7)))

    def test_copy_error_counts(self):
        def message(count):
            errors = [("src-%d" % i, "dst", "[Errno 13] Permission denied: 'src-%d'" % i) for i in range(count)]
            return scaffold._copy_error(shutil.Error(errors)).strerror
        self.assertNotIn("ďalš", message(1))
        self.assertIn("(a ďalšia 1 chyba)", message(2))
        self.assertIn("(a ďalšie 3 chyby)", message(4))
        self.assertIn("(a ďalších 5 chýb)", message(6))
        self.assertNotIn("Errno", message(1))

    def test_check_messages_use_word_forms(self):
        for count, words_ in ((1, "1 odrážku"), (2, "2 odrážky"), (8, "8 odrážok")):
            bullets = "".join("- bod %d\n" % n for n in range(count))
            self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n## V skratke\n" + bullets)
            found = [f.msg for f in self.findings() if f.code == "shape-count"]
            self.assertEqual(len(found), 1, self.codes())
            self.assertIn("má %s," % words_, found[0])
        work = "wiki/work/stara.md"
        self.put(work, WORK_HEAD % "2025-12-01")
        found = [f.msg for f in self.findings() if f.code == "work-stale" and f.path == work]
        self.assertTrue(found, self.codes())
        self.assertIn("viac než 14 dní", found[0])
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(
            "limits: {}", "limits: {work_stale_days: 1}"))
        found = [f.msg for f in self.findings() if f.code == "work-stale" and f.path == work]
        self.assertIn("viac než 1 deň", found[0])
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(
            "limits: {work_stale_days: 1}", "limits: {work_stale_days: 3}"))
        found = [f.msg for f in self.findings() if f.code == "work-stale" and f.path == work]
        self.assertIn("viac než 3 dni", found[0])

    def test_no_number_before_noun_outside_helper(self):
        pattern = re.compile(r"%d (?:existujúcich |známych )?(?:slov|úloh|otázok|upozornení|chýb|súborov|slugov|"
                             r"nálezov|dní|odrážok|stránok)\b")
        folder = os.path.join(TOOL, "wikitool")
        hits = []
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                for number, line in enumerate(read(os.path.join(folder, name)).split("\n"), 1):
                    if "plural(" in line:           # tvary pre pomocnú funkciu
                        continue
                    if pattern.search(line) or re.search(r"if \w+ < 5 else", line):
                        hits.append("%s:%d: %s" % (name, number, line.strip()))
        self.assertEqual(hits, [])


class SourceUrl018Test(Base):
    """0.1.8, bod 7: vzor stránky zdroja a skill `wiki-ingest` hovoria o `url` externého zdroja; check prijme
    hlavičku s `url` aj bez neho."""

    def test_template_has_url_with_explanation(self):
        text = read(os.path.join(KIT, "template", "wiki", "templates", "source.md"))
        head = text.split("---\n")[1]
        self.assertIn("url", yaml.safe_load(head))
        comment = [line for line in head.split("\n") if line.startswith("#") and "url" in line]
        self.assertEqual(len(comment), 1, head)
        self.assertIn("extern", comment[0])
        self.assertIn("vynechaj", comment[0])
        self.assertEqual(read(self.path("wiki/templates/source.md")), text)

    def test_ingest_skill_step_2_names_url(self):
        skill = read(os.path.join(KIT, "skills", "wiki-ingest", "SKILL.md"))
        step = skill.split("\n2. ")[1].split("\n3. ")[0]
        self.assertIn("`url`", step)
        self.assertIn("extern", step)

    def test_schema_md_is_unchanged_by_url_rule(self):
        self.assertNotIn("url", read(os.path.join(KIT, "SCHEMA.md")))

    def test_check_accepts_source_with_and_without_url(self):
        body = ("# Hovor o sklade\n\n## Čo zaznelo\n- jana-novakova tvrdí: sklad beží.\n\n"
                "## Kam sa to premietlo\n- nikam\n")
        head = "---\ntitle: Hovor o sklade\ntype: source\ndate: 2026-01-05\nactors: [jana-novakova]\n%s---\n"
        self.put("wiki/sources/2026-01-05-s-url.md", head % "url: https://example.com/dokument#cast-2\n" + body)
        self.put("wiki/sources/2026-01-05-bez-url.md", head % "" + body)
        self.build()
        found = [f.render() for f in self.findings() if f.path.startswith("wiki/sources/")]
        self.assertEqual(found, [])


TASKS = "wiki/records/tasks.yaml"


class PaddedIdTest(Base):
    """Audit 0.1.10, B2: ID s medzerou navyše."""

    def test_padded_id_is_a_duplicate(self):
        for second in ('"A1 "', "' A1'"):
            self.put(TASKS, TASK % "it-tim" + "\n" + (TASK % "peter-kral").replace("id: A1", "id: " + second))
            before = read(self.path(TASKS))
            code, out = self.wiki("check")
            self.assertEqual(code, 1, out)
            self.assertIn("`A1` je v súbore dvakrát", out)
            self.assertEqual(self.wiki("build")[0], 2)
            self.assertEqual(read(self.path(TASKS)), before)

    def test_padded_id_alone_is_cleaned_by_build(self):
        self.put(TASKS, (TASK % "it-tim").replace("id: A1", 'id: "A1 "'))
        self.build()
        self.assertIn("- id: A1\n", read(self.path(TASKS)))


if __name__ == "__main__":
    unittest.main(verbosity=1)
