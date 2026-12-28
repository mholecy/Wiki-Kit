"""`wiki init` a `wiki upgrade`: založenie projektu zo šablóny a prenos novej verzie nástroja."""
import collections
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

import yaml

from . import build, config, hooks
from .util import Refused, WikiError, first_commit_hint, git, plural, read, version_key, write

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
EMPTY_DIRS = ("raw", "outbox", "wiki/decisions", "wiki/topics", "wiki/sources", "wiki/work", "wiki/archive")
TMP_IGNORE = "/tools/wiki.tmp-*/"      # zvyšok kopírovania nástroja, ktoré niekto prerušil (riadok .gitignore)


# Verejná pošta: doména adresy autora nepatrí firme, `allowed_email_domains` by s ňou povolila každú cudziu adresu.
FREEMAIL = frozenset((
    "gmail.com", "googlemail.com", "outlook.com", "outlook.sk", "outlook.cz", "hotmail.com", "live.com", "msn.com",
    "icloud.com", "me.com", "mac.com", "yahoo.com", "ymail.com", "aol.com", "gmx.com", "gmx.net", "gmx.de", "web.de",
    "mail.com", "zoho.com", "yandex.com", "yandex.ru", "mail.ru", "proton.me", "protonmail.com", "pm.me",
    "tutanota.com", "tuta.com", "fastmail.com", "hey.com", "duck.com", "seznam.cz", "email.cz", "post.cz",
    "centrum.cz", "atlas.cz", "volny.cz", "azet.sk", "zoznam.sk", "centrum.sk", "atlas.sk", "post.sk", "pobox.sk",
    "wp.pl", "o2.pl", "onet.pl", "interia.pl", "freemail.hu", "citromail.hu"))


def _outside(root, rel):
    """Prvý priečinok na ceste `rel` (vrátane), ktorý vedie odkazom mimo projektu, alebo None.

    Zápis cez taký odkaz by menil cudzie súbory; odkaz, ktorý ostáva v projekte, je v poriadku."""
    parts = rel.replace(os.sep, "/").split("/")
    for depth in range(1, len(parts) + 1):
        here = "/".join(parts[:depth])
        if not hooks.inside(os.path.join(root, here), root):
            return here
    return None


def _refuse_outside(root, folders):
    for folder in folders:
        where = _outside(root, folder)
        if where:
            raise Refused("`%s` je odkaz (symlink) mimo projektu (%s); cez odkaz nezapisujem, preto som nič nezmenil; "
                          "nahraď ho priečinkom a spusti príkaz znova"
                          % (where, os.path.realpath(os.path.join(root, where))))


def kit_root(explicit=None):
    root = os.path.abspath(explicit) if explicit else os.path.dirname(TOOL_DIR)
    if os.path.isdir(os.path.join(root, "template")) and os.path.isfile(os.path.join(root, "SCHEMA.md")):
        return root
    return None


def version(tool_dir=TOOL_DIR):
    path = os.path.join(tool_dir, "VERSION")
    return read(path).strip() if os.path.isfile(path) else "?"


def _copy_tool(kit, target):
    """Skopíruje nástroj z kitu do projektu. Cieľ sa nahradí celý, aby neostali staré súbory.

    Kopíruje do dočasného priečinka vedľa cieľa a premenuje ho až po úspechu; starý nástroj najprv
    presunie do dočasného priečinka a zmaže ho až po výmene. Pri zlyhaní dočasnú kópiu zmaže, takže
    na mieste cieľa nikdy neostane polovičný nástroj. Dočasné priečinky, ktoré
    ostali po prerušenom kopírovaní (proces zabitý skôr, než ich zmazal), zmaže vopred.
    `shutil.Error` (zoznam chýb z `copytree`) zmení na `OSError` s prvou chybou a počtom ďalších.
    """
    src = os.path.join(kit, "tool")
    if os.path.realpath(src) == os.path.realpath(target):
        return
    if os.path.isdir(target):
        if os.path.basename(target) != "wiki" or os.path.basename(os.path.dirname(target)) != "tools":
            raise WikiError("odmietam prepísať %s" % target)
    parent = os.path.dirname(target)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    prefix = "%s.tmp-" % os.path.basename(target)
    _remove_leftovers(parent, prefix)
    holder = tempfile.mkdtemp(prefix=prefix, dir=parent)
    try:
        fresh = os.path.join(holder, os.path.basename(target))
        ignore = shutil.ignore_patterns("__pycache__", "tests", "*.pyc", ".*")
        try:
            shutil.copytree(src, fresh, ignore=ignore)
        except shutil.Error as exc:
            raise _copy_error(exc) from None
        old = None
        if os.path.isdir(target):
            old = os.path.join(holder, "old")
            os.rename(target, old)          # starý nástroj sa nemaže, kým nový nie je na mieste
        try:
            os.rename(fresh, target)
        except OSError:
            if old:
                os.rename(old, target)
            raise
    finally:
        shutil.rmtree(holder, ignore_errors=True)       # zvyšok, ktorý sa nedá zmazať, zmaže ďalšie kopírovanie


def _remove_leftovers(parent, prefix="wiki.tmp-"):
    """Zmaže dočasné priečinky po prerušenom kopírovaní nástroja (`tools/wiki.tmp-*`); odkazy nechá."""
    if not os.path.isdir(parent):
        return
    for name in os.listdir(parent):
        stale = os.path.join(parent, name)
        if name.startswith(prefix) and os.path.isdir(stale) and not os.path.islink(stale):
            shutil.rmtree(stale, ignore_errors=True)


def _copy_error(exc):
    """`shutil.Error` z `copytree` ako `OSError`: prvá chyba a počet ďalších, nie výpis zoznamu."""
    errors = exc.args[0] if exc.args and isinstance(exc.args[0], list) else []
    if not errors:
        return OSError(str(exc))
    source, _dest, why = errors[0]
    why = re.sub(r":\s*'[^']*'$", "", str(why))           # cestu z `[Errno 13] … : '<cesta>'` už má filename
    why = re.sub(r"^\[Errno \d+\]\s*", "", why)
    rest = len(errors) - 1
    if rest:
        why += " (a %s)" % plural(rest, "ďalšia %d chyba", "ďalšie %d chyby", "ďalších %d chýb")
    return OSError(None, COPY_FAILED + why, source)


COPY_FAILED = "kopírovanie nástroja zlyhalo: "


def _copy_failure(exc, root):
    """Zlyhané kopírovanie nástroja jednou vetou: čo zlyhalo a kde (cesta v projekte od jeho koreňa)."""
    why = exc.strerror or str(exc)
    why = why[len(COPY_FAILED):] if why.startswith(COPY_FAILED) else why
    where = exc.filename
    if where and ".tmp-" in os.path.basename(where):
        where = os.path.dirname(where)          # dočasná kópia: priečinok, do ktorého sa nedá zapísať
    if where:
        top = os.path.realpath(root)
        full = os.path.realpath(where)
        where = os.path.relpath(full, top) if full.startswith(top + os.sep) else where
    return "kopírovanie nástroja do tools/wiki zlyhalo: %s%s" % (why, " (%s)" % where if where else "")


SKILLS_DIR = os.path.join(".claude", "skills")


def skill_names(kit):
    """Skilly, ktoré kit dodáva: priečinky `skills/<meno>/` so súborom SKILL.md."""
    src = os.path.join(kit, "skills")
    if not os.path.isdir(src):
        return []
    return sorted(n for n in os.listdir(src) if os.path.isfile(os.path.join(src, n, "SKILL.md")))


def skill_files(kit):
    """[(meno skillu, súbor v kite, cesta od `skills/`)] bez skrytých súborov a záloh `.orig`."""
    src = os.path.join(kit, "skills")
    out = []
    for name in skill_names(kit):
        for folder, dirs, files in os.walk(os.path.join(src, name)):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for file_name in sorted(f for f in files if not f.startswith(".") and not _BACKUP.search(f)):
                path = os.path.join(folder, file_name)
                out.append((name, path, os.path.relpath(path, src)))
    return out


def skills_state(kit, target):
    """(chýbajúce, odlišné) skilly kitu v `<projekt>/.claude/skills/`; cudzie skilly a zálohy sa nerátajú."""
    missing, differ = [], []
    for name, path, rel in skill_files(kit):
        mine = os.path.join(target, SKILLS_DIR, rel)
        if not os.path.isfile(os.path.join(target, SKILLS_DIR, name, "SKILL.md")):
            if name not in missing:
                missing.append(name)
        elif (not os.path.isfile(mine) or _bytes(mine) != _bytes(path)) and name not in differ:
            differ.append(name)
    return missing, differ


def install_skills(kit, target, keep=False, skipped=None):
    """Skopíruje skilly kitu do `<projekt>/.claude/skills/`. Vráti vety pre výpis.

    Cudzie skilly v priečinku ostanú. Keď sa tam zapísať nedá (priečinok chráni sandbox
    agenta), nespadne: vráti presný príkaz, ktorý má vlastník spustiť sám.
    `keep` (prevzatie existujúcej wiki): existujúci súbor, ktorý sa od kitu líši, ostane
    a verzia z kitu sa zapíše vedľa ako `<súbor>.kit`; nič sa neprepíše. Keď aj `.kit` už existuje,
    súbor sa preskočí a jeho `.kit` (cesta od projektu) sa pridá do zoznamu `skipped`.
    """
    src = os.path.join(kit, "skills")
    files, linked = skill_files(kit), {}        # linked: {skill: odkaz mimo projektu, cez ktorý by sa zapisovalo}
    for name, _new, rel in files:
        where = _outside(target, os.path.dirname(os.path.join(SKILLS_DIR, rel)))
        if where:
            linked.setdefault(name, where)
    link_notes = ["`%s` je odkaz (symlink) mimo projektu; cez odkaz nezapisujem, tieto skilly som neinštaloval: %s"
                  % (where, ", ".join(n for n in sorted(linked) if linked[n] == where))
                  for where in sorted(set(linked.values()))]
    files = [item for item in files if item[0] not in linked]
    names = [name for name in skill_names(kit) if name not in linked]
    if not names:
        return link_notes
    dest = os.path.join(target, SKILLS_DIR)
    backups = []        # zálohy súborov, ktorých doterajší obsah sa líšil od kitu (lokálna úprava alebo staršia verzia)
    beside = []         # pri `keep`: verzia z kitu zapísaná vedľa existujúceho súboru
    try:
        for _name, new, rel in files:
            out = os.path.join(dest, rel)
            if keep and os.path.lexists(out):
                # odkaz (aj rozbitý) je kolízia: cez odkaz sa nezapisuje
                if os.path.islink(out) or not _same_bytes(out, new):
                    if not os.path.lexists(out + ".kit"):
                        shutil.copyfile(new, out + ".kit")
                        beside.append(os.path.relpath(out + ".kit", target))
                    elif skipped is not None:
                        skipped.append(os.path.relpath(out + ".kit", target))
                continue
            if not os.path.islink(out) and _same_bytes(out, new):
                continue        # nič sa nemení, preto nevadí ani priečinok chránený pred zápisom
            if not os.path.isdir(os.path.dirname(out)):
                os.makedirs(os.path.dirname(out))
            if os.path.islink(out):
                # cez odkaz sa nezapisuje (viedol by mimo projektu): odkaz sám ide bokom ako záloha
                backup = _free_backup(out)
                os.rename(out, backup)
                backups.append(os.path.relpath(backup, target))
            elif os.path.isfile(out) and _bytes(out) != _bytes(new):
                backup = _free_backup(out)
                shutil.copyfile(out, backup)
                backups.append(os.path.relpath(backup, target))
            shutil.copyfile(new, out)
    except OSError as exc:
        if keep:
            command = _keep_command(files, dest)
        else:
            command = "mkdir -p %s && cp -R %s %s/" % (
                shlex.quote(dest), " ".join(shlex.quote(os.path.join(src, n)) for n in names), shlex.quote(dest))
        return ["skilly sa nedali zapísať do %s (%s); ostatné je prenesené, spusti sám v termináli "
                "a skilly potom commitni:\n    %s" % (dest, exc.strerror or exc, command)] + link_notes
    notes = ["skilly v .claude/skills/: %s" % ", ".join(names)] + link_notes
    if backups:
        notes.append("prepísal som skilly, ktoré sa líšili od kitu (staršia verzia alebo lokálna úprava); pôvodný "
                     "obsah je vedľa: %s; lokálnu úpravu prenes do kitu, potom zálohu zmaž" % ", ".join(backups))
    if beside:
        notes.append("skilly, ktoré už existovali a líšia sa od kitu, som nechal; verzia z kitu je vedľa: %s"
                     % ", ".join(beside))
    return notes


def _keep_command(files, dest):
    """Príkaz, ktorý urobí to isté ako `install_skills(keep=True)`: nič existujúce neprepíše."""
    folders, copies = [], []
    for _name, new, rel in files:
        out = os.path.join(dest, rel)
        if os.path.lexists(out):
            if (not os.path.islink(out) and _same_bytes(out, new)) or os.path.lexists(out + ".kit"):
                continue
            out += ".kit"
        if os.path.dirname(out) not in folders:
            folders.append(os.path.dirname(out))
        copies.append("cp %s %s" % (shlex.quote(new), shlex.quote(out)))
    if not copies:
        return "true"
    return " && ".join(["mkdir -p %s" % " ".join(shlex.quote(f) for f in folders)] + copies)


_BACKUP = re.compile(r"\.orig(\.\d+)?$")


_free_backup = hooks.free_backup        # `SKILL.md.orig`, `SKILL.md.orig.2`, …


def _bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _same_bytes(path, other):
    """Majú súbory rovnaký obsah? Súbor, ktorý sa nedá prečítať, sa ráta ako odlišný."""
    try:
        return _bytes(path) == _bytes(other)
    except OSError:
        return False


def _render(text, values):
    if not values["REPO"]:
        text = re.sub(r"<!-- IF REPO -->.*?<!-- END REPO -->\n?", "", text, flags=re.S)
    text = text.replace("<!-- IF REPO -->\n", "").replace("<!-- END REPO -->\n", "")
    # Značky vnútri vety sú bez medzier: rozpočet slov šablóny CLAUDE.md ráta aj ich.
    if not values["EMAIL"]:         # bez e-mailu veta o autorovi vypadne celá, nie prázdne backticky
        text = re.sub(r"<!--IF EMAIL-->.*?<!--END EMAIL-->", "", text, flags=re.S)
    text = text.replace("<!--IF EMAIL-->", "").replace("<!--END EMAIL-->", "")
    # jeden prechod: hodnota, ktorá sama obsahuje `{{…}}` (napr. názov projektu), sa už nenahrádza
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values.get(m.group(1), m.group(0)), text)


def _template_files(kit):
    """[(cesta v šablóne, cesta v projekte)]"""
    src = os.path.join(kit, "template")
    out = []
    for folder, dirs, files in os.walk(src):
        dirs.sort()
        for name in sorted(files):
            if name == ".DS_Store":
                continue
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, src)
            out.append((path, ".gitignore" if rel == "gitignore" else rel))
    return out


def _copy_template(kit, target, values):
    """Zapíše súbory šablóny, ktoré v projekte ešte nie sú."""
    for path, rel in _template_files(kit):
        out = os.path.join(target, rel)
        if not os.path.lexists(out):
            write(out, _render(read(path), values))


InitResult = collections.namedtuple("InitResult", "target notes ok")


def _yaml(value):
    """Hodnota ako YAML skalár: JSON reťazec je platný YAML aj s úvodzovkami a dvojbodkou."""
    return json.dumps(value, ensure_ascii=False)


def _check_repo(repo):
    """Overí `--repo` a vráti ho v tvare, ktorý číta aj `config` (`./app/` → `app`), alebo None."""
    if not repo:
        return None
    problem = config.repo_problem(repo)
    if problem:
        raise WikiError("--repo `%s`: %s" % (repo, problem))
    return config.clean_repo(repo)


_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def _check_email(email, derived=False):
    """E-mail ide do wiki.yaml, CLAUDE.md aj do git config: najprv musí vyzerať ako e-mail."""
    if email and not _EMAIL.fullmatch(email):
        if derived:
            raise WikiError("git config user.email `%s` nie je e-mailová adresa; nastav platný e-mail alebo zadaj "
                            "--email; nič som nezapísal" % email)
        raise WikiError("--email `%s` nie je e-mailová adresa; nič som nezapísal" % email)


def _git_email(target):
    """`git config user.email` platný pre priečinok (lokálny, globálny aj podmienený cestou), alebo None."""
    if not os.path.isdir(target):
        return None
    try:
        return git(["config", "user.email"], target, check=False).stdout.strip() or None
    except WikiError:
        return None


def _email_notes(email, derived, claude="CLAUDE.md"):
    """Veta o e-maile autora commitov: odkiaľ je, alebo že sa nekontroluje. `claude` = súbor s vetou o autorovi."""
    if derived:
        return ["e-mail autora commitov som vzal z git config: %s (%scommit_email vo wiki/wiki.yaml)"
                % (email, "%s, " % claude if claude else "")]
    if not email:
        return ["e-mail autora nepoznám (nie je zadaný cez --email ani nastavený v gite), autor commitov sa preto "
                "nekontroluje; doplň `commit_email` vo wiki/wiki.yaml a vetu o autorovi do CLAUDE.md"]
    return []


def _values(kit, target, name, repo, email):
    repo = _check_repo(repo)
    _check_email(email)
    domains = ["example.com"]
    if email and "@" in email and email.rsplit("@", 1)[1].lower() not in FREEMAIL.union(domains):
        # Doména autora je povolená, okrem verejnej pošty; adresu samu `check` pozná z `commit_email`.
        domains.append(email.rsplit("@", 1)[1].lower())
    kit_version = version(os.path.join(kit, "tool"))
    return {"PROJECT": name, "REPO": repo or "", "EMAIL": email or "", "KIT_VERSION": kit_version,
            "PROJECT_YAML": _yaml(name), "REPO_YAML": _yaml(repo) if repo else "null",
            "EMAIL_YAML": _yaml(email or ""), "KIT_YAML": _yaml(kit), "KIT_VERSION_YAML": _yaml(kit_version),
            "DOMAINS_YAML": "[%s]" % ", ".join(_yaml(domain) for domain in domains)}


def _make_empty_dirs(target):
    """Založí prázdne priečinky; odkaz na mieste priečinka nechá tak. Vráti vety pre výpis."""
    links = []
    for folder in EMPTY_DIRS:
        full = os.path.join(target, folder)
        if os.path.islink(full):
            links.append("`%s`" % folder)
            continue
        if not os.path.isdir(full):
            os.makedirs(full)
        if not os.listdir(full):
            write(os.path.join(full, ".gitkeep"), "")
    return ["%s: odkaz (symlink) som nechal tak, cez odkaz nezapisujem" % ", ".join(links)] if links else []


def _file_state(path):
    """Obsah súboru (odkaz: kam vedie), None = nečitateľný súbor alebo priečinok."""
    if os.path.islink(path):
        return os.readlink(path)
    try:
        return _bytes(path)
    except OSError:
        return None


def _committed(target, rel):
    """Je súbor v poslednom commite presne taký, aký je na disku aj v indexe? Keď sa to nedá zistiť, nie."""
    known = git(["ls-files", "--error-unmatch", "--", rel], target, check=False)
    state = git(["status", "--porcelain", "--", rel], target, check=False)
    return known.returncode == 0 and state.returncode == 0 and not state.stdout.strip()


class _Written(object):
    """Čo zapíše `init`: cesty pre prvý commit. Vzniká pred prvým zápisom, aby sa cudzie súbory neprimiešali.

    Cesta sa skráti na prvý priečinok, ktorý ešte neexistuje; súbor, ktorý už existoval, sa ráta, len keď sa zmenil."""

    def __init__(self, kit, target):
        self.target = target
        self.fresh = not [n for n in os.listdir(target) if n not in (".git", ".DS_Store")]
        self.new, self.old = [], {}
        # Riadky kitu sa do `.gitignore` len dopĺňajú: commit celého súboru by zobral aj necommitnuté zmeny používateľa.
        self.kept = os.path.lexists(os.path.join(target, ".gitignore")) and not _committed(target, ".gitignore")
        rels = [rel for _path, rel in _template_files(kit)] + ["wiki/SCHEMA.md", "tools/wiki"]
        rels += [os.path.join(SKILLS_DIR, rel) for _name, _path, rel in skill_files(kit)]
        for folder in EMPTY_DIRS:
            full = os.path.join(target, folder)
            if not os.path.isdir(full) or not os.listdir(full):
                rels.append(folder + "/.gitkeep")
        for rel in rels:
            folder = os.path.realpath(os.path.join(target, os.path.dirname(rel)))
            if not hooks.inside(folder, target) or (rel.endswith("/.gitkeep")
                                                    and os.path.islink(os.path.join(target, os.path.dirname(rel)))):
                continue            # sem `init` nezapisuje
            # odkaz vnútri projektu: git chce skutočnú cestu
            rel = os.path.normpath(os.path.join(os.path.relpath(folder, os.path.realpath(target)),
                                                os.path.basename(rel))).replace(os.sep, "/")
            parts = rel.split("/")
            missing = [here for here in ("/".join(parts[:n]) for n in range(1, len(parts) + 1))
                       if not os.path.lexists(os.path.join(target, here))]
            if not missing:
                self.old[rel] = _file_state(os.path.join(target, rel))
            elif missing[0] not in self.new:
                self.new.append(missing[0])

    def paths(self, planned=()):
        """Zapísané cesty; `planned` pridá aj plánované, ktoré ešte nie sú (nástroj, čo sa nepodarilo skopírovať)."""
        old = [rel for rel in self.old if not (rel == ".gitignore" and self.kept)]
        out = [rel for rel in self.new if rel in planned or os.path.lexists(os.path.join(self.target, rel))]
        return sorted(out + [rel for rel in old if _file_state(os.path.join(self.target, rel)) != self.old[rel]])

    def commands(self, message, paths):
        """Príkaz na prvý commit pre človeka; v pôvodne prázdnom priečinku stačí `add -A`."""
        where = shlex.quote(self.target)
        what = "" if self.fresh else " -- " + " ".join(shlex.quote(p) for p in paths)
        return "git -C %s add%s && git -C %s commit -q -m %s%s" % (
            where, what or " -A", where, shlex.quote(message), what)


def init(path, name, repo=None, email=None, commit=True, kit=None, adopt=False):
    kit = kit_root(kit)
    if kit is None:
        raise WikiError("`wiki init` treba spustiť z kitu (priečinok s `template/` a `SCHEMA.md`), "
                        "nie z kópie nástroja v projekte")
    target = os.path.abspath(path)
    repo = _check_repo(repo)
    _check_email(email)
    if adopt:
        return adopt_wiki(kit, target, name, repo, email)
    if os.path.isfile(os.path.join(target, "wiki", "wiki.yaml")):
        raise WikiError("%s už obsahuje `wiki/wiki.yaml`; novú verziu kitu prenes cez `wiki upgrade`" % target)
    tool = os.path.join(target, "tools", "wiki")
    if os.path.lexists(tool) and not _same_tool(kit, tool):
        raise WikiError(_FOREIGN_TOOL % target)
    for existing in ("wiki", "CLAUDE.md", "tools/wiki"):
        if os.path.lexists(os.path.join(target, existing)):
            raise WikiError("%s už obsahuje `%s`; existujúcu wiki prevezmi cez `wiki init <cesta> --name … "
                            "--adopt` (nič existujúce neprepíše)" % (target, existing))
    _refuse_outside(target, ("tools",))
    for folder in ("raw", "outbox", "tools"):
        full = os.path.join(target, folder)
        if os.path.lexists(full) and not os.path.isdir(full) and (folder == "tools" or not os.path.islink(full)):
            raise WikiError("`%s` v %s nie je priečinok, ale má tam byť priečinok; nič som nezapísal"
                            % (folder, target))
    if not os.path.isdir(target):
        os.makedirs(target)
    if not os.path.isdir(os.path.join(target, ".git")):
        git(["init", "-q"], target)
    derived = None if email else _git_email(target)      # e-mail platný pre nový repozitár
    _check_email(derived, derived=True)
    email = email or derived
    values = _values(kit, target, name, repo, email)
    written = _Written(kit, target)
    had_ignore = os.path.lexists(os.path.join(target, ".gitignore"))
    _copy_template(kit, target, values)
    dir_notes = _make_empty_dirs(target)
    try:
        _copy_tool(kit, os.path.join(target, "tools", "wiki"))
        copy_failed = None
    except OSError as exc:      # ostatné dokončím; nástroj potom prenesie `upgrade` z kitu
        copy_failed = _copy_failure(exc, target)
    shutil.copyfile(os.path.join(kit, "SCHEMA.md"), os.path.join(target, "wiki", "SCHEMA.md"))
    notes = install_skills(kit, target) + dir_notes + _email_notes(email, derived)
    lines = [line for line in read(os.path.join(kit, "template", "gitignore")).split("\n") if line.strip()]
    ignore_notes = _ensure_ignored(target, *(lines + (["/%s/" % repo.strip("/")] if repo else [])))
    if had_ignore:      # do vlastného súboru používateľa: povedať, čo pribudlo
        notes.extend(ignore_notes)
    if email and not derived:
        current = git(["config", "user.email"], target, check=False).stdout.strip()
        if current != email:
            git(["config", "user.email", email], target)
            notes.append("nastavil som lokálne user.email = %s" % email)
    cfg = config.load(target)
    build.run(cfg, new=True)
    try:
        hooks.install_own(cfg)
    except (WikiError, OSError) as exc:
        notes.append("hooky sa nepodarilo nasadiť (%s); spusti `tools/wiki/wiki hooks` sám" % exc)
    ok = True
    message = "kit: založenie wiki zo šablóny (kit %s)" % values["KIT_VERSION"]
    if copy_failed:
        raise Refused("\n".join([_init_unfinished(kit, written, copy_failed, message if commit else None)] +
                                ["- %s" % note for note in notes]))
    if commit:
        who = git(["config", "user.email"], target, check=False).stdout.strip()
        paths = written.paths()
        ignored = set(git(["check-ignore", "--"] + paths, target, check=False).stdout.split("\n"))
        if ignored.intersection(paths):
            notes.append("v prvom commite nie je %s, ignoruje to gitignore"
                         % ", ".join(p for p in paths if p in ignored))
        paths = [p for p in paths if p not in ignored]
        if written.kept and not os.path.islink(os.path.join(target, ".gitignore")):     # o odkaze už veta je
            notes.append(".gitignore v prvom commite nie je, lebo si v ňom mal necommitnuté zmeny; commitni ho sám")
        if not paths:       # `git commit --` bez ciest by commitol to, čo si pripravil používateľ
            notes.append("prvý commit som nerobil: všetko, čo som zapísal, ignoruje gitignore")
            ok = False
        elif not who:
            notes.append(first_commit_hint(target, message) if written.fresh else
                         "git nemá user.email, prvý commit som nerobil; príkaz znova nespúšťaj, nastav e-mail a "
                         "commitni sám:\n    git -C %s config user.email <e-mail> && %s"
                         % (shlex.quote(target), written.commands(message, paths)))
            ok = False
        else:
            # len vlastné súbory: čo v priečinku bolo alebo už bolo pripravené na commit, ostane tak
            res = git(["add", "--"] + paths, target, check=False)
            if res.returncode == 0:
                res = git(["commit", "-q", "-m", message, "--"] + paths, target, check=False)
            if res.returncode != 0:
                notes.append("prvý commit zlyhal: %s" % (res.stderr.strip() or res.stdout.strip()))
                ok = False
            else:
                notes.append("prvý commit hotový, autor %s" % who)
    return InitResult(target, notes, ok)


def _init_unfinished(kit, written, why, message):
    """Veta pre `init`, ktorému sa nepodarilo skopírovať nástroj: presný príkaz, ktorý založenie dokončí.

    `init` znova nejde (priečinok už má `wiki/wiki.yaml`) a `tools/wiki/wiki` v projekte nie je;
    nástroj preto prenesie `upgrade` spustený z kitu. `message` je správa prvého commitu, None = bez commitu."""
    target = written.target
    command = " ".join(shlex.quote(part) for part in [os.path.join(kit, "tool", "wiki"), "--root", target, "upgrade"])
    tail = ""
    if message:
        if git(["config", "user.email"], target, check=False).stdout.strip():
            command += " && " + written.commands(message, written.paths(planned=("tools", "tools/wiki")))
        else:
            tail = "; git nemá user.email, prvý commit urob sám, keď ho nastavíš"
    return ("%s; projekt je inak založený, prvý commit som nerobil%s; po odstránení príčiny dokonči založenie "
            "v termináli:\n    %s" % (why, tail, command))


def _adopt_steps(merge_claude, other_kit):
    """Ďalšie kroky po `--adopt`; krok o `.kit` len vtedy, keď nejaký `.kit` je."""
    kit_step = []
    if merge_claude:
        kit_step.append("zlúč CLAUDE.md.kit do CLAUDE.md")
    if other_kit:
        kit_step.append("ostatné `.kit` súbory porovnaj s originálom")
    steps = [
        "úlohy, otázky a ľudí zo starých stránok prenes do registrov wiki/records/ (polia: `tools/wiki/wiki "
        "schema tasks`, `questions`, `people`, `systems`)",
        "staré prehľady (zoznamy úloh, logy, indexy) presuň do wiki/archive/",
    ]
    if kit_step:
        steps.append("%s; potom `.kit` zmaž" % " a ".join(kit_step))
    steps += [
        "`tools/wiki/wiki build`, potom `tools/wiki/wiki check`, kým nehlási chybu",
        "`tools/wiki/wiki hooks` (ak to sandbox nedovolí, spustí ho vlastník) a commit",
    ]
    return ["ďalej (agent, v tomto poradí):"] + ["  %d. %s" % (n, step) for n, step in enumerate(steps, 1)]


def _tool_files(top, kit_side):
    """{cesta od priečinka: obsah} súborov nástroja; v kite bez toho, čo `_copy_tool` nekopíruje."""
    out = {}
    for folder, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not (kit_side and (d == "tests" or d.startswith(".")))]
        for name in files:
            if name.endswith(".pyc") or (kit_side and name.startswith(".")):
                continue
            path = os.path.join(folder, name)
            out[os.path.relpath(path, top)] = _bytes(path)
    return out


_FOREIGN_TOOL = ("%s už obsahuje `tools/wiki`, ktorý nie je nástroj z tohto kitu, a ten neprepíšem; presuň ho "
                 "inam a spusti `wiki init <cesta> --name … --adopt`")


def _same_tool(kit, folder):
    """Je `folder` nezmenená kópia nástroja z kitu (napr. z nedokončeného `--adopt`)?"""
    if os.path.islink(folder) or not os.path.isdir(folder):
        return False
    try:
        return _tool_files(folder, False) == _tool_files(os.path.join(kit, "tool"), True)
    except OSError:
        return False


def _same_file(path, text):
    """Je na `path` obyčajný súbor (nie odkaz) s presne týmto obsahom?"""
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    try:
        return _bytes(path) == text.encode("utf-8")
    except OSError:
        return False


class _Plan(object):
    """Zápisy `--adopt` naplánované a overené pred prvým zápisom."""

    def __init__(self, target):
        self.target = target
        self.files = []         # (rel, text) nové súbory, wiki/wiki.yaml na konci
        self.dirs = []          # rel priečinkov, ktoré treba založiť
        self.problems = []

    def full(self, rel):
        return os.path.join(self.target, rel)

    def need_dirs(self, rel):
        """Overí, že rodičia cesty sú priečinky alebo ešte neexistujú a že sa do nich dá zapísať."""
        parts = rel.split("/")[:-1]
        where = _outside(self.target, "/".join(parts)) if parts else None
        if where:
            self.problem("`%s` je odkaz (symlink) mimo projektu (%s) a cez odkaz nezapisujem"
                         % (where, os.path.realpath(self.full(where))))
            return
        for depth in range(len(parts), -1, -1):
            here = "/".join(parts[:depth])
            full = self.full(here) if here else self.target
            if os.path.lexists(full):
                if not os.path.isdir(full):
                    self.problem("`%s` nie je priečinok, ale má tam byť priečinok" % here)
                elif not os.access(full, os.W_OK | os.X_OK):
                    self.problem("do `%s` sa nedá zapisovať" % (here or "."))
                return

    def problem(self, msg):
        if msg not in self.problems:
            self.problems.append(msg)


def adopt_wiki(kit, target, name, repo=None, email=None):
    """Prevezme ručne vedenú wiki: doplní, čo chýba, a nič existujúce neprepíše ani nezmaže.

    Kde šablóna koliduje s existujúcim súborom, zapíše ju vedľa ako `<súbor>.kit`; do `.gitignore`
    len doplní chýbajúce riadky. Nerobí commit, nespúšťa `wiki build` a nenasadzuje hooky.
    Všetky zápisy najprv naplánuje a overí; `wiki/wiki.yaml` (značka prevzatej wiki) zapíše posledný,
    takže po chybe sa dá `--adopt` zopakovať. Súbor, ktorý už je zhodný s kitom, nie je kolízia.
    """
    if not os.path.isdir(target):
        raise WikiError("%s nie je existujúci priečinok; `--adopt` preberá existujúcu wiki, nový projekt "
                        "založ bez neho" % target)
    if os.path.isfile(os.path.join(target, "wiki", "wiki.yaml")):
        raise WikiError("%s už má `wiki/wiki.yaml`, je to wiki z kitu; novú verziu prenes cez `wiki upgrade`"
                        % target)
    if os.path.lexists(os.path.join(target, "wiki", "wiki.yaml")):
        raise WikiError("%s má `wiki/wiki.yaml`, ktorý nie je čitateľný súbor (rozbitý odkaz alebo priečinok); "
                        "bez neho projekt nefunguje: oprav ho alebo zmaž a spusti `--adopt` znova; nič som nezapísal"
                        % target)
    tool = os.path.join(target, "tools", "wiki")
    copy_tool = not os.path.lexists(tool)
    if not copy_tool and not _same_tool(kit, tool):
        raise WikiError(_FOREIGN_TOOL % target)
    repo = _check_repo(repo)
    _check_email(email)
    derived = None if email else _git_email(target)
    _check_email(derived, derived=True)
    values = _values(kit, target, name, repo, email or derived)
    files = [(rel.replace(os.sep, "/"), _render(read(path), values)) for path, rel in _template_files(kit)]
    files.append(("wiki/SCHEMA.md", read(os.path.join(kit, "SCHEMA.md"))))
    files.sort(key=lambda pair: pair[0] == "wiki/wiki.yaml")        # značka prevzatia ide posledná

    plan = _Plan(target)
    beside, untouched, same = [], [], []
    ignore_lines = []
    for rel, text in files:
        out = plan.full(rel)
        if rel == ".gitignore" and os.path.isfile(out) and not os.path.islink(out):
            ignore_lines = [line for line in text.split("\n") if line.strip()]
            continue
        if _same_file(out, text):
            same.append(rel)
        elif os.path.lexists(out):
            if _same_file(out + ".kit", text):
                beside.append(rel)
            elif os.path.lexists(out + ".kit"):
                untouched.append(rel)
            else:
                plan.need_dirs(rel + ".kit")
                plan.files.append((rel + ".kit", text))
                beside.append(rel)
        else:
            plan.need_dirs(rel)
            plan.files.append((rel, text))
    links = []
    for folder in EMPTY_DIRS:
        full = plan.full(folder)
        if os.path.islink(full):
            links.append(folder)        # cez odkaz nezapisujem, ani do priečinka, kam vedie
        elif os.path.lexists(full) and not os.path.isdir(full):
            plan.problem("`%s` nie je priečinok, ale má tam byť priečinok" % folder)
        else:
            try:
                empty = not os.path.isdir(full) or not os.listdir(full)
            except OSError as exc:
                plan.problem("`%s` sa nedá prečítať (%s)" % (folder, exc.strerror or exc))
                continue
            if empty:
                plan.need_dirs(folder + "/.gitkeep")
                plan.dirs.append(folder)
    if copy_tool:
        plan.need_dirs("tools/wiki/wiki")
    if repo:
        ignore_lines.append("/%s/" % repo.strip("/"))
        plan.files = [(rel, text.rstrip("\n") + "\n/%s/\n" % repo.strip("/")
                       if rel in (".gitignore", ".gitignore.kit") else text) for rel, text in plan.files]
    ignore = plan.full(".gitignore")
    missing = []
    if os.path.isfile(ignore) and not os.path.islink(ignore):
        try:
            current = read(ignore)
        except (OSError, ValueError) as exc:
            plan.problem("`.gitignore` sa nedá prečítať (%s)" % (getattr(exc, "strerror", None) or exc))
            current = ""
        have = set(line.strip() for line in current.split("\n"))
        missing = [line for line in ignore_lines if line.strip() not in have]
        if missing and not os.access(ignore, os.W_OK):
            plan.problem("do `.gitignore` sa nedá zapisovať")
    if plan.problems:
        raise WikiError("v %s som nič nezapísal: %s; oprav to a spusti `--adopt` znova"
                        % (target, "; ".join(plan.problems)))

    written = []
    marker = [rel for rel, _text in plan.files if rel == "wiki/wiki.yaml"]
    try:
        for rel, text in plan.files:
            if rel == "wiki/wiki.yaml":
                continue
            write(plan.full(rel), text)
            written.append(rel)
        if missing:
            prefix = "" if not current or current.endswith("\n") else "\n"
            write(ignore, current + prefix + "".join(line + "\n" for line in missing))
            written.append(".gitignore")
        for folder in plan.dirs:
            full = plan.full(folder)
            created = not os.path.isdir(full)
            if created:
                os.makedirs(full)
            write(os.path.join(full, ".gitkeep"), "")
            written.append(folder + "/" if created else folder + "/.gitkeep")
        if copy_tool:
            _copy_tool(kit, tool)
            written.append("tools/wiki/")
        for rel in marker:
            write(plan.full(rel), dict(plan.files)[rel])
            written.append(rel)
    except OSError as exc:
        # Opakovanie musí mať tie isté argumenty: súbory z tohto behu sa porovnávajú s textom z nich.
        again = [os.path.join(kit, "tool", "wiki"), "init", target, "--name", name] + \
            (["--repo", repo] if repo else []) + (["--email", email] if email else []) + ["--adopt"]
        return InitResult(target, ["zápis zlyhal pri %s (%s); zapísal som: %s; `wiki/wiki.yaml` som nezapísal, "
                                   "takže po odstránení príčiny spusti znova s tými istými argumentmi: %s" % (
                                       exc.filename or target, exc.strerror or exc, ", ".join(written) or "nič",
                                       " ".join(shlex.quote(part) for part in again))], False)
    added = [rel for rel in written if rel != ".gitignore" and not rel.endswith(".kit")]
    notes = ["pridal som: %s" % (", ".join(added) or "nič")]
    if same:
        notes.append("zhodné s kitom už boli: %s" % ", ".join(same))
    if not copy_tool:
        notes.append("tools/wiki už bol nástroj z kitu, nechal som ho")
    if beside:
        notes.append("existujúce súbory som nechal a šablónu zapísal vedľa: %s"
                     % ", ".join("%s → %s.kit" % (rel, rel) for rel in beside))
    skipped = []
    skill_notes = install_skills(kit, target, keep=True, skipped=skipped)
    if untouched or skipped:
        kept = [rel + ".kit" for rel in untouched] + skipped
        sources = ([os.path.join(kit, "template")] if untouched else []) + \
            ([os.path.join(kit, "skills")] if skipped else [])
        notes.append("už existuje %s; %s som nechal, je to súbor vlastníka, nie šablóna z kitu; šablónu porovnaj "
                     "ručne s kitom (%s)" % (", ".join(kept), "ten" if len(kept) == 1 else "tie", ", ".join(sources)))
    if links:
        notes.append("%s je odkaz (symlink); cez odkaz nezapisujem, nechal som ho tak" % ", ".join(links))
    if missing:
        notes.append("do .gitignore som doplnil: %s" % ", ".join(missing))
    notes.extend(skill_notes)
    claude = "CLAUDE.md.kit" if "CLAUDE.md" in beside else None if "CLAUDE.md" in untouched else "CLAUDE.md"
    notes.extend(_email_notes(email or derived, derived, claude))
    notes.append("commit som nerobil, `wiki build` som nespúšťal (staré stránky ešte nemajú nový tvar) "
                 "a hooky som nenasadil")
    notes.append("wiki/SCHEMA.md a vzory vo wiki/templates/ patria kitu: ďalší `wiki upgrade` ich prepíše verziou "
                 "z kitu (aj tie, ktoré som teraz nechal); vlastné pravidlá a úpravy patria do CLAUDE.md alebo do tém")
    if not os.path.isdir(os.path.join(target, ".git")):
        notes.append("priečinok nie je git repozitár; spusti `git init`")
    elif email:
        current_email = git(["config", "user.email"], target, check=False).stdout.strip()
        if current_email != email:
            notes.append("git tu má user.email `%s`; nastav `git config user.email %s`" % (current_email, email))
    # krok „zlúč“ len pre `.kit`, ktoré zapísal tento beh (alebo zhodné s kitom); starší `.kit` je súbor vlastníka
    skill_kits = any(".kit" in note for note in skill_notes)
    notes.extend(_adopt_steps("CLAUDE.md" in beside, skill_kits or any(rel != "CLAUDE.md" for rel in beside)))
    return InitResult(target, notes, True)


def upgrade(cfg, kit=None, finish=False, allow_downgrade=False):
    """Prenesie do projektu novú verziu. Vráti vety pre výpis.

    `upgrade` spúšťa nástroj projektu, teda starý kód. Ten preto len skopíruje nový nástroj
    a zvyšok (SCHEMA.md, šablóny, skilly, hooky, `kit_version`) nechá na novú verziu, ktorú
    spustí ako `upgrade --finish`. Tak jeden `upgrade` stačí, aj keď nová verzia pridá krok,
    o ktorom stará nevie. Každá ďalšia verzia musí `upgrade --finish` poznať.
    Upgrade, ktorý by verziu nástroja znížil, odmietne (kód 1), kým nedostane `allow_downgrade`.
    """
    kit = kit_root(kit or cfg.kit)
    if kit is None:
        raise WikiError("neviem, kde je kit: doplň `kit:` do wiki/wiki.yaml alebo zadaj --kit <cesta>")
    _refuse_outside(cfg.root, ("tools", "wiki", "wiki/templates"))
    target = os.path.join(cfg.root, "tools", "wiki")
    notes = []
    if not finish:
        old, new = version(target), version(os.path.join(kit, "tool"))
        if not allow_downgrade and version_key(old) and version_key(new) and version_key(new) < version_key(old):
            raise Refused("kit %s má nástroj %s, starší než projekt (%s); upgrade by verziu znížil, preto som nič "
                          "nezmenil (ak ju chceš znížiť, spusti upgrade s `--allow-downgrade`)" % (kit, new, old))
        try:
            _copy_tool(kit, target)
        except OSError as exc:
            raise Refused("%s; projekt som nezmenil, po odstránení príčiny spusti upgrade znova"
                          % _copy_failure(exc, cfg.root)) from None
        notes.append("nástroj %s → %s" % ("(chýbal)" if old == "?" else old, version(target)))
        running = os.path.realpath(TOOL_DIR)
        if running == os.path.realpath(target) and running != os.path.realpath(os.path.join(kit, "tool")):
            notes.extend(_finish_in_new_tool(cfg.root, kit, target))
            # nástroj 0.1.7 a starší `kit:` nezapisuje (napr. po `--allow-downgrade`); zapíše ho tento kód
            notes.extend(_record_kit(cfg.root, kit, config.load(cfg.root).kit))
            return notes
    return notes + _finish(cfg, kit)


def _record_kit(root, kit, current):
    """Zapíše `kit: <kit>` do wiki/wiki.yaml, keď tam je iný kit (`upgrade --kit X`: ďalší upgrade ide z X).

    Vráti vety pre výpis (prázdne = v poriadku)."""
    known = kit_root(current) if current else None
    if known is not None and os.path.realpath(known) == os.path.realpath(kit):
        return []
    return _write_key(root, "kit", _yaml(kit))


def _write_key(root, key, value):
    """`_set_key` do wiki/wiki.yaml; keď sa kľúč nedá bezpečne nastaviť, súbor nechá a vráti vetu."""
    path = os.path.join(root, "wiki", "wiki.yaml")
    try:
        write(path, _set_key(read(path), key, value))
    except KeyNotSet:
        return ["`%s` vo wiki/wiki.yaml som nezmenil (kľúč má tvar, ktorý neviem bezpečne prepísať, alebo je tam "
                "dvakrát); nastav sám `%s: %s`" % (key, key, value)]
    return []


def _ensure_ignored(root, *lines):
    """Doplní do `.gitignore` projektu riadky, ktoré tam nie sú; nič iné nemení. Vráti vety pre výpis."""
    path = os.path.join(root, ".gitignore")
    missing = lines
    try:
        if os.path.islink(path):
            raise OSError(None, "je to odkaz (symlink), cez odkaz nezapisujem")
        current = read(path) if os.path.lexists(path) else ""
        have = set(line.strip() for line in current.split("\n"))
        missing = [line for line in lines if line.strip() not in have]
        if not missing:
            return []
        prefix = "" if not current or current.endswith("\n") else "\n"
        write(path, current + prefix + "".join(line + "\n" for line in missing))
    except (OSError, ValueError) as exc:
        return ["do .gitignore som nedoplnil %s (%s); doplň to sám" % (
            ", ".join("`%s`" % line for line in missing), getattr(exc, "strerror", None) or exc)]
    return ["do .gitignore som doplnil %s" % ", ".join("`%s`" % line for line in missing)]


class KeyNotSet(WikiError):
    """`_set_key` by kľúč nenastavil spoľahlivo (napr. kľúč je v súbore dvakrát)."""


def _set_key(text, key, value):
    """Nastaví hodnotu kľúča najvyššej úrovne vo wiki.yaml (`value` je už YAML skalár).

    Ostatné riadky aj komentár za hodnotou ostanú; chýbajúci kľúč pridá na koniec. Viacriadková hodnota
    (`>`, `|`, hodnota na ďalšom riadku) sa nahradí celá. Výsledok overí YAML parserom; keď kľúč nemá
    očakávanú hodnotu, vyhodí `KeyNotSet` a volajúci súbor nechá tak."""
    match = re.search(r"(?m)^%s:([^\n]*)$" % re.escape(key), text)
    if not match:
        new = text.rstrip("\n") + "\n%s: %s\n" % (key, value)
    else:
        # pokračovanie hodnoty: odsadené riadky; prázdne len medzi nimi, nie na konci
        lines = text[match.end():].split("\n")[1:]
        take = 0
        for number, line in enumerate(lines):
            if not line.strip():
                continue
            if line[:1] not in (" ", "\t"):
                break
            take = number + 1
        end = match.end() + sum(len(line) + 1 for line in lines[:take])
        tail = _comment_tail(match.group(1))
        new = text[:match.start()] + "%s: %s%s" % (key, value, tail) + text[end:]
    try:
        data = yaml.safe_load(new)
        ok = isinstance(data, dict) and data.get(key) == yaml.safe_load(value) and _top_keys(new).count(key) == 1
    except yaml.YAMLError:
        ok = False
    if not ok:
        raise KeyNotSet("kľúč `%s` sa nedá bezpečne nastaviť" % key)
    return new


def _top_keys(text):
    """Kľúče najvyššej úrovne v poradí výskytu (duplicitu `yaml.safe_load` potichu zlúči)."""
    return re.findall(r"(?m)^([A-Za-z_][\w-]*):", text)


def _comment_tail(rest):
    """Komentár za hodnotou (s medzerami pred ním), alebo ""; mriežka v úvodzovkách komentár nezačína."""
    pos = len(rest) - len(rest.lstrip())
    quote = rest[pos:pos + 1]
    if quote in ("\"", "'"):
        pos += 1
        while pos < len(rest):
            if quote == "\"" and rest[pos] == "\\":
                pos += 2
                continue
            if rest[pos] == quote:
                if quote == "'" and rest[pos + 1:pos + 2] == "'":
                    pos += 2
                    continue
                break
            pos += 1
        pos += 1
    match = re.search(r"[ \t]+#", rest[pos:])
    return rest[pos:][match.start():] if match else ""


def _finish_in_new_tool(root, kit, target):
    """Spustí `upgrade --finish` práve skopírovaným nástrojom; bežiaci kód je už neplatný."""
    command = [sys.executable, os.path.join(target, "wiki"), "--root", root, "upgrade", "--kit", kit, "--finish"]
    res = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    lines = [line[2:] if line.startswith("- ") else line for line in res.stdout.splitlines() if line.strip()]
    if res.returncode != 0:
        raise WikiError("nový nástroj je skopírovaný, ale zvyšok upgradu zlyhal; spusti `tools/wiki/wiki upgrade` "
                        "znova:\n%s" % "\n".join("  " + line for line in lines))
    notes = []
    for line in lines:          # odsadený riadok (príkaz) patrí k vete nad ním, inak by pred ním bola odrážka
        if notes and line.startswith(" "):
            notes[-1] += "\n" + line
        else:
            notes.append(line)
    return notes


def _finish(cfg, kit):
    """Kroky upgradu po skopírovaní nástroja; beží už v novej verzii."""
    links = []          # súbory kitu v projekte, ktoré boli odkazom: cez odkaz sa nezapisuje
    copies = [(os.path.join(kit, "SCHEMA.md"), "wiki/SCHEMA.md")]
    templates = os.path.join(kit, "template", "wiki", "templates")
    copies += [(os.path.join(templates, name), "wiki/templates/" + name)
               for name in sorted(os.listdir(templates)) if name.endswith(".md")]
    for source, rel in copies:
        out = os.path.join(cfg.root, rel)
        if os.path.islink(out):
            os.remove(out)
            links.append(rel)
        write(out, read(source))
    new = version(os.path.join(kit, "tool"))
    notes = ["SCHEMA.md a šablóny stránok prenesené"]
    if links:
        notes.append("%s %s odkaz (symlink); cez odkaz nezapisujem, %s súborom z kitu"
                     % (", ".join(links), "bol" if len(links) == 1 else "boli",
                        "nahradil som ho" if len(links) == 1 else "nahradil som ich"))
    notes.extend(_write_key(cfg.root, "kit_version", _yaml(new)))
    notes.extend(_record_kit(cfg.root, kit, cfg.kit))
    notes.extend(_ensure_ignored(cfg.root, TMP_IGNORE))
    _remove_leftovers(os.path.join(cfg.root, "tools"))      # nástroj 0.1.7 a starší ich pri kopírovaní nemazal
    if cfg.skills:
        notes.extend(install_skills(kit, cfg.root))
    else:
        notes.append("skilly som neinštaloval (`skills: false` vo wiki/wiki.yaml)")
    backups = []
    try:
        hooks.install_own(cfg, backups=backups)
    except (WikiError, OSError) as exc:
        notes.append("hooky sa nepodarilo nasadiť (%s)" % exc)
    if backups:
        notes.append("hook wiki bol lokálne upravený, nahradil som ho; pôvodný je v priečinku hookov ako %s"
                     % ", ".join(backups))
    notes.append("teraz spusti `tools/wiki/wiki build` a `tools/wiki/wiki check`")
    return notes
