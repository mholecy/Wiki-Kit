"""Hooky: vlastné hooky wiki (commit-msg, pre-commit) a stráž vnoreného repa."""
import hashlib
import os
import re
import shlex
import shutil
import stat

from . import config
from .util import WikiError, git, write

COMMIT_TYPES = ("ingest", "decision", "update", "query", "lint", "work", "kit")
BODY_REQUIRED = ("ingest", "decision")
DEFAULT_TRAILERS = [
    r"Co-Authored-By:.*(Claude|Anthropic|GPT|Copilot|Gemini|Codex)",
    r"Generated with",
    r"noreply@anthropic\.com",
]
MARKER = "wiki-guard"
# 3: chybný vzor (grep s kódom > 1) hook zastaví; riadky `++ …` sa kontrolujú
# 4: pre-push kontroluje obsah, názvy súborov a značky len v odchádzajúcich commitoch; pre-commit aj názvy, binárne
#    súbory a merge; správa po značke scissors sa neráta
GUARD_VERSION = 4
OWN_MARKER = "wiki-hook"


def _check_guard(cfg):
    """Chybné `guard` vo wiki.yaml: radšej odmietnuť, než stráž zostaviť zo zlých vzorov."""
    raw = cfg.data.get("guard")
    problems = (["`guard` musí byť mapa"] if raw is not None and not isinstance(raw, dict)
                else config.guard_problems(cfg.guard))
    if problems:
        raise WikiError("`guard` vo wiki/wiki.yaml má chybu, stráž som nezostavil: %s" % "; ".join(problems))


def trailers(cfg):
    """Vzory AI atribúcie; `trailers: []` ich vypne, chýbajúci kľúč = predvolené."""
    _check_guard(cfg)
    value = cfg.guard.get("trailers")
    return list(DEFAULT_TRAILERS if value is None else value)


NOT_CHECKED = object()
# Riadok, od ktorého git pri `commit -v` správu odreže (pod ním je diff); znak komentára môže byť iný než `#`.
SCISSORS = re.compile(r"(?m)^\S+ -{24} >8 -{24}$")


def check_commit_message(cfg, text, author_email=NOT_CHECKED):
    """Vráti zoznam viet, prečo správa nevyhovuje (prázdny = v poriadku).

    `author_email=None` znamená, že sa autora nepodarilo zistiť; to je chyba, nie súhlas.
    Text od značky scissors sa neráta. Riadky s `#` git väčšinou zahodí, ale pri `commit -m` ostanú,
    preto sa v nich hľadá aspoň AI atribúcia.
    """
    cut = SCISSORS.search(text)
    text = text[:cut.start()] if cut else text
    lines = [line for line in text.split("\n") if not line.startswith("#")]
    while lines and not lines[-1].strip():
        lines.pop()
    problems = []
    subject = lines[0].strip() if lines else ""
    match = re.match(r"^(%s): \S" % "|".join(COMMIT_TYPES), subject)
    if not match:
        problems.append("predmet musí mať tvar `<typ>: text`, typ je jeden z: %s" % ", ".join(COMMIT_TYPES))
    else:
        kind = match.group(1)
        bullets = [line for line in lines[1:] if re.match(r"^\s*[-*]\s+\S", line)]
        if kind in BODY_REQUIRED and len(bullets) < 2:
            problems.append("commit typu `%s` musí mať telo s aspoň dvoma odrážkami: čo sa zmenilo, ktoré ID, prečo"
                            % kind)
    searched = text[:-1] if text.endswith("\n") else text
    for pattern in trailers(cfg):
        # po riadkoch ako grep v stráži: `^` a `$` platia pre riadok, `[[:space:]]` neprejde na ďalší
        regex = re.compile(config.python_pattern(pattern), re.I)
        if any(regex.search(line) for line in searched.split("\n")):
            problems.append("správa obsahuje AI atribúciu (%s); odstráň ju" % pattern)
    if cfg.commit_email and author_email is not NOT_CHECKED:
        if not author_email:
            problems.append("neviem zistiť autora commitu (git var GIT_AUTHOR_IDENT zlyhal), má byť `%s`"
                            % cfg.commit_email)
        elif author_email != cfg.commit_email:
            problems.append("autor je `%s`, má byť `%s` (git config user.email)" % (author_email, cfg.commit_email))
    return problems


def author_email(cfg):
    res = git(["var", "GIT_AUTHOR_IDENT"], cfg.root, check=False)
    if res.returncode != 0:
        return None
    match = re.search(r"<([^>]*)>", res.stdout or "")
    return match.group(1) if match else None


def inside(path, folder):
    """Je `path` (po rozvinutí odkazov) v priečinku `folder`, alebo je to on sám?"""
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _hooks_dir(repo):
    """Priečinok hookov repozitára, ktorého koreňom je `repo` (aj worktree); inak chyba.

    `git rev-parse` v podpriečinku či v obyčajnom priečinku projektu nájde repo vyššie: hooky by išli doň."""
    if not os.path.isdir(repo):
        raise WikiError("%s neexistuje alebo nie je priečinok" % repo)
    res = git(["config", "core.hooksPath"], repo, check=False)
    if res.returncode not in (0, 1):      # 1 = kľúč nie je nastavený; všetko ostatné je chyba čítania
        raise WikiError("konfigurácia gitu sa nedá prečítať (%s); neviem overiť `core.hooksPath`, hooky som "
                        "nenasadil. Spusti príkaz tam, kde git funguje (mimo sandboxu)."
                        % (" ".join(res.stderr.split()) or "git config zlyhal"))
    if res.stdout.strip():
        raise WikiError("repozitár %s má nastavené `core.hooksPath`; hooky by šli do spoločného priečinka, "
                        "nasadenie som zastavil" % repo)
    res = git(["rev-parse", "--git-path", "hooks"], repo, check=False)
    if res.returncode != 0:
        raise WikiError("%s nie je git repozitár" % repo)
    path = res.stdout.rstrip("\r\n")
    path = path if os.path.isabs(path) else os.path.join(repo, path)
    top = git(["rev-parse", "--show-toplevel"], repo, check=False).stdout.rstrip("\r\n")
    if not top or not os.path.samefile(top, repo):
        raise WikiError("%s nie je koreň vlastného git repozitára (%s); hooky by strážili iný repozitár, preto s ním "
                        "nepracujem; zadaj koreň klonu" % (repo, "patrí do %s" % top if top else "nemá pracovný strom"))
    if os.path.islink(path):
        common = git(["rev-parse", "--git-common-dir"], repo).stdout.rstrip("\r\n")
        if not inside(path, os.path.join(repo, common)):
            raise WikiError("priečinok hookov %s je odkaz (symlink) mimo repozitára (%s); hooky by šli do spoločného "
                            "priečinka, nasadenie som zastavil" % (path, os.path.realpath(path)))
    return path


class HookWriteError(WikiError):
    """Do priečinka hookov sa nedá zapísať (napr. ho chráni sandbox agenta)."""

    def __init__(self, folder, exc):
        self.folder = folder
        self.reason = getattr(exc, "strerror", None) or str(exc)
        WikiError.__init__(self, "hooky sa nedali zapísať do %s (%s)" % (folder, self.reason))


def free_backup(path):
    """`<súbor>.orig`, a keď už existuje, `<súbor>.orig.2`, … Doterajšia záloha sa neprepíše."""
    candidate, number = path + ".orig", 1
    while os.path.lexists(candidate):        # aj rozbitý odkaz je obsadené meno
        number += 1
        candidate = "%s.orig.%d" % (path, number)
    return candidate


def _install(folder, name, text, marker, force, known=None, backups=None):
    """Zapíše hook; vráti True, keď sa zmenil. `known(bajty)`: dodal doterajší obsah kit? Ak nie, pred výmenou sa
    odloží ako `<hook>.orig` a meno zálohy sa pridá do `backups`."""
    path = os.path.join(folder, name)
    try:
        if os.path.islink(path):        # cez odkaz sa nezapisuje: viedol by do súboru mimo priečinka hookov
            if not force:
                raise WikiError("%s je odkaz (symlink), nie hook od tohto nástroja; cez odkaz nezapisujem; pozri ho "
                                "a prípadne použi --force (odkaz nahradí súborom)" % path)
            os.remove(path)
        elif os.path.isfile(path) and not force and marker.encode("utf-8") not in _bytes(path):
            raise WikiError("%s už existuje a nie je od tohto nástroja; pozri ho a prípadne použi --force" % path)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        if known is not None and os.path.isfile(path) and not known(_bytes(path)):
            backup = free_backup(path)
            shutil.copy2(path, backup)
            backups.append(os.path.basename(backup))
        changed = write(path, text)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError as exc:
        raise HookWriteError(folder, exc) from None
    return changed


def _bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


OWN_HOOKS = {
    "commit-msg": "#!/bin/sh\n# %s: kontrola správy commitu\n"
                  "exec \"$(git rev-parse --show-toplevel)/tools/wiki/wiki\" hook commit-msg \"$1\"\n" % OWN_MARKER,
    "pre-commit": "#!/bin/sh\n# %s: wiki check pred commitom\n"
                  "exec \"$(git rev-parse --show-toplevel)/tools/wiki/wiki\" check --staged --quiet\n" % OWN_MARKER,
}


# Texty vlastných hookov zo starších verzií kitu: pri upgrade sa nahradia bez zálohy. Od 0.1.0 sa nezmenili;
# kto zmení OWN_HOOKS, pridá sem doterajší text.
OLD_OWN_HOOKS = ()


def install_own(cfg, force=False, backups=None):
    """Nasadí hooky wiki a vráti mená zmenených. Obsah, ktorý nie je z kitu (lokálna úprava, s `force` aj cudzí
    hook), najprv odloží vedľa ako `<hook>.orig`; meno zálohy je vo výpise aj v zozname `backups`."""
    folder = _hooks_dir(cfg.root)
    out = []
    for name, text in sorted(OWN_HOOKS.items()):
        saved = []
        texts = [known.encode("utf-8") for known in (text,) + OLD_OWN_HOOKS]
        if _install(folder, name, text, OWN_MARKER, force, texts.__contains__, saved):
            out.append("%s (pôvodný som odložil ako %s)" % (name, saved[0]) if saved else name)
        if backups is not None:
            backups.extend(saved)
    return out


def _q(text):
    return "'" + text.replace("'", "'\\''") + "'"


def _grep_args(patterns):
    return " ".join("-e %s" % _q(p) for p in patterns)


# Prílohy a prepisy, aké bývajú v raw/ a outbox/. Obrázky a zdrojový kód tu nie sú: repo tímu môže mať vlastné raw/.
_TEXTS = ("md", "txt", "eml", "pdf", "docx", "xlsx", "pptx")
_DATA = ("csv", "html", "json")         # vlastné `raw/schema.json` môže mať aj repo tímu: len s dátumom v názve
_FILES = _TEXTS + ("vtt", "srt") + _DATA


def _any_case(word):
    """ERE pre slovo bez ohľadu na veľkosť písmen (`grep -i` by zmenil aj ostatné vzory)."""
    return "".join("[%s%s]" % (c.upper(), c) if c.isalpha() else c for c in word)


def guard_config(cfg):
    _check_guard(cfg)
    envelope = re.escape(os.path.basename(cfg.root))
    block = cfg.guard.get("block")
    names = block
    if block is None:
        # `../CLAUDE.md` sem nepatrí: repo môže mať vlastný CLAUDE.md a odkaz naň z podpriečinka je v poriadku.
        block = [r"\.\./(wiki|raw|outbox)/",
                 r"(^|[^[:alnum:]_.-])%s/(wiki|raw|outbox)/" % envelope,
                 r"(^|[^[:alnum:]_.-])%s/CLAUDE\.md" % envelope,
                 r"(^|[^[:alnum:]_./-])wiki/(records|topics|decisions|sources|work|checks|views|archive|templates)/",
                 r"(^|[^[:alnum:]_./-])wiki/(brief|catalog|SCHEMA)\.md",
                 r"(^|[^[:alnum:]_./-])(raw|outbox)/[^ ]+\.(%s)" % "|".join(_TEXTS),
                 # snímka s medzerou v názve: podľa dátumu, inak by vzor zlepil `raw/` s koncom inej vety
                 r"(^|[^[:alnum:]_./-])(raw|outbox)/[0-9]{4}-[0-9]{2}-[0-9]{2}-.*\.(%s)" % "|".join(_FILES)]
        # Názov súboru je celá cesta: medzery sa dajú pripustiť a prípona sa hľadá na konci.
        folder = r"(^|[^[:alnum:]_./-])(%s)/" % "|".join(map(_any_case, ("raw", "outbox")))
        names = block + [folder + r"%s.*\.(%s)$" % (start, "|".join(map(_any_case, kinds))) for start, kinds in (
            ("", [kind for kind in _FILES if kind not in _DATA]), ("[0-9]{4}-[0-9]{2}-[0-9]{2}-", _DATA))]
    warn = cfg.guard.get("warn")
    if warn is None:
        warn = [r"\.\./", r"wiki/"]
    return {"email": cfg.guard.get("email") or cfg.commit_email or "", "block": list(block), "names": list(names),
            "warn": list(warn), "trailers": trailers(cfg)}


def _grep(var, source, flags, patterns, key, what, indent=""):
    """`var=$(source | grep …)` a kontrola kódu grepu: 1 = bez nálezu, viac = chybný vzor, hook zastaví.

    Kód sa nesmie stratiť (`|| true`): chybný vzor by inak stráž potichu vypol. `-a`: text s bajtom mimo
    UTF-8 by grep inak označil za binárny a riadky by nevypísal."""
    return ("{i}{var}=$({source} | grep -a {flags} {args}); rc=$?\n"
            "{i}if [ \"$rc\" -gt 1 ]; then\n"
            "{i}  echo \"guard: chybný vzor v {key} (grep skončil kódom $rc); {what} som zastavil, oprav guard "
            "vo wiki.yaml a nasaď stráž znova\" >&2; exit 1\n"
            "{i}fi\n").format(i=indent, var=var, source=source, flags=flags, args=_grep_args(patterns), key=key,
                              what=what)


# Spoločné funkcie pre-commit a pre-push. Každý skript si pred nimi definuje `src <druh>`, ktorá vypíše výstup gitu:
#   lines  diffy bez kontextu, aj zo súborov, ktoré git berie ako binárne; pred každým riadok značky
#          `\001<id> <rodič>…`, pri merge jeden diff na rodiča
#   soft   to isté bez binárnych súborov (upozornenia)
#   names  názvy pridaných súborov oddelené NUL, s rovnakými riadkami značky
#   text   správy commitov, pred každou riadok značky
#   tag    objekt anotovanej značky
# O zastavení rozhoduje výstup grepu (`found`), nikdy nie výpis nálezov: ten sa číta z gitu druhý raz a môže zlyhať.
# `stream` z toho urobí riadky pre grep a na koniec dá `\001`, ale len keď git aj všetko za ním dobehlo. Grep ho
# hľadá spolu so vzormi, takže `whole` spozná neúplný výstup, aj keď sa kód gitu v rúre stratí.
# Pri merge platí riadok, ktorý je pridaný oproti všetkým rodičom: rovnaký súbor aj číslo riadku v každom diffe.
# `clean`: grep v UTF-8 na bajte mimo UTF-8 zlyhá alebo riadok preskočí, preto v takom riadku ostane len ASCII.
#    Namiesto takého bajtu je `?`, nie medzera: na tej by sa vzor pre názov súboru zastavil.
_CLEAN = r"""m=$(printf '\001')
nl='
'
clean='function clean(text, rest) {
  if (text !~ /[\200-\377]/) return text
  rest = text
  gsub(/[\302-\337][\200-\277]|\340[\240-\277][\200-\277]|[\341-\354\356\357][\200-\277][\200-\277]/, "", rest)
  gsub(/\355[\200-\237][\200-\277]|\360[\220-\277][\200-\277][\200-\277]/, "", rest)
  gsub(/[\361-\363][\200-\277][\200-\277][\200-\277]|\364[\200-\217][\200-\277][\200-\277]/, "", rest)
  if (rest ~ /[\200-\377]/) gsub(/[\200-\377]/, "?", text)
  return text
}
function visible(text) {    # do terminalu: najviac 400 bajtov, cele znaky, bez riadiacich
  if (length(text) > 400) { text = substr(text, 1, 400); sub(/[\300-\377][\200-\277]*$/, "", text) }
  text = clean(text)
  gsub(/[\001-\037\177]|\302[\200-\237]|\330\234|\342\200[\216\217\250-\256]|\342\201[\246-\251]/, "", text)
  return text
}
'
fallback='(nálezy sa nepodarilo vypísať)'
"""

_FUNCTIONS = _CLEAN + r"""GIT_NO_REPLACE_OBJECTS=1; export GIT_NO_REPLACE_OBJECTS
g() {   # git bez nastavení používateľa, ktoré menia výstup
  git -c core.quotePath=false -c log.showRoot=true -c log.showSignature=false -c log.diffMerges=separate \
    -c diff.relative=false -c i18n.logOutputEncoding=UTF-8 "$@"
}
plain='--no-color --no-ext-diff --no-textconv'
soft="$plain -p --no-prefix --submodule=short --inter-hunk-context=0 -M -U0"
patch="$soft --text"
added="$plain --name-only -z --no-renames --diff-filter=A"
stream() {  # $1 druh, $2 čísla riadkov: prázdne = všetky riadky pre grep, inak len tieto, s commitom a súborom
  { src "$1" && printf '\001ok\n'; } |
  if [ "$1" = names ]; then LC_ALL=C tr '\000' '\n'; else LC_ALL=C tr -d '\000'; fi |
  LC_ALL=C awk -v kind="$1" -v want="$2" -v m="$m" "$clean"'
    function out(text, where) {
      if (parents > 1 && ++seen[file, pos] != parents) return
      count++
      if (want == "") { gsub(m, " ", text); print clean(text) }      # samotny m je znacka konca
      else if (index(want, " " count " ")) print visible((id == m "index" ? "" : substr(id, 2) " ") where)
    }
    substr($0, 1, 1) == m {
      if ($0 == m "ok") { done = 1; next }
      if ($1 != id) { split("", seen); id = $1 }
      parents = NF - 1; head = 1; next
    }
    kind == "text" { out($0, $0); next }
    kind == "tag" { if (body) out($0, $0); else if ($0 == "") body = 1; next }
    kind == "names" { if ($0 != "") { file = $0; out($0, $0) } next }
    /^diff / { head = 1; next }
    head && /^\+\+\+ / { file = substr($0, 5); sub(/\t$/, "", file); next }
    /^@@ / { match($0, /\+[0-9]+/); pos = substr($0, RSTART + 1, RLENGTH - 1) - 1; head = 0; next }
    !head && /^\+/ { pos++; out(substr($0, 2), file ": " substr($0, 2)) }
    END { if (done && want == "") print m }'
}
whole() {   # $1 výstup grepu, $2 čo sa zastaví
  [ "$(printf '%s\n' "$1" | LC_ALL=C sed -n '$s/^[0-9]*://p')" = "$m" ] && return
  echo "guard: git alebo spracovanie jeho výstupu zlyhalo, neviem overiť obsah; $2 som zastavil" >&2; exit 1
}
found() {   # $1 výstup grepu, ktorý prešiel cez `whole`: je v ňom okrem značky konca aj nález?
  case "$1" in *"$nl"*) return 0 ;; esac
  return 1
}
show() {    # $1 druh, $2 výstup grepu: prvých 20 nálezov s commitom a súborom
  nums=$(printf '%s\n' "$2" | LC_ALL=C sed -e '$d' -e 's/:.*//' -e 20q | tr '\n' ' ')
  text=$(stream "$1" " $nums")
  printf '%s\n' "${text:-$fallback}" >&2
}
"""

_SRC_COMMIT = r"""base=HEAD
git rev-parse -q --verify HEAD >/dev/null 2>&1 || base=$(git hash-object -t tree /dev/null)
merge=$(git rev-parse --git-path MERGE_HEAD) && [ -f "$merge" ] && base="$base $(tr '\n' ' ' <"$merge")"
src() {     # index oproti HEAD; pri merge aj oproti každému ďalšiemu rodičovi
  if [ "$1" = names ]; then opts=$added; elif [ "$1" = soft ]; then opts=$soft; else opts=$patch; fi
  for parent in $base; do
    printf '\001index %s\n' "$base"
    g diff --cached $opts "$parent" -- || return 1
  done
}
"""

_SRC_PUSH = r"""remote=
for name in $(git remote); do [ "$name" != "$1" ] || remote=$name; done
src() {     # odchádzajúce commity: $new bez $old a bez toho, čo už je na tom istom vzdialenom repozitári
  case "$1" in
    tag) git cat-file tag "$tag"; return ;;
    names) set -- -m $added '--format=%x01%h %p' ;;
    lines) set -- -m $patch '--format=%x01%h %p' ;;
    text) set -- '--format=%x01%h%n%B' ;;
    who) set -- '--format=%h %ae %ce' ;;
  esac
  g log --no-color "$@" "$new" ${old:+"^$old"} --not ${remote:+"--remotes=$remote"} --
}
stop() { echo "guard: $1; push som zastavil" >&2; exit 1; }
"""


def _scan(kind, flags, patterns, key, what, sentence, block=True, indent=""):
    """Kontrola jedného druhu výstupu gitu (`src <kind>`) proti vzorom; `block=False` len vypíše."""
    mark = "-e \"^$m\\$\" "
    text = _grep("hit", "stream %s ''" % kind, flags, patterns, key, what, indent)
    text = text.replace("grep -a %s " % flags, "grep -a %s %s" % (flags, mark), 1)
    return text + ("{i}whole \"$hit\" {what}\n"
                   "{i}if found \"$hit\"; then\n"
                   "{i}  echo '{sentence}' >&2\n"
                   "{i}  show {kind} \"$hit\"{end}\n"
                   "{i}fi\n").format(i=indent, what=what, kind=kind, sentence=sentence, end="; exit 1" if block else "")


_LINES = "guard: pridané riadky odkazujú na súkromný pracovný priestor:"
_NAMES = "guard: názvy pridaných súborov odkazujú na súkromný pracovný priestor:"


def guard_scripts(cfg):
    """Tri samostatné sh hooky pre vnorené repo. Nezávisia od nástroja ani od cesty k projektu."""
    conf = guard_config(cfg)
    head = "#!/bin/sh\n# %s %d: lokálna stráž, nie je súčasťou repozitára\nwant=%s\n" % (
        MARKER, GUARD_VERSION, _q(conf["email"]))
    # Autor aj committer sa berú z `git var`, aby platili aj pri GIT_AUTHOR_EMAIL / GIT_COMMITTER_EMAIL.
    email = ("if [ -n \"$want\" ]; then\n"
             "  for kind in GIT_AUTHOR_IDENT GIT_COMMITTER_IDENT; do\n"
             "    have=$(git var $kind 2>/dev/null | sed -e 's/^.*<\\(.*\\)>.*$/\\1/')\n"
             "    if [ \"$have\" != \"$want\" ]; then\n"
             "      echo \"guard: $kind má e-mail '$have', má byť '$want' (user.email)\" >&2; exit 1\n"
             "    fi\n  done\nfi\n")
    pre_commit = head + email
    if conf["block"] or conf["warn"]:
        pre_commit += _FUNCTIONS + _SRC_COMMIT
    if conf["block"]:
        pre_commit += (_scan("names", "-nE", conf["names"], "guard.block", "commit", _NAMES) +
                       _scan("lines", "-nE", conf["block"], "guard.block", "commit", _LINES))
    if conf["warn"]:
        pre_commit += _scan("soft", "-nE", conf["warn"], "guard.warn", "commit",
                            "guard (neblokuje): over, či tieto riadky neodkazujú mimo repa:", block=False)
    pre_commit += "exit 0\n"

    message_patterns = conf["trailers"] + conf["block"]
    message_key = "guard.trailers alebo guard.block"
    commit_msg = head
    if message_patterns:            # bez vzorov žiadny grep: `grep -niE` bez `-e` by skončil chybou
        # Pod značkou scissors (`commit -v`) je diff, ktorý git zahodí. Riadky s `#` git zahodí tiež, ale pri
        # `commit -m` ostanú; `git status` v nich menuje vetvy a súbory, preto sa v nich hľadá len AI atribúcia.
        stop = " || {\n  echo 'guard: správa commitu sa nedá prečítať, commit som zastavil' >&2; exit 1\n}\n"
        commit_msg += (_CLEAN +
                       "text=$(LC_ALL=C sed '/^[^[:space:]]\\{1,\\} -\\{24\\} >8 -\\{24\\}$/,$d' \"$1\")" + stop +
                       "text=$(printf '%s\\n' \"$text\" | LC_ALL=C awk \"$clean\"'{ print clean($0) }')" + stop)
        for before, patterns, key in (
                ("", conf["trailers"], "guard.trailers"),
                ("text=$(printf '%s\\n' \"$text\" | LC_ALL=C sed '/^#/d')" + stop, conf["block"], "guard.block")):
            if patterns:
                commit_msg += (before + _grep("hit", "printf '%s\\n' \"$text\"", "-niE", patterns, key, "commit") +
                               "if [ -n \"$hit\" ]; then\n"
                               "  echo 'guard: správa commitu obsahuje AI atribúciu alebo odkaz na súkromný "
                               "priestor:' >&2\n"
                               "  text=$(printf '%s\\n' \"$hit\" | LC_ALL=C awk \"$clean\"'{ print visible($0) }')\n"
                               "  printf '%s\\n' \"${text:-$fallback}\" >&2; exit 1\nfi\n")
    commit_msg += "exit 0\n"

    pre_push = head + _FUNCTIONS + _SRC_PUSH
    pre_push += ("while read -r lref lsha rref rsha || [ -n \"$lref\" ]; do\n"
                 "  case \"$lsha\" in *[!0]*) ;; *) continue ;; esac\n"
                 "  new=$lsha\n"
                 "  while kind=$(git cat-file -t \"$new\") || stop \"objekt $new z $lref sa nedá prečítať\"; "
                 "[ \"$kind\" = tag ]; do\n"
                 "    tag=$new\n")
    if message_patterns:
        pre_push += _scan("tag", "-niE", message_patterns, message_key, "push",
                          "guard: správa značky obsahuje AI atribúciu alebo odkaz na súkromný priestor:", indent="    ")
    pre_push += ("    new=$(git cat-file tag \"$tag\" | LC_ALL=C sed -n '1s/^object //p')\n"
                 "  done\n"
                 "  [ \"$kind\" = commit ] || stop \"$lref neukazuje na commit ($kind), neviem overiť obsah\"\n"
                 # rsha, ktoré tento klon nepozná (niekto medzitým pushol): berie sa ako nová vetva
                 "  old=\n"
                 "  case \"$rsha\" in *[!0]*) git cat-file -e \"$rsha^{commit}\" 2>/dev/null && old=$rsha ;; esac\n"
                 "  src who >/dev/null || stop 'git log zlyhal'\n"
                 "  if [ -n \"$want\" ]; then\n"
                 "    bad=$({ src who && printf '\\001ok\\n'; } | LC_ALL=C awk -v w=\"$want\" -v m=\"$m\" '\n"
                 "      $0 == m \"ok\" { done = 1; next } $2 != w || $3 != w\n"
                 "      END { if (!done) exit 3 }') || stop 'git log zlyhal'\n"
                 "    if [ -n \"$bad\" ]; then\n"
                 "      echo \"guard: commity s iným autorom alebo committerom než $want:\" >&2\n"
                 "      bad=$(printf '%s\\n' \"$bad\" | LC_ALL=C awk \"$clean\"'{ print visible($0) }')\n"
                 "      printf '%s\\n' \"${bad:-$fallback}\" >&2; exit 1\n    fi\n  fi\n")
    if message_patterns:
        pre_push += _scan("text", "-niE", message_patterns, message_key, "push",
                          "guard: správy commitov obsahujú AI atribúciu alebo odkaz na súkromný priestor:", indent="  ")
    if conf["block"]:
        pre_push += (_scan("names", "-nE", conf["names"], "guard.block", "push", _NAMES, indent="  ") +
                     _scan("lines", "-nE", conf["block"], "guard.block", "push", _LINES, indent="  "))
    pre_push += "done\nexit 0\n"
    return {"pre-commit": _sign(pre_commit), "commit-msg": _sign(commit_msg), "pre-push": _sign(pre_push)}


def _sum(data):
    return hashlib.sha256(data).hexdigest()


def _sign(text):
    """Tretí riadok skriptu: súčet zvyšku. Podľa neho nasadenie spozná hook, ktorý nikto neupravil, aj keď sa
    medzitým zmenil `guard` vo wiki.yaml alebo verzia kitu."""
    lines = text.split("\n", 2)
    return "\n".join(lines[:2] + ["# súčet: %s" % _sum(text.encode("utf-8")), lines[2]])


def _unmodified_guard(data):
    """Je to skript stráže presne tak, ako ho kit vygeneroval? Verzie 1 až 3 súčet nemajú: nevie sa, teda nie."""
    match = re.match(br"(#!/bin/sh\n# %s \d+: [^\n]*\n)# s\xc3\xba\xc4\x8det: ([0-9a-f]{64})\n"
                     % MARKER.encode("ascii"), data)
    return bool(match) and _sum(match.group(1) + data[match.end():]) == match.group(2).decode("ascii")


def _team_clone(cfg, clone):
    """(koreň klonu, priečinok jeho hookov); repozitár samotnej wiki stráž nemá, tá by v ňom zastavila každý commit."""
    clone = os.path.abspath(clone)
    if os.path.isdir(clone) and os.path.samefile(clone, cfg.root):
        raise WikiError("%s je repozitár samotnej wiki, nie klon repa tímu; stráž doň nepatrí, jeho hooky nasadí "
                        "`tools/wiki/wiki hooks`" % clone)
    return clone, _hooks_dir(clone)


def guard_install(cfg, clone, force=False):
    """Nasadí stráž a vráti mená zmenených hookov. Hook, ktorý nie je preukázateľne z kitu, najprv odloží."""
    clone, folder = _team_clone(cfg, clone)
    out = []
    for name, text in sorted(guard_scripts(cfg).items()):
        saved = []
        if _install(folder, name, text, MARKER, force, _unmodified_guard, saved):
            out.append("%s (neviem, či ho niekto neupravil; pôvodný som odložil ako %s)" % (name, saved[0])
                       if saved else name)
    return out


def guard_status(cfg, clone):
    """Vráti (v poriadku?, vety)."""
    clone, folder = _team_clone(cfg, clone)
    out, ok = [], True
    for name, text in sorted(guard_scripts(cfg).items()):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            out.append("%s: chýba" % name)
            ok = False
        elif _bytes(path) != text.encode("utf-8"):
            out.append("%s: iná verzia, spusti `wiki guard-repo %s --install`" % (name, shlex.quote(clone)))
            ok = False
        elif not os.access(path, os.X_OK):
            out.append("%s: nie je spustiteľný" % name)
            ok = False
        else:
            out.append("%s: ok" % name)
    return ok, out
