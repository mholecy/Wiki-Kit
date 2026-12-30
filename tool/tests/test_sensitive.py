# -*- coding: utf-8 -*-
"""Citlivé údaje (`wikitool/sensitive.py`): čo je telefón a e-mail a čo ním nie je (tabuľky príkladov),
časti e-mailu, lineárny čas.

Spustenie: cd tool/tests && python3 -m unittest test_sensitive -v
"""
import base64
import itertools
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, Base, assert_linear, sh  # noqa: E402

from wikitool import check, config, sensitive  # noqa: E402
from wikitool.util import read  # noqa: E402

PHONES = (
    # bez popisu
    "volaj 0905 123 456 zajtra", "0905123456", "0905/123 456", "0905/123456", "0905-123-456", "0905.123.456",
    "0905 12 34 56", "(0905) 123 456", "00421 905 123 456", "00421905123456", "00421-905-123-456", "0043 660 123 4567",
    "+421 905 123 456", "+421905123456", "+421 (0)905 123 456", "+421.905123456", "+421 2 1234 5678",
    # iné medzery a pomlčky, neviditeľné znaky z adresára telefónu
    "0905\u00a0123\u00a0456", "0905\u202f123\u2009456", "0905\u2011123\u2011456", "0905\u2013123\u2013456",
    "+421\u00a0905\u00a0123\u00a0456", "+421\u2011905\u2011123\u2011456", "\u202a+421 905 123 456\u202c",
    "0905\u00ad123\u00ad456",
    # popis a číslo
    "Tel: (02) 1234 5678", "Tel.: 02/1234 5678", "**Tel:** 0905 123 456", "**Tel:** 905 123 456",
    "**Tel**: 041/123 4567",
    "| Tel | 0905 123 456 |", "| Tel. recepcia | 02 1234 5678 |", "| Telefón          | 1234 5678 |",
    "telefónne číslo: 0905123456", "telefónne číslo: 905 123 456", "telefo\u0301nne c\u030císlo: 905 123 456",
    "Mobilné číslo 905 123 456", 'phone: "0905 123 456"', "phone: '905123456'", '"phone": "0905123456"',
    '"phoneNumber": "905123456"', "contact_phone: 905123456", "phone_number=905123456", "tel:905123456",
    '<a href="tel:+421905123456">', "<phone>905 123 456</phone>", '<phone type="mobil">905123456</phone>',
    "<td>Tel.</td><td>02/1234 5678</td>", "[0905 123 456](tel:0905123456)", "Tel: [905 123 456](x.md)",
    "Mobil (súkromný): 905 123 456", "Tel./fax: 041 123 4567", "tel.č. 905 123 456", "mobil 905 123 456",
    # vCard a CSV
    "TEL;TYPE=CELL:905123456", "TEL;TYPE=cell,voice;VALUE=uri:tel:+421-905-123-456", "item1.TEL;type=pref:905 123 456",
    "TEL;PREF=1;TYPE=home:0212345678", "Jana;Nová;0905123456;Žilina", "Jana,0905123456,Žilina", "1,0905123456,Jana",
    '"Jana","0905123456"', "Jana\t0905 123 456\tŽilina",
    # dátum, čas a iný text hneď vedľa číslo neskryjú
    "+421 905 123 456 (2026-12-15)", "2026-12-15 +421 905 123 456", "+421 905 123 456, 15.12.2026",
    "Tel: 0905 123 456 (15. 12. 2026 10:30)", "Mobil 15.12.2026: 0905 123 456", "+421 905 123 456 / 2026-12-15",
    "2026-12-15 0905 123 456 10:30", "15.12.2026 0905123456", "0905 123 456, 0911 222 333", "volal (0905 123 456).",
    "10 ks, 0905 123 456", "1. 0905 123 456", "Jana: 0905123456.",
)
NOT_PHONES = (
    "2026-12-15", "15.12.2026", "15. 12. 2026", "mobil 15.12.2026 10:30", "tel 2026-12-15 10:30",
    "mobil 2026/12/15 10:30",
    "Telefón: 15. 12. 2026 o 10:30", "tel. 20261215", "mobil 2024 2025 2026",
    "mobilných 1 000 000 používateľov", "mobilných 1\u00a0000\u00a0000 používateľov", "mobilných 12 345 678 klientov",
    "Mobil: 1 299 000 Kč", "mobil 120 000 000 EUR", "Mobilné platby spolu: 905 123 456 EUR", "| Mobil | 1 234 567 |",
    "+120 000 000 EUR", "+120 000 000 používateľov", "+120\u00a0000\u00a0000 €", "+12 500 000 000",
    "+123 456 789,50 EUR", "+345 678 901 ks", "mobil 345 678 901 €",
    "nárast +1 (2026-12-14), verzia +12 2026-01-02",
    # beh číslic vnútri dlhšieho tokenu, ID, odtlačku, desatinného čísla
    "a0905123456", "0905123456b", "3f0905123456ab", "P-0905123456", "0905123456-7", "Q_0905123456", "#0905123456",
    "3.0905123456", "0,0905123456", "0905123456.78", "090512345678", "10905123456", "20260905123456", "v0.0905.123456",
    "/ticket/0905123456", "?id=0905123456", "IMG_0905123456.jpg", "0905123456.jpg", "SK3109000000000905123456",
    "SK31 0900 0000 0012 3456 7890", "účet 0912345678/0200", "550e8400-0905-1234-5678-446655440000",
    "001234567890", "0012 3456 7890", "1734567890", "1734567890123", "ICO 12345678", "IČO: 31 333 532",
    "P20009448-7926", "GPS +48.1485981, +17.1077482", "2026-12-15T10:30:00+0200",
    "Date: Mon, 15 Dec 2026 10:30:00 +0100 (CET)",
    '"phone_id": 1234567890', "phoneId=1234567890", "tel 192.168.100.200", "Telč 588 56 123", "hotel 0123 456",
    "Telefón klienta nevieme. Číslo zmluvy: 1234567890", "[tvrdí jana: sources/2026-12-15-call.md]",
    "0123456789", "D-001, P10, 3 585 passed, 12 500 000 EUR", "a1b2c3d 0905", "0905 123", "tel. 112",
    "mobile_sessions: 125000000", "+1 234 567 890,12", "mobile rate: 0.123456789", "2026/0905123456",
)
EMAILS = {
    "píš na klient@banka.sk.": ["klient@banka.sk"],
    "git@github.com:org/repo.git": [],
    "git clone git@gitlab.firma.sk:tim/app": [],
    "deploy@host.firma.sk:tim/app.git": [],
    "git@host.sk": ["git@host.sk"],
    "napíš na git@host.sk: potvrdia": ["git@host.sk"],
    "git@host.sk:": ["git@host.sk"],
    "jana@banka.sk:heslo": ["jana@banka.sk"],
    "jana@banka.sk:projekt/x": ["jana@banka.sk"],
    "git@github.com:org/repo.git,klient@banka.sk": ["klient@banka.sk"],
    "klient@banka.sk git@github.com:org/klient@inde.sk": ["klient@banka.sk", "klient@inde.sk"],
    "logo@2x.png": [], "![x](img/logo@3x.JPG)": [], "ikona@1.5x.webp": [], "logo@dark.svg": [],
    "logo@2x.png klient@banka.sk": ["klient@banka.sk"],
    "klient@banka.sk/logo@2x.png": ["klient@banka.sk"],
    "podpis-jana@banka.sk.png": ["podpis-jana@banka.sk"],
    "a@b.sk-foo@bar.sk": ["a@b.sk", "-foo@bar.sk"],
    "a@b.sk;c@d.sk<e@f.sk>": ["a@b.sk", "c@d.sk", "e@f.sk"],
    "klient@2x.sk": ["klient@2x.sk"],
    "x@y": [], "@banka.sk": [], "1@2.3": [],
}


class PatternBase(Base):
    def scan(self, text, code=None):
        out = []
        checker = check.Checker(config.load(self.root))
        checker.sensitive_text(text, "raw/x.txt", lambda c, rel, msg, line, detail: out.append((c, line, msg, detail)))
        return [row for row in out if code in (None, row[0])]


class PhoneTableTest(PatternBase):
    """Audit 0.1.10, A2: čo je telefón a čo ním nie je."""

    def test_phones_are_found(self):
        missed = [text for text in PHONES if not self.scan(text, "phone")]
        self.assertEqual(missed, [])

    def test_not_phones_are_silent(self):
        found = [(text, self.scan(text, "phone")[0][2]) for text in NOT_PHONES if self.scan(text, "phone")]
        self.assertEqual(found, [])

    def test_one_number_is_reported_once_and_two_twice(self):
        for text in ("Tel: 0905 123 456", "Tel: +421 905 123 456", "mobil 00421 905 123 456", "Tel: (0905) 123 456"):
            self.assertEqual(len(self.scan(text, "phone")), 1, text)
        self.assertEqual(len(self.scan("0905 123 456, 0911 222 333", "phone")), 2)
        self.assertEqual(len(self.scan("0905123456/0911222333", "phone")), 2)

    def test_line_number_and_key_of_known_forms_stay(self):
        """Kľúč v baseline je odtlačok hodnoty: tvary, ktoré kontrola poznala doteraz, si ho nechajú."""
        for text, value in (("Tel.: 0903 123 456", "0903 123 456"), ("Mobil +421 903 123 456.", "+421 903 123 456"),
                            ("+421 903 123 456 – 10 ks", "+421 903 123 456")):
            row, = self.scan("a\n\n" + text, "phone")
            self.assertEqual((row[1], row[3]), (3, check._digest(value)), text)

    def test_allowed_value_in_any_spacing_of_the_text(self):
        text = read(self.path("wiki/wiki.yaml"))
        self.put("wiki/wiki.yaml", text.replace("allow_sensitive: []", "allow_sensitive: ['0905\u00a0123\u00a0456', "
                                                "'+421 2 1111 2222']"))
        self.assertEqual(self.scan("0905 123 456 a 0905\u00a0123\u00a0456, +421\u00a02\u00a01111\u00a02222"), [])

    def test_allowed_number_with_a_trailing_token(self):
        text = read(self.path("wiki/wiki.yaml"))
        self.put("wiki/wiki.yaml", text.replace("allow_sensitive: []", "allow_sensitive: ['0800 123 456', '0905 123']"))
        for tail in ("", " 24h", " (24h)", " 24/7", " / 24h", " 2. poschodie"):
            self.assertEqual(self.scan("Tel: 0800 123 456%s" % tail), [], tail)
        for number in ("0800 123 456 789 012", "0800 123 4567", "0800 123 45", "0905 123 456", "0800 123 457 24h"):
            self.assertEqual(len(self.scan("Tel: " + number, "phone")), 1, number)
        self.assertEqual(len(self.scan("Tel: 0800 123 456 / 0911 222 333", "phone")), 1)
        self.assertEqual(len(self.scan("Tel: 0800 123 456 0911 222 333", "phone")), 1)

    def test_slovak_prose_table_and_json(self):
        clean = ("# Sklad\n\nV roku 2026 spracoval 12 500 000 dokladov, "
                 "od 01.01.2026 do 31.12.2026 to bolo o +15 % viac.\n"
                 "Verzia 1.12.3-4567, commit `0905123`, beh 20261215-103000, port 0.0.0.0:8080, čas 08:15-09:45.\n"
                 "| ID | Suma | Dátum |\n|---|---|---|\n| P10 | 1 234 567,89 | 2026-12-15 |\n"
                 "| P11 | 0 | 15. 12. 2026 |\n"
                 "Mobilná aplikácia má 1 250 000 stiahnutí, telefonický prieskum 2 500 respondentov.\n"
                 '{"id": 1734567890123, "ts": "2026-12-15T10:30:00+01:00", "sum": 120000000.55}\n'
                 "ID;suma;dátum\n0012;905123456;2026-12-15\n")
        self.assertEqual(self.scan(clean), [])
        leaky = ("Jana sľúbila, že sa ozve z\u00a00905\u00a0123\u00a0456 do 15.12.2026.\n"
                 "| Meno | Telefón |\n|---|---|\n| Jana | 0911/222 333 |\n"
                 '{"name": "Jana", "contact": {"mobile": "+421 948 111 222"}}\n'
                 "BEGIN:VCARD\nTEL;TYPE=WORK,VOICE:(02) 1234 5678\nEND:VCARD\n")
        self.assertEqual([row[1] for row in self.scan(leaky, "phone")], [1, 4, 5, 7])


class EmailTableTest(PatternBase):
    """Audit 0.1.10, A4: čo je e-mail a čo ním nie je."""

    def test_emails(self):
        for text, expect in EMAILS.items():
            got = [row[3] for row in self.scan(text, "email")]
            self.assertEqual(got, [check._digest(value) for value in expect], text)


class SensitiveSpeedTest(PatternBase):
    """Audit 0.1.10, A11: čas nad patologickým riadkom je lineárny."""

    def test_pathological_lines_are_fast(self):
        for unit in ("a", "a.", "@", "a@", "a@b", "a@b.", "git@h.sk:", "+", "+1", "+1 ", "0", "09", "0905 ",
                     "0905 123 45 ",
                     "00", "00421 ", "1 ", " ", "tel", "tel ", "tel:", "telefon_", "tel::::::::::", "phone number ",
                     "TEL;",
                     "<td>", "tel<b>", "mobil|", "2026-12-1", "1.1.", "(", "-", "/09", "tel (", "tel 1"):
            small, large = ((unit * size)[:size] for size in (12500, 100000))
            for prefix in ("", "tel ", "a@", "+"):
                assert_linear(self, self.scan, prefix + small, prefix + large, (unit, prefix))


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
    """Audit 0.1.10, review A2: dve čísla za jedným popisom, sumy a zahraničné čísla."""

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
            small, large = ("Tel: 1" + (unit * size)[:size] for size in (12500, 100000))
            assert_linear(self, numbers, small, large, unit)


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
    """Audit 0.1.10, review A3: každá časť e-mailu, prílohy, vnorené správy a RTF."""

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


if __name__ == "__main__":
    unittest.main()
