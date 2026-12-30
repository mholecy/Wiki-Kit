# -*- coding: utf-8 -*-
"""Testy nástroja `wiki`: org vrstva: `wiki init-org`, kontroly org, `wiki agenda`.

Spustenie: cd tool/tests && python3 -m unittest test_org -v"""
import contextlib
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from support import (EMAIL, ORG_PEOPLE, ORG_SYSTEMS, TASK, TOOL, Base, OrgBase, json_str, lock,  # noqa: E402
                     new_project, sh, snapshot, yaml)

from wikitool import cli, config, org  # noqa: E402
from wikitool.util import read, write  # noqa: E402


class InitOrgTest(OrgBase):
    """0.1.7, bod 2: `wiki init-org` založí kostru org vrstvy s gitom a prvým commitom."""

    def test_init_org_creates_skeleton_and_first_commit(self):
        org = os.path.join(self.tmp, "org")
        code, out = self.wiki("init-org", org, "--email", EMAIL)
        self.assertEqual(code, 0, out)
        for rel in ("org.yaml", "records/people.yaml", "records/systems.yaml", "README.md"):
            self.assertTrue(os.path.isfile(os.path.join(org, rel)), rel)
        self.assertTrue(os.path.isdir(os.path.join(org, "policies")))
        self.assertEqual(yaml.safe_load(read(os.path.join(org, "org.yaml"))), {"projects": []})
        for name in ("people", "systems"):
            self.assertEqual(yaml.safe_load(read(os.path.join(org, "records", name + ".yaml"))), [])
        readme = read(os.path.join(org, "README.md"))
        self.assertIn("ľudia, systémy a pravidlá", readme)
        self.assertIn("žiadne dáta klientov", readme)
        log = sh(["git", "log", "--format=%ae %s"], org).stdout
        self.assertEqual(log.strip(), "%s kit: založenie org vrstvy" % EMAIL)
        self.assertEqual(sh(["git", "status", "--porcelain"], org).stdout, "")
        self.assertEqual(sh(["git", "remote"], org).stdout, "")

    def test_init_org_refuses_non_empty_folder_and_file(self):
        org = os.path.join(self.tmp, "org")
        write(os.path.join(org, "moje.txt"), "x\n")
        code, out = self.wiki("init-org", org, "--email", EMAIL)
        self.assertEqual(code, 2, out)
        self.assertIn("nie je prázdny", out)
        self.assertEqual(os.listdir(org), ["moje.txt"])
        write(os.path.join(self.tmp, "subor"), "x\n")
        code, out = self.wiki("init-org", os.path.join(self.tmp, "subor"), "--email", EMAIL)
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        empty = os.path.join(self.tmp, "prazdny")
        os.makedirs(empty)
        self.assertEqual(self.wiki("init-org", empty, "--email", EMAIL)[0], 0)

    def test_init_and_init_org_refuse_the_same_email(self):
        """E-mail ide do git config: oba príkazy ho odmietnu rovnakou vetou a nič nezaložia."""
        target = os.path.join(self.tmp, "nove")
        for command in (["init-org", target], ["init", target, "--name", "Nove"]):
            code, out = self.wiki(*(command + ["--email", "bez zavinaca"]))
            self.assertEqual(code, 2, out)
            self.assertIn("--email `bez zavinaca` nie je e-mailová adresa; nič som nezapísal", out)
            self.assertFalse(os.path.lexists(target), command)

    def test_init_org_runs_from_project_copy_of_tool(self):
        org = os.path.join(self.tmp, "org2")
        res = sh([sys.executable, self.path("tools/wiki/wiki"), "init-org", org, "--email", EMAIL], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(os.path.isfile(os.path.join(org, "org.yaml")))

    def test_without_user_email_prints_commands_that_finish(self):
        """Recenzia 2 N9: bez user.email `init-org` aj `init` neradia `--email` (opakovanie by priečinok
        odmietlo), ale vypíšu príkaz, ktorý e-mail nastaví a prvý commit dokončí."""
        for args, folder in ((["init-org"], "org-bez"), (["init", "--name", "Bez"], "proj-bez")):
            target = os.path.join(self.tmp, folder)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main([args[0], target] + args[1:])
            out = out.getvalue()
            self.assertEqual(code, 1, out)
            self.assertNotIn("zadaj --email", out)
            lines = [line.strip() for line in out.split("\n") if "config user.email" in line and "commit" in line]
            self.assertEqual(len(lines), 1, out)
            command = lines[0].replace("<e-mail>", EMAIL)
            self.assertIn("git -C", command)
            res = sh(["sh", "-c", command], self.tmp)
            self.assertEqual(res.returncode, 0, "%s\n%s" % (command, res.stdout))
            self.assertEqual(sh(["git", "log", "--format=%ae"], target).stdout.strip(), EMAIL)
            self.assertEqual(sh(["git", "status", "--porcelain"], target).stdout, "")

    def test_init_org_into_locked_parent(self):
        parent = os.path.join(self.tmp, "zamknuty")
        os.makedirs(parent)
        lock(self, parent)
        code, out = self.wiki("init-org", os.path.join(parent, "org"), "--email", EMAIL)
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)


class OrgCheckTest(OrgBase):
    """0.1.7, bod 2: projekt s `org:` berie slugy z org vrstvy; chyby org vrstvy sú len upozornenia."""

    def test_template_has_org_null_and_bad_types_are_config_errors(self):
        self.assertIsNone(config.load(self.root).org)
        text = read(self.path("wiki/wiki.yaml"))
        for bad in ("org: [a]", "org: 5", "org: {a: 1}", "org: true"):
            write(self.path("wiki/wiki.yaml"), text.replace("org: null", bad))
            self.assertIn("config", self.codes("error"), bad)
        write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^org:.*\n", "", text))      # projekt spred 0.1.7
        self.assertIsNone(config.load(self.root).org)
        self.build()
        self.assertClean()

    def test_org_slug_is_valid_in_project(self):
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.put("wiki/records/questions.yaml", "- id: Q-001\n  ask: [eva-mala]\n  owner: sklad\n"
                 "  question: Kedy?\n  status: open\n  raised: 2026-01-02\n")
        self.build()
        self.assertIn("unknown-slug", self.codes("error"))
        self.make_org()
        found = [f.render() for f in self.findings() if f.code == "unknown-slug"]
        self.assertEqual(found, ["CHYBA [unknown-slug] wiki/records/questions.yaml: Q-001: `owner: sklad` nie je "
                                 "v people.yaml ani v org vrstve"])
        self.assertEqual(self.org_findings(), [])

    def test_relative_org_path(self):
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.build()
        self.make_org(relative=True)
        self.assertNotIn("unknown-slug", self.codes())
        self.assertEqual(config.load(self.root).org, os.path.join(self.tmp, "org"))

    def test_org_conflict_and_duplicate(self):
        self.make_org()
        people = ORG_PEOPLE.replace("name: Jana Nováková", "name: Jana Iná") + \
            "\n- slug: pkral\n  kind: person\n  name: Peter Kráľ\n"
        write(os.path.join(self.org, "records", "people.yaml"), people)
        write(os.path.join(self.org, "records", "systems.yaml"), ORG_SYSTEMS)
        self.put("wiki/records/systems.yaml", "- slug: sklad\n  name: Skladník\n  what: iný systém\n")
        self.build()
        found = dict(((f.code, f.level, f.detail.split()[0]), f) for f in self.org_findings())
        self.assertEqual(sorted(found), [("org-conflict", "error", "jana-novakova"),
                                         ("org-conflict", "error", "sklad"),
                                         ("org-duplicate", "warning", "peter-kral")])
        self.assertIn("Jana Iná", found[("org-conflict", "error", "jana-novakova")].msg)
        self.assertIn("pkral", found[("org-duplicate", "warning", "peter-kral")].msg)
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)

    def test_org_problems_are_warnings_and_narrow(self):
        """Chyba v org vrstve vypne len to, čoho sa týka: zoznam projektov, jeden register, jednu položku."""
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.build()
        self.make_org(listed=False)
        found = self.org_findings()
        self.assertEqual([(f.code, f.level) for f in found], [("org", "warning")])
        self.assertIn("org.yaml", found[0].msg)
        self.assertNotIn("unknown-slug", self.codes())          # org je čitateľná, slug platí
        people = os.path.join(self.org, "records", "people.yaml")
        systems = os.path.join(self.org, "records", "systems.yaml")
        org_yaml = os.path.join(self.org, "org.yaml")
        # (súbor, text, čo sa stane so slugom eva-mala: None = platí, "org-unknown-slug" = upozornenie)
        cases = [
            (org_yaml, "projects: [\n", None),                                     # rozbitý YAML
            (org_yaml, "projects: {a: 1}\n", None),                                # zlý typ
            (org_yaml, "projects:\n  - {name: X, path: relativna}\n", None),        # zlý projekt
            (org_yaml, "- a\n", None),                                             # nie je mapa
            (systems, ORG_SYSTEMS + "  kind: person\n", None),                    # pole navyše v systémoch
            (systems, "a: [\n", None),                                             # rozbitý register systémov
            (people, ORG_PEOPLE.replace("name: Jana Nováková", "name: Jana Nováková #2"), None),   # iná položka
            (people, ORG_PEOPLE.replace("kind: person", "kind: osoba", 1), "org-unknown-slug"),    # chybné pole
            (people, ORG_PEOPLE.replace("name: Eva Malá", "name: Eva Malá #3"), "org-unknown-slug"),
            (people, ORG_PEOPLE + "\n- slug: eva-mala\n  kind: person\n  name: Eva Iná\n", "org-unknown-slug"),
            (people, "slug: x\n", "org-unknown-slug"),                             # register nie je zoznam
            (people, "a: [\n", "org-unknown-slug"),                                # rozbitý YAML
        ]
        for path, text, outcome in cases:
            original = read(path)
            write(path, text)
            codes = [(f.code, f.level) for f in self.findings()]
            self.assertIn(("org", "warning"), codes, text)
            self.assertNotIn("error", [level for _code, level in codes], text)
            if outcome is None:
                self.assertNotIn("org-unknown-slug", [code for code, _level in codes], text)
            else:
                self.assertIn((outcome, "warning"), codes, text)
            write(path, original)
        os.remove(people)
        self.assertEqual(self.codes("error"), [])
        self.assertIn("org-unknown-slug", self.codes("warning"))
        self.assertIn("org", self.codes("warning"))
        # register ľudí sa prečítal a slug v ňom nie je: to ostáva chybou
        write(people, ORG_PEOPLE)
        self.put("wiki/records/tasks.yaml", TASK % "nikto-taky")
        self.build()
        self.assertIn("unknown-slug", self.codes("error"))
        write(org_yaml, "projects: [\n")
        self.assertIn("unknown-slug", self.codes("error"))

    def test_org_problem_never_blocks_project_commit(self):
        """Pre-commit hook projektu prejde pri každom type chyby org vrstvy."""
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.put("wiki/records/questions.yaml", "- id: Q-001\n  ask: [jana-novakova, eva-mala]\n"
                 "  question: Kedy?\n  status: open\n  raised: 2026-01-02\n")
        self.make_org()
        self.build()
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "update: základ"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        people = os.path.join(self.org, "records", "people.yaml")
        systems = os.path.join(self.org, "records", "systems.yaml")
        org_yaml = os.path.join(self.org, "org.yaml")

        def rewrite(path, text):
            original = read(path)
            write(path, text)
            return lambda: write(path, original)

        def chmod(path):
            os.chmod(path, 0)
            return lambda: os.chmod(path, 0o755 if os.path.isdir(path) else 0o644)

        cases = [
            ("zlý projekt v org.yaml", lambda: rewrite(org_yaml, read(org_yaml) + "  - {name: Rel, path: relative/x}\n")),
            ("pole navyše v systems.yaml", lambda: rewrite(systems, ORG_SYSTEMS + "  kind: person\n")),
            ("meno odrezané mriežkou", lambda: rewrite(people, ORG_PEOPLE.replace("Eva Malá", "Eva Malá #2"))),
            ("people.yaml nie je YAML", lambda: rewrite(people, "a: [\n")),
            ("nečitateľný people.yaml", lambda: chmod(people)),
            ("org vrstva mimo dosahu", lambda: chmod(self.org)),
        ]
        for number, (label, breaker) in enumerate(cases):
            if label.startswith(("nečitateľný", "org vrstva mimo")) and hasattr(os, "geteuid") and os.geteuid() == 0:
                continue        # root číta aj súbor bez práv
            restore = breaker()
            try:
                self.put("raw/n%d.txt" % number, "poznámka\n")
                sh(["git", "add", "-A"], self.root)
                res = sh(["git", "commit", "-m", "update: poznámka %d" % number], self.root)
                self.assertEqual(res.returncode, 0, "%s\n%s" % (label, res.stdout))
                self.assertIn("org", self.codes("warning"), label)
            finally:
                restore()

    def test_value_that_is_not_a_slug_is_always_an_error(self):
        """Recenzia 2 N1 (a): hodnota, ktorá nemá tvar slugu, v žiadnom registri byť nemôže, preto je chyba
        `unknown-slug` aj vtedy, keď sa org vrstva nedala použiť."""
        self.put("wiki/records/tasks.yaml", TASK % "Jana Typo")
        self.put("wiki/records/questions.yaml", "- id: Q-001\n  ask: [nikto-taky]\n"
                 "  question: Kedy?\n  status: open\n  raised: 2026-01-02\n")
        self.build()
        self.link_org(os.path.join(self.tmp, "orgg"))           # preklep v ceste: org vrstva sa nepoužije
        found = dict((f.detail, (f.code, f.level)) for f in self.findings() if f.code.endswith("unknown-slug"))
        self.assertEqual(found["A1 owner Jana Typo"], ("unknown-slug", "error"))
        self.assertIn("slug", [f for f in self.findings() if f.detail == "A1 owner Jana Typo"][0].msg)
        self.assertEqual(found["Q-001 ask nikto-taky"], ("org-unknown-slug", "warning"))
        # aj pri položke s chybou v čitateľnej org vrstve
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(
            json_str(os.path.join(self.tmp, "orgg")), "null"))
        self.make_org()
        write(os.path.join(self.org, "records", "people.yaml"), "a: [\n")
        found = dict((f.detail, (f.code, f.level)) for f in self.findings() if f.code.endswith("unknown-slug"))
        self.assertEqual(found["A1 owner Jana Typo"], ("unknown-slug", "error"))
        code, out = self.wiki("check")
        self.assertEqual(code, 1, out)

    def test_quiet_check_and_commit_show_unused_org(self):
        """Recenzia 2 N1 (b, d): `check --quiet` (hook pre-commit) vypíše jeden súhrnný riadok, keď je upozornenie
        `org` alebo `org-unknown-slug`; commit s hodnotou bez tvaru slugu neprejde, s platným tvarom prejde."""
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.put("wiki/records/questions.yaml", "- id: Q-001\n  ask: [jana-novakova, eva-mala]\n"
                 "  question: Kedy?\n  status: open\n  raised: 2026-01-02\n")
        self.make_org()
        self.build()
        code, out = self.wiki("check", "--quiet")
        self.assertEqual((code, out), (0, ""))                  # bez problému org vrstvy nič
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "update: základ"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        missing = os.path.join(self.tmp, "orgg")
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(json_str(self.org),
                                                                                     json_str(missing)))
        code, out = self.wiki("check", "--quiet")
        self.assertEqual(code, 0, out)
        lines = [line for line in out.split("\n") if line]
        self.assertEqual(len(lines), 1, out)
        for needle in ("org vrstv", "1 slug", "neexistuje", "wiki check"):     # eva-mala (v A1 aj Q-001) raz
            self.assertIn(needle, lines[0])
        # skutočný commit cez hook: neplatný tvar slugu neprejde
        self.put("wiki/records/tasks.yaml", TASK % "Eva Typo")
        self.build()
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "update: preklep"], self.root)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("unknown-slug", res.stdout)
        self.assertIn("Eva Typo", res.stdout)
        # platný tvar prejde a hook vypíše súhrnný riadok
        self.put("wiki/records/tasks.yaml", TASK % "nikto-taky")
        self.build()
        sh(["git", "add", "-A"], self.root)
        res = sh(["git", "commit", "-m", "update: neznámy slug"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout)
        org_lines = [line for line in res.stdout.split("\n") if "org vrstv" in line]
        self.assertEqual(len(org_lines), 1, res.stdout)
        self.assertIn("wiki check", org_lines[0])
        # aj iné upozornenie org vrstvy (e-mail v nej) dá súhrnný riadok
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(json_str(missing),
                                                                                     json_str(self.org)))
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.build()
        write(os.path.join(self.org, "README.md"), "kontakt someone@client.example.org\n")
        code, out = self.wiki("check", "--quiet")
        self.assertEqual(code, 0, out)
        self.assertEqual(len([line for line in out.split("\n") if line]), 1, out)
        self.assertIn("org vrstv", out)

    def test_duplicate_org_slug_says_items_are_not_used(self):
        """Recenzia 2 N11: hláška pri slugu v people.yaml org vrstvy dvakrát povie, že položky nepoužívam."""
        self.build()
        self.make_org()
        write(os.path.join(self.org, "records", "people.yaml"),
              ORG_PEOPLE + "\n- slug: eva-mala\n  kind: person\n  name: Eva Iná\n")
        found = [f.msg for f in self.org_findings() if "dvakrát" in f.msg]
        self.assertEqual(len(found), 1, found)
        self.assertIn("nepoužívam", found[0])

    def test_missing_or_locked_org_does_not_crash(self):
        self.build()
        self.link_org(os.path.join(self.tmp, "neexistuje"))
        self.assertEqual([(f.code, f.level) for f in self.org_findings()], [("org", "warning")])
        code, out = self.wiki("check")
        self.assertEqual(code, 0, out)
        self.assertIn("pozor [org]", out)
        org = os.path.join(self.tmp, "org")
        code, out = self.wiki("init-org", org, "--email", EMAIL)
        text = read(self.path("wiki/wiki.yaml")).replace(os.path.join(self.tmp, "neexistuje"), org)
        write(self.path("wiki/wiki.yaml"), text)
        os.chmod(org, 0)
        self.addCleanup(os.chmod, org, 0o755)
        if os.access(org, os.R_OK):
            self.skipTest("root číta aj priečinok bez práv")
        code, out = self.wiki("check")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("pozor [org]", out)

    def test_sensitive_data_in_org_is_a_warning(self):
        self.build()
        self.make_org()
        write(os.path.join(self.org, "README.md"), read(os.path.join(self.org, "README.md")) +
              "\nKontakt: someone@client.example.org, tel. +421 900 123 456\n")
        write(os.path.join(self.org, "policies", "pravidla.md"), "---\ntitle: P\ntype: policy\nupdated: "
              "2026-01-01\n---\n# P\nvolaj +421 900 111 222\n")
        found = [(f.code, f.level) for f in self.findings() if f.code in ("org", "email", "phone")]
        self.assertEqual(found, [("org", "warning")] * 3)
        code, out = self.wiki("check")
        self.assertEqual(code, 0, out)

    def test_sensitive_scan_only_known_org_files(self):
        self.build()
        # `org:` na priečinok, ktorý nie je org vrstva (nemá org.yaml): jedno upozornenie, nič sa neprehľadáva
        write(os.path.join(self.tmp, "iny", "raw", "n.md"), "someone@client.example.org\n")
        self.link_org(self.tmp)
        found = [(f.code, f.path) for f in self.org_findings()]
        self.assertEqual(len(found), 1, found)
        self.assertIn("org.yaml", self.org_findings()[0].msg)
        self.assertNotIn("email", " ".join(f.detail or "" for f in self.findings()))
        # v org vrstve sa prehľadá len org.yaml, records/, policies/ a README.md
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(json_str(self.tmp), "null"))
        self.make_org()
        write(os.path.join(self.org, "poznamky", "x.md"), "someone@client.example.org\n")
        write(os.path.join(self.org, "records", "kontakty.txt"), "tel. +421 900 123 456\n")
        found = [f.path for f in self.org_findings()]
        self.assertEqual(found, [os.path.join(self.org, "records", "kontakty.txt")])

    def test_unreadable_org_file_or_folder_is_a_warning(self):
        self.build()
        self.make_org()
        self.assertEqual(self.org_findings(), [])
        with open(os.path.join(self.org, "policies", "zla.md"), "wb") as handle:
            handle.write(b"\xff\xfe pravidlo\n")
        found = [f for f in self.org_findings() if f.code == "org"]
        self.assertEqual([f.path for f in found], [os.path.join(self.org, "policies", "zla.md")])
        os.remove(os.path.join(self.org, "policies", "zla.md"))
        policies = os.path.join(self.org, "policies")
        os.chmod(policies, 0)
        self.addCleanup(os.chmod, policies, 0o755)
        if os.access(policies, os.R_OK):
            self.skipTest("root číta aj priečinok bez práv")
        found = [f for f in self.org_findings() if f.code == "org"]
        self.assertEqual([f.path for f in found], [policies])
        code, out = self.wiki("check")
        self.assertEqual(code, 0, out)

    def put_org(self, rel, data):
        path = os.path.join(self.org, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def test_org_files_are_scanned_like_project_files(self):
        """0.1.12, B-1: org vrstva mala vlastný, užší zoznam prípon; `.csv` ani `A.MD` nik neprehľadal."""
        self.build()
        self.make_org()
        for rel in ("records/kontakty.csv", "policies/A.MD", "policies/mail.eml"):
            path = self.put_org(rel, b"\nTel: 0905 123 456, someone@client.example.org\n")
            found = self.org_findings()
            self.assertEqual([f.path for f in found], [path, path], rel)
            self.assertEqual({f.level for f in found}, {"warning"})
            self.assertEqual(sorted(f.detail.split()[0] for f in found), ["email", "phone"])
            os.remove(path)

    def test_org_file_in_other_encoding_is_scanned_and_reported(self):
        """0.1.12, B-1: export z Excelu (cp1250, UTF-16) je upozornenie, ale nález v ňom sa nestratí."""
        self.build()
        self.make_org()
        text = "Kráľ;someone@client.example.org\n"
        for data in (text.encode("cp1250"), text.encode("utf-16")):
            self.put_org("records/kontakty.csv", data)
            found = self.org_findings()
            self.assertEqual(sorted(f.detail.split()[0] for f in found), ["email", "unreadable"])
            self.assertNotIn("nekontroloval", " ".join(f.msg for f in found))

    def test_org_files_that_cannot_be_scanned_are_counted(self):
        """0.1.12, B-1: jedno upozornenie `unscanned` za org vrstvu, aj keď leží v skrytom priečinku."""
        self.build()
        self.make_org()
        hidden = os.path.join(self.tmp, ".skryta")
        os.rename(self.org, hidden)
        write(self.path("wiki/wiki.yaml"), read(self.path("wiki/wiki.yaml")).replace(json_str(self.org),
                                                                                    json_str(hidden)))
        self.org = hidden
        self.put_org("policies/.gitkeep", b"")
        self.put_org("policies/.cache/obrazok.png", b"x")
        self.assertEqual([f for f in self.findings() if f.code == "unscanned"], [])
        self.put_org("policies/smernica.pdf", b"%PDF")
        self.put_org("policies/mail.eml", b"Subject: x\nMIME-Version: 1.0\nContent-Type: multipart/mixed; boundary=b\n\n"
                     b"--b\nContent-Type: application/pdf\nContent-Disposition: attachment; filename=a.pdf\n"
                     b"Content-Transfer-Encoding: base64\n\nJVBERg==\n--b--\n")
        os.makedirs(os.path.join(self.tmp, "inde"))
        os.symlink(os.path.join(self.tmp, "inde"), os.path.join(hidden, "policies", "odkaz"))
        found = [f for f in self.findings() if f.code == "unscanned"]
        self.assertEqual([(f.level, f.path) for f in found], [("warning", hidden)])
        for needle in ("3 súboroch", ".pdf: 1", "príloha .pdf: 1", "symlink na priečinok: 1", "org vrstv"):
            self.assertIn(needle, found[0].msg)
        self.assertEqual(self.org_findings(), [])           # riadok hooku o org vrstve sa kvôli PDF nevypíše
        self.assertEqual(self.wiki("check")[0], 0)

    def test_org_duplicate_ignores_diacritics_like_agenda(self):
        """0.1.12, B-6: `Peťo` a `Peto` sú pre agendu to isté meno, preto aj pre `org-duplicate`."""
        self.make_org()
        write(os.path.join(self.org, "records", "people.yaml"), ORG_PEOPLE +
              "\n- slug: pkral\n  kind: person\n  name: Pavol Kráľ\n  aliases: [Peto]\n")
        self.build()
        found = self.org_findings()
        self.assertEqual([(f.code, f.detail) for f in found], [("org-duplicate", "peter-kral pkral")])
        self.assertIn("„Peťo“", found[0].msg)               # tvar, ako je napísaný v projekte
        self.assertEqual(self.wiki("agenda", "Peto")[0], 2)
        # spoločné priezvisko (Peter Kráľ, Pavol Kráľ) nie je tá istá osoba
        write(os.path.join(self.org, "records", "people.yaml"), ORG_PEOPLE +
              "\n- slug: pkral\n  kind: person\n  name: Pavol Kráľ\n")
        self.assertEqual(self.org_findings(), [])

    def test_build_never_writes_org(self):
        self.make_org()
        unsorted = ORG_SYSTEMS + "\n- slug: archiv\n  name: Archív\n  what:   archív\n"
        write(os.path.join(self.org, "records", "systems.yaml"), unsorted)
        before = snapshot(self.org)
        self.build()
        self.wiki("check")
        self.assertEqual(snapshot(self.org), before)

    def test_find_says_org_person_was_rejected(self):
        """Recenzia 2 N5: `wiki find` povie, že osobu z org vrstvy pre chybu v jej položke nepoužil."""
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.build()
        self.make_org()
        people = os.path.join(self.org, "records", "people.yaml")
        write(people, ORG_PEOPLE.replace("name: Eva Malá", "name: Eva Malá #3"))
        for term in ("eva-mala", "Evka", "Eva Malá", "Malá"):
            code, out = self.wiki("find", term)
            self.assertEqual(code, 0, out)
            notes = [line for line in out.split("\n") if "eva-mala" in line and "nepouž" in line]
            self.assertEqual(len(notes), 1, "%s\n%s" % (term, out))
            self.assertIn("wiki check", notes[0])
        code, out = self.wiki("find", "Sklad")
        self.assertNotIn("nepouž", out)
        # osobu, ktorú pozná projekt sám (jana-novakova), find nehlási, aj keď je v org vrstve vyradená
        write(people, ORG_PEOPLE.replace("name: Jana Nováková", "name: Jana Nováková #2"))
        self.assertNotIn("nepouž", self.wiki("find", "jana-novakova")[1])
        write(people, ORG_PEOPLE)
        code, out = self.wiki("find", "Evka")
        self.assertNotIn("nepouž", out)
        self.assertIn("eva-mala", out.split("\n")[0])

    def test_find_uses_org_names_and_aliases(self):
        self.put("wiki/records/tasks.yaml", TASK % "eva-mala")
        self.build()
        self.make_org()
        code, out = self.wiki("find", "Evka")
        self.assertEqual(code, 0, out)
        head = out.split("\n")[0]
        self.assertIn("eva-mala", head)
        self.assertIn("org vrstvy", head)
        self.assertIn("wiki/records/tasks.yaml", out)
        code, out = self.wiki("find", "Janka")
        self.assertNotIn("org vrstvy", out.split("\n")[0])     # slug je aj v projekte


AGENDA_TASKS = """\
- id: A1
  title: Pripraviť podklady
  gate: brana-a
  priority: 2
  status: todo
  due: 2026-01-05
  owner: eva-mala
  note: Čaká sa na cenník.
  updated: 2026-01-05

- id: A2
  title: Opraviť import
  priority: 1
  status: in_progress
  owner: eva-mala
  updated: 2026-01-05

- id: A3
  title: Schváliť rozpočet
  priority: 2
  status: blocked
  owner: jana-novakova
  waiting_on: [eva-mala]
  updated: 2026-01-05

- id: A4
  title: Nasadiť sklad
  priority: 3
  status: todo
  owner: peter-kral
  with: [eva-mala]
  updated: 2026-01-05

- id: A5
  title: Hotová vec
  priority: 1
  status: done
  owner: eva-mala
  updated: 2026-01-05
"""


AGENDA_QUESTIONS = """\
- id: Q-001
  ask: [eva-mala]
  question: Kto podpíše zmluvu?
  why: Bez podpisu sa nenasadí.
  blocks: [brana-a]
  status: open
  raised: 2026-01-02

- id: Q-002
  ask: [peter-kral]
  owner: eva-mala
  question: Aký je limit skladu?
  status: open
  raised: 2026-01-02

- id: Q-003
  ask: [eva-mala]
  question: Už vyriešené?
  status: answered
  raised: 2026-01-02
  answer: Áno.
"""


class AgendaTest(OrgBase):
    """0.1.7, bod 3: `wiki agenda <slug>` naprieč projektmi z org vrstvy; len číta."""

    def setUp(self):
        super(AgendaTest, self).setUp()
        self.put("wiki/records/tasks.yaml", AGENDA_TASKS)
        self.put("wiki/records/questions.yaml", AGENDA_QUESTIONS)
        self.beta = os.path.join(self.tmp, "beta")
        new_project(self.beta, "Beta")
        write(os.path.join(self.beta, "wiki", "records", "tasks.yaml"),
              (TASK % "eva-mala").replace("A1", "B1").replace("  gate: brana-a\n", ""))
        self.make_org()
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Test, path: %s}\n  - {name: Beta, path: %s}\n"
              % (json_str(self.root), json_str(self.beta)))

    def agenda(self, *args):
        return self.wiki("agenda", "--today", "2026-01-10", *args)

    def section(self, out, title):
        lines = out.split("\n")
        if title not in lines:
            return None
        body = []
        for line in lines[lines.index(title) + 1:]:
            if not line.startswith(" "):
                break
            body.append(line)
        return "\n".join(body)

    def test_groups_order_and_sum(self):
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("Eva Malá", out.split("\n")[0])
        owes = self.section(out, "Dlží")
        self.assertIsNotNone(owes, out)
        for ident in ("A1", "A2", "B1", "Q-001"):
            self.assertIn(ident, owes)
        self.assertLess(owes.index("A2"), owes.index("A1"))          # podľa priority
        self.assertLess(owes.index("B1"), owes.index("A1"))
        a1 = [line for line in owes.split("\n") if "A1" in line][0]
        for needle in ("Pripraviť podklady", "Test", "brana-a", "2026-01-05", "po termíne"):
            self.assertIn(needle, a1)
        self.assertNotIn("po termíne", [line for line in owes.split("\n") if "A2" in line][0])
        self.assertIn("Beta", [line for line in owes.split("\n") if "B1" in line][0])
        self.assertIn("brana-a", [line for line in owes.split("\n") if "Q-001" in line][0])
        self.assertIn("A3", self.section(out, "Čaká sa naňho"))
        self.assertIn("A4", self.section(out, "Spolupracuje"))
        self.assertIn("Q-002", self.section(out, "Zháňa odpoveď"))
        for closed in ("A5", "Q-003", "Hotová vec"):
            self.assertNotIn(closed, out)
        self.assertNotIn("Čaká sa na cenník", out)
        self.assertIn("spolu 7", out.strip().split("\n")[-1])
        code, out = self.agenda("eva-mala", "-v")
        self.assertIn("Čaká sa na cenník", self.section(out, "Dlží"))
        self.assertIn("Bez podpisu", self.section(out, "Dlží"))

    def test_empty_groups_are_not_printed(self):
        code, out = self.agenda("peter-kral")
        self.assertEqual(code, 0, out)
        self.assertIn("A4", self.section(out, "Dlží"))
        self.assertIn("Q-002", self.section(out, "Dlží"))
        for title in ("Čaká sa naňho", "Spolupracuje", "Zháňa odpoveď"):
            self.assertIsNone(self.section(out, title), out)

    def test_alias_and_unknown_slug(self):
        self.assertEqual(self.agenda("Evka")[1], self.agenda("eva-mala")[1])
        code, out = self.agenda("eva-mal")
        self.assertEqual(code, 2, out)
        self.assertIn("eva-mala", out)
        code, out = self.agenda("zzzzzz")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)

    def test_reads_only(self):
        before = (snapshot(self.root), snapshot(self.beta), snapshot(self.org))
        code, out = self.agenda("eva-mala", "-v")
        self.assertEqual(code, 0, out)
        self.assertEqual((snapshot(self.root), snapshot(self.beta), snapshot(self.org)), before)

    def test_unavailable_projects_do_not_break_agenda(self):
        gama = os.path.join(self.tmp, "gama")
        old = os.path.join(self.tmp, "stara")
        write(os.path.join(old, "wiki", "wiki.yaml"), "project: Stará\n")
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Test, path: %s}\n  - {name: Beta, path: %s}\n"
              "  - {name: Gama, path: %s}\n  - {name: Stará, path: %s}\n"
              % (json_str(self.root), json_str(self.beta), json_str(gama), json_str(old)))
        write(os.path.join(self.beta, "wiki", "records", "tasks.yaml"), "a: [\n")
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        for name in ("Beta", "Gama", "Stará"):
            self.assertIn("nedostupné: %s (" % name, out)
        self.assertIn("A2", out)
        self.assertNotIn("B1", out)
        os.chmod(self.beta, 0)
        self.addCleanup(os.chmod, self.beta, 0o755)
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("nedostupné: Beta (", out)

    def test_register_with_minor_problems_is_noted_not_skipped(self):
        tasks = os.path.join(self.beta, "wiki", "records", "tasks.yaml")
        write(tasks, read(tasks).replace("  priority: 1\n", "  note: hotovo #2 čoskoro\n  priority: 1\n"))
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        self.assertNotIn("nedostupné: Beta", out)
        self.assertIn("B1", self.section(out, "Dlží"))
        head = out.split("\n\n")[0]
        self.assertIn("Beta", head.split("\n", 1)[1])
        self.assertIn("wiki/records/tasks.yaml", head)
        write(tasks, read(tasks).replace("  status: todo\n", "  status: hotovo\n"))       # chybné pole
        code, out = self.agenda("eva-mala")
        self.assertNotIn("nedostupné: Beta", out)
        self.assertIn("B1", out)

    def test_nothing_readable_is_an_error(self):
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Gama, path: %s}\n"
              % json_str(os.path.join(self.tmp, "gama")))
        res = sh([sys.executable, os.path.join(TOOL, "wiki"), "agenda", "eva-mala", "--org", self.org], self.tmp)
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("nedostupné: Gama (", res.stdout)
        self.assertNotIn("Traceback", res.stdout)

    def test_unknown_slug_says_what_could_not_be_read(self):
        people = os.path.join(self.org, "records", "people.yaml")
        write(people, ORG_PEOPLE.replace("name: Eva Malá", "name: Eva Malá #2"))
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 2, out)
        self.assertIn("nepoznám", out)
        self.assertIn("records/people.yaml", out)
        self.assertIn("#", out.split("records/people.yaml", 1)[1])
        write(people, "a: [\n")
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 2, out)
        self.assertIn("records/people.yaml", out)
        # všetky projekty nedostupné a slug neznámy: chyba vymenuje aj nedostupné projekty
        write(people, ORG_PEOPLE)
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Gama, path: %s}\n"
              % json_str(os.path.join(self.tmp, "gama")))
        res = sh([sys.executable, os.path.join(TOOL, "wiki"), "agenda", "zzz", "--org", self.org], self.tmp)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertIn("nepoznám", res.stdout)
        self.assertIn("nedostupné: Gama (", res.stdout)
        self.assertNotIn("Traceback", res.stdout)

    def test_partly_used_org_is_noted(self):
        write(os.path.join(self.org, "records", "systems.yaml"), "a: [\n")
        write(os.path.join(self.org, "records", "people.yaml"),
              ORG_PEOPLE + "\n- slug: zla\n  kind: osoba\n  name: Zlá\n")
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        head = out.split("\n\n")[0]
        self.assertIn("records/systems.yaml", head)
        self.assertIn("zla", head)
        self.assertIn("A2", out)

    def test_org_option_runs_from_anywhere(self):
        res = sh([sys.executable, os.path.join(TOOL, "wiki"), "agenda", "eva-mala", "--org", self.org,
                  "--today", "2026-01-10"], self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("A2", res.stdout)
        self.assertIn("B1", res.stdout)
        res = sh([sys.executable, os.path.join(TOOL, "wiki"), "agenda", "eva-mala", "--org",
                  os.path.join(self.tmp, "nie")], self.tmp)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertNotIn("Traceback", res.stdout)
        res = sh([sys.executable, os.path.join(TOOL, "wiki"), "agenda", "eva-mala"], self.tmp)
        self.assertEqual(res.returncode, 2, res.stdout)        # bez projektu a bez --org
        self.assertNotIn("Traceback", res.stdout)

    def test_without_org_only_current_project(self):
        write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^org: .*$", "org: null", read(self.path("wiki/wiki.yaml"))))
        code, out = self.agenda("jana-novakova")
        self.assertEqual(code, 0, out)
        self.assertIn("bez org vrstvy", out)
        self.assertIn("A3", self.section(out, "Dlží"))
        code, out = self.agenda("eva-mala")           # slug je len v org vrstve, ktorú projekt nemá
        self.assertEqual(code, 2, out)

    def test_bad_org_value_is_reported_not_called_no_org(self):
        for bad in ("5", "[a]", "true"):
            write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^org: .*$", "org: %s" % bad,
                                                      read(self.path("wiki/wiki.yaml"))))
            code, out = self.agenda("jana-novakova")
            self.assertEqual(code, 0, out)
            self.assertNotIn("bez org vrstvy", out, bad)
            self.assertIn("`org`", out, bad)
            self.assertIn("wiki/wiki.yaml", out, bad)
            self.assertIn("A3", out)

    def test_broken_org_falls_back_to_current_project(self):
        write(os.path.join(self.org, "org.yaml"), "projects: [\n")
        code, out = self.agenda("jana-novakova")
        self.assertEqual(code, 0, out)
        self.assertIn("org vrstva", out)
        self.assertIn("A3", out)

    def test_project_listed_twice_is_read_once_and_warned(self):
        link = os.path.join(self.tmp, "proj-link")
        os.symlink(self.root, link)
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Test, path: %s}\n  - {name: Beta, path: %s}\n"
              "  - {name: Test-znova, path: %s}\n  - {name: Beta-znova, path: %s}\n"
              % (json_str(self.root), json_str(self.beta), json_str(link), json_str(self.beta + "/")))
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Test-znova", out.split("\n")[0])
        self.assertEqual(out.count("A2  "), 1, out)
        self.assertIn("spolu 7", out.strip().split("\n")[-1])
        self.build()
        warned = [f.msg for f in self.org_findings() if f.code == "org"]
        self.assertEqual(len([m for m in warned if "Test-znova" in m or "Beta-znova" in m]), 2, warned)

    def test_current_project_missing_from_org_yaml_is_read_too(self):
        write(os.path.join(self.org, "org.yaml"), "projects:\n  - {name: Beta, path: %s}\n" % json_str(self.beta))
        code, out = self.agenda("eva-mala")
        self.assertEqual(code, 0, out)
        self.assertIn("A2", out)
        self.assertIn("B1", out)
        self.assertIn("org.yaml", out)


class PaddedOrgSlugTest(OrgBase):
    """Audit 0.1.10, B2: slug s medzerou navyše v org vrstve."""

    def test_padded_slug_twice_in_org_is_not_used(self):
        self.make_org()
        path = os.path.join(self.org, "records", "people.yaml")
        write(path, read(path) + "\n- {slug: 'eva-mala ', kind: person, name: Iná}\n")
        warned = [f.msg for f in self.org_findings() if "eva-mala" in f.msg]
        self.assertTrue([m for m in warned if "ani jednu z týchto položiek nepoužívam" in m], warned)


class OrgTwiceTest(OrgBase):
    """Audit WS-R2, P4: dvakrát uvedený slug v org vrstve."""

    def test_duplicate_slug_in_org_people_is_rejected(self):
        self.make_org()
        text = read(os.path.join(self.org, "records", "people.yaml"))
        write(os.path.join(self.org, "records", "people.yaml"),
              text + "\n- slug: eva-mala\n  kind: person\n  name: Eva Malá\n")
        loaded = org.Org(self.org)
        self.assertIn("eva-mala", loaded.rejected["people"])
        self.assertNotIn("jana-novakova", loaded.rejected["people"])


class InitOrgEmailTest(Base):
    """Audit WS-R2: `init-org` overí e-mail ako `init`."""

    def test_invalid_email_is_refused_before_writing(self):
        target = os.path.join(self.tmp, "org")
        for bad in ("nie-je-email", "a@b.sk\nx: 1", "a b@c.sk"):
            code, out = self.wiki("init-org", target, "--email", bad)
            self.assertEqual(code, 2, out)
            self.assertIn("--email", out)
            self.assertNotIn("Traceback", out)
            self.assertFalse(os.path.exists(target), bad)


if __name__ == "__main__":
    unittest.main(verbosity=1)
