"""Spoločné pomôcky: súbory, slová, git, nálezy."""
import io
import os
import re
import stat
import subprocess


class WikiError(Exception):
    """Chyba, ktorú má používateľ vidieť ako jednu vetu, bez tracebacku. Príkaz skončí kódom `code`."""
    code = 2


class Refused(WikiError):
    """Príkaz odmietol pokračovať alebo zápis nedokončil: jedna veta, kód 1."""
    code = 1


def version_key(text):
    """`0.1.10` → (0, 1, 10) na porovnanie; neznáma verzia (`?`, prázdna) → None."""
    parts = (text or "").strip().split(".")
    if not all(part.isdecimal() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def read(path):
    """Text súboru v UTF-8; BOM na začiatku (Windows editory) zahodí, inak by z prvého riadku
    hlavičky registra či stránky urobil obyčajný text."""
    with io.open(path, encoding="utf-8-sig") as fh:
        return fh.read()


def decode_text(data):
    """Bajty (obsah z gitu) ako text rovnako, ako ich zo súboru číta `read`."""
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig").read()


# Riadiace znaky, oddeľovače U+2028 a U+2029, ktoré tiež lámu riadok, a náhradné znaky, ktoré sa nedajú zapísať.
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")


def one_line(value):
    """Je hodnota z YAML neprázdny text v jednom riadku bez riadiacich znakov (okrajové medzery nevadia)?

    Pevná medzera, diakritika a spojky v emoji sú v poriadku."""
    text = value.strip() if isinstance(value, str) else ""
    return bool(text) and not _CONTROL.search(text)


def output_line(text):
    """Jeden riadok výstupu: znaky, ktoré by ho zlomili alebo ovládali terminál, ako `\\x1b`. Neškodné neviditeľné
    znaky (pevná medzera, spojky v emoji) ostanú, inak by boli mená nečitateľné; tie ukáže `printable`."""
    return _CONTROL.sub(lambda match: repr(match.group())[1:-1], text)


def output_text(lines):
    """Výstup príkazu z riadkov; čo je jeden riadok v zozname, ostane jedným aj na obrazovke."""
    return "\n".join(output_line(line) for line in lines)


def printable(text):
    """Text do hlášky: riadiace a neviditeľné znaky ako `\\x00`, inak bez zmeny."""
    return text if text.isprintable() else repr(text)[1:-1]


def plural(count, one, few, many):
    """Číslo a tvar slova za ním: 1 → `one`, 2 až 4 → `few`, 0 a 5+ → `many`.

    Tvar s `%d` určuje, kam číslo patrí (`ďalšie %d chyby`); inak ide pred slovo (`2 chyby`)."""
    form = one if count == 1 else few if 2 <= count <= 4 else many
    return form % count if "%d" in form else "%d %s" % (count, form)


def unreadable_reason(exc):
    """Prečo sa súbor nedal prečítať: právo či chyba súboru (`OSError`), alebo kódovanie (nie je UTF-8)."""
    if isinstance(exc, OSError):
        return "súbor sa nedá prečítať (%s)" % (exc.strerror or exc.__class__.__name__)
    return "súbor sa nedá prečítať ako UTF-8 text (%s)" % exc.__class__.__name__


def write(path, text):
    """Zapíše súbor (UTF-8, bez prekladu koncov riadkov), len ak sa jeho bajty líšia. Vráti True, keď zapisoval.

    Zápis je atómový: nový obsah ide do dočasného súboru v tom istom priečinku a `os.replace` ho vymení
    naraz, takže prerušený zápis nechá celý starý súbor. Symbolický odkaz na mieste `path` sa nahradí
    obyčajným súborom (nikdy sa nepíše cez neho mimo projektu). Existujúci súbor si nechá svoje práva."""
    data = text.encode("utf-8")
    mode = None
    if not os.path.islink(path):        # cez odkaz nečítam ani nepíšem
        try:
            with io.open(path, "rb") as fh:
                if fh.read() == data:
                    return False
                mode = stat.S_IMODE(os.fstat(fh.fileno()).st_mode)
        except FileNotFoundError:
            pass
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    tmp = os.path.join(parent, ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(tmp, flags, 0o666)
    except FileExistsError:             # zvyšok po zabitom procese s tým istým pid
        os.unlink(tmp)
        fd = os.open(tmp, flags, 0o666)
    try:
        try:
            fh = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)                # fdopen deskriptor neprevzal
            raise
        with fh:
            fh.write(data)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


_WORD = re.compile(r"\S+")


def words(text):
    return len(_WORD.findall(text))


def natural_key(value):
    """Poradie, v ktorom je Q-9 pred Q-10 a A3 pred B1. Horný index (`²`) je `isdigit`, ale `int` ho neprečíta."""
    parts = re.split(r"(\d+)", str(value))
    return [(1, int(p), "") if p.isdecimal() else (0, 0, p.lower()) for p in parts if p != ""]


# Príkazy, ktoré nič nemenia a ktorých výsledok nezávisí od globálnej konfigurácie.
# `config` a `var` sem nepatria: bez globálnej konfigurácie by vrátili inú odpoveď.
GIT_READONLY = ("log", "diff", "status", "rev-parse", "cat-file", "ls-files", "show", "merge-base", "ls-tree",
                "diff-files")


def _config_trouble(stderr):
    low = stderr.lower()
    return "config" in low or "not permitted" in low or "permission denied" in low


def git(args, cwd, check=True):
    """Spustí git. Príkazy sú len na čítanie alebo ich volajúci výslovne chce.

    Keď git padne na nečitateľnej globálnej konfigurácii (sandbox), čítanie sa
    zopakuje bez nej. Commit sa takto nikdy nerobí: stratil by e-mail autora.
    Výstup sa číta ako UTF-8 bez ohľadu na locale; bajt, ktorý ním nie je, nahradí znak `\ufffd`.
    """
    def run(env):
        return subprocess.run(["git"] + list(args), cwd=cwd, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8", errors="replace")

    try:
        res = run(None)
    except OSError as exc:
        raise WikiError("git sa nedá spustiť: %s" % exc) from None
    command = list(args)
    while command[:1] == ["-c"]:        # `-c kľúč=hodnota` pred príkazom
        command = command[2:]
    if res.returncode != 0 and command and command[0] in GIT_READONLY and _config_trouble(res.stderr):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        res = run(env)
    if check and res.returncode != 0:
        raise WikiError("git %s zlyhal: %s" % (" ".join(args), res.stderr.strip()))
    return res


class Finding(object):
    """Jeden nález kontroly. `key` neobsahuje číslo riadku, aby baseline prežil úpravy."""

    def __init__(self, level, code, path, msg, line=None, detail=None):
        self.level = level      # "error" | "warning"
        self.code = code
        self.path = path
        self.msg = msg
        self.line = line
        self.detail = detail if detail is not None else msg
        self.local = False      # True = nález sa týka len tejto stránky (režim --changed ho smie skryť)

    @property
    def key(self):
        key = "%s|%s|%s" % (self.code, self.path, self.detail)
        if not re.search("[\0\r\n]", key) and not self.path.startswith("|"):
            return key
        # Riadok v baseline: nový riadok v odkaze či názve súboru by ho rozdelil a nález by sa neskryl nikdy. `||`:
        # tak bežný kľúč nezačína, preto neskryje nález, ktorý má `\n` naozaj napísané ako dva znaky.
        rest = key[len(self.code):].replace("\\", "\\\\")
        for char, shown in (("\0", "\\x00"), ("\r", "\\r"), ("\n", "\\n")):
            rest = rest.replace(char, shown)
        return "%s|%s" % (self.code, rest)

    def render(self):
        where = self.path if self.line is None else "%s:%d" % (self.path, self.line)
        label = "CHYBA" if self.level == "error" else "pozor"
        return output_line("%s [%s] %s: %s" % (label, self.code, where, self.msg))


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def check_email(email, derived=False):
    """E-mail ide do wiki.yaml, CLAUDE.md aj do git config: najprv musí vyzerať ako e-mail."""
    if email and not _EMAIL.fullmatch(email):
        if derived:
            raise WikiError("git config user.email `%s` nie je e-mailová adresa; nastav platný e-mail alebo zadaj "
                            "--email; nič som nezapísal" % email)
        raise WikiError("--email `%s` nie je e-mailová adresa; nič som nezapísal" % email)


def first_commit_hint(target, message):
    """Veta pre prípad, keď git nemá user.email: opakovanie príkazu by priečinok odmietlo (už nie je
    prázdny), preto presný príkaz, ktorý e-mail nastaví a prvý commit dokončí."""
    import shlex
    where = shlex.quote(target)
    return ("git nemá user.email, prvý commit som nerobil; príkaz znova nespúšťaj (priečinok už nie je prázdny), "
            "nastav e-mail a commitni sám:\n    git -C %s config user.email <e-mail> && git -C %s add -A && "
            "git -C %s commit -q -m %s" % (where, where, where, shlex.quote(message)))
