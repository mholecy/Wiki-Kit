# -*- coding: utf-8 -*-
"""`wiki check`: ktoré súbory sa prehľadajú a ako sa dekódujú, čo sa prehľadať nedá, nemenné snímky,
projekt v podpriečinku väčšieho repa.

Spustenie: cd tool/tests && python3 -m unittest test_check_scope -v
"""
import base64
import os
import quopri
import shutil
import sys
import unicodedata
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import EMAIL, TODAY, TOPIC_HEAD, Base, put_bytes, sh  # noqa: E402

from wikitool import check, config  # noqa: E402
from wikitool.util import read  # noqa: E402

LEAK = "Zápis\nkontakt: klient@banka.sk, 0905 123 456\n"


def eml(headers, *parts):
    """E-mail zložený z hlavičiek a častí [(hlavičky časti, telo)]; jedna časť je bez multipart."""
    if len(parts) == 1:
        return "\n".join(headers + parts[0][0]) + "\n\n" + parts[0][1]
    out = "\n".join(headers + ['Content-Type: multipart/mixed; boundary="HRANICA"']) + "\n\n"
    for head, body in parts:
        out += "--HRANICA\n%s\n\n%s\n" % ("\n".join(head), body)
    return out + "--HRANICA--\n"


def b64(text, charset="utf-8"):
    return base64.encodebytes(text.encode(charset)).decode("ascii")


class ScopeBase(Base):
    def setUp(self):
        super(ScopeBase, self).setUp()
        self.build()
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "-m", "update: základ").returncode, 0)

    def git(self, *args, **kw):
        return sh(["git"] + list(args), kw.get("cwd", self.root))

    def run_check(self, staged=False):
        return check.Checker(config.load(self.root), today=TODAY).run(staged=staged)

    def both(self, rel, data, on_disk=b"x\n"):
        """[(kód, riadok)] citlivých nálezov súboru z disku a (po vyčistení disku) z indexu."""
        data = data.encode("utf-8") if isinstance(data, str) else data
        put_bytes(self, rel, data)
        disk = sorted((f.code, f.line) for f in self.run_check() if f.path == rel and f.code in ("email", "phone"))
        self.assertEqual(self.git("add", "--", rel).returncode, 0)
        put_bytes(self, rel, on_disk)
        index = sorted((f.code, f.line) for f in self.run_check(staged=True)
                       if f.path == rel and f.code in ("email", "phone"))
        self.git("rm", "-q", "--cached", "--", rel)
        os.remove(self.path(rel))
        self.assertEqual(disk, index, rel)
        return disk


class CoverageTest(ScopeBase):
    """Audit 0.1.10, A3: ktoré súbory sa prehľadajú a ako sa dekódujú."""

    def test_extensions_in_any_case_raw_and_wiki(self):
        names = ["a%d%s" % pair for pair in enumerate((".md", ".markdown", ".MD", ".Txt", ".vcf", ".VCF", ".log",
                                                       ".xml", ".tsv", ".rtf",
                                       ".EML", ".CSV", ".json", ".html", ".YAML"))]
        for folder in ("raw", "raw/hlbsie/x", "wiki/work"):
            for name in names:
                rel = "%s/%s" % (folder, name)
                self.assertEqual(self.both(rel, LEAK), [("email", 2), ("phone", 2)], rel)

    def test_utf16_with_and_without_bom(self):
        for encoding in ("utf-16", "utf-16-le", "utf-16-be", "utf-32"):
            data = LEAK.encode(encoding)
            self.assertEqual(self.both("raw/export.txt", data), [("email", 2), ("phone", 2)], encoding)
        data = b"\xfe\xff" + ("Žltý kôň č. 1\n" + LEAK).encode("utf-16-be")
        self.assertEqual(self.both("raw/export.csv", data), [("email", 3), ("phone", 3)])
        put_bytes(self, "raw/export.txt", "Čistý zápis\n".encode("utf-16"))
        self.assertEqual([f.render() for f in self.run_check() if f.path.startswith("raw")], [])

    def test_utf16_page_without_bom_is_scanned(self):
        put_bytes(self, "wiki/topics/a.md", "# A\nkontakt: klient@banka.sk\n".encode("utf-16-le"))
        self.assertIn("email", [f.code for f in self.run_check() if f.path == "wiki/topics/a.md"])

    def test_eml_transfer_encodings(self):
        qp = quopri.encodestring((LEAK + "a" * 90 + " klient2@banka.sk\n").encode("utf-8")).decode("ascii")
        text = "Content-Type: text/plain; charset=utf-8"
        cases = {
            "base64": eml(["Subject: x"], ([text, "Content-Transfer-Encoding: base64"], b64(LEAK))),
            "base64 veľkými": eml(["Subject: x"], ([text, "Content-Transfer-Encoding: BASE64"], b64(LEAK))),
            "cp1250": eml(["Subject: x"], (["Content-Type: text/plain; charset=windows-1250",
                                            "Content-Transfer-Encoding: base64"], b64(LEAK, "cp1250"))),
            "neznáma sada": eml(["Subject: x"], (["Content-Type: text/plain; charset=nic-take",
                                                  "Content-Transfer-Encoding: base64"], b64(LEAK))),
            "multipart": eml(["Subject: x"], ([text], "čistá časť"),
                             (["Content-Type: text/html; charset=utf-8", "Content-Transfer-Encoding: base64"],
                              b64("<p>%s</p>" % LEAK))),
            "príloha csv": eml(["Subject: x"], ([text], "čistá časť"),
                               (["Content-Type: application/octet-stream; name=\"ludia.CSV\"",
                                 "Content-Disposition: attachment; filename=\"ludia.CSV\"",
                                 "Content-Transfer-Encoding: base64"], b64(LEAK))),
        }
        for name, message in cases.items():
            self.assertEqual(self.both("raw/mail.eml", message), [("email", None), ("phone", None)], name)
            self.assertEqual(self.both("raw/mail.eml", message.replace("\n", "\r\n")),
                             [("email", None), ("phone", None)], name)
        message = eml(["Subject: x"], ([text, "Content-Transfer-Encoding: quoted-printable"], qp))
        self.assertEqual(self.both("raw/mail.eml", message), [("email", None), ("email", None), ("phone", None)])
        nested = eml(["Subject: x"], ([text], "čistá"), (["Content-Type: message/rfc822"], cases["base64"]))
        self.assertEqual(self.both("raw/mail.eml", nested), [("email", None), ("phone", None)])

    def test_eml_encoded_headers(self):
        word = "=?utf-8?B?%s?=" % base64.b64encode("Ján Malý <klient@banka.sk>".encode("utf-8")).decode("ascii")
        self.assertEqual(self.both("raw/mail.eml", eml(["Subject: " + word], ([], "text"))), [("email", None)])
        word = "=?iso-8859-2?Q?volaj_0905_123_456_=E1?="
        self.assertEqual(self.both("raw/mail.eml", eml(["Subject: " + word], ([], "text"))), [("phone", None)])

    def test_soft_line_break_does_not_cut_an_allowed_domain(self):
        """`info@example.co=⏎m` v surovom texte vyzerá ako cudzia doména."""
        body = "dlhy text " * 6 + "info@example.co=\nm\n"
        message = eml(["Subject: x"], (["Content-Type: text/plain", "Content-Transfer-Encoding: quoted-printable"],
                                        body))
        self.assertEqual(self.both("raw/mail.eml", message), [])

    def test_plain_eml_keeps_line_numbers_and_broken_eml_is_scanned(self):
        self.assertEqual(self.both("raw/mail.eml", eml(["Subject: x"], ([], LEAK))), [("email", 4), ("phone", 4)])
        for data in (b"=?utf-8?B?!!!?= klient@banka.sk\n", b"\x00\x01=?x?q?=?= klient@banka.sk",
                     b"Subject: =?utf-8?B?xx?=\nContent-Type: multipart/mixed\nContent-Transfer-Encoding: base64\n\n"
                     b"klient@banka.sk\n"):
            self.assertEqual([code for code, _line in self.both("raw/mail.eml", data)], ["email"], data)


class UnscannedTest(ScopeBase):
    """Audit 0.1.10, A3: čo sa prehľadať nedá, sa ohlási."""

    def unscanned(self, staged=False):
        return [f for f in self.run_check(staged) if f.code == "unscanned"]

    def test_one_aggregated_warning(self):
        self.assertEqual(self.unscanned(), [])
        for rel in ("raw/a.pdf", "raw/b.PDF", "raw/c.docx", "raw/hlbsie/foto.jpg", "raw/bez-pripony",
                    "wiki/topics/x.png",
                    "raw/.DS_Store", "raw/.gitkeep", "raw/.skryty", "raw/.git/objects/ab", "outbox/list.pdf"):
            put_bytes(self, rel, b"%PDF klient@banka.sk")
        found = self.unscanned()
        self.assertEqual([(f.level, f.path) for f in found], [("warning", "raw")])
        self.assertIn("6 súboroch", found[0].msg)
        for needle in (".pdf: 2", ".docx: 1", ".jpg: 1", ".png: 1", "bez prípony: 1"):
            self.assertIn(needle, found[0].msg)

    def test_symlinked_folder_and_scan_raw_off(self):
        outside = os.path.join(self.tmp, "inde")
        os.makedirs(outside)
        os.symlink(outside, self.path("raw/inde"))
        found = self.unscanned()
        self.assertEqual(len(found), 1)
        self.assertIn("symlink", found[0].msg)
        text = read(self.path("wiki/wiki.yaml"))
        self.put("wiki/wiki.yaml", text.replace("scan_raw: true", "scan_raw: false"))
        self.assertEqual(self.unscanned(), [])

    def test_staged_file_missing_on_disk_is_counted(self):
        put_bytes(self, "raw/a.pdf", b"%PDF")
        self.git("add", "raw/a.pdf")
        self.assertIn("1 súbor", self.unscanned(staged=True)[0].msg)
        os.remove(self.path("raw/a.pdf"))
        self.assertEqual(self.unscanned(), [])
        self.assertEqual(len(self.unscanned(staged=True)), 1)

    def test_unreadable_folder_is_an_error(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root prečíta aj priečinok bez práva")
        self.put("raw/zamknute/a.txt", LEAK)
        os.chmod(self.path("raw/zamknute"), 0)
        self.addCleanup(os.chmod, self.path("raw/zamknute"), 0o755)
        found = [(f.code, f.level) for f in self.run_check() if f.path == "raw/zamknute"]
        self.assertEqual(found, [("unreadable", "error")])


class ImmutableTest(ScopeBase):
    """Audit 0.1.10, A8: zmena nemenného zdroja je upozornenie."""

    def setUp(self):
        super(ImmutableTest, self).setUp()
        self.put("raw/2026-01-01-call.txt", "Zápis\n")
        self.put("wiki/sources/2026-01-01-call.md", "---\ntitle: Call\ntype: source\ndate: 2026-01-01\n---\n# Call\n")
        self.build()
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "-m", "update: call").returncode, 0)

    def immutable(self):
        return sorted((f.path, f.level) for f in self.run_check(staged=True) if f.code == "immutable")

    def test_new_files_are_fine(self):
        self.put("raw/2026-01-02-call.txt", "Zápis\n")
        self.git("rm", "-q", "raw/.gitkeep")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), [])

    def test_modified_and_deleted(self):
        self.put("raw/2026-01-01-call.txt", "Zápis, doplnené\n")
        self.git("rm", "-q", "wiki/sources/2026-01-01-call.md")
        self.assertEqual(self.immutable(), [("wiki/sources/2026-01-01-call.md", "warning")])
        self.git("add", "-A")
        self.assertEqual(self.immutable(), [("raw/2026-01-01-call.txt", "warning"),
                                            ("wiki/sources/2026-01-01-call.md", "warning")])
        self.assertNotIn("immutable", [f.code for f in self.run_check()])

    def test_mode_change_only_is_fine(self):
        os.chmod(self.path("raw/2026-01-01-call.txt"), 0o755)
        self.git("add", "-A")
        self.assertEqual(self.immutable(), [])


class SubdirProjectTest(Base):
    """Audit 0.1.10, A10: projekt je priečinok väčšieho repa."""
    def setUp(self):
        super(SubdirProjectTest, self).setUp()
        shutil.rmtree(self.path(".git"))
        self.git("init", "-q")
        self.git("config", "user.email", EMAIL)
        self.git("config", "user.name", "Tester")
        self.build()
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "-m", "x").returncode, 0)

    def git(self, *args):
        return sh(["git"] + list(args), self.tmp)

    def test_staged_blob_and_page_count(self):
        self.put("raw/účet.txt", LEAK)
        with open(os.path.join(self.tmp, "mimo.txt"), "w") as handle:
            handle.write("klient@banka.sk\n")
        self.git("add", "-A")
        self.put("raw/účet.txt", "x\n")
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("[email] raw/účet.txt:2", out)
        self.assertNotIn("mimo.txt", out)

    def test_changed_uses_project_paths(self):
        self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[zlý](nie.md)\n")
        self.build()
        self.assertIn("wiki/topics/a.md:9", self.wiki("check", "--changed")[1])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "y")
        with open(os.path.join(self.tmp, "mimo.txt"), "w") as handle:
            handle.write("x\n")
        self.assertNotIn("nie.md", self.wiki("check", "--changed")[1])
        self.git("mv", "proj/wiki/topics/a.md", "proj/wiki/topics/b.md")
        self.assertIn("wiki/topics/b.md:9", self.wiki("check", "--changed")[1])

    def test_changed_with_project_folder_written_differently(self):
        """Priečinok projektu má na disku iný zápis než v indexe (veľkosť písmen), alebo má názov v NFD."""
        for name, precompose in (("Proj", "true"), (unicodedata.normalize("NFD", "účty"), "false"),
                                 (unicodedata.normalize("NFD", "dôkazy"), "true")):
            self.git("config", "core.precomposeunicode", precompose)
            self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n")
            self.put("wiki/topics/b.md", TOPIC_HEAD + "# B\n[starý](nieto.md)\n")
            self.build()
            if name != "Proj":
                self.move(name)
            self.git("add", "-A")
            self.git("commit", "-q", "-m", name)
            self.move(name)
            self.put("wiki/topics/a.md", TOPIC_HEAD + "# A\n[zlý](nie.md)\n")
            out = self.wiki("check", "--changed")[1]
            self.assertIn("wiki/topics/a.md:9: odkaz `nie.md`", out, name)
            if name != "Proj":          # pri inej veľkosti písmen git projekt v indexe nenájde: radšej viac nálezov
                self.assertNotIn("nieto.md", out, name)

    def move(self, name):
        old, self.root = self.root, os.path.join(self.tmp, name)
        os.rename(old, old + "-x")
        os.rename(old + "-x", self.root)


class SensitiveReuseTest(Base):
    """Audit WS-R2, P5: stránky sa na citlivé údaje nečítajú druhý raz."""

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


if __name__ == "__main__":
    unittest.main()
