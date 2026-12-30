"""Príkazový riadok nástroja `wiki`."""
import argparse
import datetime
import os
import shlex
import sys

from . import agenda, build, check, config, hooks, invariants, org, query, schema, scaffold
from .util import WikiError, output_line, output_text, plural, read, unreadable_reason


def say(text, file=None):
    """Jediné miesto, kde nástroj vypisuje: cesta, argument či chyba systému nesmie ovládať terminál (B-20). Nové
    riadky v texte ostanú; hodnotu, ktorá má ostať v jednom, ošetrí `output_line` ten, kto riadok skladá."""
    print(output_text(text.split("\n")), file=file)


def _cfg(args):
    return config.load(getattr(args, "root", None))


def _today(args, default=None):
    """Skrytý prepínač --today (testy, audit): rovnaká chyba vo všetkých príkazoch, nie traceback."""
    if not args.today:
        return default
    try:
        return datetime.datetime.strptime(args.today, "%Y-%m-%d").date()
    except ValueError:
        raise WikiError("--today musí byť dátum YYYY-MM-DD") from None


def _at_least(minimum):
    """Typ pre argparse: celé číslo aspoň `minimum` (záporný počet by vypísal nezmysel)."""
    def parse(text):
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("`%s` nie je celé číslo" % text) from None
        if value < minimum:
            raise argparse.ArgumentTypeError("musí byť aspoň %d, nie %d" % (minimum, value))
        return value
    return parse


def cmd_build(args):
    cfg = _cfg(args)
    changed = build.run(cfg)
    for rel in changed:
        say("zapísané %s" % rel)
    say("build hotový, zmenených súborov: %d" % len(changed))
    return 0


def cmd_check(args):
    cfg = _cfg(args)
    today = _today(args)
    findings = check.Checker(cfg, today=today).run(staged=args.staged)
    if args.update_baseline:
        count = check.save_baseline(cfg, findings)
        say("baseline zapísaný: %s v %s" % (plural(count, "známy nález", "známe nálezy", "známych nálezov"),
                                            check.BASELINE))
        if check.not_stored(findings):
            say(check.not_stored(findings))
        return 0
    known = check.load_baseline(cfg)
    fresh = [f for f in findings if f.key not in known]
    if args.changed:
        unchanged = check.unchanged_files(cfg)
        if unchanged is None:
            say("pozor: git status zlyhal, kontrolujem všetko", file=sys.stderr)
        else:
            fresh = [f for f in fresh if not (f.local and unchanged(f.path))]
    errors = [f for f in fresh if f.level == "error"]
    warnings = [f for f in fresh if f.level == "warning"]
    for finding in errors:
        say(finding.render())
    if not args.quiet:
        for finding in warnings:
            say(finding.render())
    else:
        for line in (check.org_summary(warnings), check.immutable_summary(warnings),
                     check.unverified_summary(warnings)):
            if line:
                say(output_line(line))
    hidden = len(findings) - len([f for f in findings if f.key not in known])
    tail = ", známych z baseline skrytých: %d" % hidden if hidden else ""
    summary = "wiki check: chýb %d, upozornení %d%s" % (len(errors), len(warnings), tail)
    if errors or not args.quiet:
        say(summary)
    return 1 if errors else 0


def cmd_find(args):
    say(query.find(_cfg(args), args.term, everything=args.all, files_only=args.files, limit=args.limit))
    return 0


def cmd_tasks(args):
    say(query.tasks(_cfg(args), args))
    return 0


def cmd_questions(args):
    say(query.questions(_cfg(args), args))
    return 0


def cmd_invariants(args):
    cfg = _cfg(args)
    if not args.grade:
        say(invariants.questions(cfg))
        return 0
    today = _today(args, datetime.date.today())
    text, code = invariants.grade(cfg, args.grade, today)
    say(text)
    return code


def cmd_agenda(args):
    try:
        cfg = _cfg(args)
    except WikiError:
        if not args.org:
            raise
        cfg = None          # s --org sa agenda smie spustiť odkiaľkoľvek
    today = _today(args)
    text, code = agenda.run(cfg, args.slug, org_path=args.org, verbose=args.verbose, today=today)
    say(text)
    return code


def cmd_id(args):
    say(query.next_id(_cfg(args), args.prefix))
    return 0


def cmd_recent(args):
    say(query.recent(_cfg(args), count=args.count, include_work=args.work))
    return 0


def cmd_drift(args):
    text, code = query.drift(_cfg(args))
    say(text)
    return code


def cmd_schema(args):
    names = list(schema.REGISTERS) + list(schema.PAGES)
    if not args.name:
        say("registre: %s\nstránky:  %s\npoužitie: wiki schema <názov>" % (
            ", ".join(schema.REGISTERS), ", ".join(schema.PAGES)))
        return 0
    text = schema.describe(args.name)
    if text is None:
        raise WikiError("neznáma schéma `%s`; poznám: %s" % (args.name, ", ".join(names)))
    say(text)
    return 0


TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "wiki")


def _hooks_refused(exc, cfg, command):
    """Zápis hookov zamietnutý: jedna veta a presný príkaz pre vlastníka, kód 1 (nie traceback)."""
    line = " ".join(shlex.quote(part) for part in [TOOL, "--root", cfg.root] + command)
    say("wiki: %s; spusti sám v termináli (mimo sandboxu agenta):\n    %s" % (exc, line), file=sys.stderr)
    return 1


def cmd_guard(args):
    cfg = _cfg(args)
    if args.install:
        try:
            changed = hooks.guard_install(cfg, args.clone, force=args.force)
        except hooks.HookWriteError as exc:
            return _hooks_refused(exc, cfg, ["guard-repo", os.path.abspath(args.clone), "--install"]
                                  + (["--force"] if args.force else []))
        say("stráž nasadená do %s (zmenené hooky: %s)" % (
            output_line(args.clone), ", ".join(changed) or "žiadne, boli aktuálne"))
        return 0
    ok, lines = hooks.guard_status(cfg, args.clone)
    say("\n".join(lines))
    return 0 if ok else 1


def cmd_hooks(args):
    cfg = _cfg(args)
    try:
        changed = hooks.install_own(cfg, force=args.force)
    except hooks.HookWriteError as exc:
        return _hooks_refused(exc, cfg, ["hooks"] + (["--force"] if args.force else []))
    say("hooky wiki nasadené (zmenené: %s)" % (", ".join(changed) or "žiadne, boli aktuálne"))
    return 0


def cmd_hook(args):
    cfg = _cfg(args)
    if args.kind != "commit-msg":
        raise WikiError("neznámy hook `%s`" % args.kind)
    try:
        message = read(args.file)
    except (OSError, ValueError) as exc:
        raise WikiError("správa commitu %s: %s" % (args.file, unreadable_reason(exc))) from None
    problems = hooks.check_commit_message(cfg, message, author_email=hooks.author_email(cfg))
    for problem in problems:
        say("commit odmietnutý: %s" % problem, file=sys.stderr)
    return 1 if problems else 0


def cmd_init(args):
    result = scaffold.init(args.path, args.name, repo=args.repo, email=args.email,
                           commit=not args.no_commit, kit=args.kit, adopt=args.adopt)
    if args.adopt:
        if not result.ok:
            for note in result.notes:
                say("wiki: %s" % note, file=sys.stderr)
            return 1
        say("wiki prevzatá v %s" % output_line(result.target))
        for note in result.notes:
            say(note if note.startswith((" ", "ďalej")) else "- %s" % note)
        return 0
    say("wiki založená v %s" % output_line(result.target))
    for note in result.notes:
        say("- %s" % note)
    say("- ďalej: doplň popis projektu v CLAUDE.md, brány a domény vo wiki/wiki.yaml, ľudí v records/people.yaml")
    if not result.ok:
        say("wiki: projekt je založený, ale prvý commit sa nepodaril; pozri vyššie", file=sys.stderr)
    return 0 if result.ok else 1


def cmd_init_org(args):
    target, notes, ok = org.init_org(args.path, email=args.email)
    say("org vrstva založená v %s" % output_line(target))
    for note in notes:
        say("- %s" % note)
    return 0 if ok else 1


def cmd_upgrade(args):
    for note in scaffold.upgrade(_cfg(args), kit=args.kit, finish=args.finish,
                                 allow_downgrade=args.allow_downgrade):
        say("- %s" % note)
    return 0


def cmd_version(args):
    say(scaffold.version())
    return 0


IDS_HELP = "jedno alebo viac ID: `--id A1 A2`, `--id A1,A2` alebo `--id A1 --id A2`"


class _Parser(argparse.ArgumentParser):
    """Nápovedu vypíše tak, aby chybu zápisu videl `main`. Novší `argparse` ju zahodí a pri výstupe bez
    vyrovnávacej pamäte (PYTHONUNBUFFERED) by `wiki --help` do zavretej rúry či na plný disk skončilo kódom 0."""
    def print_help(self, file=None):
        out = file or sys.stdout or sys.stderr      # None: spustené so zatvoreným deskriptorom
        if out is not None:
            out.write(self.format_help())

    def error(self, message):
        """Chyba argumentu opakuje, čo človek zadal; až tu, lebo novší `argparse` hlášku sám zafarbí."""
        super(_Parser, self).error(output_line(message))


def parser():
    top = _Parser(prog="wiki", description="Nástroj na vedenie projektovej wiki.")
    top.add_argument("--root", help="koreň projektu (predvolene sa hľadá `wiki/wiki.yaml` od aktuálneho priečinka)")
    sub = top.add_subparsers(dest="command", metavar="<príkaz>")

    p = sub.add_parser("build", help="upraví registre, archivuje uzavreté položky, vygeneruje prehľady")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("check", help="overí wiki; nič nemení")
    p.add_argument("--staged", action="store_true", help="navyše prehľadá verziu pripravenú na commit (e-maily, "
                   "telefóny) a posúdi počet súborov pripravených na commit")
    p.add_argument("--changed", action="store_true", help="nálezy na stránkach len pre zmenené súbory")
    p.add_argument("-q", "--quiet", action="store_true", help="vypíše len chyby")
    p.add_argument("--update-baseline", action="store_true", help="zapíše dnešné nálezy ako známe")
    p.add_argument("--today", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("find", help="hľadá pojem alebo slug vo wiki, s aliasmi z registrov")
    p.add_argument("term")
    p.add_argument("--all", action="store_true", help="aj archív, views a generované súbory")
    p.add_argument("--files", action="store_true", help="len názvy súborov s počtom výskytov")
    p.add_argument("--limit", type=_at_least(0), default=5, help="riadkov na súbor (predvolene 5)")
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("tasks", help="vypíše úlohy podľa filtra")
    p.add_argument("--open", action="store_true")
    p.add_argument("--all", action="store_true", help="aj archív")
    p.add_argument("--owner")
    p.add_argument("--person", help="vlastník, spolupracovník alebo ten, na koho sa čaká")
    p.add_argument("--waiting-on", dest="waiting_on")
    p.add_argument("--gate")
    p.add_argument("--status", choices=schema.TASK_STATUS)
    p.add_argument("--priority", type=int, choices=(1, 2, 3))
    p.add_argument("--id", action="append", nargs="+", help=IDS_HELP)
    p.add_argument("--overdue", action="store_true", help="otvorené úlohy po termíne")
    p.add_argument("-v", "--verbose", action="store_true", help="aj poznámky")
    p.set_defaults(func=cmd_tasks)

    p = sub.add_parser("questions", help="vypíše otázky podľa filtra")
    p.add_argument("--open", action="store_true")
    p.add_argument("--all", action="store_true", help="aj archív")
    p.add_argument("--ask", help="kto vie odpovedať")
    p.add_argument("--owner", help="kto odpoveď zháňa")
    p.add_argument("--blocks", help="brána alebo ID, ktoré otázka drží")
    p.add_argument("--status", choices=schema.QUESTION_STATUS)
    p.add_argument("--id", action="append", nargs="+", help=IDS_HELP)
    p.add_argument("-v", "--verbose", action="store_true", help="aj zdroje")
    p.set_defaults(func=cmd_questions)

    p = sub.add_parser("agenda", help="čo človek dlží a čo naňho čaká, naprieč projektmi org vrstvy; len číta")
    p.add_argument("slug", help="slug, meno alebo alias osoby")
    p.add_argument("--org", help="cesta k org vrstve (predvolene `org:` z wiki/wiki.yaml projektu)")
    p.add_argument("-v", "--verbose", action="store_true", help="aj poznámky úloh a prečo pri otázkach")
    p.add_argument("--today", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_agenda)

    p = sub.add_parser("invariants", help="otázky invariantov pre čistého agenta; --grade vyhodnotí jeho odpovede")
    p.add_argument("--grade", metavar="SÚBOR",
                   help="YAML mapa `ID: odpoveď`; výsledok zapíše do checks/last-audit.yaml")
    p.add_argument("--today", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_invariants)

    p = sub.add_parser("id", help="ďalšie voľné ID: `wiki id Q` (otázka), `wiki id D` (rozhodnutie), "
                                  "`wiki id <prefix>` (úloha)")
    p.add_argument("prefix")
    p.set_defaults(func=cmd_id)

    p = sub.add_parser("recent", help="posledné zmeny wiki z gitu (bez commitov `work:`)")
    p.add_argument("-n", "--count", type=_at_least(1), default=15)
    p.add_argument("--work", action="store_true", help="aj commity `work:`")
    p.set_defaults(func=cmd_recent)

    p = sub.add_parser("drift", help="témy, ktorých kód sa od overenia zmenil")
    p.set_defaults(func=cmd_drift)

    p = sub.add_parser("schema", help="polia registra alebo hlavičky stránky")
    p.add_argument("name", nargs="?")
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("guard-repo", help="stráž vnoreného repa: hooky proti odkazom na súkromný priestor")
    p.add_argument("clone", help="cesta ku klonu repa")
    p.add_argument("--install", action="store_true", help="nasadí hooky (bez toho len vypíše stav)")
    p.add_argument("--force", action="store_true", help="prepíše aj cudzie hooky")
    p.set_defaults(func=cmd_guard)

    p = sub.add_parser("hooks", help="nasadí hooky tejto wiki (commit-msg, pre-commit)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_hooks)

    p = sub.add_parser("hook")         # skrytý: volá ho hook commit-msg; bez help= nie je v zozname príkazov
    p.add_argument("kind")
    p.add_argument("file")
    p.set_defaults(func=cmd_hook)

    p = sub.add_parser("init", help="založí nový projekt zo šablóny (spúšťa sa z kitu)")
    p.add_argument("path")
    p.add_argument("--name", required=True, help="názov projektu")
    p.add_argument("--repo", help="názov priečinka s vnoreným repozitárom tímu")
    p.add_argument("--email", help="e-mail autora commitov")
    p.add_argument("--kit", help="cesta ku kitu, ak sa nespúšťa z neho")
    p.add_argument("--no-commit", action="store_true")
    p.add_argument("--adopt", action="store_true",
                   help="prevezme existujúcu wiki: doplní, čo chýba, nič neprepíše (kolízie zapíše ako .kit), "
                        "nerobí commit ani build")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("init-org", help="založí org vrstvu: ľudia, systémy a pravidlá spoločné pre projekty")
    p.add_argument("path")
    p.add_argument("--email", help="e-mail autora commitov")
    p.set_defaults(func=cmd_init_org)

    p = sub.add_parser("upgrade", help="prenesie do projektu novú verziu nástroja, SCHEMA.md, vzory stránok a skilly z kitu")
    p.add_argument("--kit", help="cesta ku kitu; zapíše sa ako `kit:` do wiki/wiki.yaml")
    p.add_argument("--allow-downgrade", action="store_true", help="dovolí prejsť na nižšiu verziu nástroja")
    p.add_argument("--finish", action="store_true", help=argparse.SUPPRESS)   # druhá polovica, už novým kódom
    p.set_defaults(func=cmd_upgrade)

    p = sub.add_parser("version", help="verzia nástroja")
    p.set_defaults(func=cmd_version)
    return top


def _os_error(exc):
    """`<súbor>: <dôvod>` z chyby systému; bez názvu súboru len dôvod."""
    reason = exc.strerror or str(exc) or exc.__class__.__name__
    names = " -> ".join(str(name) for name in (exc.filename, exc.filename2) if name is not None)
    return "%s: %s" % (names, reason) if names else reason


def _flush(stream):
    if stream is not None:          # None: spustené so zatvoreným deskriptorom (`wiki … >&-`)
        stream.flush()


def _drop_output():
    """Výstup, ktorý sa nedá zapísať (rúru za `wiki tasks | head` už nikto nečíta, plný disk), zahodí;
    inak by sa interpret pri konci sťažoval, že ho nezapísal."""
    for stream in (sys.stdout, sys.stderr):
        try:
            _flush(stream)
        except OSError:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, stream.fileno())
            os.close(null)


def main(argv=None):
    """Kód príkazu. Neznáma výnimka je chyba nástroja a ostáva tracebackom."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        try:
            return _run(argv)
        finally:
            _flush(sys.stdout)      # zavretú rúru treba zistiť tu, nie až pri konci interpreta
    except BrokenPipeError:
        _drop_output()
        return 141                  # 128 + SIGPIPE, ako iné príkazy v rúre
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        _drop_output()
        say("wiki: %s; príkaz som nedokončil" % output_line(_os_error(exc)), file=sys.stderr)
        return 2


def _run(argv):
    top = parser()
    args = top.parse_args(argv)
    if not getattr(args, "func", None):
        top.print_help()
        return 2
    try:
        return args.func(args)
    except WikiError as exc:
        say("wiki: %s" % exc, file=sys.stderr)
        return exc.code
