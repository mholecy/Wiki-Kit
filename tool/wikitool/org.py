"""Org vrstva: ľudia, systémy a pravidlá spoločné pre viac projektov jedného vlastníka.

Nástroj ju v projekte len číta: žiadny kanonický zápis, žiadne generované súbory, žiadne hooky.
Chyba v org vrstve nesmie zablokovať prácu v projekte, preto ju volajúci hlási ako upozornenie
a vypne len to, čoho sa týka (pozri `Org`).
"""
import collections
import os

import yaml

from .records import Register, cut_by_hash, cut_message, strict_load
from .scaffold import _check_email
from .sensitive import scannable
from .util import WikiError, first_commit_hint, git, read, write

ORG_FILE = "org.yaml"
FIRST_COMMIT = "kit: založenie org vrstvy"
REGISTERS = ("people", "systems")

ORG_YAML = """\
# Projekty, ktoré používajú túto org vrstvu (kľúč `org:` v ich wiki/wiki.yaml).
# Položka: - {name: "<názov>", path: "<absolútna cesta ku koreňu projektu>"}
projects: []
"""
PEOPLE_YAML = """\
# Ľudia, tímy a roly spoloční pre viac projektov. Polia ako v projekte: `wiki schema people`.
# Nástroj tento súbor len číta; slug odtiaľto platí v každom projekte s `org:`.

[]
"""
SYSTEMS_YAML = """\
# Systémy a služby spoločné pre viac projektov. Polia ako v projekte: `wiki schema systems`.
# Nástroj tento súbor len číta; slug odtiaľto platí v každom projekte s `org:`.

[]
"""
README = """\
# Org vrstva

Čo platí naprieč projektmi jedného vlastníka: ľudia, systémy a pravidlá firmy.
Sem patria len ľudia, systémy a pravidlá firmy, žiadne dáta klientov ani projektov
(úlohy, otázky, rozhodnutia a zistenia ostávajú v projekte).

| Cesta | Čo |
|---|---|
| `org.yaml` | zoznam projektov (`name`, absolútna `path`), ktoré túto vrstvu používajú |
| `records/people.yaml` | ľudia, tímy a roly spoloční pre projekty (polia: `wiki schema people`) |
| `records/systems.yaml` | systémy spoločné pre projekty (polia: `wiki schema systems`) |
| `policies/` | pravidlá spoločné pre projekty; hlavička `title`, `type: policy`, `updated` |

Projekt sa sem odkáže kľúčom `org: <cesta>` vo `wiki/wiki.yaml`. Slug odtiaľto potom platí
v projekte (`owner`, `with`, `waiting_on`, `ask`, …) a `wiki agenda <slug>` číta úlohy a otázky
všetkých projektov z `org.yaml`. Nástroj túto vrstvu nikdy neprepisuje; zápis je na agentovi
alebo vlastníkovi a ide do commitu tu. Tento repozitár nemá remote.
"""


class Org(object):
    """Načítaná org vrstva. `problems` sú (cesta v org vrstve, veta).

    Chyba zasiahne len to, čoho sa týka: problém v `org.yaml` nevypne registre, chyba jedného
    registra nevypne druhý a v registri sa nepoužije len položka s chybou (`rejected`).
    `loaded[register]` je False, keď sa register nedal použiť celý (chýba, nedá sa prečítať,
    nie je to zoznam); slug, ktorý projekt nepozná, je potom len upozornenie.
    """

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.problems = []
        self.projects = []          # [(názov, absolútna cesta)]
        self.readable = False       # org.yaml sa dal prečítať ako mapa
        self.has_file = False       # priečinok má org.yaml (je to org vrstva)
        self.unreadable = []        # (cesta v org vrstve, veta) z posledného text_files()
        self.unscanned = []         # druhy súborov z posledného text_files(), v ktorých sa hľadať nedá
        self.registers = {}
        self.loaded = dict((name, False) for name in REGISTERS)
        self.rejected = dict((name, set()) for name in REGISTERS)
        self._load()

    def _problem(self, rel, msg):
        self.problems.append((rel, msg))

    def _load(self):
        if not os.path.isdir(self.path):
            self._problem("", "org vrstva %s neexistuje alebo nie je priečinok; ľudí ani systémy z nej "
                              "nepoužívam" % self.path)
            return
        try:
            names = os.listdir(self.path)
        except OSError as exc:
            self._problem("", "org vrstva %s sa nedá prečítať (%s); ľudí ani systémy z nej nepoužívam"
                          % (self.path, exc.strerror or exc))
            return
        if ORG_FILE not in names:
            self._problem("", "%s nie je org vrstva (chýba org.yaml; zakladá ju `wiki init-org`); ľudí ani systémy "
                              "z neho nepoužívam a nič v ňom neprehľadávam" % self.path)
            return
        self.has_file = True
        self._load_projects()
        for name in REGISTERS:
            self._load_register(name)

    def _load_projects(self):
        tail = "; zoznam projektov pre `wiki agenda` nepoznám (registre ľudí a systémov platia)"
        org_file = os.path.join(self.path, ORG_FILE)
        try:
            text = read(org_file)
        except (OSError, ValueError) as exc:
            self._problem(ORG_FILE, "nedá sa prečítať (%s)%s" % (getattr(exc, "strerror", None) or exc, tail))
            return
        try:
            data = strict_load(text)
        except (yaml.YAMLError, ValueError) as exc:
            self._problem(ORG_FILE, "YAML sa nedá prečítať: %s%s" % (" ".join(str(exc).split()), tail))
            return
        for line, key, value, kind in cut_by_hash(text):
            self._problem(ORG_FILE, "riadok %d: %s" % (line, cut_message(key, value, kind)))
        data = {} if data is None else data
        if not isinstance(data, dict):
            self._problem(ORG_FILE, "musí byť mapa s kľúčom `projects`%s" % tail)
            return
        self.readable = True
        projects = data.get("projects")
        if projects is not None and not isinstance(projects, list):
            self._problem(ORG_FILE, "`projects` musí byť zoznam%s" % tail)
            projects = []
        for pos, item in enumerate(projects or [], 1):
            name = item.get("name") if isinstance(item, dict) else None
            where = item.get("path") if isinstance(item, dict) else None
            if not (isinstance(name, str) and name.strip() and isinstance(where, str) and os.path.isabs(where)):
                self._problem(ORG_FILE, "projekt č. %d musí mať `name` a absolútnu `path`; vynechávam ho" % pos)
                continue
            real = os.path.realpath(where)
            same = [other for other, path in self.projects if os.path.realpath(path) == real]
            if same:
                self._problem(ORG_FILE, "projekt %s má tú istú cestu ako %s; vynechávam ho, aby agenda nečítala "
                                        "projekt dvakrát" % (name.strip(), same[0]))
                continue
            self.projects.append((name.strip(), os.path.normpath(where)))

    def _load_register(self, name):
        rel = "records/%s.yaml" % name
        full = os.path.join(self.path, rel)
        whole = "; slugy z neho nepoužívam, slug, ktorý projekt nepozná, je len upozornenie"
        if not os.path.isfile(full):
            self._problem(rel, "chýba alebo sa nedá otvoriť%s" % whole)
            return
        reg = Register(name, full, rel)
        self.registers[name] = reg
        if not reg.loaded:
            for msg in reg.fatal:
                self._problem(rel, msg + whole)
            return
        self.loaded[name] = True
        spans = _item_spans(reg.text)
        slugs = [slug for _line, slug in spans if slug]
        rejected = self.rejected[name]
        twice = set(slug for slug, count in collections.Counter(slugs).items() if count > 1)
        rejected.update(twice)
        cut = {}
        for line, key, value, kind in reg.cut:
            slug = _slug_at(spans, line)
            if kind != "comment" and slug:
                rejected.add(slug)
                cut[reg.cut_text(line, key, value, kind)] = slug
        rejected.update(ident for ident, _msg in reg.problems)
        for msg in reg.fatal:
            if msg in cut:
                msg += "; položku `%s` nepoužívam" % cut[msg]
            elif any(msg == "`%s` je v súbore dvakrát" % slug for slug in twice):
                msg += "; ani jednu z týchto položiek nepoužívam"
            self._problem(rel, msg)
        for ident, msg in reg.problems:
            self._problem(rel, "%s: %s; položku nepoužívam" % (ident, msg))

    def items(self, name):
        """Použiteľné položky registra org vrstvy: bez položiek s chybou, prázdne pri nepoužiteľnom registri."""
        if not self.loaded.get(name):
            return []
        return [it for it in self.registers[name].items if it[self.registers[name].key] not in self.rejected[name]]

    def lists(self, root):
        real = os.path.realpath(root)
        return any(os.path.realpath(path) == real for _name, path in self.projects)

    def display(self, rel):
        return os.path.join(self.path, rel) if rel else self.path

    KNOWN = (ORG_FILE, "README.md", "records", "policies")

    def text_files(self):
        """Súbory org vrstvy na kontrolu citlivých údajov: len org.yaml, README.md, records/ a policies/, a len keď
        priečinok org vrstvou je (má org.yaml). Prípony sú tie isté ako v projekte; súbor, v ktorom sa hľadať nedá,
        si poznačí do `unscanned`."""
        if not self.has_file:
            return []
        out = []

        def unreadable(exc):
            path = getattr(exc, "filename", None) or self.path
            self.unreadable.append((os.path.relpath(path, self.path), "priečinok sa nedá prečítať (%s); jeho súbory "
                                    "som nekontroloval" % (exc.strerror or exc)))
        self.unreadable, self.unscanned = [], []
        for rel in self.KNOWN:
            top = os.path.join(self.path, rel)
            if os.path.isfile(top):
                out.append(top)
                continue
            for folder, dirs, files in os.walk(top, onerror=unreadable):
                dirs[:] = sorted(d for d in dirs if d != ".git")
                hidden = any(part.startswith(".") for part in os.path.relpath(folder, self.path).split(os.sep))
                for name in dirs:           # os.walk do nich nevojde
                    if os.path.islink(os.path.join(folder, name)) and not (hidden or name.startswith(".")):
                        self.unscanned.append("symlink na priečinok")
                for name in sorted(files):
                    if scannable(name):
                        out.append(os.path.join(folder, name))
                    elif not (hidden or name.startswith(".")):          # .gitkeep, .DS_Store
                        self.unscanned.append(os.path.splitext(name)[1].lower() or "bez prípony")
        return out


def _item_spans(text):
    """[(prvý riadok položky od 1, slug alebo None)] pre položky zoznamu v poradí v súbore."""
    try:
        node = yaml.compose(text, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, ValueError):
        return []
    if not isinstance(node, yaml.SequenceNode):
        return []
    out = []
    for item in node.value:
        slug = None
        if isinstance(item, yaml.MappingNode):
            for key, value in item.value:
                if isinstance(key, yaml.ScalarNode) and key.value == "slug" and isinstance(value, yaml.ScalarNode):
                    slug = value.value.strip() or None
        out.append((item.start_mark.line + 1, slug))
    return out


def _slug_at(spans, line):
    """Slug položky, do ktorej patrí riadok (posledná položka, ktorá začína na ňom alebo pred ním)."""
    slug = None
    for start, item_slug in spans:
        if start > line:
            break
        slug = item_slug
    return slug


def for_config(cfg):
    """Org vrstva projektu, alebo None, keď ju projekt nemá (`org: null` alebo bez kľúča)."""
    return Org(cfg.org) if cfg.org else None


def init_org(path, email=None):
    """Založí kostru org vrstvy, git bez remote a prvý commit. Vráti (cesta, vety, ok)."""
    _check_email(email)                 # e-mail ide do git config: rovnaké pravidlo ako `wiki init`
    target = os.path.abspath(path)
    if os.path.lexists(target) and not os.path.isdir(target):
        raise WikiError("%s existuje a nie je priečinok" % target)
    if os.path.isdir(target) and os.listdir(target):
        raise WikiError("%s nie je prázdny priečinok; org vrstvu zakladám len do nového alebo prázdneho" % target)
    try:
        for rel, text in ((ORG_FILE, ORG_YAML), ("records/people.yaml", PEOPLE_YAML),
                          ("records/systems.yaml", SYSTEMS_YAML), ("README.md", README),
                          ("policies/.gitkeep", "")):
            write(os.path.join(target, rel), text)
    except OSError as exc:
        raise WikiError("org vrstvu sa nepodarilo zapísať do %s (%s)" % (target, exc.strerror or exc)) from None
    notes = []
    git(["init", "-q"], target)
    if email:
        git(["config", "user.email", email], target)
        notes.append("nastavil som lokálne user.email = %s" % email)
    who = git(["config", "user.email"], target, check=False).stdout.strip()
    ok = True
    if not who:
        notes.append(first_commit_hint(target, FIRST_COMMIT))
        ok = False
    else:
        git(["add", "-A"], target)
        res = git(["commit", "-q", "-m", FIRST_COMMIT], target, check=False)
        if res.returncode != 0:
            notes.append("prvý commit zlyhal: %s" % (res.stderr.strip() or res.stdout.strip()))
            ok = False
        else:
            notes.append("prvý commit hotový, autor %s" % who)
    notes.append("ďalej: projekty doplň do org.yaml, v každom do wiki/wiki.yaml `org: %s`; spoločných ľudí a "
                 "systémy prenes do records/ (nástroj ich sám nepresúva)" % target)
    return target, notes, ok
