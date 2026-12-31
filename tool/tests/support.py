# -*- coding: utf-8 -*-
"""Spoločné pomôcky testov nástroja `wiki`: prostredie, konštanty, funkcie a základné triedy testov.

Testové moduly ich berú odtiaľto (`from support import Base, ...`). Modul nemá testy, takže import
základných tried do viacerých modulov nič nezdvojí.
"""
import atexit
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
# Testy nesmú závisieť od konfigurácie gitu na stroji: v sandboxe býva nečitateľná
# a `git init` na nej padne skôr, než sa test začne. Kto ju potrebuje rozbitú, nastaví si ju sám.
# Vlastná len vypína údržbu na pozadí, ktorá by menila `.git` aj po skončení commitu.
os.environ["GIT_CONFIG_GLOBAL"] = os.path.join(os.path.dirname(os.path.realpath(__file__)), "gitconfig")
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
for _name in ("FORCE_COLOR", "PYTHON_COLORS"):       # novší `argparse` by hlášky zafarbil aj mimo terminálu
    os.environ.pop(_name, None)
# Meno autora git inak berie z účtu na stroji; na CI (Linux) je prázdne a commit by zlyhal.
os.environ.setdefault("GIT_AUTHOR_NAME", "Tester")
os.environ.setdefault("GIT_COMMITTER_NAME", "Tester")
HERE = os.path.dirname(os.path.realpath(__file__))
TOOL = os.path.dirname(HERE)
KIT = os.path.dirname(TOOL)
FIXTURES = os.path.join(HERE, "fixtures")
for _path in (os.path.join(TOOL, "vendor"), TOOL, HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import yaml  # noqa: E402,F401  (testy ho berú odtiaľto)

from wikitool import check, cli, config, scaffold  # noqa: E402
from wikitool.util import read, write  # noqa: E402

EMAIL = "tester@example.com"
TODAY = datetime.date(2026, 1, 10)
PEOPLE = """\
- slug: jana-novakova
  kind: person
  name: Jana Nováková
  role: vedúca projektu
  aliases: [Janka]

- slug: peter-kral
  kind: person
  name: Peter Kráľ
  aliases: [Peťo]

- slug: it-tim
  kind: team
  name: IT tím
"""
GATES = "gates:\n  - {id: brana-a, title: \"Prvé nasadenie\", status: open}\n"
TOPIC_HEAD = "---\ntitle: Sklad\ntype: topic\nsummary: Ako funguje sklad a čo je rozhodnuté.\nupdated: 2026-01-10\nsources: []\n---\n"
WORK_HEAD = ("---\ntitle: Práca\ntype: work\nstatus: open\nupdated: %s\nreview: {state: none, by: null}\n"
             "verified: []\nnot_verified: []\n---\n# Práca\n")
SKILLS = ("wiki-ingest", "wiki-check", "wiki-audit", "wiki-agenda", "wiki-init", "wiki-intake")
ORG_PEOPLE = """\
# ľudia spoloční pre projekty

- slug: eva-mala
  kind: person
  name: Eva Malá
  aliases: [Evka]

- slug: jana-novakova
  kind: person
  name: Jana Nováková
  aliases: [Janka]
"""
ORG_SYSTEMS = """\
- slug: sklad
  name: Sklad
  what: skladový systém
"""
TASK = """\
- id: A1
  title: Pripraviť podklady
  gate: brana-a
  priority: 1
  status: todo
  owner: %s
  updated: 2026-01-05
"""
TMP_IGNORE = "/tools/wiki.tmp-*/"


def forbidden_words():
    """Slová, ktoré nesmú uniknúť do kitu (mená, firmy): voliteľný súbor `.forbidden-words` vedľa testov,
    jedno slovo na riadok, v .gitignore. Bez súboru sa kontroluje len, že v kite nie sú absolútne cesty."""
    path = os.path.join(HERE, ".forbidden-words")
    if not os.path.isfile(path):
        return ()
    words = (line.strip() for line in read(path).splitlines())
    return tuple(w for w in words if w and not w.startswith("#"))


def sh(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True)


def json_str(value):
    return json.dumps(value, ensure_ascii=False)


def lock(test, folder):
    """Odoberie právo zápisu do priečinka (ako sandbox agenta); po teste ho vráti."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        test.skipTest("root zapisuje aj do priečinka bez práva zápisu")
    os.chmod(folder, 0o555)
    test.addCleanup(os.chmod, folder, 0o755)


def assert_linear(test, run, small, large, note):
    """`run(large)`, kde je vstup 8× dlhší než v `run(small)`, smie trvať najviac 16× dlhšie (kvadraticky by to
    bolo 64×). Pomer nezávisí od rýchlosti stroja, pevný limit v sekundách na pomalom CI padal. Meria sa raz;
    keď pomer nevyjde, rozhodne najlepší z piatich pokusov (stroj mohol práve robiť niečo iné)."""
    def best(value, count):
        times = []
        for _ in range(count):
            start = time.process_time()
            run(value)
            times.append(time.process_time() - start)
        return min(times)

    for count in (1, 5):
        base, full = max(best(small, count), 0.002), best(large, count)
        if full < 16 * base:
            return
    test.assertLess(full, 16 * base, "%r: %.3f s, osemina vstupu %.3f s" % (note, full, base))


def printed_command(test, out, needle):
    lines = [line.strip() for line in out.split("\n") if needle in line and not line.startswith("wiki:")]
    test.assertEqual(len(lines), 1, out)
    return lines[0]


def snapshot(root):
    """{cesta: obsah} všetkých súborov mimo .git; odkaz (aj rozbitý) ako ("link", kam vedie)."""
    out = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files + [d for d in dirs if os.path.islink(os.path.join(folder, d))]:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                out[os.path.relpath(path, root)] = ("link", os.readlink(path))
                continue
            with open(path, "rb") as handle:
                out[os.path.relpath(path, root)] = handle.read()
    return out


def set_yaml(test, old, new):
    """Nahradí v `wiki/wiki.yaml` text `old` (musí tam byť) textom `new`."""
    text = read(test.path("wiki/wiki.yaml"))
    test.assertIn(old, text)
    write(test.path("wiki/wiki.yaml"), text.replace(old, new))


def put_bytes(test, rel, data):
    path = test.path(rel)
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    with open(path, "wb") as handle:
        handle.write(data)


def kit_copy(test, name, version=None):
    """Kópia kitu (pracovný strom, bez .git) v dočasnom priečinku testu; voliteľne s inou verziou."""
    kit = os.path.join(test.tmp, name)
    shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    if version:
        write(os.path.join(kit, "tool", "VERSION"), version + "\n")
    return kit


def old_kit(test, version, name="old"):
    """Kit danej verzie (0.1.5, 0.1.6, 0.1.7) rozbalený z `tool/tests/fixtures` do priečinka testu."""
    folder = os.path.join(test.tmp, name)
    with tarfile.open(os.path.join(FIXTURES, "kit-%s.tar.gz" % version)) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(folder, filter="data")
        else:
            tar.extractall(folder)
    test.assertEqual(read(os.path.join(folder, "tool", "VERSION")).strip(), version)
    return folder


def run_tool(root, *args):
    return sh([sys.executable, os.path.join(root, "tools", "wiki", "wiki")] + list(args), root)


def run_split(root, *args):
    """Nástroj projektu so stdout a stderr oddelene."""
    return subprocess.run([sys.executable, os.path.join(root, "tools", "wiki", "wiki")] + list(args), cwd=root,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


_GOLDEN = {}


def new_project(dest, name="Test", repo=None, email=EMAIL):
    """Čerstvo založený projekt v `dest` (nesmie existovať): prvý raz `scaffold.init` s commitom, potom kópia.

    `init` trvá asi 0,4 s, kópia stotinu z toho. Vzor je pre každý proces nový (zmena kitu sa prejaví hneď),
    test ho nikdy nedostane priamo a nik ho nemení; kópia je plná (nie tvrdé odkazy), testy súbory menia."""
    key = (name, repo, email)
    if key not in _GOLDEN:
        base = tempfile.mkdtemp(prefix="wikitest-golden-")
        atexit.register(shutil.rmtree, base, True)
        src = os.path.join(base, "proj")
        result = scaffold.init(src, name, repo=repo, email=email, commit=True)
        if not result.ok:
            raise AssertionError("init vzorového projektu zlyhal: %s" % result.notes)
        _GOLDEN[key] = src
    shutil.copytree(_GOLDEN[key], dest, symlinks=True)
    return dest


class Base(unittest.TestCase):
    repo = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wikitest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "proj")
        new_project(self.root, "Test", repo=self.repo)
        text = read(self.path("wiki/wiki.yaml")).replace("gates: []\n", GATES)
        write(self.path("wiki/wiki.yaml"), text)
        self.put("wiki/records/people.yaml", PEOPLE)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def put(self, rel, text):
        write(self.path(rel), text)

    def wiki(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--root", self.root] + list(args))
        return code, out.getvalue()

    def build(self):
        code, out = self.wiki("build")
        self.assertEqual(code, 0, out)
        return out

    def findings(self, today=None):
        return check.Checker(config.load(self.root), today=today or TODAY).run()

    def codes(self, level=None, today=None):
        return sorted(f.code for f in self.findings(today) if level in (None, f.level))

    def assertClean(self):
        found = [f.render() for f in self.findings()]
        self.assertEqual(found, [])


class OrgBase(Base):
    def make_org(self, listed=True, relative=False):
        self.org = os.path.join(self.tmp, "org")
        code, out = self.wiki("init-org", self.org, "--email", EMAIL)
        self.assertEqual(code, 0, out)
        write(os.path.join(self.org, "records", "people.yaml"), ORG_PEOPLE)
        write(os.path.join(self.org, "records", "systems.yaml"), ORG_SYSTEMS)
        projects = "projects:\n  - {name: Test, path: %s}\n" % json_str(self.root) if listed else "projects: []\n"
        write(os.path.join(self.org, "org.yaml"), projects)
        self.link_org("../org" if relative else self.org)

    def link_org(self, value):
        text = read(self.path("wiki/wiki.yaml"))
        self.assertRegex(text, r"(?m)^org: null +# ")
        write(self.path("wiki/wiki.yaml"), re.sub(r"(?m)^org: null", "org: %s" % json_str(value), text))

    def org_findings(self):
        return [f for f in self.findings() if f.code.startswith("org")]


class CloneBase(Base):
    """Projekt s vnoreným repom `app` (vlastný git) a so stráži `guard` (None = šablóna ostane `guard: {}`)."""
    repo = "app"
    guard = "{email: %s}" % EMAIL

    def setUp(self):
        super(CloneBase, self).setUp()
        self.clone = self.path("app")
        os.makedirs(self.clone)
        sh(["git", "init", "-q"], self.clone)
        sh(["git", "config", "user.email", EMAIL], self.clone)
        sh(["git", "config", "user.name", "Tester"], self.clone)
        if self.guard is not None:
            self.set_guard(self.guard)

    def set_guard(self, text):
        yaml_text = read(self.path("wiki/wiki.yaml"))
        start = yaml_text.index("\nguard:") + 1
        # `guard:` musí byť posledný kľúč, inak by sa odrezalo aj to, čo je za ním
        self.assertNotIn("\n", yaml_text[start:].strip(), "guard: nie je posledný kľúč wiki.yaml")
        write(self.path("wiki/wiki.yaml"), yaml_text[:start] + "guard: %s\n" % text)

    def commit(self, name, body, message="add file", env=None):
        write(os.path.join(self.clone, name), body)
        sh(["git", "add", "-A"], self.clone)
        return sh(["git", "commit", "-m", message], self.clone, env)

    def hook(self, name):
        return os.path.join(self.clone, ".git", "hooks", name)

    def install(self, *extra):
        code, out = self.wiki("guard-repo", self.clone, "--install", *extra)
        self.assertEqual(code, 0, out)
        return out
