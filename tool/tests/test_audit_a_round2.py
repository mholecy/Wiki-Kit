# -*- coding: utf-8 -*-
"""Audit 0.1.10, review workstreamu A (F1 až F7): dve čísla za jedným popisom, sumy a zahraničné čísla, časti e-mailu,
komentáre a bloky kódu v zozname, `immutable` v hooku.

Spustenie: cd tool/tests && python3 -m unittest test_audit_a_round2 -v
"""
import base64
import itertools
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, TOPIC_HEAD, Base, sh, snapshot  # noqa: E402

from wikitool import check, config, sensitive  # noqa: E402
from wikitool.pages import Page  # noqa: E402

PAIRS = {
    "Tel: 905 123 456 / 905 654 321": ["905 123 456", "905 654 321"],
    "tel. 905123456/911222333": ["905123456", "911222333"],
    "Tel. 905 123 456 (911 222 333)": ["905 123 456", "911 222 333"],
    "tel. 1234 5678 / 1234 5679": ["1234 5678", "1234 5679"],
    "phone: 555-123-4567 / 555-765-4321": ["555-123-4567", "555-765-4321"],
    "Tel: 905 123 456 (8.00-16.00)": ["905 123 456"],
    "mobil: 905 123 456 / 0911 222 333": ["905 123 456", "0911 222 333"],
    "Tel: 0905 123 456 / 0911 222 333": ["0905 123 456", "0911 222 333"],
    "Tel: 0905/123 456 / 0911/222 333": ["0905/123 456", "0911/222 333"],
    "Tel: 02/1234 5678 - 02/8765 4321": ["02/1234 5678", "02/8765 4321"],
    "Tel: 905 123 456  911 222 333": ["905 123 456", "911 222 333"],
    "Tel: 905 123 456 911 222 333": ["905 123 456", "911 222 333"],
    "Tel: 905 123 456, 911 222 333": ["905 123 456", "911 222 333"],
    "Tel: 02/1234 5678; 02/8765 4321, 041/123 4567": ["02/1234 5678", "02/8765 4321", "041/123 4567"],
    "Mobil (súkromný): 905 123 456 / 911 222 333": ["905 123 456", "911 222 333"],
    "+421 905 123 456 / +421 911 222 333": ["+421 905 123 456", "+421 911 222 333"],
    "+421 905 123 456 / 0911 222 333": ["+421 905 123 456", "0911 222 333"],
    # jedno číslo ostáva jedno
    "Tel: 0905/123 456": ["0905/123 456"], "0905 / 123 456": ["0905 / 123 456"],
    "Tel: (02) 1234 5678": ["(02) 1234 5678"],
    "Tel: +421 (0)905 123 456": ["+421 (0)905 123 456"], "Tel: 041 / 123 45 67": ["041 / 123 45 67"],
    "Tel: 02/1234 5678 / 12": ["02/1234 5678 / 12"],
    # dlhý beh za popisom sa nezahodí potichu
    "Tel: 12345678901234567": ["12345678901234567"],
    # za popisom cez pár slov áno: IMEI, číslo karty
    "Mobil IMEI: 356938035643809": [],
    "Tel. 905 123 456, 1 234 567 ks": ["905 123 456"], "Tel: 905123456;1234567;7654321": ["905123456"],
    # za číslom token s písmenom: posledná skupina číslic patrí k nemu
    "Tel: 905 123 456 24h": ["905 123 456"], "mobil: 800 123 456 24h": ["800 123 456"],
    "Tel: 905 123 456 / 24h": ["905 123 456"], "Mobil 905 123 456 8h-16h": ["905 123 456"],
    "Tel: 905 123 456 (24h)": ["905 123 456"], "Mobil (práca): 905 123 456 24h": ["905 123 456"],
    "Tel: 905 123 456 911 222 333 24h": ["905 123 456", "911 222 333"],
    "Mobil 12 345 678 900MB": [], "Mobil 1 234 567 5G": [], "Mobil: 120 000 000EUR": [], "mobil 1234567.50EUR": [],
    "Mobil 905 123 2x": [], "Tel. 20261215 10h": [], "phone: 12345678-1234-1234-1234-123456789abc": [],
    # druhé číslo za bodkočiarkou bez medzery, za vynechaným údajom a za menom v zátvorke
    "Tel: 905 123 456;911 222 333": ["905 123 456", "911 222 333"],
    "Tel: 905123456;911222333;02/1234 5678": ["905123456", "911222333", "02/1234 5678"],
    "Tel: [vynechané];911 222 333": ["911 222 333"], "Tel: [vynechané], 911 222 333": ["911 222 333"],
    "Telefón (Peter): 905 123 456, (Jana) 911 222 333": ["905 123 456", "911 222 333"],
    "Tel: 905 123 456 (Peter), 911 222 333 (Jana)": ["905 123 456", "911 222 333"],
    "Tel: 905 123 456, (IČO) 12345678": ["905 123 456"], "Tel: 905123456;912345678.55": ["905123456"],
    "Tel: 905123456;9123456789": ["905123456"], "Tel: [vynechané];1234567;7654321": [],
    "Tel: [vynechané]; IČO 911222333": [],
    # sumy a zahraničné čísla
    "Mobil 905 123 456 mil.": ["905 123 456"], "+36 20 123 4567 ks": ["+36 20 123 4567"],
    "+48 600 200 000": ["+48 600 200 000"], "+33 612 345 000": ["+33 612 345 000"],
    "+421 905 000 000 ks": ["+421 905 000 000"], "+420 603 000 000": ["+420 603 000 000"],
    "+421 2 1234 5678 ks": ["+421 2 1234 5678"], "Tel: 12 345 678": ["12 345 678"],
    "+120 000 000 EUR": [], "+120 000 000": [], "+12 345 678 901 EUR": [], "+345 678 901 ks": [],
    "Mobil: 1 234 567": [],
    "905 123 456&nbsp;Tel:&nbsp;905&nbsp;123&nbsp;456": ["905 123 456"],
    "0905&#160;123&#xA0;456": ["0905 123 456"],
}
# Vzory nástroja 0.1.9: čo za popisom našli ony, nájsť sa má aj teraz.
OLD_LABEL = re.compile(
    r"(?i)(?<!\w)(?:tel|telef[oó]n\w*|phone|mobil\w*|mob)\.?[ \t]*(?:(?:č\.|c\.|number|no\.?)[ \t]*)?"
    r"(?:[:=][ \t]*)?(\+?\d[\d ()/.\-]{5,}\d)")


def numbers(text):
    return [value for _pos, value in sensitive.phones(sensitive.prepare(text))]


class NumbersTest(unittest.TestCase):
    def test_table(self):
        wrong = dict((text, numbers(text)) for text, expect in PAIRS.items() if numbers(text) != expect)
        self.assertEqual(wrong, {})

    def test_whatever_old_label_found_is_still_found(self):
        labels = ("Tel: ", "tel. ", "mobil ", "phone no: ")
        parts = ("905 123 456", "905123456", "0905 123 456", "0905/123 456", "02/1234 5678", "1234 5678", "12 345 678",
                 "555-123-4567", "+421 905 123 456", "00421 905 123 456", "905.123.456", "(02) 1234 5678",
                 "421905123456",
                 "123 45 67", "48 600 200 000", "905 123 000", "123456789012345")
        joins = ("", " / ", "/", " - ", " (", "  ", " ", ", ", "-")
        tails = ("", ".", " ks", " mil.", " (8.00-16.00)", " 2026-12-15", " klapka 12", " / 12", ")", " x")
        missed, count = [], 0
        for label, first, join, tail in itertools.product(labels, parts, joins, tails):
            for second in (parts if join else ("",)):
                text = label + first + join + second + tail
                match = OLD_LABEL.search(text)
                if match and len(re.sub(r"\D", "", match.group(1))) >= 7:
                    count += 1
                    amount = first == "12 345 678" and not join and tail in (" ks", " mil.")       # počet, zadanie A2
                    if not amount and not numbers(text):
                        missed.append(text)
        self.assertGreater(count, 60000)
        self.assertEqual(missed[:10], [])

    def test_speed(self):
        for unit in ("Tel: 905 123 456 / ", "/ 1", " (1", "  1", "1 ", "905 123 456, ", "905 123 456 ", "&nbsp;", "1/",
                     "905 123 456 24h ", "[vynechané];", ";911222333", ", (Jana) 911 222 333", " (a", "1 1h"):
            text = "Tel: 1" + (unit * 100000)[:100000]
            start = time.process_time()
            numbers(text)
            self.assertLess(time.process_time() - start, 0.5, unit)


def b64(data):
    return base64.encodebytes(data if isinstance(data, bytes) else data.encode("utf-8")).decode("ascii")


def mixed(*parts, **around):
    out = "Subject: x\nContent-Type: multipart/mixed; boundary=H\n\n%s" % around.get("before", "")
    for head, body in parts:
        out += "--H\n%s\n\n%s\n" % (head, body)
    return out + "--H--\n" + around.get("after", "")


CODED = ("Content-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: base64", b64("čisté"))
BASE64 = "\nContent-Transfer-Encoding: base64"


class MailTest(Base):
    def found(self, message, staged=False):
        self.put("raw/mail.eml", message)
        return check.Checker(config.load(self.root), today=TODAY).run(staged)

    def emails(self, message):
        return len([f for f in self.found(message) if f.code == "email"])

    def test_every_part_is_scanned(self):
        leak = "klient@banka.sk\n"
        inner = "Subject: vnútri\nContent-Type: text/plain%s\n\n%s" % (BASE64, b64(leak))
        for name, message in {
                "json bez kódovania": mixed(CODED, ("Content-Type: application/json", '{"a": "%s"}' % leak.strip())),
                "json v base64": mixed(CODED, ("Content-Type: application/json" + BASE64, b64(leak))),
                "bez typu v base64": mixed(CODED, ("Content-Type: application/octet-stream" + BASE64, b64(leak))),
                "preambula": mixed(CODED, before=leak), "epilóg": mixed(CODED, after=leak),
                "správa v prílohe": mixed(CODED, ("Content-Type: message/rfc822", inner)),
                "správa v base64": mixed(CODED, ("Content-Type: message/rfc822" + BASE64, b64(inner))),
                "príloha .eml": mixed(CODED, ('Content-Type: application/octet-stream; name="a.eml"' + BASE64,
                                      b64(inner))),
                }.items():
            self.assertEqual(self.emails(message), 1, name)

    def test_attachments_that_cannot_be_scanned(self):
        pdf = b"%PDF-1.7\n\x00\xff\xfe\x01klient"
        message = mixed(CODED, ('Content-Type: application/pdf; name="Zmluva.PDF"' + BASE64, b64(pdf)),
                        ("Content-Type: image/png" + BASE64, b64(pdf)))
        found = [f for f in self.found(message) if f.code == "unscanned"]
        self.assertEqual(len(found), 1)
        self.assertIn("2 súboroch", found[0].msg)
        self.assertIn("príloha .pdf: 1", found[0].msg)
        self.assertIn("príloha image/png: 1", found[0].msg)
        # to isté pre obsah pripravený na commit
        sh(["git", "add", "raw/mail.eml"], self.root)
        found = [f for f in self.found("Subject: x\n\ntext\n", staged=True) if f.code == "unscanned"]
        self.assertIn("príloha .pdf: 1", found[0].msg)
        self.assertEqual([f for f in self.found(mixed(CODED)) if f.code == "unscanned"], [])

    def test_nesting_has_a_limit_but_no_loss(self):
        message = "Subject: x\n\nklient@banka.sk\n"
        for _n in range(30):
            message = mixed(CODED, ("Content-Type: message/rfc822" + BASE64, b64(message)))
            if len(message) > 200000:
                break
        self.assertTrue([f for f in self.found(message) if f.code in ("email", "unscanned")])

    def test_rtf_separators(self):
        self.put("raw/a.rtf", "{\\rtf1 0905\\~123\\~456 a 0911\\_222\\_333}\n")
        found = [f for f in check.Checker(config.load(self.root), today=TODAY).run() if f.code == "phone"]
        self.assertEqual(len(found), 2)


class PagesRoundTest(Base):
    def page(self, body):
        self.put("wiki/topics/a.md", TOPIC_HEAD + body)
        return Page(self.root, "wiki/topics/a.md")

    def test_comments_are_linear(self):
        for unit, tail in (("a <!-- ", "\n\n--> x"), ("a <!-- ", ""), ("`<!--` ", "\n\n-->"),
                           ("a <!-- b --> ", "\n\n-->"),
                           ("a <!--\n", "\n\n-->"), ("a <!--\n\n", "-->")):
            text = (unit * 400000)[:400000] + tail
            start = time.process_time()
            self.page(text).links()
            self.assertLess(time.process_time() - start, 1.5, (unit, tail))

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


class HookAndBuildTest(Base):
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


if __name__ == "__main__":
    unittest.main()
