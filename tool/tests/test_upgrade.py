# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: skilly a `wiki upgrade`, aj zo starých verzií kitu (`fixtures/`).

Spustenie: cd tool/tests && python3 -m unittest test_upgrade -v"""
import os
import re
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import (EMAIL, KIT, SKILLS, TMP_IGNORE, TOOL, Base, forbidden_words, kit_copy, lock, old_kit,  # noqa: E402
                     printed_command, run_tool, sh, snapshot, yaml)

from wikitool import cli, config, scaffold  # noqa: E402
from wikitool.util import WikiError, read, write  # noqa: E402


class SkillsTest(Base):
    """0.1.6, bod 5: kit dodáva skilly a `wiki init` / `wiki upgrade` ich kopírujú do `.claude/skills/`."""

    def kit_skill(self, name, kit=KIT):
        return read(os.path.join(kit, "skills", name, "SKILL.md"))

    def project_skill(self, name):
        return self.path(".claude/skills/%s/SKILL.md" % name)

    def test_wiki_check_skill_knows_org_and_skills_warnings(self):
        """Recenzia 2 N1 (c), N6: krok 2 skillu `wiki-check` vymenúva aj upozornenia org vrstvy a `skills`."""
        step = self.kit_skill("wiki-check").split("\n2. ")[1].split("\n3. ")[0]
        codes = set(re.findall(r"`([a-z-]+)`", step))
        for code in ("org", "org-unknown-slug", "org-duplicate", "skills"):
            self.assertIn(code, codes, step)
        self.assertIn("org vrstv", step)

    def test_kit_skills_are_short_generic_and_name_real_commands(self):
        sub = [a for a in cli.parser()._actions if a.dest == "command"][0]
        for name in SKILLS:
            text = self.kit_skill(name)
            self.assertTrue(text.startswith("---\n"), name)
            head = yaml.safe_load(text.split("---\n")[1])
            self.assertEqual(head.get("name"), name)
            self.assertIsInstance(head.get("description"), str)
            self.assertGreater(len(head["description"].split()), 8, name)
            self.assertIn("SCHEMA.md", text, name)
            self.assertLess(len(text.split()), 450, name)
            for command in set(re.findall(r"`(?:tools/wiki/)?wiki ([a-z][a-z-]*)", text)):
                self.assertIn(command, sub.choices, (name, command))
            for word in ("/Users/", "/Volumes/") + forbidden_words():
                self.assertNotIn(word, text, (name, word))
        ingest = self.kit_skill("wiki-ingest")
        for needle in ("wiki questions --open --ask", "wiki id", "wiki build", "wiki check", "outbox/", "raw/",
                       "sources/"):
            self.assertIn(needle, ingest)
        check_skill = self.kit_skill("wiki-check")
        for needle in ("wiki check", "wiki drift", "work/", "blocked-by-closed"):
            self.assertIn(needle, check_skill)
        audit = self.kit_skill("wiki-audit")
        for needle in ("wiki invariants", "--grade", "last-audit.yaml", "wiki drift", "wiki questions"):
            self.assertIn(needle, audit)
        # 0.1.7, bod 4
        agenda_skill = self.kit_skill("wiki-agenda")
        for needle in ("wiki agenda", "-v", "1:1", "wiki tasks --id", "wiki questions --id"):
            self.assertIn(needle, agenda_skill)
        init_skill = self.kit_skill("wiki-init")
        for needle in ("wiki init", "--adopt", "wiki/records/", "wiki/archive/", "CLAUDE.md.kit", "wiki build",
                       "wiki check", "wiki hooks", "wiki guard-repo", "--install", ".claude/skills", "čist",
                       "init-org"):
            self.assertIn(needle, init_skill)
        steps = [init_skill.index(n) for n in ("wiki/records/", "wiki/archive/", "CLAUDE.md.kit", "wiki build",
                                               "wiki check")]
        self.assertEqual(steps, sorted(steps), "poradie prenosu")
        # review 1, M2: zmenené témy sa hľadajú od predošlého auditu, nie od commitu, ktorý zapísal --grade
        self.assertIn("previous_commit", audit.split("## 3.")[1].split("## 4.")[0])

    def test_upgrade_help_names_skills(self):
        # review 1, n2
        sub = [a for a in cli.parser()._actions if a.dest == "command"][0]
        self.assertIn("skilly", sub.choices["upgrade"].description or sub._choices_actions[
            [a.dest for a in sub._choices_actions].index("upgrade")].help)

    def test_init_installs_skills_and_commits_them(self):
        tracked = sh(["git", "ls-files", ".claude/skills"], self.root).stdout.split()
        for name in SKILLS:
            self.assertEqual(read(self.project_skill(name)), self.kit_skill(name))
            self.assertIn(".claude/skills/%s/SKILL.md" % name, tracked)

    def test_upgrade_refreshes_skills_and_keeps_foreign_ones(self):
        write(self.project_skill("wiki-check"), "stará verzia\n")
        os.remove(self.project_skill("wiki-audit"))
        write(self.path(".claude/skills/vlastny/SKILL.md"), "môj skill\n")
        code, out = self.wiki("upgrade")
        self.assertEqual(code, 0, out)
        for name in SKILLS:
            self.assertEqual(read(self.project_skill(name)), self.kit_skill(name))
        self.assertEqual(read(self.path(".claude/skills/vlastny/SKILL.md")), "môj skill\n")
        # review 1, m4: prepísanie lokálne upraveného skillu nie je tiché
        warned = [line for line in out.split("\n") if "prepísal" in line]
        self.assertEqual(len(warned), 1, out)
        self.assertIn("wiki-check", warned[0])
        self.assertNotIn("wiki-audit", warned[0])      # chýbal, nič sa neprepísalo
        self.assertNotIn("wiki-ingest", warned[0])     # bol rovnaký
        # review 2, N5: necommitnutá úprava sa nestratí, pôvodný súbor ostane vedľa
        orig = self.path(".claude/skills/wiki-check/SKILL.md.orig")
        self.assertEqual(read(orig), "stará verzia\n")
        self.assertIn(".claude/skills/wiki-check/SKILL.md.orig", warned[0])
        self.assertNotIn("git diff", warned[0])
        self.assertEqual(sorted(os.listdir(self.path(".claude/skills/wiki-audit"))), ["SKILL.md"])
        self.assertEqual(sorted(os.listdir(self.path(".claude/skills/wiki-ingest"))), ["SKILL.md"])
        code, out = self.wiki("upgrade")
        self.assertNotIn("prepísal", out)       # `.orig` nie je rozdiel oproti kitu
        self.assertEqual(read(orig), "stará verzia\n")
        # ďalšia lokálna úprava doterajšiu zálohu neprepíše
        write(self.project_skill("wiki-check"), "druhá úprava\n")
        code, out = self.wiki("upgrade")
        self.assertEqual(read(orig), "stará verzia\n")
        backups = sorted(n for n in os.listdir(self.path(".claude/skills/wiki-check")) if n != "SKILL.md")
        self.assertEqual(len(backups), 2, backups)
        self.assertEqual(read(self.path(".claude/skills/wiki-check/" + backups[1])), "druhá úprava\n")
        self.assertIn(backups[1], out)
        self.assertNotIn("skills-", " ".join(self.codes()))

    def test_backup_files_in_kit_are_not_installed(self):
        # Review 2, N5: záloha `.orig` nie je súčasť skillu, ani keď sa ocitne v kite.
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        write(os.path.join(kit, "skills", "wiki-check", "SKILL.md.orig"), "záloha\n")
        code, out = self.wiki("upgrade", "--kit", kit)
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.path(".claude/skills/wiki-check/SKILL.md.orig")))

    def test_compiled_python_in_kit_is_not_installed(self):
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        for name in (os.path.join("__pycache__", "kontrola_dat.cpython-312.pyc"), "kontrola_dat.pyc"):
            write(os.path.join(kit, "skills", "wiki-intake", name), "x")
        code, out = self.wiki("upgrade", "--kit", kit)
        self.assertEqual(code, 0, out)
        self.assertNotIn("kontrola_dat.pyc", os.listdir(self.path(".claude/skills/wiki-intake")))
        self.assertNotIn("__pycache__", os.listdir(self.path(".claude/skills/wiki-intake")))

    def new_kit(self):
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        write(os.path.join(kit, "tool", "VERSION"), "9.0.0\n")
        write(os.path.join(kit, "skills", "wiki-check", "SKILL.md"), self.kit_skill("wiki-check") + "\nnové\n")
        return kit

    def test_one_upgrade_from_an_older_tool_finishes_with_the_new_code(self):
        # Review 2, N1: `upgrade` spúšťa nástroj projektu, teda starý kód. Starý nástroj tu o skilloch nevie
        # (install_skills nič nerobí); jeden `upgrade` aj tak musí skilly nainštalovať, lebo zvyšok krokov
        # po skopírovaní nástroja robí už nová verzia.
        kit = self.new_kit()
        old = self.path("tools/wiki/wikitool/scaffold.py")
        text = read(old)
        signature = "def install_skills(kit, target, keep=False, skipped=None):\n"
        self.assertIn(signature, text)
        write(old, text.replace(signature, "def install_skills(kit, target, keep=False, skipped=None):\n"
                                           "    return []\n\n\ndef _unused(kit, target, keep=False, skipped=None):\n"))
        write(self.path("tools/wiki/VERSION"), "0.1.0\n")
        shutil.rmtree(self.path(".claude/skills"))
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade", "--kit", kit], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        self.assertIn("0.1.0 → 9.0.0", res.stdout)
        self.assertIn("skilly v .claude/skills/", res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")
        self.assertNotIn("_unused", read(old))
        for name in SKILLS:
            self.assertEqual(read(self.project_skill(name)), self.kit_skill(name, kit))
        self.assertEqual(res.stdout.count("teraz spusti"), 1, res.stdout)

    def skill_warnings(self):
        return [f for f in self.findings() if f.code == "skills"]

    def test_check_warns_when_kit_skills_are_missing_or_differ(self):
        # Review 2, N1: projekt bez skillov z kitu (napr. po upgrade starým nástrojom) sa to dozvie z `check`.
        self.assertEqual(self.skill_warnings(), [])
        shutil.rmtree(self.path(".claude/skills/wiki-audit"))
        write(self.project_skill("wiki-check"), "upravené\n")
        write(self.path(".claude/skills/wiki-check/SKILL.md.orig"), "záloha\n")
        write(self.path(".claude/skills/vlastny/SKILL.md"), "môj skill\n")
        found = self.skill_warnings()
        self.assertEqual([(f.level, f.path) for f in found], [("warning", ".claude/skills")])
        self.assertIn("chýba wiki-audit", found[0].msg)
        self.assertIn("líši sa wiki-check", found[0].msg)
        self.assertNotIn("ingest", found[0].msg)
        self.assertNotIn("vlastny", found[0].msg)
        self.assertIn("wiki upgrade", found[0].msg)
        self.assertIn("skills: false", found[0].msg)
        self.build()
        code, out = self.wiki("check")
        self.assertEqual(code, 0, out)        # upozornenie, nie chyba
        # vlastník, ktorý skilly nechce, upozornenie vypne a upgrade ich potom neinštaluje
        cfg = read(self.path("wiki/wiki.yaml"))
        self.assertRegex(cfg, r"(?m)^skills: true ")       # šablóna má prepínač, predvolene zapnutý
        cfg = re.sub(r"(?m)^skills:.*\n", "", cfg)
        write(self.path("wiki/wiki.yaml"), cfg + "skills: false\n")
        self.assertEqual(self.skill_warnings(), [])
        self.assertEqual(self.codes("error"), [])
        code, out = self.wiki("upgrade")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.path(".claude/skills/wiki-audit")))
        self.assertEqual(read(self.project_skill("wiki-check")), "upravené\n")
        self.assertIn("skills: false", out)
        for bad in ("skills: nie\n", "skills: 0\n", "skills: [a]\n"):
            write(self.path("wiki/wiki.yaml"), cfg + bad)
            self.assertIn("config", self.codes("error"), bad)
        write(self.path("wiki/wiki.yaml"), cfg + "skills: true\n")
        self.assertEqual(len(self.skill_warnings()), 1)
        write(self.path("wiki/wiki.yaml"), cfg)          # projekt spred 0.1.6 prepínač nemá: zapnuté
        self.assertEqual(len(self.skill_warnings()), 1)

    def test_check_without_kit_or_kit_skills_says_nothing(self):
        shutil.rmtree(self.path(".claude"))
        kit = self.new_kit()
        shutil.rmtree(os.path.join(kit, "skills"))
        cfg = read(self.path("wiki/wiki.yaml"))
        write(self.path("wiki/wiki.yaml"), cfg.replace('kit: "%s"' % KIT, 'kit: "%s"' % kit))
        self.assertEqual(self.skill_warnings(), [])
        write(self.path("wiki/wiki.yaml"), cfg.replace('kit: "%s"' % KIT, "kit: null"))
        self.assertEqual(self.skill_warnings(), [])
        write(self.path("wiki/wiki.yaml"), cfg.replace('kit: "%s"' % KIT, 'kit: "%s"' % os.path.join(self.tmp, "nie")))
        self.assertEqual(self.skill_warnings(), [])

    def test_upgrade_with_tool_0_1_5_is_caught_by_check(self):
        # Review 2, N1: nástroj 0.1.5 v projekte už zmeniť nejde; jeho `upgrade` skilly nenainštaluje,
        # nový nástroj to potom v `check` povie.
        old = old_kit(self, "0.1.5")
        shutil.rmtree(self.path("tools/wiki"))
        shutil.copytree(os.path.join(old, "tool"), self.path("tools/wiki"),
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.rmtree(self.path(".claude"))
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade", "--kit", KIT], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("0.1.5 → ", res.stdout)
        self.assertFalse(os.path.exists(self.path(".claude/skills")))
        self.build()
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("pozor [skills]", res.stdout)
        self.assertIn("chýba wiki-agenda, wiki-audit, wiki-check, wiki-ingest, wiki-init, wiki-intake", res.stdout)
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertNotIn("[skills]", res.stdout)

    def run_printed(self, out):
        lines = [line.strip() for line in out.split("\n") if "cp -R" in line]
        self.assertEqual(len(lines), 1, out)
        res = sh(["sh", "-c", lines[0]], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_upgrade_without_write_access_to_skills_prints_the_command(self):
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        write(os.path.join(kit, "tool", "VERSION"), "9.0.0\n")
        write(os.path.join(kit, "skills", "wiki-check", "SKILL.md"), self.kit_skill("wiki-check") + "\nnové\n")
        shutil.rmtree(self.path(".claude/skills"))
        lock(self, self.path(".claude"))
        code, out = self.wiki("upgrade", "--kit", kit)
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")
        self.assertIn("v termináli", out)
        os.chmod(self.path(".claude"), 0o755)
        self.run_printed(out)
        for name in SKILLS:
            self.assertEqual(read(self.project_skill(name)), self.kit_skill(name, kit))

    def test_upgrade_through_new_process_prints_a_usable_command(self):
        """0.1.12, B-5: nástroj projektu dával `- ` pred každý riadok vety, ktorú vypísala nová verzia."""
        kit = kit_copy(self, "kit", "9.0.0")
        write(os.path.join(kit, "skills", "wiki-check", "SKILL.md"), self.kit_skill("wiki-check") + "\nnové\n")
        shutil.rmtree(self.path(".claude/skills"))
        lock(self, self.path(".claude"))
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual([line[:9] for line in res.stdout.split("\n") if "cp -R" in line], ["    mkdir"], res.stdout)
        os.chmod(self.path(".claude"), 0o755)
        self.run_printed(res.stdout)
        self.assertEqual(read(self.project_skill("wiki-check")), self.kit_skill("wiki-check", kit))

    def test_locked_skills_that_did_not_change_need_no_command(self):
        """0.1.12, B-8: skilly zhodné s kitom sa nekopírujú, takže chránený priečinok nevadí."""
        for name in SKILLS:
            path = self.project_skill(name)
            os.chmod(path, 0o444)
            self.addCleanup(os.chmod, path, 0o644)
            lock(self, os.path.dirname(path))
        code, out = self.wiki("upgrade", "--kit", KIT)
        self.assertEqual(code, 0, out)
        self.assertNotIn("cp -R", out)

    def test_linked_skill_with_equal_content_is_still_replaced(self):
        """0.1.12, B-8: preskočí sa len obyčajný zhodný súbor; odkaz ide bokom, aj keď vedie na rovnaký obsah."""
        path, other = self.project_skill("wiki-check"), os.path.join(self.tmp, "inde.md")
        os.rename(path, other)
        os.symlink(other, path)
        self.assertEqual(self.wiki("upgrade", "--kit", KIT)[0], 0)
        self.assertFalse(os.path.islink(path))
        self.assertTrue(os.path.islink(path + ".orig"))

    def test_init_without_write_access_to_skills_prints_the_command(self):
        target = os.path.join(self.tmp, "zamknuty")
        os.makedirs(os.path.join(target, ".claude"))
        lock(self, os.path.join(target, ".claude"))
        code, out = self.wiki("init", target, "--name", "Zamknutý", "--email", EMAIL)
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("v termináli", out)
        self.assertTrue(os.path.isfile(os.path.join(target, "wiki", "brief.md")))
        self.assertIn("kit: založenie wiki", sh(["git", "log", "--format=%s"], target).stdout)
        self.assertIn("commitni", out)      # review 1, n4: prvý commit skilly neobsahuje
        os.chmod(os.path.join(target, ".claude"), 0o755)
        self.run_printed(out)
        for name in SKILLS:
            self.assertEqual(read(os.path.join(target, ".claude", "skills", name, "SKILL.md")), self.kit_skill(name))


class UpgradeTest(Base):
    def test_upgrade_brings_new_tool_and_schema(self):
        kit = os.path.join(self.tmp, "kit")
        shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        write(os.path.join(kit, "tool", "VERSION"), "9.0.0\n")
        write(os.path.join(kit, "SCHEMA.md"), "# SCHEMA wiki (kit 9.0.0)\nnové pravidlo\n")
        text = read(self.path("wiki/wiki.yaml"))
        write(self.path("wiki/wiki.yaml"), text.replace('kit: "%s"' % KIT, 'kit: "%s"' % kit))
        self.build()
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertIn("kit-behind", res.stdout)
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")
        self.assertIn("nové pravidlo", read(self.path("wiki/SCHEMA.md")))
        self.assertIn('kit_version: "9.0.0"', read(self.path("wiki/wiki.yaml")))
        self.assertIn("# odkiaľ", read(self.path("wiki/wiki.yaml")))
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertNotIn("kit-behind", res.stdout)


class Upgrade016Test(Base):
    """0.1.7, bod 6: `wiki upgrade` z 0.1.6 prenesie nové skilly a od projektu nevyžaduje `org:`."""

    def test_upgrade_from_0_1_6(self):
        old = old_kit(self, "0.1.6")
        shutil.rmtree(self.path("tools/wiki"))
        shutil.copytree(os.path.join(old, "tool"), self.path("tools/wiki"),
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for name in ("wiki-agenda", "wiki-init"):
            shutil.rmtree(self.path(".claude/skills/%s" % name))
        text = re.sub(r"(?m)^org:.*\n", "", read(self.path("wiki/wiki.yaml")))
        write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^kit_version:.*$", 'kit_version: "0.1.6"', text))
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade", "--kit", KIT], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        version = read(os.path.join(TOOL, "VERSION")).strip()
        self.assertIn("0.1.6 → %s" % version, res.stdout)
        for name in SKILLS:
            self.assertEqual(read(self.path(".claude/skills/%s/SKILL.md" % name)),
                             read(os.path.join(KIT, "skills", name, "SKILL.md")))
        text = read(self.path("wiki/wiki.yaml"))
        self.assertNotRegex(text, r"(?m)^org:")
        self.assertIn('kit_version: "%s"' % version, text)
        self.build()
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("[org", res.stdout)
        self.assertNotIn("[config]", res.stdout)
        self.assertNotIn("[skills]", res.stdout)
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "agenda", "jana-novakova"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("bez org vrstvy", res.stdout)


class Upgrade015Test(Base):
    """Recenzia 1 (chýbajúci test): upgrade z 0.1.5 na 0.1.7. Nástroj 0.1.5 o skilloch nevie: prvý `upgrade`
    skopíruje nový nástroj, `check` upozorní na chýbajúce skilly a druhý `upgrade` ich prenesie (README)."""

    def test_upgrade_from_0_1_5_needs_second_run_for_skills(self):
        old = old_kit(self, "0.1.5")
        shutil.rmtree(self.path("tools/wiki"))
        shutil.copytree(os.path.join(old, "tool"), self.path("tools/wiki"),
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.rmtree(self.path(".claude/skills"))
        text = re.sub(r"(?m)^org:.*\n", "", read(self.path("wiki/wiki.yaml")))
        write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^kit_version:.*$", 'kit_version: "0.1.5"', text))
        version = read(os.path.join(TOOL, "VERSION")).strip()
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade", "--kit", KIT], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), version)
        self.build()
        self.assertIn("skills", self.codes("warning"))
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "upgrade", "--kit", KIT], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        for name in SKILLS:
            self.assertEqual(read(self.path(".claude/skills/%s/SKILL.md" % name)),
                             read(os.path.join(KIT, "skills", name, "SKILL.md")))
        self.assertIn('kit_version: "%s"' % version, read(self.path("wiki/wiki.yaml")))
        self.build()
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "check"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("[skills]", res.stdout)
        self.assertNotIn("[org", res.stdout)


class UpgradeKit018Test(Base):
    """0.1.8, bod 1: `upgrade --kit X` zapíše `kit: X`; upgrade na nižšiu verziu len s `--allow-downgrade`."""

    def kit_line(self):
        return re.search(r"(?m)^kit:.*$", read(self.path("wiki/wiki.yaml"))).group(0)

    def test_upgrade_kit_writes_kit_and_keeps_other_lines(self):
        kit = kit_copy(self, "kit-novy", "9.0.0")
        with open(os.path.join(kit, "skills", "wiki-check", "SKILL.md"), "a") as handle:
            handle.write("\nnový krok\n")
        before = read(self.path("wiki/wiki.yaml")).split("\n")
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")
        after = read(self.path("wiki/wiki.yaml")).split("\n")
        self.assertEqual(len(before), len(after))
        changed = [(old, new) for old, new in zip(before, after) if old != new]
        self.assertEqual(sorted(new.split(":")[0] for _old, new in changed), ["kit", "kit_version"], changed)
        self.assertTrue(self.kit_line().startswith('kit: "%s"' % kit), self.kit_line())
        self.assertIn("# odkiaľ `wiki upgrade` berie novú verziu", self.kit_line())
        self.build()
        res = run_tool(self.root, "check")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("[skills]", res.stdout)
        # ďalší upgrade bez --kit ide z nového kitu, nie späť na starý
        res = run_tool(self.root, "upgrade")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")

    def test_upgrade_kit_keeps_comment_after_plain_value(self):
        kit = kit_copy(self, "kit-novy", "9.0.0")
        text = re.sub(r"(?m)^kit:.*$", "kit: %s   # môj komentár" % KIT, read(self.path("wiki/wiki.yaml")))
        write(self.path("wiki/wiki.yaml"), text)
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(self.kit_line(), 'kit: "%s"   # môj komentár' % kit)
        self.assertEqual(config.load(self.root).kit, kit)

    def test_upgrade_kit_adds_missing_kit_line(self):
        kit = kit_copy(self, "kit-novy", "9.0.0")
        write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^kit:.*\n", "", read(self.path("wiki/wiki.yaml"))))
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(config.load(self.root).kit, kit)

    def test_downgrade_is_refused_without_flag(self):
        version = read(os.path.join(TOOL, "VERSION")).strip()
        old = kit_copy(self, "kit-stary", "0.0.1")
        text = re.sub(r"(?m)^kit:.*$", 'kit: "%s"' % old, read(self.path("wiki/wiki.yaml")))
        write(self.path("wiki/wiki.yaml"), text)
        res = run_tool(self.root, "upgrade")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        lines = [line for line in res.stdout.split("\n") if line.strip()]
        self.assertEqual(len(lines), 1, res.stdout)
        self.assertIn("--allow-downgrade", lines[0])
        self.assertIn("0.0.1", lines[0])
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), version)
        self.assertEqual(read(self.path("wiki/wiki.yaml")), text)
        res = run_tool(self.root, "upgrade", "--allow-downgrade")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "0.0.1")

    def test_check_compares_versions_like_upgrade(self):
        """Recenzia 1, N4: `check` porovnáva verzie tou istou funkciou ako `upgrade`; verziu, ktorá nie je
        z čísel, neporovnáva ani jeden (predtým `check` bral `0-dev` ako 0 a hlásil `kit-behind`)."""
        for kit_version, behind in (("9.0.0", True), ("0.1.100", True), ("0.1.9", False),
                                    ("9.0.0-dev", False), ("?", False)):
            kit = kit_copy(self, "kit-%s" % kit_version.replace("?", "x"), kit_version)
            text = re.sub(r"(?m)^kit:.*$", 'kit: "%s"' % kit, read(self.path("wiki/wiki.yaml")))
            write(self.path("wiki/wiki.yaml"), text)
            self.assertEqual("kit-behind" in self.codes(), behind, kit_version)

    def test_same_version_upgrade_passes(self):
        version = read(os.path.join(TOOL, "VERSION")).strip()
        res = run_tool(self.root, "upgrade")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("%s → %s" % (version, version), res.stdout)

    def test_ticket_reproduction_from_0_1_6(self):
        """Projekt z kitu 0.1.6, `upgrade --kit <tento kit>`, commit, `check` bez `skills`, `upgrade` nevráti 0.1.6."""
        k16 = old_kit(self, "0.1.6", "k16")
        project = os.path.join(self.tmp, "p")
        res = sh([sys.executable, os.path.join(k16, "tool", "wiki"), "init", project, "--name", "P",
                  "--email", EMAIL], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        version = read(os.path.join(TOOL, "VERSION")).strip()
        res = run_tool(project, "upgrade", "--kit", KIT)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(config.load(project).kit, KIT)
        self.assertEqual(run_tool(project, "build").returncode, 0)
        sh(["git", "add", "-A"], project)
        res = sh(["git", "commit", "-q", "-m", "kit: upgrade na %s" % version], project)
        self.assertEqual(res.returncode, 0, res.stdout)
        res = run_tool(project, "check")
        self.assertNotIn("[skills]", res.stdout)
        res = run_tool(project, "upgrade")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(os.path.join(project, "tools", "wiki", "VERSION")).strip(), version)
        # kit vrátený ručne na 0.1.6: upgrade by znížil verziu, preto ho odmietne
        text = read(os.path.join(project, "wiki", "wiki.yaml"))
        write(os.path.join(project, "wiki", "wiki.yaml"), re.sub(r"(?m)^kit:.*$", 'kit: "%s"' % k16, text))
        res = run_tool(project, "upgrade")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertEqual(read(os.path.join(project, "tools", "wiki", "VERSION")).strip(), version)

    def test_allow_downgrade_to_0_1_7_writes_kit(self):
        """Recenzia 1, M1: návrat na kit 0.1.7 zapíše `kit:` tohto kitu, hoci zvyšok upgradu robí nástroj 0.1.7."""
        k17 = old_kit(self, "0.1.7", "k17")
        res = run_tool(self.root, "upgrade", "--kit", k17, "--allow-downgrade")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "0.1.7")
        self.assertEqual(os.path.realpath(config.load(self.root).kit), os.path.realpath(k17))
        self.assertIn('kit_version: "0.1.7"', read(self.path("wiki/wiki.yaml")))
        self.assertEqual(run_tool(self.root, "build").returncode, 0)
        res = run_tool(self.root, "check")
        self.assertNotIn("kit-behind", res.stdout)
        self.assertNotIn("[skills]", res.stdout)
        res = run_tool(self.root, "upgrade")              # nástroj 0.1.7 bez --kit ostane na 0.1.7
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "0.1.7")


class ToolTmpLeftover018Test(Base):
    """0.1.8, bod 2: zvyšok `tools/wiki.tmp-*` po prerušenom kopírovaní sa ignoruje a pri ďalšom kopírovaní zmaže."""

    def leftover(self, root, name="wiki.tmp-zvysok"):
        folder = os.path.join(root, "tools", name)
        write(os.path.join(folder, "wiki", "VERSION"), "0.0.0\n")
        return folder

    def test_template_and_fresh_project_ignore_leftover(self):
        self.assertIn(TMP_IGNORE, read(os.path.join(KIT, "template", "gitignore")).split("\n"))
        self.assertIn(TMP_IGNORE, read(self.path(".gitignore")).split("\n"))
        self.leftover(self.root)
        res = sh(["git", "status", "--porcelain", "--untracked-files=all", "tools"], self.root)
        self.assertEqual(res.stdout.strip(), "", res.stdout)

    def test_upgrade_adds_ignore_line_and_removes_leftover(self):
        write(self.path(".gitignore"), "moje/\n# komentár\n")
        stale = self.leftover(self.root)
        code, out = self.wiki("upgrade", "--kit", KIT)
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(stale))
        self.assertEqual(os.listdir(self.path("tools")), ["wiki"])
        self.assertEqual(read(self.path(".gitignore")), "moje/\n# komentár\n%s\n" % TMP_IGNORE)
        self.assertIn(".gitignore", out)
        # druhý upgrade nič nepridá
        code, out = self.wiki("upgrade", "--kit", KIT)
        self.assertEqual(code, 0, out)
        self.assertEqual(read(self.path(".gitignore")), "moje/\n# komentár\n%s\n" % TMP_IGNORE)

    def test_upgrade_by_project_tool_removes_leftover(self):
        stale = self.leftover(self.root, "wiki.tmp-abc123")
        res = run_tool(self.root, "upgrade")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertFalse(os.path.exists(stale))

    def test_first_upgrade_from_0_1_7_removes_leftover(self):
        """Recenzia 1, N2: nástroj 0.1.7 zvyšky pri kopírovaní nemaže; zmaže ich `upgrade --finish` novej verzie."""
        k17 = old_kit(self, "0.1.7", "k17")
        project = os.path.join(self.tmp, "p17")
        res = sh([sys.executable, os.path.join(k17, "tool", "wiki"), "init", project, "--name", "P",
                  "--email", EMAIL], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        stale = self.leftover(project, "wiki.tmp-old1")
        res = run_tool(project, "upgrade", "--kit", KIT)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertFalse(os.path.exists(stale))
        self.assertEqual(sorted(os.listdir(os.path.join(project, "tools"))), ["wiki"])

    def test_init_removes_leftover(self):
        target = os.path.join(self.tmp, "novy")
        stale = self.leftover(target)
        result = scaffold.init(target, "Nový", email=EMAIL)
        self.assertTrue(result.ok, result.notes)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.isfile(os.path.join(target, "tools", "wiki", "wiki")))

    def test_adopt_adds_ignore_line(self):
        target = os.path.join(self.tmp, "stara")
        write(os.path.join(target, ".gitignore"), "node_modules/\n")
        write(os.path.join(target, "wiki", "index.md"), "# Index\n")
        result = scaffold.init(target, "Stará", email=EMAIL, adopt=True)
        self.assertTrue(result.ok, result.notes)
        lines = read(os.path.join(target, ".gitignore")).split("\n")
        self.assertEqual(lines[0], "node_modules/")
        self.assertIn(TMP_IGNORE, lines)


class CopyFailure018Test(Base):
    """0.1.8, bod 3: zlyhané kopírovanie nástroja v `init` a `upgrade`: jedna veta, kód 1, bez tracebacku;
    `init` vypíše príkaz na dokončenie, ktorý naozaj funguje."""

    def no_root(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root prečíta aj súbor bez práva čítania")

    def test_init_prints_working_command(self):
        self.no_root()
        kit = kit_copy(self, "kit-zamknuty")
        locked = os.path.join(kit, "tool", "vendor", "yaml", "LICENSE")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        target = os.path.join(self.tmp, "novy")
        res = sh([sys.executable, os.path.join(kit, "tool", "wiki"), "init", target, "--name", "Nový",
                  "--email", EMAIL], self.tmp)
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        self.assertNotIn("shutil.Error", res.stdout)
        self.assertIn("LICENSE", res.stdout)
        self.assertFalse(os.path.exists(os.path.join(target, "tools", "wiki")))
        command = printed_command(self, res.stdout, " upgrade")
        tool = os.path.join(os.path.realpath(kit), "tool", "wiki")      # kit spustený priamo: cesta bez odkazov
        self.assertTrue(command.startswith("%s --root %s upgrade" % (tool, target)), command)
        os.chmod(locked, 0o644)
        res = sh(["sh", "-c", command], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(os.path.isfile(os.path.join(target, "tools", "wiki", "wiki")))
        log = sh(["git", "log", "--format=%ae %s"], target).stdout
        self.assertIn("%s kit: založenie wiki zo šablóny" % EMAIL, log)
        self.assertEqual(sh(["git", "status", "--porcelain"], target).stdout, "")
        res = run_tool(target, "check")
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_failed_init_keeps_other_notes(self):
        """Recenzia 1, N6: zlyhaný `init` vypíše aj ostatné vety, napr. odkiaľ vzal e-mail autora."""
        self.no_root()
        kit = kit_copy(self, "kit-zamknuty")
        locked = os.path.join(kit, "tool", "vendor", "yaml", "LICENSE")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        target = os.path.join(self.tmp, "novy")
        os.makedirs(target)
        sh(["git", "init", "-q"], target)
        sh(["git", "config", "user.email", "jana.novakova@example.com"], target)
        res = sh([sys.executable, os.path.join(kit, "tool", "wiki"), "init", target, "--name", "Nový"], self.tmp)
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        self.assertIn("vzal z git config: jana.novakova@example.com", res.stdout)
        command = printed_command(self, res.stdout, " upgrade")
        os.chmod(locked, 0o644)
        res = sh(["sh", "-c", command], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_init_without_commit_prints_only_upgrade(self):
        self.no_root()
        kit = kit_copy(self, "kit-zamknuty")
        locked = os.path.join(kit, "tool", "vendor", "yaml", "LICENSE")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        target = os.path.join(self.tmp, "novy")
        res = sh([sys.executable, os.path.join(kit, "tool", "wiki"), "init", target, "--name", "Nový",
                  "--email", EMAIL, "--no-commit"], self.tmp)
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        command = printed_command(self, res.stdout, " upgrade")
        self.assertNotIn("commit", command)
        os.chmod(locked, 0o644)
        res = sh(["sh", "-c", command], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(os.path.isfile(os.path.join(target, "tools", "wiki", "wiki")))

    def test_upgrade_into_locked_tools_is_one_sentence(self):
        version = read(self.path("tools/wiki/VERSION"))
        lock(self, self.path("tools"))
        res = run_tool(self.root, "upgrade")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        lines = [line for line in res.stdout.split("\n") if line.strip()]
        self.assertEqual(len(lines), 1, res.stdout)
        self.assertIn("tools", lines[0])
        self.assertEqual(read(self.path("tools/wiki/VERSION")), version)
        code, out = self.wiki("upgrade", "--kit", KIT)          # nástroj z kitu, v tom istom procese
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)

    def tool_files(self):
        top = self.path("tools/wiki")
        return sorted(os.path.relpath(os.path.join(folder, name), top)
                      for folder, dirs, files in os.walk(top) for name in dirs + files if name != "__pycache__")

    def test_upgrade_into_locked_tool_names_tool_folder_and_keeps_it(self):
        """Recenzia 1, N3: `chmod 555 tools/wiki`: veta menuje `tools/wiki` a starý nástroj ostane celý."""
        kit = kit_copy(self, "kit-novy", "9.0.0")
        before = self.tool_files()
        lock(self, self.path("tools/wiki"))
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 1, res.stdout)
        lines = [line for line in res.stdout.split("\n") if line.strip()]
        self.assertEqual(len(lines), 1, res.stdout)
        self.assertIn("(tools/wiki)", lines[0])
        self.assertEqual(self.tool_files(), before)
        self.assertNotEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")

    def test_upgrade_with_locked_tool_subfolder_replaces_tool(self):
        """Recenzia 1, N3: starý nástroj sa nemaže pred výmenou; zamknutý podpriečinok upgrade nezastaví."""
        kit = kit_copy(self, "kit-novy", "9.0.0")
        lock(self, self.path("tools/wiki/wikitool"))
        self.addCleanup(lambda: [os.chmod(os.path.join(folder, name), 0o755)
                                 for folder, dirs, _files in os.walk(self.path("tools")) for name in dirs])
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")).strip(), "9.0.0")
        self.assertEqual(run_tool(self.root, "build").returncode, 0)

    def test_upgrade_with_unreadable_kit_file_is_one_sentence(self):
        self.no_root()
        kit = kit_copy(self, "kit-zamknuty", "9.0.0")
        locked = os.path.join(kit, "tool", "vendor", "yaml", "LICENSE")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        version = read(self.path("tools/wiki/VERSION"))
        res = run_tool(self.root, "upgrade", "--kit", kit)
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        self.assertEqual(len([line for line in res.stdout.split("\n") if line.strip()]), 1, res.stdout)
        self.assertIn("LICENSE", res.stdout)
        self.assertEqual(read(self.path("tools/wiki/VERSION")), version)


class UpgradeLinkTest(Base):
    """Audit 0.1.10, C10: `upgrade` a inštalácia skillov."""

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


if __name__ == "__main__":
    unittest.main(verbosity=1)
