# -*- coding: utf-8 -*-
"""Audit 0.1.10, A9, A11: kotvy ako na GitHube, čo je odkaz a čo kód či komentár, lineárny čas.

Spustenie: cd tool/tests && python3 -m unittest test_audit_a_pages -v
"""
import os
import sys
import time
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, TOPIC_HEAD, Base  # noqa: E402

from wikitool import check, config  # noqa: E402
from wikitool.pages import Page, anchor_of  # noqa: E402

ANCHORS = {
    "snake_case_name": "snake_case_name",
    "Pole `verified_at` v hlavičke": "pole-verified_at-v-hlavičke",
    "Súbor `__init__.py`": "súbor-__init__py",
    "_Dôležité_ slovo": "dôležité-slovo",
    "__Dôležité__ a _iné_": "dôležité-a-iné",
    "**Tučné** *šikmé*": "tučné-šikmé",
    "_neuzavreté a a_b": "_neuzavreté-a-a_b",
    "Odkaz [na _text_](x_(y).md) tu": "odkaz-na-text-tu",
    "Otázky & odpovede": "otázky--odpovede",
    "C# a C++": "c-a-c",
    unicodedata.normalize("NFD", "Príjem a výdaj"): "príjem-a-výdaj",
    '<a id="x"></a>Nadpis': "nadpis",
    "wiki agenda `<slug>`": "wiki-agenda-slug",
    "<téma> a <my_arch>": "téma-a-my_arch",
    "Kit [![CI](https://x.sk/b.svg)](https://x.sk)": "kit",
    "1. Úvod (2026)": "1-úvod-2026",
}


class PagesBase(Base):
    def page(self, body, head=TOPIC_HEAD):
        self.put("wiki/topics/a.md", head + body)
        return Page(self.root, "wiki/topics/a.md")

    def targets(self, body):
        return [target for target, _pos in self.page(body).links()]


class AnchorTest(PagesBase):
    def test_anchor_table(self):
        for heading, anchor in ANCHORS.items():
            self.assertEqual(anchor_of(heading), anchor, heading)

    def test_setext_headings(self):
        page = self.page("Prvý nadpis\n===\n\ntext\n\nDruhý\nna dvoch riadkoch\n---\n\n## Tretí\n")
        self.assertEqual([(h[0], h[2]) for h in page.headings],
                         [(1, "prvý-nadpis"), (2, "druhý-na-dvoch-riadkoch"), (2, "tretí")])
        self.assertEqual([h[3] for h in page.headings], [8, 13, 17])

    def test_not_setext(self):
        for body in ("text\n\n---\n", "- odrážka\n---\n", "- odrážka\n  pokračuje\n---\n", "> citát\n---\n",
                     "| a | b |\n|---|---|\n| 1 | 2 |\n---\n", "```\nkód\n---\n```\n", "# A\n---\n", "---\n---\n",
                     "1. bod\n---\n", "<!-- x -->\n---\n", "text\n- - -\n", "text\n--- x\n", "    kód\n---\n"):
            self.assertEqual([h[1] for h in self.page(body).headings if h[1] != "A"], [], body)

    def test_atx_headings(self):
        page = self.page("## Príjem ##\n## C#\n####### nie\n#nie\n#\tTab\n## `kód` #\n")
        self.assertEqual([h[1] for h in page.headings], ["Príjem", "C#", "Tab", "`kód`"])

    def test_html_anchor(self):
        page = self.page('<a id="prvá"></a>\n<A name=\'druhá\' class="x">text</A> <a class=x id=tretia>\n'
                         '`<a id="kód">` <!-- <a id="komentár"> --> <a data-id="nie" href="#x">\n')
        self.assertEqual(page.anchors, {"prvá", "druhá", "tretia"})

    def test_check_accepts_and_hints(self):
        nfd = unicodedata.normalize("NFD", "#príjem-tovaru")
        self.put("wiki/topics/b.md", TOPIC_HEAD + "# B\n\n## Pole verified_at\n\nVýdaj\n---\n")
        self.put("wiki/records/tasks.yaml", "- {id: A1, title: x, priority: 3, status: todo, owner: it-tim, "
                 "updated: 2026-01-02, links: ['topics/b.md#pole-verifiedat']}\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + '# A\n\n## Príjem tovaru\n<a id="moja"></a>\n'
                 "[1](%s) [2](#moja) [3](b.md#výdaj) [4](b.md#pole-verified_at) [5](#pr%%C3%%ADjem-tovaru)\n"
                 "[6](#prijem-tovaru) [7](b.md#pole-verifiedat) [8](#úplne-iné-qqq)\n" % nfd)
        self.build()
        found = [f for f in check.Checker(config.load(self.root), today=TODAY).run() if f.level == "error"]
        msgs = [f.msg for f in found if f.code == "broken-anchor"]
        self.assertEqual(len(msgs), 3, [f.render() for f in found])
        self.assertIn("`#príjem-tovaru`", msgs[0])
        self.assertIn("`#pole-verified_at`", msgs[1])
        self.assertNotIn("najbližšia", msgs[2])
        self.assertIn("`#pole-verified_at`", [f.msg for f in found if f.code == "broken-ref"][0])

    def test_summary_links_count_encoded_anchor(self):
        body = ("# A\n\n## V skratke\n- a [d](#pr%C3%ADjem)\n- b [d](#pole_x)\n- c [d](#pole_x)\n\n## Príjem\nx\n\n"
                "## Pole_x\nx\n")
        self.put("wiki/topics/a.md", TOPIC_HEAD + body)
        self.build()
        self.assertClean()


class LinkTest(PagesBase):
    def test_code_spans(self):
        for body in ("``[x](nie.md) ` [y](nie.md)``", "```[x](nie.md)``` text", "`začiatok\n[x](nie.md)\nkoniec`",
                     "``a\n`[x](nie.md)`\nb``", "text `a` a `[x](nie.md)`"):
            self.assertEqual(self.targets("# A\n%s\n" % body), [], body)

    def test_unclosed_backticks_hide_nothing(self):
        for body in ("`neuzavretý\n\n[x](ano.md) `", "``dva [x](ano.md) `jeden", "- `a\n- [x](ano.md) `b",
                     "\\`[x](ano.md)\\`", "## `a\n[x](ano.md) `", "`a` [x](ano.md) `b`", "| ` | [x](ano.md) |\n\n`"):
            self.assertEqual(self.targets("# A\n%s\n" % body), ["ano.md"], body)

    def test_html_comments(self):
        self.assertEqual(self.targets("# A\n<!-- [x](nie.md) --> [y](ano.md)\n"), ["ano.md"])
        self.assertEqual(self.targets("# A\n<!--\n[x](nie.md)\n\n## Nie\n```\n-->\n[y](ano.md)\n"), ["ano.md"])
        self.assertEqual(self.targets("# A\n`<!--` [y](ano.md) `-->`\n"), ["ano.md"])
        self.assertEqual(self.targets("# A\n```\n<!--\n```\n[y](ano.md)\n"), ["ano.md"])
        self.assertEqual(self.targets("# A\nšípka <!-- bez konca [y](ano.md)\n"), ["ano.md"])
        page = self.page("# A\n<!--\n## Nie\n-->\n## Áno\n")
        self.assertEqual([h[1] for h in page.headings], ["A", "Áno"])
        self.assertEqual(page.headings[1][3], 12)

    def test_fences_in_blockquotes(self):
        self.assertEqual(self.targets("# A\n> ```\n> [x](nie.md)\n> ```\n> [y](ano.md)\n"), ["ano.md"])
        self.assertEqual(self.targets("# A\n> > ~~~\n> > [x](nie.md)\n> > ~~~\n[y](ano.md)\n"), ["ano.md"])
        # koniec citátu ukončí aj blok kódu v ňom
        self.assertEqual(self.targets("# A\n> ```\n> [x](nie.md)\n\n[y](ano.md)\n"), ["ano.md"])
        # `>` vnútri obyčajného bloku kódu je text
        self.assertEqual(self.targets("# A\n```\n> ```\n[x](nie.md)\n```\n[y](ano.md)\n"), ["ano.md"])

    def test_escaped_brackets(self):
        self.assertEqual(self.targets("# A\n\\[x](nie.md) [y\\](nie.md) \\\\[z](ano.md) \\![w](ano2.md)\n"),
                         ["ano.md", "ano2.md"])
        page = self.page("# A\n\\[[x]] [[y]]\n")
        self.assertEqual(len(page.wikilinks()), 1)

    def test_positions_survive(self):
        page = self.page("# A\n<!-- c\n--> `a\nb` [y](ano.md)\n")
        self.assertEqual(len(page.prose), len(page.text))
        (_target, pos), = page.links()
        self.assertEqual(page.text[pos:pos + 11], "[y](ano.md)")


class PagesSpeedTest(PagesBase):
    def test_pathological_lines_are_fast(self):
        size = 100000
        units = ("# ", "#", " ", "# #", "\t#", "[", "[[", "[[a", "]", "](", "[a](", "[a](<", "`", "` ", "`` ` ", "<!--",
                 "<!-- -->", "<a ", "<a id", "<a id=", "_", "_a ", " _", "*", "> ", ">", "\\", "\\[", "](#a", "!", "- ",
                 "a@", "`a`→", "(", "[a](x\"")
        for unit in units:
            line = (unit * size)[:size]
            for body in ("# " + line, "# x" + line + "x", line + "\n===", "## V skratke\n- " + line, "a\n" + line):
                self.put("wiki/topics/a.md", TOPIC_HEAD + body + "\n")
                start = time.process_time()
                page = Page(self.root, "wiki/topics/a.md")
                page.links()
                page.wikilinks()
                self.assertTrue(page.anchors is not None)
                checker = check.Checker.__new__(check.Checker)
                self.assertLess(time.process_time() - start, 0.5, (unit, body[:20]))
                checker.cfg, checker.out, checker._local = config.load(self.root), [], False
                start = time.process_time()
                checker.shape(page)
                self.assertLess(time.process_time() - start, 0.5, (unit, body[:20]))

    def test_many_lines_are_fast(self):
        for unit in ("`a\n", "``\n", "> `\n", "<!--\n", "<a id=x>\n", "a\n---\n", "- `\n", "[x](#nie)\n"):
            self.put("wiki/topics/a.md", TOPIC_HEAD + unit * 20000)
            start = time.process_time()
            Page(self.root, "wiki/topics/a.md").links()
            self.assertLess(time.process_time() - start, 1.0, unit)


if __name__ == "__main__":
    unittest.main()
