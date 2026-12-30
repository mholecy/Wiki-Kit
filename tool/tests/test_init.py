# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: založenie projektu: `wiki init`, `--adopt`, e-mail autora.

Spustenie: cd tool/tests && python3 -m unittest test_init -v"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import EMAIL, KIT, TOOL, Base, lock, printed_command, sh, snapshot  # noqa: E402

from wikitool import cli, config, scaffold  # noqa: E402
from wikitool.util import read, write  # noqa: E402


class InitTest(Base):
    def test_fresh_project_is_clean_and_committed(self):
        # setUp zmenil wiki.yaml a people.yaml bez buildu, preto najprv build
        self.build()
        self.assertClean()
        log = sh(["git", "log", "--format=%ae %s"], self.root).stdout
        self.assertIn("%s kit: založenie wiki zo šablóny" % EMAIL, log)
        for rel in ("CLAUDE.md", "wiki/SCHEMA.md", "wiki/brief.md", "wiki/catalog.md", "tools/wiki/wiki",
                    "tools/wiki/vendor/yaml/__init__.py", "raw/.gitkeep", ".git/hooks/commit-msg"):
            self.assertTrue(os.path.exists(self.path(rel)), rel)
        self.assertFalse(os.path.exists(self.path("tools/wiki/tests")))

    def test_init_refuses_existing_wiki(self):
        with self.assertRaises(Exception) as ctx:
            scaffold.init(self.root, "Znova", email=EMAIL)
        self.assertIn("už obsahuje", str(ctx.exception))

    def test_init_without_repo_drops_repo_section(self):
        text = read(self.path("CLAUDE.md"))
        self.assertNotIn("IF REPO", text)
        self.assertNotIn("Repo nesmie", text)
        self.assertIn("repo: null", read(self.path("wiki/wiki.yaml")))

    def test_copied_tool_runs_on_system_python_with_ascii_locale(self):
        env = dict(os.environ, LC_ALL="C", LANG="C", PYTHONIOENCODING="")
        self.build()
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root, env)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("wiki check", res.stdout)


class InitWithRepoTest(Base):
    repo = "app"

    def test_repo_is_ignored_and_rules_present(self):
        self.assertIn("/app/\n", read(self.path(".gitignore")))
        self.assertIn("Repo nesmie vedieť", read(self.path("CLAUDE.md")))
        self.assertIn('repo: "app"', read(self.path("wiki/wiki.yaml")))
        self.assertEqual(config.load(self.root).repo, "app")


class AdoptTest(unittest.TestCase):
    """0.1.7, bod 1: `wiki init --adopt` prevezme ručne vedenú wiki a nič existujúce neprepíše."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "stara")
        files = {
            "CLAUDE.md": "# Stará wiki\n\nMoje pravidlá.\n",
            ".gitignore": "node_modules/\n.DS_Store\n",
            "wiki/index.md": "# Index\n\n- [téma](topics/sklad.md)\n",
            "wiki/topics/sklad.md": "# Sklad\n\nStará téma bez hlavičky.\n",
            "wiki/templates/topic.md": "# môj vzor\n",
            "wiki/tasks.md": "- [ ] úloha pre Janu\n",
            "raw/2026-01-01-call.md": "prepis\n",
        }
        for rel, text in files.items():
            write(os.path.join(self.root, rel), text)
        sh(["git", "init", "-q"], self.root)
        sh(["git", "config", "user.email", EMAIL], self.root)
        sh(["git", "add", "-A"], self.root)
        sh(["git", "commit", "-q", "-m", "stará wiki"], self.root)
        self.before = snapshot(self.root)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def wiki(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(args))
        return code, out.getvalue()

    def adopt(self, *extra):
        return self.wiki("init", self.root, "--name", "Stará", "--email", EMAIL, "--adopt", *extra)

    def commits(self):
        return sh(["git", "rev-list", "--count", "HEAD"], self.root).stdout.strip()

    def test_init_without_adopt_points_to_adopt(self):
        code, out = self.wiki("init", self.root, "--name", "Stará", "--email", EMAIL)
        self.assertEqual(code, 2, out)
        self.assertIn("--adopt", out)
        self.assertNotIn("upgrade", out)
        self.assertEqual(snapshot(self.root), self.before)

    def test_adopt_adds_missing_and_overwrites_nothing(self):
        code, out = self.adopt("--repo", "app")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        after = snapshot(self.root)
        for rel, data in self.before.items():
            if rel == ".gitignore":
                continue
            self.assertEqual(after[rel], data, rel)
        ignore = read(self.path(".gitignore"))
        self.assertTrue(ignore.startswith("node_modules/\n.DS_Store\n"), ignore)
        self.assertEqual(ignore.count(".DS_Store"), 1, ignore)
        self.assertIn("__pycache__/\n", ignore)
        self.assertIn("/app/\n", ignore)
        self.assertIn("DOPLŇ", read(self.path("CLAUDE.md.kit")))
        self.assertEqual(read(self.path("wiki/templates/topic.md.kit")),
                         read(os.path.join(KIT, "template", "wiki", "templates", "topic.md")))
        for rel in ("wiki/wiki.yaml", "wiki/SCHEMA.md", "tools/wiki/wiki", "wiki/records/tasks.yaml",
                    "wiki/records/people.yaml", "wiki/checks/invariants.yaml", "wiki/templates/decision.md",
                    "wiki/archive/.gitkeep", "outbox/.gitkeep", ".claude/skills/wiki-ingest/SKILL.md"):
            self.assertTrue(os.path.exists(self.path(rel)), rel)
        self.assertFalse(os.path.exists(self.path("raw/.gitkeep")))       # raw/ už nebol prázdny
        cfg = config.load(self.root)
        self.assertEqual((cfg.project, cfg.repo, cfg.commit_email), ("Stará", "app", EMAIL))
        # žiadny commit, žiadny build, žiadne hooky
        self.assertEqual(self.commits(), "1")
        self.assertFalse(os.path.exists(self.path("wiki/brief.md")))
        hook = self.path(".git/hooks/commit-msg")
        self.assertFalse(os.path.isfile(hook) and "wiki-hook" in read(hook))
        # výpis: čo pridal, čo nechal ako .kit, ďalšie kroky
        for needle in ("CLAUDE.md.kit", "wiki/templates/topic.md.kit", "wiki/wiki.yaml", "wiki/archive/",
                       "wiki build", "wiki check", "wiki hooks", "records"):
            self.assertIn(needle, out)

    def test_check_after_adopt_does_not_crash(self):
        write(self.path("wiki/topics/zla.md"), "---\ntitle: [nezatvorené\n---\n# Zlá\n")
        write(self.path("wiki/topics/zoznam.md"), "---\n- a\n- b\n---\n# Zoznam\n")
        write(self.path("wiki/decisions/rozhodnutie.md"), "---\ntitle: x\n---\n# x\n")
        write(self.path("wiki/records/tasks.yaml"), "ulohy:\n  A1: hotovo\n")
        write(self.path("wiki/poznamky.yaml"), "a: [\n")
        with open(self.path("wiki/topics/latin1.md"), "wb") as handle:
            handle.write("# Téma\n".encode("latin-1"))
        write(self.path("wiki/topics/zamknuta.md"), "# Zamknutá\n")
        os.chmod(self.path("wiki/topics/zamknuta.md"), 0)
        self.addCleanup(os.chmod, self.path("wiki/topics/zamknuta.md"), 0o644)
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertEqual(read(self.path("wiki/records/tasks.yaml")), "ulohy:\n  A1: hotovo\n")
        self.assertTrue(os.path.isfile(self.path("wiki/records/tasks.yaml.kit")))
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertNotIn("Traceback", res.stdout)
        self.assertEqual(res.returncode, 1, res.stdout)        # chyby tvaru starých stránok, nie pád
        self.assertIn("wiki check: chýb", res.stdout)
        for needle in ("wiki/topics/zla.md", "wiki/topics/latin1.md", "wiki/topics/zamknuta.md",
                       "wiki/records/tasks.yaml"):
            self.assertIn(needle, res.stdout)

    def test_adopt_over_project_with_wiki_yaml_points_to_upgrade(self):
        write(self.path("wiki/wiki.yaml"), "project: x\n")
        self.before = snapshot(self.root)
        code, out = self.adopt()
        self.assertEqual(code, 2, out)
        self.assertIn("wiki upgrade", out)
        self.assertEqual(snapshot(self.root), self.before)

    def test_adopt_refuses_existing_tool_and_missing_folder(self):
        write(self.path("tools/wiki/wiki"), "#!/bin/sh\necho cudzí\n")
        self.before = snapshot(self.root)
        code, out = self.adopt()
        self.assertEqual(code, 2, out)
        self.assertIn("tools/wiki", out)
        self.assertEqual(snapshot(self.root), self.before)
        code, out = self.wiki("init", os.path.join(self.tmp, "nie"), "--name", "X", "--adopt")
        self.assertEqual(code, 2, out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nie")))
        write(os.path.join(self.tmp, "subor"), "x\n")
        code, out = self.wiki("init", os.path.join(self.tmp, "subor"), "--name", "X", "--adopt")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)

    def test_blocked_write_is_found_before_anything_is_written(self):
        # recenzia 1 M2: vzor v priečinku bez práva zápisu; predtým traceback a polovičný stav
        lock(self, self.path("wiki/templates"))
        code, out = self.adopt()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("wiki/templates", out)
        self.assertEqual(snapshot(self.root), self.before)
        os.chmod(self.path("wiki/templates"), 0o755)
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertEqual(read(self.path("wiki/templates/topic.md")), "# môj vzor\n")
        self.assertTrue(os.path.isfile(self.path("wiki/templates/topic.md.kit")))

    def test_file_where_folder_belongs_is_found_before_writing(self):
        os.remove(self.path("raw/2026-01-01-call.md"))
        os.rmdir(self.path("raw"))
        write(self.path("raw"), "poznámky\n")
        write(self.path("wiki/records"), "nie som priečinok\n")
        self.before = snapshot(self.root)
        code, out = self.adopt()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        for rel in ("raw", "wiki/records"):
            self.assertIn(rel, out)
        self.assertEqual(snapshot(self.root), self.before)

    def test_write_error_midway_is_one_sentence_and_rerun_finishes(self):
        real = scaffold.write
        calls = []

        def flaky(path, text):
            calls.append(path)
            if len(calls) == 4:
                raise OSError(28, "No space left on device", path)
            return real(path, text)

        with mock.patch.object(scaffold, "write", flaky):
            code, out = self.adopt()
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("No space left on device", out)
        self.assertIn(os.path.relpath(calls[0], self.root), out)        # čo sa už zapísalo
        self.assertIn("--adopt", out)
        self.assertNotIn("upgrade", out)
        self.assertFalse(os.path.lexists(self.path("wiki/wiki.yaml")))   # značka prevzatia až na konci
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(self.path("wiki/wiki.yaml")))
        self.assertEqual(read(self.path("CLAUDE.md")), "# Stará wiki\n\nMoje pravidlá.\n")

    def test_write_error_names_the_same_arguments(self):
        """Recenzia 2 N8: opakovaný --adopt s inými argumentmi by vlastný výstup prvého behu bral ako súbor
        vlastníka; chyba zápisu preto vypíše presný príkaz s tými istými argumentmi."""
        real = scaffold.write
        calls = []

        def flaky(path, text):
            calls.append(path)
            if len(calls) == 2:
                raise OSError(28, "No space left on device", path)
            return real(path, text)

        with mock.patch.object(scaffold, "write", flaky):
            code, out = self.adopt("--repo", "app")
        self.assertEqual(code, 1, out)
        self.assertIn("tými istými argumentmi", out)
        for needle in ("--email %s" % EMAIL, "--repo app", "--adopt", "--name "):
            self.assertIn(needle, out)
        self.assertNotIn("--name …", out)

    def test_rerun_without_wiki_yaml_finishes_and_adds_no_kit_copies(self):
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        os.remove(self.path("wiki/wiki.yaml"))
        first = snapshot(self.root)
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        after = snapshot(self.root)
        for rel, data in first.items():
            self.assertEqual(after[rel], data, rel)
        self.assertEqual(sorted(set(after) - set(first)), ["wiki/wiki.yaml"])
        for rel in ("wiki/SCHEMA.md.kit", "wiki/records/tasks.yaml.kit", "tools/wiki.kit"):
            self.assertFalse(os.path.lexists(self.path(rel)), rel)

    def test_init_and_adopt_agree_about_tools_wiki(self):
        folder = os.path.join(self.tmp, "len-nastroj")
        write(os.path.join(folder, "tools", "wiki", "wiki"), "#!/bin/sh\necho cudzí\n")
        outs = []
        for extra in ((), ("--adopt",)):
            code, out = self.wiki("init", folder, "--name", "X", *extra)
            self.assertEqual(code, 2, out)
            self.assertIn("tools/wiki", out)
            self.assertIn("presuň", out)
            outs.append(out)
        self.assertNotIn("prevezmi", outs[0])
        # tools/wiki zhodný s kitom (nedokončený --adopt): init odkáže na --adopt a ten dobehne
        shutil.rmtree(os.path.join(folder, "tools"))
        scaffold._copy_tool(KIT, os.path.join(folder, "tools", "wiki"))
        code, out = self.wiki("init", folder, "--name", "X")
        self.assertEqual(code, 2, out)
        self.assertIn("--adopt", out)
        code, out = self.wiki("init", folder, "--name", "X", "--adopt")
        self.assertEqual(code, 0, out)

    def test_claude_md_kit_step_only_when_written(self):
        folder = os.path.join(self.tmp, "len-wiki")
        write(os.path.join(folder, "wiki", "index.md"), "# Index\n")
        code, out = self.wiki("init", folder, "--name", "X", "--adopt")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(folder, "CLAUDE.md.kit")))
        self.assertNotIn("CLAUDE.md.kit", out)
        self.assertNotIn(".kit", out)
        code, out = self.adopt()
        self.assertIn("zlúč CLAUDE.md.kit do CLAUDE.md", out)

    def test_owners_old_kit_file_is_not_merged_as_template(self):
        """Recenzia 2 N10: `CLAUDE.md.kit`, ktorý už existoval (súbor vlastníka, nie šablóna), nemá dostať krok
        „zlúč“; výpis odkáže na šablónu v kite."""
        write(self.path("CLAUDE.md.kit"), "# t\n")
        write(self.path("wiki/templates/topic.md.kit"), "starší návrh\n")
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertNotIn("zlúč CLAUDE.md.kit", out)
        self.assertNotIn("ostatné `.kit`", out)
        line = [line for line in out.split("\n") if line.startswith("- už existuje")][0]
        self.assertIn("CLAUDE.md.kit", line)
        self.assertIn(os.path.join(KIT, "template"), line)
        self.assertEqual(read(self.path("CLAUDE.md.kit")), "# t\n")

    def test_broken_wiki_yaml_link_is_an_error_before_writing(self):
        os.symlink(os.path.join(self.tmp, "neexistuje.yaml"), self.path("wiki/wiki.yaml"))
        self.before = snapshot(self.root)
        code, out = self.adopt()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("wiki/wiki.yaml", out)
        self.assertEqual(snapshot(self.root), self.before)
        self.assertFalse(os.path.lexists(self.path("wiki/wiki.yaml.kit")))

    def test_adopt_never_writes_through_symlinks(self):
        outside = os.path.join(self.tmp, "mimo")
        os.makedirs(os.path.join(outside, "prazdny"))
        write(os.path.join(outside, "spolocny-gitignore"), "node_modules/\n")
        os.makedirs(self.path(".claude/skills/wiki-check"))
        os.symlink(os.path.join(outside, "ukradnuty.md"), self.path(".claude/skills/wiki-check/SKILL.md"))
        os.remove(self.path(".gitignore"))
        os.symlink(os.path.join(outside, "spolocny-gitignore"), self.path(".gitignore"))
        os.symlink(os.path.join(outside, "prazdny"), self.path("outbox"))
        os.symlink(os.path.join(outside, "nic.md"), self.path("wiki/templates/decision.md"))
        before = snapshot(outside)
        code, out = self.adopt("--repo", "app")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(snapshot(outside), before)
        self.assertFalse(os.path.lexists(os.path.join(outside, "ukradnuty.md")))
        self.assertEqual(os.listdir(os.path.join(outside, "prazdny")), [])
        self.assertTrue(os.path.islink(self.path(".gitignore")))
        kit_ignore = read(self.path(".gitignore.kit"))
        self.assertIn("__pycache__/", kit_ignore)
        self.assertIn("/app/", kit_ignore)
        self.assertEqual(read(self.path(".claude/skills/wiki-check/SKILL.md.kit")),
                         read(os.path.join(KIT, "skills", "wiki-check", "SKILL.md")))
        self.assertTrue(os.path.isfile(self.path("wiki/templates/decision.md.kit")))
        for needle in (".gitignore.kit", "outbox", "SKILL.md.kit"):
            self.assertIn(needle, out)

    def test_new_gitignore_gets_repo_line(self):
        os.remove(self.path(".gitignore"))
        code, out = self.adopt("--repo", "app")
        self.assertEqual(code, 0, out)
        ignore = read(self.path(".gitignore"))
        self.assertIn("__pycache__/\n", ignore)
        self.assertTrue(ignore.endswith("\n/app/\n"), ignore)

    def test_existing_kit_files_and_skills_are_kept(self):
        write(self.path("CLAUDE.md.kit"), "moja poznámka\n")
        write(self.path(".claude/skills/wiki-check/SKILL.md"), "môj skill\n")
        self.before = snapshot(self.root)
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        after = snapshot(self.root)
        for rel, data in self.before.items():
            if rel != ".gitignore":
                self.assertEqual(after[rel], data, rel)
        self.assertIn("CLAUDE.md.kit", out)
        self.assertEqual(read(self.path(".claude/skills/wiki-check/SKILL.md.kit")),
                         read(os.path.join(KIT, "skills", "wiki-check", "SKILL.md")))
        self.assertIn(".claude/skills/wiki-check/SKILL.md.kit", out)

    def test_adopt_says_upgrade_overwrites_schema_and_templates(self):
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        lines = [line for line in out.split("\n") if "wiki upgrade" in line]
        self.assertEqual(len(lines), 1, out)
        for needle in ("wiki/SCHEMA.md", "wiki/templates/", "prepíše"):
            self.assertIn(needle, lines[0])
        skill = read(os.path.join(KIT, "skills", "wiki-init", "SKILL.md")).split("## Prevzatie")[1].split("## ")[0]
        self.assertIn("wiki upgrade", skill)
        self.assertIn("prepíše", skill)
        self.assertIn("wiki/templates/", skill)

    def test_skipped_skill_kit_is_reported_like_template(self):
        write(self.path("wiki/templates/topic.md.kit"), "starší návrh\n")
        write(self.path(".claude/skills/wiki-check/SKILL.md"), "môj skill\n")
        write(self.path(".claude/skills/wiki-check/SKILL.md.kit"), "starší návrh\n")
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertEqual(read(self.path(".claude/skills/wiki-check/SKILL.md.kit")), "starší návrh\n")
        lines = [line for line in out.split("\n") if line.startswith("- už existuje")]
        self.assertEqual(len(lines), 1, out)
        for needle in ("wiki/templates/topic.md.kit", ".claude/skills/wiki-check/SKILL.md.kit"):
            self.assertIn(needle, lines[0])

    def test_adopt_without_write_access_to_skills_prints_no_clobber_command(self):
        write(self.path(".claude/skills/wiki-check/SKILL.md"), "môj skill\n")
        lock(self, self.path(".claude/skills"))
        code, out = self.adopt()
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("v termináli", out)
        command = printed_command(self, out, "&& cp ")
        os.chmod(self.path(".claude/skills"), 0o755)
        res = sh(["sh", "-c", command], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path(".claude/skills/wiki-check/SKILL.md")), "môj skill\n")
        self.assertTrue(os.path.isfile(self.path(".claude/skills/wiki-audit/SKILL.md")))

    def test_unreadable_empty_dir_is_one_sentence_before_writing(self):
        """Recenzia 2 N4: priečinok zo šablóny, ktorý sa nedá prečítať, je chyba pred zápisom, nie traceback."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root číta aj priečinok bez práv")
        os.chmod(self.path("raw"), 0o300)
        self.addCleanup(os.chmod, self.path("raw"), 0o755)
        code, out = self.adopt()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("`raw`", out)
        self.assertIn("nič nezapísal", out)
        os.chmod(self.path("raw"), 0o755)
        self.assertEqual(snapshot(self.root), self.before)
        self.assertEqual(self.adopt()[0], 0)

    def test_failed_tool_copy_leaves_nothing_and_rerun_finishes(self):
        """Recenzia 2 N3: nástroj sa kopíruje vedľa a premenuje až po úspechu; chyba je jedna veta."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root číta aj súbor bez práv")
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        broken = [os.path.join(kit, "tool", "vendor", "yaml", name) for name in ("LICENSE", "nodes.py")]
        for path in broken:
            os.chmod(path, 0)
            self.addCleanup(os.chmod, path, 0o644)
        code, out = self.wiki("init", self.root, "--name", "Stará", "--email", EMAIL, "--kit", kit, "--adopt")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("[(", out)                     # nie výpis zoznamu z shutil.Error
        lines = [line for line in out.split("\n") if line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("vendor/yaml/", lines[0])
        self.assertIn("ďalš", lines[0])                 # prvá chyba a počet ďalších
        self.assertFalse(os.path.lexists(self.path("tools/wiki")))
        self.assertEqual([n for n in os.listdir(self.path("tools")) if n.startswith("wiki")]
                         if os.path.isdir(self.path("tools")) else [], [])
        for path in broken:
            os.chmod(path, 0o644)
        code, out = self.wiki("init", self.root, "--name", "Stará", "--email", EMAIL, "--kit", kit, "--adopt")
        self.assertEqual(code, 0, out)
        self.assertTrue(scaffold._same_tool(kit, self.path("tools/wiki")))
        self.assertTrue(os.path.isfile(self.path("wiki/wiki.yaml")))

    def test_denied_write_seen_only_at_write_time_is_one_sentence(self):
        """Recenzia 2 N3: v sandboxe kontrola práv vopred zamietnutie nevidí (os.access vráti áno) a chyba príde
        až pri zápise. Každý zápis `--adopt` musí skončiť jednou vetou a opakovaný `--adopt` dobehne."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root zapisuje aj do priečinka bez práva zápisu")
        original = self.root

        def deny(path, mode):
            os.chmod(path, mode)
            self.addCleanup(os.chmod, path, 0o755 if os.path.isdir(path) else 0o644)
            return path

        cases = [
            ("koreň", lambda: deny(self.root, 0o555)),
            ("wiki/", lambda: deny(self.path("wiki"), 0o555)),
            ("wiki/templates", lambda: deny(self.path("wiki/templates"), 0o555)),
            (".gitignore", lambda: deny(self.path(".gitignore"), 0o444)),
            ("tools/", lambda: (os.makedirs(self.path("tools")), deny(self.path("tools"), 0o555))[1]),
            ("nečitateľný skill a .claude/skills bez zápisu", lambda: (
                write(self.path(".claude/skills/wiki-check/SKILL.md"), "môj skill\n"),
                deny(self.path(".claude/skills/wiki-check/SKILL.md"), 0),
                deny(self.path(".claude/skills"), 0o555))[2]),
        ]
        for number, (label, breaker) in enumerate(cases):
            self.root = os.path.join(self.tmp, "kopia%d" % number)
            shutil.copytree(original, self.root, symlinks=True)
            denied = breaker()
            with mock.patch("os.access", return_value=True):
                try:
                    code, out = self.adopt()
                except Exception as exc:        # traceback by v termináli videl vlastník
                    self.fail("%s: %r" % (label, exc))
            self.assertIn(code, (0, 1), "%s\n%s" % (label, out))
            self.assertNotIn("Traceback", out, label)
            if code == 1:
                lines = [line for line in out.split("\n") if line]
                self.assertEqual(len(lines), 1, "%s\n%s" % (label, out))
                self.assertIn("--adopt", lines[0], label)
            os.chmod(denied, 0o755 if os.path.isdir(denied) else 0o644)
            if label.startswith("nečitateľný"):
                os.chmod(self.path(".claude/skills"), 0o755)
            if code == 1:                       # skilly nezapísané nie sú chyba: --adopt vypíše príkaz a dobehne
                code, out = self.adopt()
            self.assertEqual(code, 0, "%s\n%s" % (label, out))
            self.assertTrue(os.path.isfile(self.path("wiki/wiki.yaml")), label)
            self.assertTrue(scaffold._same_tool(KIT, self.path("tools/wiki")), label)
            self.assertEqual(read(self.path("CLAUDE.md")), "# Stará wiki\n\nMoje pravidlá.\n", label)


class InitEmail018Test(unittest.TestCase):
    """0.1.8, bod 6: `init` bez `--email` vezme `git config user.email` cieľa; keď nie je, vetu o e-maile
    do CLAUDE.md nezapíše a výpis povie, že e-mail sa nekontroluje."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.target = os.path.join(self.tmp, "novy")

    def init(self, env=None):
        return sh([sys.executable, os.path.join(TOOL, "wiki"), "init", self.target, "--name", "Nový"], self.tmp,
                  env=env)

    def text(self, rel):
        return read(os.path.join(self.target, rel))

    def test_email_from_local_git_config(self):
        os.makedirs(self.target)
        sh(["git", "init", "-q"], self.target)
        sh(["git", "config", "user.email", "jana.novakova@example.com"], self.target)
        res = self.init()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("autor je `jana.novakova@example.com`", self.text("CLAUDE.md"))
        self.assertEqual(config.load(self.target).commit_email, "jana.novakova@example.com")
        self.assertIn("jana.novakova@example.com", res.stdout)
        log = sh(["git", "log", "--format=%ae"], self.target).stdout.strip()
        self.assertEqual(log, "jana.novakova@example.com")

    def test_email_from_global_git_config(self):
        gitconfig = os.path.join(self.tmp, "gitconfig")
        write(gitconfig, "[user]\n\temail = peter.kral@example.com\n\tname = Peter Kral\n"
              "[maintenance]\n\tauto = false\n")
        res = self.init(env=dict(os.environ, GIT_CONFIG_GLOBAL=gitconfig))
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("autor je `peter.kral@example.com`", self.text("CLAUDE.md"))
        self.assertEqual(config.load(self.target).commit_email, "peter.kral@example.com")

    def test_no_email_anywhere_omits_sentence(self):
        res = self.init()
        self.assertNotIn("Traceback", res.stdout)
        claude = self.text("CLAUDE.md")
        self.assertNotIn("``", claude)
        self.assertNotIn("autor je", claude)
        self.assertNotIn("EMAIL", claude)
        self.assertIn("**Commity** sú bez AI atribúcie", claude)
        self.assertIsNone(config.load(self.target).commit_email)
        self.assertIn("nekontroluje", res.stdout)

    def test_explicit_email_wins(self):
        os.makedirs(self.target)
        sh(["git", "init", "-q"], self.target)
        sh(["git", "config", "user.email", "jana.novakova@example.com"], self.target)
        result = scaffold.init(self.target, "Nový", email=EMAIL)
        self.assertTrue(result.ok, result.notes)
        self.assertIn("autor je `%s`" % EMAIL, self.text("CLAUDE.md"))
        self.assertNotIn("EMAIL", self.text("CLAUDE.md"))

    def test_adopt_email_note_names_claude_kit(self):
        """Recenzia 1, N7: pri `--adopt` s vlastným CLAUDE.md ide veta o autorovi do CLAUDE.md.kit; výpis to povie."""
        write(os.path.join(self.target, "CLAUDE.md"), "# Môj projekt\n")
        sh(["git", "init", "-q"], self.target)
        sh(["git", "config", "user.email", "jana.novakova@example.com"], self.target)
        result = scaffold.init(self.target, "Nový", adopt=True)
        self.assertTrue(result.ok, result.notes)
        self.assertIn("autor je `jana.novakova@example.com`", self.text("CLAUDE.md.kit"))
        lines = [note for note in result.notes if "vzal z git config" in note]
        self.assertEqual(len(lines), 1, result.notes)
        self.assertIn("CLAUDE.md.kit", lines[0])


class FreemailTest(unittest.TestCase):
    """Audit 0.1.10, C11: doména verejnej pošty by povolila každú adresu na nej; adresa autora je povolená aj tak."""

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
    unittest.main(verbosity=1)
