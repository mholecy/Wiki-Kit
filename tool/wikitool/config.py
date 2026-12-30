"""Projektová konfigurácia `wiki/wiki.yaml` a hľadanie koreňa projektu."""
import difflib
import functools
import itertools
import os
import re
import stat
import unicodedata
import warnings

import yaml

from .pages import nfc
from .records import strict_load
from .util import WikiError, git, one_line, printable, read, unreadable_reason

DEFAULT_LIMITS = {
    "brief_words": 800,          # horná hranica generovaného brief.md
    "l0_words": 2100,            # SCHEMA.md + CLAUDE.md + brief.md
    "page_words": 1500,          # od tejto dĺžky tému deliť
    "shape_min_words": 300,      # od tejto dĺžky musí mať téma sekciu V skratke
    "work_stale_days": 14,
    "max_files_per_commit": 6,
}
GATE_STATUS = ("open", "closed")
KEYS = ("project", "kit", "kit_version", "repo", "repos", "commit_email", "skills", "org", "gates", "allowed_email_domains",
        "allow_sensitive", "scan_raw", "raw_dirs", "limits", "guard")
RESERVED = ("wiki", "raw", "outbox", "tools")       # priečinky projektu, ktoré nemôžu byť repom tímu
OWN_REPO = "; repo samotného projektu zapíš presne ako `.`"


def _text(value):
    """Text z hodnoty YAML (číslo sa berie ako text), prázdne a zložené hodnoty sú None."""
    if isinstance(value, bool) or value is None or isinstance(value, (list, dict)):
        return None
    text = str(value).strip()
    return text or None


def _list(value):
    return value if isinstance(value, list) else []


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def fold_path(path):
    """Cesta na porovnanie: NFC a bez ohľadu na veľkosť písmen (disk macOS nerozlišuje ani jedno, git áno)."""
    return nfc(path).lower()


def path_inside(rel, folder):
    """Je cesta `rel` vnútri priečinka `folder` (nie priečinok sám)? Porovnáva sa po častiach ako `fold_path`."""
    parts, top = fold_path(rel).rstrip("/").split("/"), fold_path(folder).rstrip("/").split("/")
    return len(parts) > len(top) and parts[:len(top)] == top


def paths_overlap(one, two):
    return fold_path(one).rstrip("/") == fold_path(two).rstrip("/") or path_inside(one, two) or path_inside(two, one)


def _git_dir(folder):
    """Git priečinok, na ktorý ukazuje `.git` v `folder` (priečinok, alebo súbor `gitdir: …`), inak None."""
    path = os.path.join(folder, ".git")
    if os.path.isdir(path):
        return path
    try:
        text = read(path)
    except (OSError, ValueError):
        return None
    return os.path.join(folder, text[len("gitdir:"):].strip()) if text.startswith("gitdir:") else None


class RepoPlace(object):
    """Kde je projekt v git repozitári: `top` je koreň repa, v ktorom sa má git púšťať, `project` cesta projektu v ňom
    (prázdna, keď je projekt koreňom repa) a `problem` dôvod, prečo sa miesto zistiť nedalo, inak None.

    Projekt v podpriečinku väčšieho repa git v hooku poznať nemusí: s GIT_DIR (linkovaný worktree, oddelený git
    priečinok) berie za koreň priečinok, v ktorom ho spustíš, a vypíše cesty od skutočného koreňa; každá by vypadla
    z rozsahu skenu. Koreň je potom priečinok nad projektom, ktorého `.git` je práve GIT_DIR. Keď taký nie je
    (`--git-dir` a `--work-tree`), je to ten, pod ktorým súbory z indexu naozaj ležia. Z názvov sa nič neháda: v repe
    `a` môžu byť projekty `b/` aj `a/b/`."""
    # Otázka z iného priečinka: porovnaj aj inode, never monitoru súborov a súbor vynechaný v sparse checkout neber ako
    # prítomný, keď tu náhodou leží iný s rovnakým názvom.
    ASK = ["-c", "core.checkStat=default", "-c", "core.fsmonitor=false", "-c", "sparse.expectFilesOutsideOfPatterns=true"]
    ADVICE = ("v hooku pred `cd` do projektu pridaj riadok "
              "`export GIT_DIR=\"$(git rev-parse --absolute-git-dir)\" GIT_WORK_TREE=\"$PWD\"`")

    def __init__(self, root):
        root = os.path.realpath(root)
        self.top, self.project, self.problem = root, "", None
        if os.path.lexists(os.path.join(root, ".git")):     # bežný projekt sa gitu na nič nepýta
            return
        parts = root.split(os.sep)
        tops = [os.sep.join(parts[:count]) or os.sep for count in range(len(parts), 0, -1)]     # od projektu nahor
        active = os.environ.get("GIT_DIR")
        for top in tops[1:] if active else ():
            found = _git_dir(top)
            if found and os.path.realpath(found) == os.path.realpath(os.path.join(top, active)):
                return self._set(root, top)
        prefix = git(["rev-parse", "--show-prefix"], root, check=False)
        if prefix.returncode == 0 and prefix.stdout.strip("\n"):
            return self._set(root, tops[prefix.stdout.count("/")])
        if active and len(tops) > 1:
            # Koreň, ktorý git pozná sám (`core.worktree`, absolútny GIT_WORK_TREE), nezávisí od toho, odkiaľ sa pýtaš.
            known = git(["rev-parse", "--show-toplevel"], tops[1], check=False)
            if known.returncode != 0 or os.path.realpath(known.stdout.rstrip("\n")) != root:
                self._by_files(root, tops)

    def _by_files(self, root, tops):
        """Koreň je jediný priečinok, od ktorého git aspoň jeden súbor z indexu pozná ako nezmenený. Index si pamätá
        číslo súboru na disku (inode) aj časy a commit ich pred hookom obnoví, preto kópia s rovnakým názvom a obsahom
        nevyhrá. Relatívny GIT_DIR a GIT_INDEX_FILE platia od koreňa, z iných priečinkov git repo či index nenájde."""
        fits, seen, tracked, error = [], {}, False, ""
        for top in tops:
            index = git(self.ASK + ["ls-files", "-s", "-v", "-z"], top, check=False)
            entries = [entry.partition("\t") for entry in index.stdout.split("\0") if entry]
            # `H 100…`, `H 120…`: súbor alebo symlink, ktorý git naozaj porovnáva; nie submodul, súbor vynechaný v sparse
            # checkout ani s `--assume-unchanged`
            paths = set(path for info, _tab, path in entries if info.startswith(("H 100", "H 120")))
            changed = git(self.ASK + ["diff-files", "--name-only", "-z", "--ignore-submodules=all"], top,
                          check=False) if paths else index
            if index.returncode != 0 or changed.returncode != 0:
                error = error or " ".join((index.stderr or changed.stderr).split()) or "git zlyhal"
                continue
            seen[top] = paths
            tracked = tracked or bool(entries)
            if paths - set(changed.stdout.split("\0")):
                fits.append(top)
        if len(fits) == 1 and not self._moved(root, fits[0], seen) or not tracked and len(seen) == 1:
            self._set(root, (fits or list(seen))[0])
        elif not seen:
            self.problem = "%s; %s" % (error, self.ADVICE)
        elif tracked or not os.path.isabs(os.environ.get("GIT_INDEX_FILE") or os.sep):
            self.problem = "koreň repa, v ktorom je projekt, sa nedá zistiť; " + self.ADVICE

    @staticmethod
    def _moved(root, fit, seen):
        """Je v indexe súbor projektu, ktorý od iného priečinka na disku je, ale od `fit` nie? Potom je nezmenený súbor
        vo `fit` len presunutý (`mv` mu inode nechá) a za koreň sa vziať nesmie."""
        for top, paths in seen.items():
            if top != fit:
                inside = fold_path(os.path.relpath(root, top).replace(os.sep, "/")) + "/"
                if any(fold_path(path).startswith(inside) and os.path.lexists(os.path.join(top, path))
                       and not os.path.lexists(os.path.join(fit, path)) for path in paths):
                    return True
        return False

    def _set(self, root, top):
        self.top, self.project = top, "" if top == root else os.path.relpath(root, top).replace(os.sep, "/")

    def own(self, path):
        """Cesta z gitu (od koreňa repa) ako cesta od koreňa projektu, alebo None, keď do projektu nepatrí. Priečinok
        projektu môže mať git zapísaný inak než disk."""
        if not self.project:
            return path
        return path.split("/", self.project.count("/") + 1)[-1] if path_inside(path, self.project) else None


def _shown(value):
    """Hodnota z wiki.yaml do hlášky: ako v súbore (`null`, `2026-01-02`), riadiace znaky ako `\\x00`."""
    if isinstance(value, str):
        return "`%s`" % (printable(value) if value.strip() else '""')
    return "`null`" if value is None else "`%s`" % (str(value).lower() if isinstance(value, bool) else value)


def repo_problem(repo, key="repo"):
    """Prečo `repo` (alebo položka zoznamu `repos`) nie je priečinok vnútri projektu (veta), alebo None."""
    if not isinstance(repo, str) or not repo.strip() or any(c in repo for c in "\\\n\r") or os.path.isabs(repo) \
            or ".." in repo.split("/") or os.path.normpath(repo) == "." \
            or key != "repo" and (not one_line(repo) or clean_repo(repo) != clean_repo(repo).strip()):
        if key != "repo":
            return "`%s`: %s nie je priečinok vnútri projektu (bez `..`, nie absolútna cesta)%s" % (
                key, _shown(repo), OWN_REPO)
        return "`repo` musí byť priečinok vnútri projektu (bez `..`, nie absolútna cesta), alebo null"
    parts = os.path.normpath(repo).replace(os.sep, "/").lower().split("/")
    if parts[0] in RESERVED and (parts[0] != "tools" or parts[1:2] in ([], ["wiki"])):
        return ("`%s: %s` je priečinok samotnej wiki; repo tímu patrí do vlastného priečinka (nie %s)%s"
                % (key, repo, ", ".join("`%s/`" % name for name in RESERVED), OWN_REPO if key != "repo" else ""))
    return None


def _path(root, value):
    """Cesta z wiki.yaml: absolútna, od `~`, alebo relatívna ku koreňu projektu (nie k aktuálnemu priečinku)."""
    return os.path.normpath(os.path.join(root, os.path.expanduser(value))) if value else None


def domain_problem(value):
    """Prečo položka `allowed_email_domains` nikdy nič nepovolí (veta), alebo None."""
    text = value.strip()
    bare = text.lstrip("*@.")
    if "@" in bare or not bare:
        return "`allowed_email_domains`: `%s` nie je doména; celú adresu daj do `allow_sensitive`" % value
    if bare != value:
        return "`allowed_email_domains`: namiesto `%s` napíš `%s` (subdomény platia tiež)" % (value, bare)
    return None


def clean_repo(repo):
    """`./app/` → `app`: jeden tvar cesty pre celý nástroj (odkazy, .gitignore, drift)."""
    return os.path.normpath(repo).replace(os.sep, "/")


def _repos(value, repo):
    """(vyčistené platné položky `repos`, vety o chybách); za jednu zlú položku je jedna veta."""
    if value is None:
        return [], []
    if not isinstance(value, list):
        return [], ["`repos` musí byť zoznam priečinkov, napr. `repos: [\".\", sluzba]`"]
    out, problems = [], []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            problems.append("`repos`: položka %s nie je neprázdny text; napíš priečinok, alebo `.`" % _shown(item))
            continue
        item = item.strip()
        problem = repo_problem(item, "repos") if item != "." else None
        item = clean_repo(item)
        if problem:
            problems.append(problem)
        elif repo and fold_path(item) == fold_path(repo):
            problems.append("`repos`: `%s` je už v `repo`; sem patria len ďalšie repozitáre" % item)
        elif fold_path(item) in [fold_path(known) for known in out]:
            problems.append("`repos`: `%s` je uvedené dvakrát" % item)
        else:
            out.append(item)
    return out, problems


def _folder_problem(root, rel):
    """Prečo `rel` pod koreňom projektu nie je obyčajný priečinok (koniec vety), alebo None."""
    path, mode = root, 0
    for part in rel.split("/"):
        path = os.path.join(path, part)
        try:
            mode = os.lstat(path).st_mode
        except (FileNotFoundError, NotADirectoryError):
            return "neexistuje; ak priečinok zanikol, odstráň ho z `raw_dirs`"
        except (OSError, ValueError) as exc:
            return "sa nedá prečítať (%s)" % (getattr(exc, "strerror", None) or exc)
        if stat.S_ISLNK(mode):
            return "vedie cez symlink; napíš skutočný priečinok v projekte"
    return None if stat.S_ISDIR(mode) else "nie je priečinok"


def _raw_dirs(root, value, repos):
    """(vyčistené platné priečinky z `raw_dirs`, vety o chybách); za jednu zlú položku je jedna veta."""
    if value is None:
        return [], []
    if not isinstance(value, list):
        return [], ["`raw_dirs` musí byť zoznam priečinkov, napr. `raw_dirs: [docs/zmluvy]`; dovtedy sa v nich nič "
                    "nekontroluje"]
    out, problems = [], []
    for item in value:
        rel = item.strip().rstrip("/") if one_line(item) else ""
        if "\\" in rel or any(not part or part.startswith(".") for part in rel.split("/")):
            problems.append("`raw_dirs`: %s nie je priečinok vnútri projektu (bez `.`, `..`, skrytých priečinkov, `\\` "
                            "a riadiacich znakov, nie absolútna cesta)" % _shown(item))
            continue
        taken = [top for top in ("raw", "wiki", "outbox", "tools/wiki") + tuple(repos) if paths_overlap(rel, top)]
        known = [other for other in out if paths_overlap(rel, other)]
        why = _folder_problem(root, rel) if not taken and not known else None
        if taken:
            problems.append("`raw_dirs`: `%s` sa prekrýva s `%s/`; originály patria do vlastného priečinka"
                            % (rel, taken[0]))
        elif known:
            problems.append("`raw_dirs`: `%s` sa prekrýva s položkou `%s`; nechaj len jednu" % (rel, known[0]))
        elif why:
            problems.append("`raw_dirs`: `%s` %s" % (rel, why))
        else:
            out.append(rel)
    return out, problems


_POSIX = {
    "alpha": str.isalpha, "alnum": str.isalnum, "upper": str.isupper, "lower": str.islower, "space": str.isspace,
    "digit": "0123456789".__contains__, "xdigit": "0123456789abcdefABCDEF".__contains__, "blank": " \t".__contains__,
    "cntrl": lambda c: unicodedata.category(c) == "Cc", "print": str.isprintable,
    "graph": lambda c: c.isprintable() and c != " ", "punct": lambda c: unicodedata.category(c)[0] in "PS"}
_CLASS = r"\[:[^\]]*:\]"      # `[:space:]`
_BRACKET = re.compile(r"\\.|(\[\^?)(\]?(?:%s|[^\]])*)\]" % _CLASS)      # hranatá zátvorka, nie `\[`
# znak, trieda, rozsah alebo `a-z-[:x:]`; `[:` bez konca je tiež trieda (neuzavretá)
_BRACKET_ITEM = re.compile(r"(C|.)(?:-(C|.)(?:-(?=(C)))?)?".replace("C", _CLASS + r"|\[:"))


@functools.lru_cache(maxsize=None)
def _posix_ranges(name):
    """Znaky triedy ako rozsahy do hranatej zátvorky regexu (po U+1FFFF, teda aj s emoji)."""
    codes = [n for n in range(0x20000) if not 0xd800 <= n < 0xe000 and _POSIX[name](chr(n))]
    out = []
    for _key, group in itertools.groupby(enumerate(codes), lambda pair: pair[1] - pair[0]):
        run = [code for _pos, code in group]
        out.append("\\U%08x-\\U%08x" % (run[0], run[-1]))
    return "".join(out)


def python_pattern(pattern):
    """Vzor pre grep (ERE) ako vzor pre `re`. Triedy ako `[:space:]` Python nepozná a vzor s nimi by potichu nikdy
    neplatil; spätná lomka je v hranatej zátvorke obyčajný znak. Vzor, ktorý grep odmietne alebo ho rôzne grepy či
    `re` čítajú inak, je `re.error`: neznáma či neuzavretá trieda, trieda ako kraj rozsahu (`[[:space:]-z]`), trieda
    mimo zátvorky (`a[:space:]b`) a lomka ako v Pythone (`[\\s]`, `[^\\]]`)."""
    def item(match):
        parts = [part for part in match.groups() if part]
        classes = [part for part in parts if part.startswith("[:")]
        if not classes:
            return "-".join(re.escape(part) for part in parts)
        if len(parts) > 1:
            raise re.error("trieda %s nemôže byť kraj rozsahu, pomlčku daj na koniec zátvorky" % classes[0])
        if classes[0][2:-2] not in _POSIX:
            raise re.error("neznáma alebo neuzavretá trieda %s" % classes[0])
        return _posix_ranges(classes[0][2:-2])

    def bracket(match):
        opening, body = match.groups()
        if opening is None:
            return match.group(0)
        if opening == "[" and re.match(r":\w+:\Z", body):
            raise re.error("triedu daj do hranatej zátvorky: `[[%s]]`" % body)
        if re.search(r"\\([A-Za-z0-9-]|\Z)", body.replace(r"\\", "")):
            raise re.error(r"spätná lomka je v hranatej zátvorke obyčajný znak: namiesto `[\s]` napíš `[[:space:]]`, "
                           r"namiesto `[\w]` `[[:alnum:]_]`, zátvorku `]` daj na začiatok (`[]x]`), "
                           r"pomlčku na koniec, lomku zdvoj")
        return opening + _BRACKET_ITEM.sub(item, body) + "]"
    return _BRACKET.sub(bracket, pattern)


GUARD_KEYS = ("email", "block", "warn", "trailers")


def guard_problems(guard):
    """Chyby v mape `guard` (zoznam viet). Vzory sa skúsia preložiť Python `re`: grep (ERE) je iný
    dialekt, takže je to len hrubá kontrola; vzor, ktorý odmietne až grep, zastaví hook sám. `trailers` používa aj
    hook wiki cez `python_pattern`, preto sa skúšajú v tej podobe."""
    out = ["neznámy kľúč `guard.%s`" % key for key in guard if key not in GUARD_KEYS]
    for key in GUARD_KEYS[1:]:
        value = guard.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
            out.append("`guard.%s` musí byť zoznam regexov (textov)" % key)
            continue
        for pattern in value:
            if not pattern.strip() or "\n" in pattern or "\r" in pattern:
                out.append("`guard.%s`: vzor nesmie byť prázdny ani mať nový riadok: %r" % (key, pattern))
                continue
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")     # `[[:alnum:]]` je ERE; Python ho prijme s varovaním
                    re.compile(python_pattern(pattern) if key == "trailers" else pattern)
            except re.error as exc:
                out.append("`guard.%s`: vzor `%s` nie je platný regex (%s)" % (key, pattern, exc))
    if guard.get("email") is not None and not isinstance(guard.get("email"), str):
        out.append("`guard.email` musí byť text (e-mail)")
    return out


class Config(object):
    def __init__(self, root, data):
        self.root = root
        self.wiki = os.path.join(root, "wiki")
        self.data = data
        # Hodnoty sa tu čistia, aby zvyšok nástroja nepadal; čo je zle, vypíše problems().
        self.project = _text(data.get("project")) or os.path.basename(root)
        repo = _text(data.get("repo"))
        self.repo = clean_repo(repo) if repo and not repo_problem(repo) else None
        self.repos, self._repos_problems = _repos(data.get("repos"), self.repo)     # ďalšie repozitáre; `.` = projekt
        self.kit = _path(root, _text(data.get("kit")))
        self.gates = []
        for gate in _list(data.get("gates")):
            if isinstance(gate, dict) and _text(gate.get("id")) and _text(gate.get("title")):
                clean = dict(gate, id=_text(gate["id"]), title=_text(gate["title"]))
                if clean.get("status", "open") not in GATE_STATUS:
                    clean["status"] = "open"
                if clean["id"] not in [g["id"] for g in self.gates]:
                    self.gates.append(clean)
        self.allowed_domains = [str(d).lower() for d in _list(data.get("allowed_email_domains"))]
        self.allow_sensitive = [str(v) for v in _list(data.get("allow_sensitive"))]
        self.scan_raw = data.get("scan_raw", True) is not False
        # Priečinky s originálmi zdrojov okrem `raw/`. Ich chyby nie sú v problems(): `check` ich hlási pod vlastným
        # kódom, ktorý baseline neskryje.
        self.raw_dirs, self.raw_dirs_problems = _raw_dirs(
            root, data.get("raw_dirs"), [name for name in [self.repo] + self.repos if name not in (None, ".")])
        self.limits = dict(DEFAULT_LIMITS)
        raw_limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
        for key, value in raw_limits.items():
            if key in DEFAULT_LIMITS and _is_int(value):
                self.limits[key] = value
        self.guard = data.get("guard") if isinstance(data.get("guard"), dict) else {}
        self.commit_email = _text(data.get("commit_email"))
        self.skills = data.get("skills", True) is not False     # skilly z kitu v .claude/skills/
        org = _text(data.get("org")) if isinstance(data.get("org"), str) else None
        self.org = _path(root, org)     # None = bez org vrstvy

    @property
    def gate_ids(self):
        return [g.get("id") for g in self.gates if isinstance(g, dict)]

    def in_raw_dirs(self, rel):
        return any(path_inside(rel, folder) for folder in self.raw_dirs)

    def is_original(self, rel):
        """Patrí cesta (od koreňa projektu) medzi originály zdrojov, teda do `raw/` alebo priečinka z `raw_dirs`?
        Aj `Raw/…`: tak môže priečinok zapísať git."""
        return path_inside(rel, "raw") or self.in_raw_dirs(rel)

    def problems(self):
        """Chyby v samotnom wiki.yaml (zoznam viet)."""
        out = []
        for key in self.data:
            if key not in KEYS:         # preklep by nastavenie potichu vypol
                close = difflib.get_close_matches(str(key), KEYS, 1)
                out.append("neznámy kľúč `%s`%s" % (key, "; mal si na mysli `%s`?" % close[0] if close else ""))
        if not isinstance(self.data.get("project"), str):
            out.append("chýba `project`")
        seen = set()
        if self.data.get("gates") is not None and not isinstance(self.data.get("gates"), list):
            out.append("`gates` musí byť zoznam")
        for gate in _list(self.data.get("gates")):
            if not isinstance(gate, dict) or not _text(gate.get("id")) or not _text(gate.get("title")):
                out.append("brána musí mať `id` a `title`: %r" % (gate,))
                continue
            ident = _text(gate["id"])
            if ident in seen:
                out.append("brána `%s` je uvedená dvakrát" % ident)
            seen.add(ident)
            if gate.get("status", "open") not in GATE_STATUS:
                out.append("brána `%s`: `status` musí byť open alebo closed" % ident)
        limits = self.data.get("limits")
        if limits is not None and not isinstance(limits, dict):
            out.append("`limits` musí byť mapa")
        for key, value in (limits if isinstance(limits, dict) else {}).items():
            if key not in DEFAULT_LIMITS:
                out.append("neznámy limit `%s`" % key)
            elif not _is_int(value):
                out.append("limit `%s` musí byť číslo" % key)
        for key in ("allowed_email_domains", "allow_sensitive"):
            if self.data.get(key) is not None and not isinstance(self.data.get(key), list):
                out.append("`%s` musí byť zoznam" % key)
            for value in _list(self.data.get(key)):
                if not isinstance(value, str) or not value.strip():
                    out.append("`%s`: `%s` nie je text; daj hodnotu do úvodzoviek (YAML by číslo či dátum zmenil)"
                               % (key, value))
                elif key == "allowed_email_domains" and domain_problem(value):
                    out.append(domain_problem(value))
        if self.data.get("commit_email") is not None and not isinstance(self.data["commit_email"], str):
            out.append("`commit_email` musí byť text (e-mail autora commitov) alebo null")
        if "skills" in self.data and not isinstance(self.data.get("skills"), bool):
            out.append("`skills` musí byť true alebo false")
        if self.data.get("org") is not None and not (isinstance(self.data.get("org"), str)
                                                     and self.data["org"].strip()):
            out.append("`org` musí byť cesta k org vrstve (absolútna alebo relatívna ku koreňu projektu) alebo null")
        if self.data.get("guard") is not None and not isinstance(self.data.get("guard"), dict):
            out.append("`guard` musí byť mapa")
        out.extend(guard_problems(self.guard))
        repo = self.data.get("repo")
        if repo is not None and str(repo).strip() and (isinstance(repo, (bool, list, dict))
                                                       or repo_problem(str(repo).strip())):
            out.append(repo_problem(repo.strip() if isinstance(repo, str) else None) or repo_problem(None))
        return out + self._repos_problems


def find_root(start=None):
    path = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isfile(os.path.join(path, "wiki", "wiki.yaml")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            raise WikiError("nenašiel som `wiki/wiki.yaml` v tomto priečinku ani vyššie; "
                            "spusti príkaz v projekte alebo zadaj --root")
        path = parent


def load(root=None):
    root = os.path.abspath(root) if root else find_root()
    path = os.path.join(root, "wiki", "wiki.yaml")
    if not os.path.isfile(path):
        raise WikiError("chýba %s" % path)
    try:
        text = read(path)
    except (OSError, ValueError) as exc:        # právo, chyba disku, nie UTF-8
        raise WikiError("wiki/wiki.yaml: %s" % unreadable_reason(exc)) from None
    try:
        data = strict_load(text) or {}      # dvakrát uvedený kľúč by inak prvú hodnotu ticho zahodil
    except (yaml.YAMLError, ValueError) as exc:
        raise WikiError("wiki/wiki.yaml sa nedá prečítať: %s" % " ".join(str(exc).split())) from None
    if not isinstance(data, dict):
        raise WikiError("wiki/wiki.yaml musí byť mapa")
    return Config(root, data)
