# -*- coding: utf-8 -*-
"""0.1.13: e-maily a telefóny v commite, keď disk a index nie sú to isté (B-15 až B-18): priečinok nahradený symlinkom,
`Raw/` a NFD v indexe, cieľ symlinku. To isté v `raw_dirs` overuje `test_raw_dirs`, projekt v podpriečinku repa
`test_repo_place`.

Spustenie: cd tool/tests && python3 -m unittest test_staged -v
"""
import os
import re
import shutil
import sys
import unicodedata
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Base, put_bytes, sh  # noqa: E402

from wikitool import check, config  # noqa: E402

KNOWN, NEW = "a@znamy.sk", "b@novy.sk"
SOURCE = "---\ntitle: Call\ntype: source\ndate: 2026-01-01\nactors: []\nraw: %s\n---\n# Call\n"
MAIL = ("Subject: x\nContent-Type: multipart/mixed; boundary=b\n\n--b\nContent-Type: application/pdf; name=a.pdf\n"
        "Content-Transfer-Encoding: base64\n\nJVBERg==\n--b--\n")


def nfd(text):
    return unicodedata.normalize("NFD", text)


class StagedBase(Base):
    def setUp(self):
        super(StagedBase, self).setUp()
        self.commit_all()

    def git(self, *args, **kw):
        res = sh(["git"] + list(args), kw.get("cwd", self.root))
        self.assertEqual(res.returncode, 0, (args, res.stdout))
        return res.stdout

    def commit_all(self):
        self.build()
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "update: x")

    def stage(self, rel, text):
        self.put(rel, text)
        self.git("add", "-A")

    def stage_blob(self, rel, text, mode="100644"):
        """Vloží obsah do indexu presne pod cestou `rel` (aj NFD či iná veľkosť písmen), disk nemení."""
        put_bytes(self, "../blob", text.encode("utf-8"))
        sha = self.git("hash-object", "-w", "../blob").strip()
        self.git("-c", "core.precomposeunicode=false", "-c", "core.ignorecase=false", "update-index", "--add",
                 "--cacheinfo", "%s,%s,%s" % (mode, sha, rel))

    def folds(self):
        return os.path.exists(self.path("RAW"))

    def spell(self, folder):
        """Priečinok projektu (`Raw`) má na disku aj v gite iné písmená, než pozná wiki."""
        if not self.folds():
            self.skipTest("disk rozlišuje veľkosť písmen: je to iný priečinok")
        os.rename(self.path(folder.lower()), self.path("docasny"))
        os.rename(self.path("docasny"), self.path(folder))
        self.git("rm", "-r", "-q", "--cached", ".")
        self.commit_all()

    def hook(self, cwd=None):
        """(kód, výstup) skutočného commitu cez hook pre-commit."""
        res = sh(["git", "commit", "-q", "-m", "update: x"], cwd or self.root)
        return res.returncode, res.stdout

    def assertStopped(self, *places):
        code, out = self.hook()
        self.assertEqual((code, re.findall(r"CHYBA \[(?:email|phone)\] ([^\n]*?): ", out)), (1, list(places)), out)
        return out


class LinkedFolderTest(StagedBase):
    """B-15: sken disku do priečinka, ktorý je symlink, nevojde, ale súbor za ním sa otvorí a obsah je rovnaký."""
    def swap(self, rel, away):
        shutil.move(self.path(rel), away)
        os.symlink(away, self.path(rel))

    def test_new_address_is_found(self):
        for number, (link, rel) in enumerate((("raw/x", "raw/x/a.md"), ("raw/x/y", "raw/x/y/a.md"),
                                              ("raw/x", "raw/x/y/z/a.md"), ("wiki/work/x", "wiki/work/x/a.txt"))):
            self.stage(rel, NEW + "\n")
            self.swap(link, os.path.join(self.tmp, "inde%d" % number))
            out = self.assertStopped(rel + ":1")
            self.assertNotIn("git add", out)            # na disku je to isté
            os.remove(self.path(link))
            self.git("reset", "-q", "--hard")

    def test_target_inside_the_project(self):
        """Známa adresa v cieli symlinku neskryje tú istú novú pod inou cestou."""
        self.put("raw/z/a.md", NEW + "\n")
        self.wiki("check", "--update-baseline")
        self.commit_all()
        self.stage("raw/x/a.md", NEW + "\n")
        shutil.rmtree(self.path("raw/x"))
        os.symlink("z", self.path("raw/x"))
        self.assertStopped("raw/x/a.md:1")

    def test_known_address_passes(self):
        self.put("raw/x/a.md", KNOWN + "\n")
        self.wiki("check", "--update-baseline")
        self.git("add", "-A")
        self.swap("raw/x", os.path.join(self.tmp, "inde"))
        self.assertEqual(self.hook(), (0, ""))

    def test_file_replaced_by_a_link(self):
        for target, text in (("obsah", NEW + "\n"), ("cisty", "x\n"), ("priecinok", None), ("nie-je", None)):
            self.stage("raw/a.md", NEW + "\n")
            os.remove(self.path("raw/a.md"))
            target = os.path.join(self.tmp, target)
            if text:
                with open(target, "w") as handle:
                    handle.write(text)
            elif target.endswith("priecinok"):
                os.mkdir(target)
            os.symlink(target, self.path("raw/a.md"))
            self.assertStopped("raw/a.md:1")
            os.remove(self.path("raw/a.md"))
            self.git("reset", "-q", "--hard")


class SpellingTest(StagedBase):
    """B-16 a B-17: git zapisuje cestu do `raw/` a `wiki/` inak než sken disku."""
    FILES = (("Raw", "Raw/a.md", "raw/a.md"), ("Wiki", "Wiki/work/a.txt", "wiki/work/a.txt"),
             ("WIKI", "WIKI/a.txt", "wiki/a.txt"),
             (None, nfd("raw/správa.md"), nfd("raw/správa.md")),
             (None, nfd("wiki/work/zápisy/a.txt"), nfd("wiki/work/zápisy/a.txt")))

    def start(self, folder):
        """Nový projekt; `folder` má na disku aj v gite iné písmená."""
        StagedBase.setUp(self)
        if not self.folds():
            self.skipTest("disk rozlišuje veľkosť písmen aj tvar Unicode")
        self.git("config", "core.precomposeunicode", "true")
        if folder:
            self.spell(folder)

    def test_scope_does_not_depend_on_spelling(self):
        """Na každom disku: aj keď sú `Raw/` a `raw/` dva priečinky, na inom počítači to bude jeden."""
        for rel in ("Raw/c.md", "RAW/x/c.md", "Wiki/c.txt", "WIKI/work/c.txt", nfd("raw/zápis.md")):
            self.stage_blob(rel, NEW + "\n")
            self.assertStopped(rel + ":1")
            self.git("reset", "-q")

    def test_changed_pages_are_counted_in_other_letter_case(self):
        """B-24: upravené stránky pod `Wiki/` sa rátajú; generované a archív sa nerátajú ani tam."""
        rels = ["Wiki/topics/t%d.md" % n for n in range(7)] + ["Wiki/brief.md", "Wiki/archive/a.md"]
        for text in ("a\n", "b\n"):
            for rel in rels:
                self.stage_blob(rel, text)
            if text == "a\n":
                self.git("commit", "-q", "--no-verify", "-m", "x")
        self.assertIn("commit mení 7 existujúcich stránok wiki", self.wiki("check", "--staged")[1])

    def test_other_folders_stay_out(self):
        for rel in ("Raw-stare/c.md", "docs/raw/c.md", "Outbox/c.md", "Raw"):
            self.stage_blob(rel, NEW + "\n")
        self.assertEqual(self.hook(), (0, ""))

    def test_new_address_is_one_error_on_the_disk_path(self):
        for folder, disk, walked in self.FILES:
            self.start(folder)
            self.stage(disk, NEW + "\n")
            self.put(disk, "x\n")
            index = [rel for rel in self.git("diff", "--cached", "--name-only", "-z").split("\0")
                     if rel.endswith(disk[-3:])]
            self.assertEqual(len(index), 1)
            self.assertNotEqual(index[0], walked)
            out = self.assertStopped(walked + ":1")
            self.assertRegex(out, r"spusti `git add '?%s'?`" % re.escape(index[0]))

    def test_known_address_and_ordinary_commit_pass(self):
        for folder, disk, _walked in self.FILES:
            for text in ("x\n", "úprava\n%s\n" % KNOWN):
                self.start(folder)
                self.put(disk, KNOWN + "\n")
                self.wiki("check", "--update-baseline")
                self.git("add", "-A")
                self.put(disk, text)
                self.assertEqual(self.hook(), (0, ""), (disk, text))

    def test_two_index_entries_are_two_files(self):
        self.stage("raw/c.md", KNOWN + "\n")
        self.wiki("check", "--update-baseline")
        self.commit_all()
        self.stage_blob("Raw/c.md", KNOWN + "\n")
        self.assertStopped("Raw/c.md:1")

    def test_baseline_file_is_never_scanned(self):
        """Kľúč nálezu môže mať adresu v názve súboru."""
        for folder in (None, "Wiki"):
            self.start(folder)
            name = "%s/checks/baseline.txt" % (folder or "wiki")
            self.stage(name, "broken-ref|raw/%s.md|x\n" % NEW)
            self.put(name, "")
            self.assertEqual(self.hook(), (0, ""), name)

    def test_git_add_from_the_message_works(self):
        rel = nfd("raw/správa.md")
        self.start(None)
        self.put("raw/správa.md", "x\n")
        self.stage_blob(rel, NEW + "\n")
        out = self.assertStopped("raw/správa.md:1")
        res = sh(["sh", "-c", re.search(r"spusti `(git .*)`", out).group(1)], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(self.hook()[0], 0)
        self.assertEqual(self.git("-c", "core.precomposeunicode=false", "show", "HEAD:" + rel), "x\n")

    def test_unscanned_file_is_counted_once(self):
        for disk, index in (("raw/a.pdf", "Raw/a.pdf"), (nfd("raw/správa.pdf"), "raw/správa.pdf"),
                            (nfd("wiki/správa.png"), "wiki/správa.png"), (nfd("raw/správa.eml"), "raw/správa.eml")):
            self.start(None)
            self.put(disk, MAIL)
            self.stage_blob(index, MAIL + "\n")         # iný obsah: prílohu nájde aj sken indexu
            self.assertRegex(self.wiki("check", "--staged")[1], r"\[unscanned\] \w+: v 1 súbore ", disk)

    def test_unscanned_file_missing_on_disk_is_counted(self):
        self.stage_blob("Raw/a.pdf", "x")
        self.assertRegex(self.wiki("check", "--staged")[1], r"\[unscanned\] Raw: v 1 súbore ")

    def test_changed_source_is_announced(self):
        for folder, rel in (("Raw", "Raw/a.txt"), ("Wiki", "Wiki/sources/2026-01-01-call.md")):
            self.start(folder)
            self.put(rel, SOURCE % "[]")
            self.commit_all()
            self.stage(rel, SOURCE % "[]" + "zmena\n")
            code, out = self.hook()
            self.assertEqual(code, 0, out)
            self.assertIn("uložený zdroj (%s)" % rel, out)

    def test_changed_original_linked_from_a_page(self):
        self.start("Wiki")
        self.put("docs/a.md", "x\n")
        with open(self.path("wiki/wiki.yaml"), "a") as handle:
            handle.write("raw_dirs: [docs]\n")
        self.put("wiki/sources/2026-01-01-call.md", SOURCE % "[docs/a.md]")
        self.put("wiki/work/2026-01-01-call.md", SOURCE % "[docs/b.md]")        # nie je v sources/: nič nechráni
        self.put("docs/b.md", "x\n")
        self.commit_all()
        for name in ("a.md", "b.md"):
            self.stage("docs/" + name, "zmena\n")
        self.git("rm", "-q", "-f", "Wiki/work/2026-01-01-call.md")
        code, out = self.hook()
        self.assertEqual(code, 0, out)
        self.assertIn("1 uložený zdroj (docs/a.md)", out)

    def test_raw_field_keeps_the_exact_spelling(self):
        """`raw: Raw/…` by na disku, ktorý písmená rozlišuje, nikam neviedlo."""
        self.put("raw/a.txt", "x\n")
        self.put("wiki/sources/2026-01-01-call.md", SOURCE % "[Raw/a.txt]")
        self.assertIn("broken-ref", self.codes("error"))


class LinkTargetTest(StagedBase):
    """Symlink nesie v commite text svojho cieľa; cloudové priečinky majú v ceste adresu účtu."""
    def test_address_in_the_target(self):
        for rel in ("raw/zmluvy", "raw/zmluva.md", "wiki/work/x", "Raw/y"):
            self.stage_blob(rel, "/Users/x/Library/CloudStorage/GoogleDrive-%s/My Drive/Zmluvy" % NEW, "120000")
            out = self.assertStopped(rel)
            self.assertIn("v cieli symlinku", out)
            self.assertNotIn("git add", out)
            self.git("reset", "-q")

    def test_whole_folder_is_a_link(self):
        """`raw/` v cloude je najbežnejší prípad; symlink je potom priečinok sám, nie súbor v ňom."""
        with open(self.path("wiki/wiki.yaml"), "a") as handle:
            handle.write("raw_dirs: [docs/zmluvy]\n")
        self.put("docs/zmluvy/a.md", "x\n")
        self.commit_all()
        for rel in ("raw", "Raw", "wiki", "docs/zmluvy", "docs", "wiki/checks/baseline.txt"):
            self.git("rm", "-r", "-q", "--cached", "--ignore-unmatch", rel)
            self.stage_blob(rel, "../GoogleDrive-%s/x" % NEW, "120000")
            self.assertStopped(rel)
            self.git("reset", "-q")

    def test_real_link_in_place_of_raw(self):
        away = os.path.join(self.tmp, "GoogleDrive-" + NEW, "raw")
        shutil.move(self.path("raw"), away)
        os.symlink(away, self.path("raw"))
        self.git("add", "-A")
        self.assertStopped("raw")

    def test_target_is_a_path_not_a_document(self):
        """Prípona symlinku nehovorí nič o tom, ako čítať cestu v ňom."""
        self.stage_blob("raw/x.eml", "a: b\nContent-Transfer-Encoding: base64\n\n/x/%s" % NEW, "120000")
        self.stage_blob("raw/y.rtf", "/x/moj\\_" + NEW, "120000")
        self.assertStopped("raw/x.eml", "raw/y.rtf")
        self.assertIn(NEW, self.git("show", ":raw/x.eml"))

    def test_real_link(self):
        away = os.path.join(self.tmp, "GoogleDrive-" + NEW)
        os.makedirs(away)
        os.symlink(away, self.path("raw/zmluvy"))
        self.git("add", "-A")
        self.assertStopped("raw/zmluvy")

    def test_file_behind_the_link_is_not_read(self):
        """Môže to byť veľké video alebo súbor, ktorý by cloud musel najprv stiahnuť."""
        with open(os.path.join(self.tmp, "video.mp4"), "w") as handle:
            handle.write("x\n")
        os.symlink("../../video.mp4", self.path("raw/video.mp4"))
        self.git("add", "-A")
        opened, real = [], open
        with mock.patch.object(check, "open", lambda path, *args: opened.append(path) or real(path, *args), create=True):
            self.wiki("check", "--staged")
        self.assertNotIn(self.path("raw/video.mp4"), opened)

    def test_ordinary_links_are_silent(self):
        self.put("raw/b.md", "x\n")
        self.put("outbox/x.md", "x\n")
        for rel, target in (("raw/a.md", "b.md"), ("raw/x", "../outbox"), ("outbox/o", "GoogleDrive-" + NEW)):
            os.symlink(target, self.path(rel))
        self.git("add", "-A")
        self.assertRegex(self.wiki("check", "--staged")[1], r"v 1 súbore .*\(symlink na priečinok: 1\)")
        self.assertEqual(self.hook(), (0, ""))


class ReplacedObjectTest(StagedBase):
    def test_commit_carries_the_original_object(self):
        self.stage("raw/a.md", NEW + "\n")
        real = self.git("rev-parse", ":raw/a.md").strip()
        self.put("raw/a.md", "x\n")
        self.git("replace", real, self.git("hash-object", "-w", "raw/a.md").strip())
        self.assertStopped("raw/a.md:1")


class RepositoryRootTest(StagedBase):
    def test_no_extra_git_command(self):
        """Hook beží pri každom commite: bežný projekt sa gitu pýta len na pripravené súbory."""
        calls, real = [], check.git
        with mock.patch.object(check, "git", lambda args, *rest, **kw: calls.append(args[0]) or real(args, *rest, **kw)):
            self.wiki("check", "--staged", "--quiet")
        self.assertEqual(calls, ["diff"])

    def test_place_of_the_project_is_asked_only_in_a_subfolder(self):
        with mock.patch.object(config, "git", side_effect=AssertionError):
            self.assertEqual(self.wiki("check", "--staged", "--quiet"), (0, ""))


if __name__ == "__main__":
    unittest.main()
