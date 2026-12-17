"""Hooky: vlastné hooky wiki (commit-msg, pre-commit) a stráž vnoreného repa."""
import os
import re
import shlex
import stat

from . import config
from .util import WikiError, git, read, write

COMMIT_TYPES = ("ingest", "decision", "update", "query", "lint", "work", "kit")
BODY_REQUIRED = ("ingest", "decision")
DEFAULT_TRAILERS = [
    r"Co-Authored-By:.*(Claude|Anthropic|GPT|Copilot|Gemini|Codex)",
    r"Generated with",
    r"noreply@anthropic\.com",
]
MARKER = "wiki-guard"
GUARD_VERSION = 3        # 3: chybný vzor (grep s kódom > 1) hook zastaví; riadky `++ …` sa kontrolujú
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


def check_commit_message(cfg, text, author_email=NOT_CHECKED):
    """Vráti zoznam viet, prečo správa nevyhovuje (prázdny = v poriadku).

    `author_email=None` znamená, že sa autora nepodarilo zistiť; to je chyba, nie súhlas.
    """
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
    body = "\n".join(lines)
    for pattern in trailers(cfg):
        if re.search(pattern, body, re.I):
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


def _hooks_dir(repo):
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
    path = res.stdout.strip()
    return path if os.path.isabs(path) else os.path.join(repo, path)


class HookWriteError(WikiError):
    """Do priečinka hookov sa nedá zapísať (napr. ho chráni sandbox agenta)."""

    def __init__(self, folder, exc):
        self.folder = folder
        self.reason = getattr(exc, "strerror", None) or str(exc)
        WikiError.__init__(self, "hooky sa nedali zapísať do %s (%s)" % (folder, self.reason))


def _install(folder, name, text, marker, force):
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


def install_own(cfg, force=False):
    folder = _hooks_dir(cfg.root)
    return [name for name, text in sorted(OWN_HOOKS.items()) if _install(folder, name, text, OWN_MARKER, force)]


def _q(text):
    return "'" + text.replace("'", "'\\''") + "'"


def _grep_args(patterns):
    return " ".join("-e %s" % _q(p) for p in patterns)


def guard_config(cfg):
    _check_guard(cfg)
    envelope = re.escape(os.path.basename(cfg.root))
    block = cfg.guard.get("block")
    if block is None:
        # `../CLAUDE.md` sem nepatrí: repo môže mať vlastný CLAUDE.md a odkaz naň z podpriečinka je v poriadku.
        block = [r"\.\./(wiki|raw|outbox)/",
                 r"(^|[^[:alnum:]_.-])%s/(wiki|raw|outbox)/" % envelope,
                 r"(^|[^[:alnum:]_.-])%s/CLAUDE\.md" % envelope,
                 r"(^|[^[:alnum:]_./-])wiki/(records|topics|decisions|sources|work|checks|views|archive|templates)/",
                 r"(^|[^[:alnum:]_./-])wiki/(brief|catalog|SCHEMA)\.md",
                 r"(^|[^[:alnum:]_./-])(raw|outbox)/[^ ]+\.(md|txt|eml|pdf|docx)"]
    warn = cfg.guard.get("warn")
    if warn is None:
        warn = [r"\.\./", r"wiki/"]
    return {"email": cfg.guard.get("email") or cfg.commit_email or "", "block": list(block), "warn": list(warn),
            "trailers": trailers(cfg)}


def _grep(var, source, flags, patterns, key, what, indent=""):
    """`var=$(source | grep …)` a kontrola kódu grepu: 1 = bez nálezu, viac = chybný vzor, hook zastaví.

    Kód sa nesmie stratiť (`|| true`): chybný vzor by inak stráž potichu vypol."""
    return ("{i}{var}=$({source} | grep {flags} {args}); rc=$?\n"
            "{i}if [ \"$rc\" -gt 1 ]; then\n"
            "{i}  echo \"guard: chybný vzor v {key} (grep skončil kódom $rc); {what} som zastavil, oprav guard "
            "vo wiki.yaml a nasaď stráž znova\" >&2; exit 1\n"
            "{i}fi\n").format(i=indent, var=var, source=source, flags=flags, args=_grep_args(patterns), key=key,
                              what=what)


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
        # Pridané riadky bez hlavičiek diffu: hlavička je od `diff ` po prvé `@@`; riadok obsahu `++ x`
        # (v diffe `+++ x`) sa tak kontroluje tiež.
        pre_commit += ("diff=$(git diff --cached --no-color --no-ext-diff --no-textconv -U0) || {\n"
                       "  echo 'guard: git diff zlyhal, commit som zastavil' >&2; exit 1\n}\n"
                       "added=$(printf '%s\\n' \"$diff\" | LC_ALL=C awk '/^diff /{h=1;next} /^@@/{h=0;next} !h && /^\\+/') || {\n"
                       "  echo 'guard: spracovanie diffu (awk) zlyhalo, commit som zastavil' >&2; exit 1\n}\n")
    if conf["block"]:
        pre_commit += (_grep("hit", "printf '%s\\n' \"$added\"", "-nE", conf["block"], "guard.block", "commit") +
                       "if [ -n \"$hit\" ]; then\n"
                       "  echo 'guard: pridané riadky odkazujú na súkromný pracovný priestor:' >&2\n"
                       "  printf '%s\\n' \"$hit\" | head -20 >&2; exit 1\nfi\n")
    if conf["warn"]:
        pre_commit += (_grep("soft", "printf '%s\\n' \"$added\"", "-nE", conf["warn"], "guard.warn", "commit") +
                       "if [ -n \"$soft\" ]; then\n"
                       "  echo 'guard (neblokuje): over, či tieto riadky neodkazujú mimo repa:' >&2\n"
                       "  printf '%s\\n' \"$soft\" | head -10 >&2\nfi\n")
    pre_commit += "exit 0\n"

    message_patterns = conf["trailers"] + conf["block"]
    message_key = "guard.trailers alebo guard.block"
    commit_msg = head
    if message_patterns:            # bez vzorov žiadny grep: `grep -niE` bez `-e` by skončil chybou
        commit_msg += (_grep("hit", "grep -v '^#' \"$1\"", "-niE", message_patterns, message_key, "commit") +
                       "if [ -n \"$hit\" ]; then\n"
                       "  echo 'guard: správa commitu obsahuje AI atribúciu alebo odkaz na súkromný priestor:' >&2\n"
                       "  printf '%s\\n' \"$hit\" >&2; exit 1\nfi\n")
    commit_msg += "exit 0\n"

    pre_push = head + ("while read lref lsha rref rsha; do\n"
                       "  case \"$lsha\" in *[!0]*) ;; *) continue ;; esac\n"
                       "  case \"$rsha\" in *[!0]*) range=\"$rsha..$lsha\" ;; *) range=\"$lsha --not --remotes\" ;; esac\n"
                       "  if [ -n \"$want\" ]; then\n"
                       "    bad=$(git log --format='%h %ae %ce' $range | awk -v w=\"$want\" '$2 != w || $3 != w')\n"
                       "    if [ -n \"$bad\" ]; then\n"
                       "      echo \"guard: commity s iným autorom alebo committerom než $want:\" >&2\n"
                       "      printf '%s\\n' \"$bad\" >&2; exit 1\n    fi\n  fi\n")
    if message_patterns:
        pre_push += (_grep("hit", "git log --format='%h %B' $range", "-niE", message_patterns, message_key, "push",
                           indent="  ") +
                     "  if [ -n \"$hit\" ]; then\n"
                     "    echo 'guard: správy commitov obsahujú AI atribúciu alebo odkaz na súkromný priestor:' >&2\n"
                     "    printf '%s\\n' \"$hit\" >&2; exit 1\n  fi\n")
    pre_push += "done\nexit 0\n"
    return {"pre-commit": pre_commit, "commit-msg": commit_msg, "pre-push": pre_push}


def guard_install(cfg, clone, force=False):
    clone = os.path.abspath(clone)
    folder = _hooks_dir(clone)
    return [name for name, text in sorted(guard_scripts(cfg).items()) if _install(folder, name, text, MARKER, force)]


def guard_status(cfg, clone):
    """Vráti (v poriadku?, vety)."""
    clone = os.path.abspath(clone)
    folder = _hooks_dir(clone)
    out, ok = [], True
    for name, text in sorted(guard_scripts(cfg).items()):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            out.append("%s: chýba" % name)
            ok = False
        elif read(path) != text:
            out.append("%s: iná verzia, spusti `wiki guard-repo %s --install`" % (name, shlex.quote(clone)))
            ok = False
        elif not os.access(path, os.X_OK):
            out.append("%s: nie je spustiteľný" % name)
            ok = False
        else:
            out.append("%s: ok" % name)
    return ok, out
