# -*- coding: utf-8 -*-
"""Audit 0.1.10, C9, C10, C11: `init` v neprázdnom priečinku, odkazy mimo projektu, verejné domény.

Spustenie: cd tool/tests && python3 -m unittest test_audit_c_scaffold -v"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, KIT, Base, sh, snapshot  # noqa: E402

from wikitool import config, scaffold  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402


class FolderBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.target = os.path.join(self.tmp, "projekt")
        self.outside = os.path.join(self.tmp, "mimo")
        os.makedirs(self.target)
        os.makedirs(self.outside)

    def path(self, rel):
        return os.path.join(self.target, rel)

    def put(self, rel, text):
        write(self.path(rel), text)

    def git(self, *args):
        res = sh(["git", "-c", "core.quotePath=false"] + list(args), self.target)
        self.assertEqual(res.returncode, 0, res.stdout)
        return res.stdout

    def init(self, **kwargs):
        kwargs.setdefault("email", EMAIL)
        return scaffold.init(self.target, "Projekt", **kwargs)

    def link(self, rel, name="ciel"):
        """Odkaz `rel` na priečinok mimo projektu."""
        where = os.path.join(self.outside, name)
        os.makedirs(where)
        if not os.path.isdir(os.path.dirname(self.path(rel))):
            os.makedirs(os.path.dirname(self.path(rel)))
        os.symlink(where, self.path(rel))
        return where


class InitNonEmptyTest(FolderBase):
    """C9: prvý commit má len to, čo zapísal `init`."""

    def test_unrelated_and_staged_files_stay_as_they_were(self):
        self.git("init", "-q")
        self.put("poznámky.txt", "moje\n")
        self.put("raw/2026-01-01-hovor.txt", "prepis\n")
        self.put(".claude/skills/moj/SKILL.md", "moje\n")
        self.put("pripravene.txt", "index\n")
        self.git("add", "pripravene.txt")
        self.put("pripravene.txt", "strom\n")
        result = self.init()
        self.assertTrue(result.ok, result.notes)
        files = self.git("ls-tree", "-r", "--name-only", "HEAD").split("\n")
        for rel in ("CLAUDE.md", ".gitignore", "wiki/wiki.yaml", "wiki/SCHEMA.md", "wiki/brief.md", "outbox/.gitkeep",
                    "tools/wiki/wiki", "tools/wiki/vendor/yaml/__init__.py", ".claude/skills/wiki-check/SKILL.md"):
            self.assertIn(rel, files)
        for rel in ("poznámky.txt", "pripravene.txt", "raw/2026-01-01-hovor.txt", ".claude/skills/moj/SKILL.md"):
            self.assertNotIn(rel, files)
        self.assertEqual(self.git("status", "--porcelain", "-uall").rstrip().split("\n"), [
            "AM pripravene.txt", "?? .claude/skills/moj/SKILL.md", "?? poznámky.txt", "?? raw/2026-01-01-hovor.txt"])
        self.assertEqual(self.git("show", ":pripravene.txt"), "index\n")

    def test_repo_with_history(self):
        self.git("init", "-q")
        self.git("config", "user.email", EMAIL)
        self.git("config", "user.name", "Tester")
        self.put("a.txt", "a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "prvý")
        self.put("a.txt", "zmena\n")
        self.git("add", "a.txt")
        self.assertTrue(self.init().ok)
        self.assertEqual(self.git("status", "--porcelain"), "M  a.txt\n")
        self.assertNotIn("a.txt", self.git("show", "--name-only", "--format=", "HEAD").split("\n"))

    def test_existing_gitignore_gets_the_missing_lines(self):
        self.put(".gitignore", "*.log\n__pycache__/")
        result = self.init(repo="app")
        text = read(self.path(".gitignore"))
        self.assertTrue(text.startswith("*.log\n__pycache__/\n"), text)
        lines = text.split("\n")
        for line in ("__pycache__/", ".DS_Store", scaffold.TMP_IGNORE, "/app/"):
            self.assertEqual(lines.count(line), 1, line)
        self.assertTrue(any(".gitignore" in n and "/app/" in n for n in result.notes), result.notes)

    def test_gitignore_that_cannot_be_read_is_left_alone(self):
        with open(self.path(".gitignore"), "wb") as handle:
            handle.write(b"\xff\xfe\n")
        result = self.init(repo="app")
        with open(self.path(".gitignore"), "rb") as handle:
            self.assertEqual(handle.read(), b"\xff\xfe\n")
        self.assertTrue(any("nedoplnil" in n and "/app/" in n for n in result.notes), result.notes)

    def test_ignored_files_are_named_and_not_forced(self):
        self.put(".gitignore", ".claude/\n")
        result = self.init()
        self.assertTrue(result.ok, result.notes)
        self.assertNotIn(".claude", self.git("ls-files"))
        self.assertTrue(any("gitignore" in n and ".claude" in n and "nie je" in n for n in result.notes), result.notes)

    def test_printed_command_adds_only_written_files(self):
        self.put("poznámky.txt", "moje\n")
        result = self.init(email=None)
        self.assertFalse(result.ok)
        command = [line.strip() for n in result.notes for line in n.split("\n") if "commit -q" in line][0]
        self.assertNotIn("add -A", command)
        res = sh(["sh", "-c", command.replace("<e-mail>", EMAIL)], self.tmp,
                 dict(os.environ, GIT_AUTHOR_NAME="T", GIT_COMMITTER_NAME="T"))
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(self.git("status", "--porcelain"), "?? poznámky.txt\n")

    def test_file_in_place_of_a_folder(self):
        for name in ("raw", "outbox", "tools"):
            self.put(name, "súbor\n")
            with self.assertRaises(WikiError) as ctx:
                self.init()
            self.assertIn("`%s`" % name, str(ctx.exception))
            self.assertEqual(os.listdir(self.target), [name])
            os.remove(self.path(name))


class OutsideLinkTest(FolderBase):
    """C10: cez priečinok, ktorý je odkazom mimo projektu, sa nezapisuje; cesta je vo výpise."""

    def assertUntouched(self):
        self.assertEqual([f for _d, _s, files in os.walk(self.outside) for f in files], [])

    def test_init_refuses_linked_tools(self):
        self.link("tools")
        with self.assertRaises(WikiError) as ctx:
            self.init()
        self.assertIn("`tools`", str(ctx.exception))
        self.assertEqual(os.listdir(self.target), ["tools"])
        self.assertUntouched()

    def test_init_skips_linked_raw_and_skills(self):
        self.link("raw", "a")
        self.link(".claude", "b")
        os.symlink(os.path.join(self.tmp, "nikde"), self.path("outbox"))
        result = self.init()
        self.assertTrue(result.ok, result.notes)
        for rel in ("raw", "outbox", ".claude"):
            self.assertTrue(any("`%s`" % rel in n and "odkaz" in n for n in result.notes), (rel, result.notes))
        self.assertUntouched()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nikde")))
        self.assertFalse(any(n.startswith("skilly v .claude") for n in result.notes), result.notes)

    def test_adopt_refuses_linked_wiki_folder(self):
        self.put("wiki/stara.md", "stará\n")
        self.link("wiki/templates")
        before = snapshot(self.target)
        with self.assertRaises(WikiError) as ctx:
            self.init(adopt=True)
        self.assertIn("`wiki/templates`", str(ctx.exception))
        self.assertIn("mimo projektu", str(ctx.exception))
        self.assertEqual(snapshot(self.target), before)
        self.assertUntouched()

    def test_adopt_skips_linked_skills(self):
        self.put("wiki/stara.md", "stará\n")
        self.link(".claude/skills")
        result = self.init(adopt=True)
        self.assertTrue(result.ok, result.notes)
        self.assertTrue(any("`.claude/skills`" in n for n in result.notes), result.notes)
        self.assertUntouched()

    def test_link_inside_the_project_works(self):
        os.makedirs(self.path("sklad/claude"))
        os.symlink("sklad/claude", self.path(".claude"))
        self.assertTrue(self.init().ok)
        self.assertIn("sklad/claude/skills/wiki-check/SKILL.md", self.git("ls-files"))
        self.assertEqual(self.git("status", "--porcelain"), "?? .claude\n")


class UpgradeLinkTest(Base):
    """C10: `upgrade` a inštalácia skillov."""

    def move_out(self, rel):
        """Priečinok projektu presunie mimo neho a nechá naň odkaz; vráti jeho nové miesto."""
        out = os.path.join(self.tmp, "mimo-" + os.path.basename(rel))
        os.rename(self.path(rel), out)
        os.symlink(out, self.path(rel))
        return out

    def test_upgrade_refuses_linked_folders(self):
        for rel in ("tools", "wiki/templates", "wiki"):
            out = self.move_out(rel)
            before = snapshot(out)
            for finish in (False, True):
                with self.assertRaises(WikiError) as ctx:
                    scaffold.upgrade(config.load(self.root), kit=KIT, finish=finish)
                self.assertIn("`%s`" % rel, str(ctx.exception))
                self.assertEqual(snapshot(out), before)
            os.remove(self.path(rel))
            os.rename(out, self.path(rel))

    def test_linked_skill_is_skipped_and_the_rest_installed(self):
        out = self.move_out(".claude/skills/wiki-check")
        write(os.path.join(out, "SKILL.md"), "cudzí\n")
        before = snapshot(out)
        other = self.path(".claude/skills/wiki-audit/SKILL.md")
        os.remove(other)
        notes = scaffold.install_skills(KIT, self.root)
        self.assertEqual(snapshot(out), before)
        self.assertTrue(os.path.isfile(other))
        self.assertTrue(any("`.claude/skills/wiki-check`" in n for n in notes), notes)
        installed = [n for n in notes if n.startswith("skilly v .claude/skills/")][0]
        self.assertNotIn("wiki-check", installed)

    def test_linked_gitignore_is_left_alone(self):
        out = os.path.join(self.tmp, "gitignore")
        write(out, "*.log\n")
        os.remove(self.path(".gitignore"))
        os.symlink(out, self.path(".gitignore"))
        notes = scaffold._finish(config.load(self.root), KIT)
        self.assertTrue(os.path.islink(self.path(".gitignore")))
        self.assertEqual(read(out), "*.log\n")
        self.assertTrue(any(".gitignore" in n and "odkaz" in n for n in notes), notes)


class FreemailTest(unittest.TestCase):
    """C11: doména verejnej pošty by povolila každú adresu na nej; adresa autora je povolená aj tak."""

    def domains(self, email):
        return scaffold._values(KIT, "/tmp/x", "P", None, email)["DOMAINS_YAML"]

    def test_domains(self):
        for domain in ("gmail.com", "Outlook.com", "icloud.com", "seznam.cz", "azet.sk", "zoznam.sk", "centrum.sk"):
            self.assertEqual(self.domains("jana@" + domain), '["example.com"]', domain)
        self.assertEqual(self.domains("jana@firma.example"), '["example.com", "firma.example"]')

    def test_author_address_is_allowed_by_check(self):
        tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = os.path.join(tmp, "p")
        scaffold.init(root, "P", email="jana@gmail.com", commit=False)
        write(os.path.join(root, "raw", "2026-01-01-x.txt"), "od jana@gmail.com\n")
        tool = [sys.executable, os.path.join(root, "tools", "wiki", "wiki"), "check"]
        self.assertNotIn("[email]", sh(tool, root).stdout)
        write(os.path.join(root, "raw", "2026-01-01-x.txt"), "od iny@gmail.com\n")
        self.assertIn("[email]", sh(tool, root).stdout)


if __name__ == "__main__":
    unittest.main()
