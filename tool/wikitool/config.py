"""Projektová konfigurácia `wiki/wiki.yaml` a hľadanie koreňa projektu."""
import difflib
import functools
import itertools
import os
import re
import unicodedata
import warnings

import yaml

from .records import strict_load
from .util import WikiError, read, unreadable_reason

DEFAULT_LIMITS = {
    "brief_words": 800,          # horná hranica generovaného brief.md
    "l0_words": 2100,            # SCHEMA.md + CLAUDE.md + brief.md
    "page_words": 1500,          # od tejto dĺžky tému deliť
    "shape_min_words": 300,      # od tejto dĺžky musí mať téma sekciu V skratke
    "work_stale_days": 14,
    "max_files_per_commit": 6,
}
GATE_STATUS = ("open", "closed")
KEYS = ("project", "kit", "kit_version", "repo", "commit_email", "skills", "org", "gates", "allowed_email_domains",
        "allow_sensitive", "scan_raw", "limits", "guard")
RESERVED = ("wiki", "raw", "outbox", "tools")       # priečinky projektu, ktoré nemôžu byť repom tímu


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


def repo_problem(repo):
    """Prečo `repo` nie je priečinok vnútri projektu (veta), alebo None."""
    if not isinstance(repo, str) or not repo.strip() or any(c in repo for c in "\\\n\r") or os.path.isabs(repo) \
            or ".." in repo.split("/") or os.path.normpath(repo) == ".":
        return "`repo` musí byť priečinok vnútri projektu (bez `..`, nie absolútna cesta), alebo null"
    parts = os.path.normpath(repo).replace(os.sep, "/").lower().split("/")
    if parts[0] in RESERVED and (parts[0] != "tools" or parts[1:2] in ([], ["wiki"])):
        return ("`repo: %s` je priečinok samotnej wiki; repo tímu patrí do vlastného priečinka (nie %s)"
                % (repo, ", ".join("`%s/`" % name for name in RESERVED)))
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
        return out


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
