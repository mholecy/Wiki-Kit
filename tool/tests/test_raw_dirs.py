# -*- coding: utf-8 -*-
"""0.1.13: originály zdrojov mimo `raw/` (`raw_dirs` vo wiki.yaml): pole `raw:`, e-maily a telefóny, `immutable`.

Spustenie: cd tool/tests && python3 -m unittest test_raw_dirs -v
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, Base, put_bytes, sh  # noqa: E402

from wikitool import check, config  # noqa: E402
from wikitool.util import read  # noqa: E402

LEAK = "Zápis\nkontakt: klient@banka.sk\n"
SOURCE = "---\ntitle: Call\ntype: source\ndate: 2026-01-01\nactors: []\nraw: %s\n---\n# Call\n"


def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0


class RawDirsBase(Base):
    raw_dirs = "[docs/zmluvy]"

    def setUp(self):
        super(RawDirsBase, self).setUp()
        self.plain_config = read(self.path("wiki/wiki.yaml"))
        self.put("docs/zmluvy/a.md", "Zmluva\n")
        self.set_raw_dirs(self.raw_dirs)

    def set_raw_dirs(self, value, extra=""):
        line = "" if value is None else "raw_dirs: %s\n" % value
        self.put("wiki/wiki.yaml", self.plain_config + "\n" + line + extra)

    def git(self, *args):
        return sh(["git"] + list(args), self.root)

    def commit(self):
        self.build()
        self.git("add", "-A")
        res = self.git("commit", "-q", "--no-verify", "-m", "update: x")
        self.assertEqual(res.returncode, 0, res.stdout)

    def run_check(self, staged=False):
        return check.Checker(config.load(self.root), today=TODAY).run(staged=staged)

    def found(self, code, staged=False):
        return [f for f in self.run_check(staged) if f.code == code]

    def stage_blob(self, rel, text):
        """Vloží obsah do indexu presne pod cestou `rel` (aj NFD či iná veľkosť písmen), disk nemení."""
        put_bytes(self, "blob.tmp", text.encode("utf-8"))
        sha = self.git("hash-object", "-w", "blob.tmp").stdout.strip()
        os.remove(self.path("blob.tmp"))
        res = self.git("-c", "core.precomposeunicode=false", "update-index", "--add", "--cacheinfo",
                       "100644,%s,%s" % (sha, rel))
        self.assertEqual(res.returncode, 0, res.stdout)


class RawDirsConfigTest(RawDirsBase):
    def test_empty_values_mean_none(self):
        for value in (None, "null", "[]"):
            self.set_raw_dirs(value)
            self.assertEqual(self.found("raw-dirs") + self.found("config"), [], value)
            self.assertEqual(config.load(self.root).raw_dirs, [], value)

    def test_valid_items_are_cleaned(self):
        self.put("docs/zapisy/b.md", "x\n")
        self.set_raw_dirs('[" docs/zmluvy/ ", docs/zapisy]')
        self.assertEqual(self.found("raw-dirs"), [])
        self.assertEqual(config.load(self.root).raw_dirs, ["docs/zmluvy", "docs/zapisy"])

    def test_each_bad_value_is_one_error(self):
        self.put("docs/subor.md", "x\n")
        os.symlink(self.path("docs/zmluvy"), self.path("docs/odkaz"))
        os.symlink(self.tmp, self.path("von"))
        os.makedirs(os.path.join(self.tmp, "inde"))
        overlaps = ("[raw]", "[Raw]", "[raw/x]", "[wiki]", "[wiki/sources]", "[outbox]", "[tools]", "[tools/wiki]",
                    "[app]", "[app/docs]", "[sluzba]", "[docs/zmluvy, docs/zmluvy]", "[docs/zmluvy, Docs/Zmluvy]",
                    "[docs/zmluvy, docs]", "[docs, docs/zmluvy]")
        for value in overlaps + (
                      "docs/zmluvy", "{a: b}", "5", "true", "[5]", "[null]", "['']", "[[a]]", "[/tmp]", "['/']",
                      "[docs/../docs]", "['..']", "['.']", "[./docs]", "[docs//zmluvy]", "[.git]", "[docs/.skryte]",
                      "['docs\\zmluvy']", '["docs/a\\nb"]', '["docs/a\\0b"]',
                      '["docs/a\\u2028b"]', '["docs/a\\u2029b"]', '["docs/zmluvy\\n/"]',
                      "[docs/nie-je]", "[docs/subor.md]",
                      "[docs/subor.md/x]", "[docs/odkaz]", "[von/inde]", "[2026-01-02]"):
            self.set_raw_dirs(value, "repos: ['.', sluzba]\n")
            text = read(self.path("wiki/wiki.yaml"))
            self.put("wiki/wiki.yaml", text.replace("repo: null", "repo: app"))
            found = self.found("raw-dirs")
            self.assertEqual([(f.level, f.path) for f in found], [("error", "wiki/wiki.yaml")], value)
            self.assertIn("`raw_dirs`", found[0].msg, value)
            self.assertEqual(self.found("config"), [], value)
            self.assertTrue(found[0].msg.isprintable(), (value, found[0].msg))
            self.assertEqual("prekrýva" in found[0].msg, value in overlaps, (value, found[0].msg))

    def test_unusual_but_legal_names_are_accepted(self):
        for name in ("docs/s\u00a0medzerou", "docs/cafe\u0301", "docs/t\u00edm-\U0001f469\u200d\U0001f4bb"):
            self.put(name + "/a.md", "x\n")
            self.set_raw_dirs('["%s"]' % name)
            self.assertEqual(self.found("raw-dirs"), [], ascii(name))
            self.assertEqual(config.load(self.root).raw_dirs, [name], ascii(name))

    def test_overlap_ignores_a_trailing_slash(self):
        for one, two in (("docs", "docs/"), ("docs/", "Docs"), ("docs/", "docs/zmluvy"), ("docs/zmluvy/", "docs")):
            self.assertTrue(config.paths_overlap(one, two), (one, two))
            self.assertTrue(config.paths_overlap(two, one), (two, one))
        self.assertFalse(config.paths_overlap("docs/", "docs-stare"))

    def test_message_shows_the_value_as_written(self):
        for value, shown in (("[null]", "`null`"), ("[2026-01-02]", "`2026-01-02`"), ('["a\\0b"]', "`a\\x00b`"),
                             ('["a\\u2028b"]', "`a\\u2028b`")):
            self.set_raw_dirs(value)
            self.assertIn(shown, self.found("raw-dirs")[0].msg, value)

    def test_good_items_are_scanned_beside_a_bad_one(self):
        self.put("docs/zmluvy/a.md", LEAK)
        self.set_raw_dirs("[docs/nie-je, docs/zmluvy]")
        self.assertEqual(len(self.found("raw-dirs")), 1)
        self.assertEqual([f.path for f in self.found("email")], ["docs/zmluvy/a.md"])

    def test_missing_folder_says_how_to_fix_it(self):
        self.set_raw_dirs("[docs/nie-je]")
        self.assertIn("odstráň ho z `raw_dirs`", self.found("raw-dirs")[0].msg)

    @unittest.skipIf(is_root(), "root prečíta aj priečinok bez práva")
    def test_unreadable_parent_is_not_reported_as_missing(self):
        os.chmod(self.path("docs"), 0)
        self.addCleanup(os.chmod, self.path("docs"), 0o755)
        found = self.found("raw-dirs")
        self.assertEqual(len(found), 1)
        self.assertIn("nedá prečítať", found[0].msg)
        self.assertNotIn("odstráň", found[0].msg)

    def test_baseline_never_hides_it(self):
        self.build()
        self.set_raw_dirs("docs/zmluvy")
        self.wiki("check", "--update-baseline")
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)
        self.assertIn("[raw-dirs]", out)

    def test_typo_suggests_raw_dirs(self):
        self.set_raw_dirs(None, "raw_dir: [docs/zmluvy]\n")
        self.assertEqual([f.msg for f in self.found("config")], ["neznámy kľúč `raw_dir`; mal si na mysli `raw_dirs`?"])


class RawFieldTest(RawDirsBase):
    def broken(self, *values):
        self.put("wiki/sources/2026-01-01-call.md", SOURCE % ("[%s]" % ", ".join(values)))
        return [f.detail for f in self.found("broken-ref")]

    def test_only_paths_inside_the_folder(self):
        self.put("docs/zmluvy/2026-01/x.md", "x\n")
        self.put("docs/zmluvy-stare/x", "x\n")
        self.put("docs/x", "x\n")
        self.put("raw/2026-01-01-call.txt", "x\n")
        self.assertEqual(self.broken("docs/zmluvy/a.md", "docs/zmluvy/2026-01", "docs/zmluvy/2026-01/",
                                     "raw/2026-01-01-call.txt"), [])
        bad = ["docs/zmluvy", "docs/zmluvy/", "docs/zmluvy/nie-je.md", "docs/zmluvy/../x", "docs/zmluvy-stare/x", "docs/x"]
        self.assertEqual(self.broken(*bad), ["raw " + value for value in bad])

    def test_message_names_the_folders(self):
        self.broken("docs/x")
        self.assertIn("`docs/zmluvy/`", self.found("broken-ref")[0].msg)
        self.put("docs/zapisy/b.md", "x\n")
        self.set_raw_dirs("[docs/zmluvy, docs/zapisy]")
        self.assertIn("v `raw/`, `docs/zmluvy/` alebo `docs/zapisy/`)", self.found("broken-ref")[0].msg)
        self.set_raw_dirs(None)
        self.assertEqual(self.broken("docs/zmluvy/a.md"), ["raw docs/zmluvy/a.md"])
        self.assertEqual(self.found("broken-ref")[0].msg,
                         "`raw: docs/zmluvy/a.md` neexistuje (cesta od koreňa projektu, v `raw/`)")


class SensitiveTest(RawDirsBase):
    raw_dirs = '[docs/zmluvy, "docs/zápisy"]'

    def setUp(self):
        super(SensitiveTest, self).setUp()
        self.put("docs/zápisy/b.md", "x\n")
        self.commit()

    def emails(self, staged=False):
        return [f.path for f in self.found("email", staged)]

    def test_disk_and_index(self):
        self.put("docs/zmluvy/a.md", LEAK)
        self.put("docs/ine/a.md", LEAK)
        self.assertEqual(self.emails(), ["docs/zmluvy/a.md"])
        self.assertIn("miesto v snímke označ", self.found("email")[0].msg)
        self.git("add", "-A")
        self.put("docs/zmluvy/a.md", "čisté\n")
        self.assertEqual(self.emails(), [])
        self.assertEqual(self.emails(staged=True), ["docs/zmluvy/a.md"])
        code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)

    def test_scan_raw_off(self):
        self.put("docs/zmluvy/a.md", LEAK)
        self.git("add", "-A")
        self.put("wiki/wiki.yaml", read(self.path("wiki/wiki.yaml")).replace("scan_raw: true", "scan_raw: false"))
        self.assertEqual(self.emails(staged=True), [])

    def test_unscanned_counts_the_folder(self):
        put_bytes(self, "docs/zmluvy/a.pdf", b"%PDF")
        put_bytes(self, "docs/ine.pdf", b"%PDF")
        self.assertIn("1 súbore", self.found("unscanned")[0].msg)

    def test_index_path_in_other_case_or_unicode_form(self):
        for rel in ("Docs/Zmluvy/c.md", unicodedata.normalize("NFD", "docs/zápisy/c.md")):
            self.stage_blob(rel, LEAK)
            self.assertIn(rel, self.git("-c", "core.quotepath=false", "ls-files", "-z").stdout.split("\0"))
            self.assertEqual(self.emails(staged=True), [rel])
            self.git("reset", "-q")

    def test_same_content_is_skipped_only_when_the_disk_scan_read_that_path(self):
        """Disk, ktorý rozlišuje veľkosť písmen: `Docs/zmluvy` sken neprejde, v indexe a na disku je to isté."""
        rel = "Docs/zmluvy/c.md"
        self.stage_blob(rel, LEAK)
        self.put("inde/c.md", LEAK)
        real_open = open

        def fake_open(path, *args, **kw):
            same = isinstance(path, str) and path == self.path(rel)
            return real_open(self.path("inde/c.md") if same else path, *args, **kw)
        with mock.patch.object(check, "open", fake_open, create=True):
            found = self.found("email", staged=True)
        self.assertEqual([f.path for f in found], [rel])
        self.assertNotIn("nie v súbore na disku", found[0].msg)

    def test_same_content_on_the_scanned_path_is_reported_once(self):
        self.put("docs/zmluvy/a.md", LEAK)
        self.git("add", "-A")
        found = self.found("email", staged=True)
        self.assertEqual(len(found), 1)
        self.assertNotIn("git add", found[0].msg)


class SpellingTest(RawDirsBase):
    """Git zapisuje cestu inak než sken disku (B-10): iná veľkosť písmen v `raw_dirs`, alebo NFD názov na disku."""
    KNOWN, NEW = "a@znamy.sk", "b@novy.sk"
    # (súbor na disku, ako ho pomenuje sken disku)
    FILES = (("Docs/Zmluvy/c.md", "docs/zmluvy/c.md"),
             (unicodedata.normalize("NFD", "docs/zmluvy/správa.md"),) * 2)

    def folds(self):
        return os.path.exists(self.path("DOCS"))

    def known(self, disk):
        """Projekt so súborom `disk`, ktorého e-mail je v baseline; vráti jeho cestu v indexe."""
        RawDirsBase.setUp(self)
        if not self.folds():
            self.skipTest("disk rozlišuje veľkosť písmen aj tvar Unicode")
        shutil.rmtree(self.path("docs"))
        self.put(disk, "x\n")
        self.commit()
        self.git("config", "core.precomposeunicode", "true")
        self.put(disk, self.KNOWN + "\n")
        self.wiki("check", "--update-baseline")
        self.git("add", "-A")
        return next(rel for rel in self.git("ls-files", "-z").stdout.split("\0") if rel.startswith(("docs", "Docs")))

    def hook(self):
        res = self.git("commit", "-q", "-m", "update: x")
        return res.returncode, res.stdout

    def test_known_value_passes_the_hook(self):
        for disk, walked in self.FILES:
            for text in (self.KNOWN + "\n", "čisté\n", "úprava\n" + self.KNOWN + "\n"):
                index = self.known(disk)
                self.assertNotEqual(index, walked)
                self.put(disk, text)
                self.assertEqual(self.hook(), (0, ""), (disk, text))

    def test_new_value_is_one_error_on_the_disk_path(self):
        for disk, walked in self.FILES:
            index = self.known(disk)
            self.put(disk, "%s %s\n" % (self.KNOWN, self.NEW))
            self.git("add", "-A")
            code, out = self.hook()
            self.assertEqual((code, out.count("CHYBA")), (1, 1), out)
            self.assertIn("CHYBA [email] %s:1:" % walked, out)
            self.put(disk, self.KNOWN + "\n")
            code, out = self.hook()
            self.assertEqual((code, out.count("CHYBA")), (1, 1), out)
            self.assertIn("CHYBA [email] %s:1:" % walked, out)
            self.assertIn("`git add %s`" % shlex.quote(index), out)      # cestu z disku by git ticho nepridal

    def test_two_index_entries_are_two_files(self):
        self.known("docs/zmluvy/c.md")
        self.git("commit", "-q", "--no-verify", "-m", "update: x")
        self.stage_blob("Docs/zmluvy/c.md", self.KNOWN + "\n")
        code, out = self.hook()
        self.assertEqual(code, 1, out)
        self.assertIn("CHYBA [email] Docs/zmluvy/c.md:1:", out)

    def test_file_missing_on_disk_is_reported(self):
        for disk, _walked in self.FILES:
            index = self.known(disk)
            os.remove(self.path(disk))
            code, out = self.hook()
            self.assertEqual(code, 1, out)
            self.assertIn("CHYBA [email] %s:1:" % index, out)

    def test_hard_link_with_its_own_name_is_another_file(self):
        """Na disku, ktorý písmená rozlišuje, naozaj; inde sa druhý názov (v každej hĺbke cesty) len predstiera."""
        self.put("docs/zmluvy/c.md", self.KNOWN + "\n")
        self.build()
        self.wiki("check", "--update-baseline")
        real, folds = os.listdir, self.folds()
        for index, folder, name in (("Docs/zmluvy/c.md", self.root, "Docs"),
                                    ("docs/Zmluvy/c.md", self.path("docs"), "Zmluvy"),
                                    ("docs/zmluvy/C.md", self.path("docs/zmluvy"), "C.md")):
            self.stage_blob(index, self.KNOWN + "\n")
            if not folds:
                os.makedirs(os.path.dirname(self.path(index)), exist_ok=True)
                os.link(self.path("docs/zmluvy/c.md"), self.path(index))
            self.assertTrue(os.path.samefile(self.path("docs/zmluvy/c.md"), self.path(index)))
            second = mock.patch.object(check.os, "listdir", lambda path: real(path) + [name] * (path == folder))
            with second if folds else mock.MagicMock():
                code, out = self.wiki("check", "--staged", "--quiet")
            self.assertEqual(code, 1, (index, out))
            self.assertIn("CHYBA [email] %s:1:" % index, out)
            self.git("reset", "-q")

    def test_failed_ls_files_merges_nothing(self):
        """Aj keď git pred chybou vypíše časť indexu: chýbať v nej môže práve druhý záznam tej istej cesty."""
        self.known("docs/zmluvy/c.md")
        self.git("commit", "-q", "--no-verify", "-m", "update: x")
        self.stage_blob("Docs/zmluvy/c.md", self.KNOWN + "\n")
        real = check.git

        def failing(args, cwd, check=True):
            if args[0] == "ls-files":
                return subprocess.CompletedProcess(args, 128, "Docs/zmluvy/c.md\0", "fatal: x")
            return real(args, cwd, check=check)
        with mock.patch.object(check, "git", failing):
            self.assertIn("Docs/zmluvy/c.md", [f.path for f in self.found("email", staged=True)])

    def test_each_folder_is_listed_once(self):
        """Hromadný import tisícov súborov s NFD názvom do jedného priečinka nesmie hook zdržať."""
        self.known("Docs/Zmluvy/c.md")
        for number in range(5):
            self.put("Docs/Zmluvy/%d.md" % number, "x\n")
        self.git("add", "-A")
        listed, real = [], os.listdir
        with mock.patch.object(check.os, "listdir", lambda path: listed.append(path) or real(path)):
            self.run_check(staged=True)
        mine = [path for path in listed if path == self.root or path.startswith(self.path("docs"))]
        self.assertTrue(mine)
        self.assertEqual(len(mine), len(set(mine)), mine)

    def test_git_add_from_the_message_works(self):
        """Rada sa dá skopírovať, aj keď sa priečinok začína pomlčkou alebo má index cestu v NFD."""
        nfd = unicodedata.normalize("NFD", "docs/zmluvy/správa.md")
        for folder, disk, index in (("-docs", "-docs/a.md", "-docs/a.md"),
                                    ("docs/zmluvy", unicodedata.normalize("NFC", nfd), nfd)):
            RawDirsBase.setUp(self)
            if not self.folds() and index == nfd:
                continue                # disk rozlišuje tvar Unicode: v indexe by to bol iný súbor
            self.put(disk, "čisté\n")
            self.set_raw_dirs("['%s']" % folder)
            self.build()
            self.git("config", "core.precomposeunicode", "true")
            self.stage_blob(index, self.NEW + "\n")
            found = self.found("email", staged=True)
            self.assertEqual(len(found), 1, index)
            command = re.search(r"spusti `(git .*)`$", found[0].msg).group(1)
            res = sh(["sh", "-c", command], self.root)
            self.assertEqual(res.returncode, 0, (command, res.stdout))
            self.assertEqual(self.found("email", staged=True), [], command)

    def test_index_file_missing_on_a_case_sensitive_disk(self):
        """`Docs/zmluvy/c.md` je len v indexe, na disku je iba `docs/zmluvy/c.md`; na disku, ktorý písmená
        nerozlišuje, sa neexistujúca cesta len predstiera."""
        self.put("docs/zmluvy/c.md", self.KNOWN + "\n")
        self.wiki("check", "--update-baseline")
        self.stage_blob("Docs/zmluvy/c.md", self.KNOWN + "\n")
        missing = mock.patch.object(check.os.path, "samefile", side_effect=FileNotFoundError(2, "chýba"))
        with missing if self.folds() else mock.MagicMock():
            code, out = self.wiki("check", "--staged", "--quiet")
        self.assertEqual(code, 1, out)
        self.assertIn("CHYBA [email] Docs/zmluvy/c.md:1:", out)


class ImmutableTest(RawDirsBase):
    def setUp(self):
        super(ImmutableTest, self).setUp()
        for name in ("2026-01/x.md", "2026-01/.gitkeep", "2026-01-b/x.md", "volny.md"):
            self.put("docs/zmluvy/" + name, "x\n")
        self.source("call", "[docs/zmluvy/a.md, docs/zmluvy/2026-01/]")
        self.commit()

    def source(self, slug, raw):
        self.put("wiki/sources/2026-01-01-%s.md" % slug, SOURCE % raw)

    def immutable(self):
        return sorted(f.path for f in self.found("immutable", staged=True))

    def test_only_linked_files(self):
        for rel in ("a.md", "2026-01/x.md", "2026-01/.gitkeep", "2026-01-b/x.md", "volny.md"):
            self.put("docs/zmluvy/" + rel, "zmena\n")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), ["docs/zmluvy/2026-01/x.md", "docs/zmluvy/a.md"])
        found = self.found("immutable", staged=True)
        self.assertEqual({f.level for f in found}, {"warning"})
        self.assertIn("`wiki/sources/2026-01-01-call.md`", found[0].msg)
        self.assertEqual(self.found("immutable"), [])

    def test_deleted_file_and_new_file(self):
        self.git("rm", "-q", "docs/zmluvy/a.md")
        self.put("docs/zmluvy/2026-01/novy.md", "x\n")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), ["docs/zmluvy/a.md"])

    def test_original_replaced_by_a_symlink(self):
        os.remove(self.path("docs/zmluvy/a.md"))
        os.symlink("volny.md", self.path("docs/zmluvy/a.md"))
        self.git("add", "-A")
        self.assertIn("T\t", self.git("diff", "--cached", "--name-status").stdout)
        self.assertEqual(self.immutable(), ["docs/zmluvy/a.md"])

    def test_link_in_other_letter_case(self):
        self.source("pismena", "[Docs/Zmluvy/Volny.md]")
        self.commit()
        self.put("docs/zmluvy/volny.md", "zmena\n")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), ["docs/zmluvy/volny.md"])

    def test_page_new_in_this_commit_or_only_on_disk_does_not_count(self):
        self.source("novy", "[docs/zmluvy/volny.md, docs/zmluvy/a.md]")
        self.put("docs/zmluvy/volny.md", "zmena\n")
        self.git("add", "docs")
        self.assertEqual(self.immutable(), [])
        self.git("add", "-A")
        self.assertEqual(self.immutable(), [])
        self.put("docs/zmluvy/a.md", "zmena\n")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), ["docs/zmluvy/a.md"])       # chráni ho stará stránka

    def test_renamed_page_still_protects(self):
        self.git("mv", "wiki/sources/2026-01-01-call.md", "wiki/sources/2026-01-02-call.md")
        self.put("docs/zmluvy/a.md", "zmena\n")
        self.git("add", "-A")
        self.assertIn("docs/zmluvy/a.md", self.immutable())

    def test_two_pages_one_warning(self):
        self.source("druhy", "[docs/zmluvy/a.md]")
        self.commit()
        self.put("docs/zmluvy/a.md", "zmena\n")
        self.git("add", "-A")
        found = self.found("immutable", staged=True)
        self.assertEqual(len(found), 1)
        self.assertIn("`wiki/sources/2026-01-01-call.md`, `wiki/sources/2026-01-01-druhy.md`", found[0].msg)

    def test_bom_crlf_and_spaces_in_the_source_page(self):
        text = SOURCE % '[" docs/zmluvy/volny.md "]'
        put_bytes(self, "wiki/sources/2026-01-01-win.md", b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8"))
        self.commit()
        self.put("docs/zmluvy/volny.md", "zmena\n")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), ["docs/zmluvy/volny.md"])

    def test_broken_pages_and_values_protect_nothing(self):
        for slug, raw in (("a", "docs/zmluvy/volny.md"), ("b", "['']"), ("c", "[docs/zmluvy]"), ("d", "[docs/zmluvy/]"),
                          ("e", "[5]"), ("f", "[docs/zmluvy/../zmluvy/volny.md]")):
            self.source(slug, raw)
        put_bytes(self, "wiki/sources/2026-01-01-g.md", (SOURCE % "[docs/zmluvy/volny.md]").encode("utf-16"))
        # Cieľ symlinku je v gite obsah súboru: keby sa čítal, vyzeral by ako stránka zdroja.
        os.symlink(SOURCE % "[docs/zmluvy/volny.md]", self.path("wiki/sources/odkaz.md"))
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-q", "--no-verify", "-m", "update: x").returncode, 0)
        self.put("docs/zmluvy/volny.md", "zmena\n")
        self.git("add", "-A")
        self.assertEqual(self.immutable(), [])

    def test_failed_git_is_reported(self):
        for name in ("a.md", "volny.md"):
            self.put("docs/zmluvy/" + name, "zmena\n")
        self.git("add", "-A")
        real = check.git

        def failing(args, cwd, check=True):
            return real(["ls-tree", "nic-take"] if args[0] == "ls-tree" else args, cwd, check=check)
        with mock.patch.object(check, "git", failing):
            found = self.found("staged", staged=True)
            code, out = self.wiki("check", "--staged", "--quiet")        # tak ho púšťa hook
        self.assertEqual([f.level for f in found], ["warning"])
        self.assertIn("wiki/sources", found[0].msg)
        self.assertEqual((code, out), (0, "pozor: %s; commit to neblokuje\n" % found[0].msg))

    def test_raw_and_sources_keep_their_message(self):
        self.put("raw/a.txt", "x\n")
        self.commit()
        self.put("raw/a.txt", "y\n")
        self.git("add", "-A")
        self.assertEqual([f.msg for f in self.found("immutable", staged=True)], [
            "commit mení uložený zdroj; `raw/` a `sources/` sa po zapísaní nemenia (výnimka: vynechanie citlivého "
            "údaja), opravu zapíš do témy alebo ako nový zdroj"])


if __name__ == "__main__":
    unittest.main()
