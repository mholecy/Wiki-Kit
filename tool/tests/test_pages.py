# -*- coding: utf-8 -*-
"""Stránky (`wikitool/pages.py`): nadpisy a ich kotvy, čo je odkaz a čo kód či komentár, cieľ odkazu,
lineárny čas.

Spustenie: cd tool/tests && python3 -m unittest test_pages -v
"""
import os
import sys
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, TOPIC_HEAD, Base, assert_linear  # noqa: E402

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
    """Audit 0.1.10, A9: kotvy nadpisov ako na GitHube."""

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
    """Audit 0.1.10, A9: čo je odkaz a čo kód či komentár."""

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
    """Audit 0.1.10, A11: čas nad patologickým riadkom je lineárny."""

    def test_pathological_lines_are_fast(self):
        def parse(body):
            self.put("wiki/topics/a.md", TOPIC_HEAD + body + "\n")
            page = Page(self.root, "wiki/topics/a.md")
            page.links()
            page.wikilinks()
            self.assertTrue(page.anchors is not None)
            return page

        def shape(page):
            checker = check.Checker.__new__(check.Checker)
            checker.cfg, checker.out, checker._local = cfg, [], False
            checker.shape(page)

        cfg = config.load(self.root)
        wraps = ("# %s", "# x%sx", "%s\n===", "## V skratke\n- %s", "a\n%s")
        units = ("# ", "#", " ", "# #", "\t#", "[", "[[", "[[a", "]", "](", "[a](", "[a](<", "`", "` ", "`` ` ", "<!--",
                 "<!-- -->", "<a ", "<a id", "<a id=", "_", "_a ", " _", "*", "> ", ">", "\\", "\\[", "](#a", "!", "- ",
                 "a@", "`a`→", "(", "[a](x\"")
        for unit in units:
            for wrap in wraps:
                small, large = (wrap % (unit * size)[:size] for size in (12500, 100000))
                assert_linear(self, parse, small, large, (unit, wrap))
                assert_linear(self, shape, parse(small), parse(large), (unit, wrap, "shape"))

    def test_many_lines_are_fast(self):
        def links(body):
            self.put("wiki/topics/a.md", TOPIC_HEAD + body)
            Page(self.root, "wiki/topics/a.md").links()

        for unit in ("`a\n", "``\n", "> `\n", "<!--\n", "<a id=x>\n", "a\n---\n", "- `\n", "[x](#nie)\n"):
            assert_linear(self, links, unit * 2500, unit * 20000, unit)


class PagesRoundTest(Base):
    """Audit 0.1.10, review A9, A11: komentáre, blok kódu na riadku zoznamu, číslovanie rovnakých nadpisov."""

    def page(self, body):
        self.put("wiki/topics/a.md", TOPIC_HEAD + body)
        return Page(self.root, "wiki/topics/a.md")

    def test_comments_are_linear(self):
        for unit, tail in (("a <!-- ", "\n\n--> x"), ("a <!-- ", ""), ("`<!--` ", "\n\n-->"),
                           ("a <!-- b --> ", "\n\n-->"),
                           ("a <!--\n", "\n\n-->"), ("a <!--\n\n", "-->")):
            small, large = ((unit * size)[:size] + tail for size in (50000, 400000))
            assert_linear(self, lambda text: self.page(text).links(), small, large, (unit, tail))

    def test_fence_on_a_list_line(self):
        for body in ("- ```sh\n  [x](nie.md)\n  ```\n[y](ano.md)\n", "1. ~~~\n   [x](nie.md)\n   ~~~\n[y](ano.md)\n",
                     "- - ```\n    [x](nie.md)\n    ```\n[y](ano.md)\n",
                     "> * ```\n>   [x](nie.md)\n>   ```\n[y](ano.md)\n",
                     "```\n- ```\n[x](nie.md)\n```\n[y](ano.md)\n"):
            page = self.page(body + "## Koniec\n")
            self.assertEqual([target for target, _pos in page.links()], ["ano.md"], body)
            self.assertEqual([h[1] for h in page.headings], ["Koniec"], body)

    def test_github_numbering(self):
        self.assertEqual([h[2] for h in self.page("# A\n# A\n# A-1\n# A\n# A-1\n").headings],
                         ["a", "a-1", "a-1-1", "a-2", "a-1-2"])
        self.assertEqual([h[2] for h in self.page("# A-1\n# A\n# A\n").headings], ["a-1", "a", "a-2"])


class LinkTargetTest(Base):
    """Audit WS-R2: odkazy v `<…>`, zátvorky v ceste, %XX."""

    def links_of(self, body):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n" + body)
        return [t for t, _pos in Page(self.root, "wiki/topics/sklad.md").links()]

    def broken(self, body):
        self.put("wiki/topics/sklad.md", TOPIC_HEAD + "# Sklad\n\n" + body)
        return sorted(f.detail for f in self.findings() if f.code in ("broken-link", "broken-anchor"))

    def test_link_with_a_nul_is_broken_not_a_crash(self):
        """Python 3.12 na ceste s nulovým znakom spadne; súbor `a%00b.md` je iný súbor než cieľ odkazu."""
        self.put("wiki/topics/a%00b.md", TOPIC_HEAD + "# X\n")
        self.put("wiki/topics/n.md", TOPIC_HEAD + "# N\n[x](a%00b.md) [y](a%00b.md#k)\n"
                 "[z](nie.md#k%00m) [q](#k%00m) [r](a%2500b.md#k%00m)\n")
        self.assertEqual([(f.code, f.detail) for f in self.findings() if f.path == "wiki/topics/n.md"],
                         [("broken-link", "a\0b.md"), ("broken-link", "a\0b.md#k"), ("broken-link", "nie.md#k\0m"),
                          ("broken-anchor", "k\0m"), ("broken-anchor", "a%00b.md#k\0m")])
        self.assertNotIn("\0", "".join(f.msg for f in self.findings()))
        self.put("wiki/topics/n.md", TOPIC_HEAD + "# N\n<a id=\"k%00m\"></a>\n"
                 "[q](#k%00m) [r](#k%2500m) [s](o.md#k%00m)\n")
        self.put("wiki/topics/o.md", TOPIC_HEAD + "# O\n<a id=\"k%00m\"></a>\n")
        found = [f for f in self.findings() if f.code == "broken-anchor"]
        self.assertEqual([f.detail for f in found], ["k\0m", "o.md#k\0m"])
        self.assertIn("kotva `#k%00m` na stránke nie je", found[0].msg)
        self.assertNotIn("najbližšia je `#k%00m`", "".join(f.msg for f in found))      # rada by si protirečila

    def test_known_link_with_a_nul_does_not_hide_a_literal_one(self):
        for known, new in (("#k%00m", "#k%2500m"), ("a%00b.md", "a%2500b.md"), ("#k%2500m", "#k%00m")):
            for link in (known, new):
                self.put("wiki/topics/n.md", TOPIC_HEAD + "# N\n[x](%s)\n" % link)
                self.build()
                if link == known:
                    self.wiki("check", "--update-baseline")
                self.assertEqual(self.wiki("check")[0], 0 if link == known else 1, (known, new))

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


class LinkTargetR2Test(Base):
    """Audit WS-R2, review: cieľ odkazu: %XX, `\\` v `<…>`, titulky, lineárny čas."""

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
        for head, unit in (("", "["), ("[a](", "x"), ("", "[a](x"), ("", "[a](<"), ("[a](", "("), ("", "[a](x \""),
                           ("", "![a](x"), ("[a](<", "\\>"), ("[a](x \"", "\\\""), ("[a](", "((x)")):
            small, large = (head + unit * count + "\n" for count in (2500, 20000))
            assert_linear(self, self.links_of, small, large, (head, unit))


if __name__ == "__main__":
    unittest.main()
