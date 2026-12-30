"""Príkazy na čítanie: find, tasks, questions, recent, drift, id."""
import collections
import datetime
import difflib
import errno
import fnmatch
import os
import re
import unicodedata

from . import build, schema
from .pages import GENERATED, list_pages, load_pages, decision_id
from .records import Records
from .util import WikiError, git, natural_key, one_line, output_text, plural, printable, read

FIND_ORDER = ("records", "decisions", "topics", "work", "sources", "checks", "")
FIND_SKIP = ("archive", "views", "templates")


_VOWELS = "aáäeéiíoóuúyý"


def fold(text):
    """Bez diakritiky a bez ohľadu na veľkosť písmen: `Novákovou` aj `novakovou` je to isté."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).casefold()


def _stem(form):
    """Janka → Jank, Nováková → Novákov, redakcia → redakci: nájde aj Janke, Novákovou, redakciu."""
    return form[:-1] if len(form) >= 5 and form[-1].lower() in _VOWELS else form


# Krátke meno na -a alebo -o (Béla, Sára, Jano) sa skloňuje výmenou poslednej hlásky. Kmeň má
# len tri písmená, preto sa k nemu berú iba pádové koncovky: `Kat` + čokoľvek by našlo aj katalóg.
_SHORT_ENDINGS = r"(?:[aeiouy]|ou|om|ovi|ov\w{0,3}|in\w{0,3})?(?!\w)"


def _short_name(form):
    return len(form) == 4 and form.isalpha() and form[-1].lower() in "ao"


def _form_pattern(form, person):
    if person and _short_name(form):
        return re.escape(form[:-1]) + _SHORT_ENDINGS
    if form[-1:].isdecimal():           # `P1` nie je `P10` ani `0.1.1` nie je `0.1.10`
        return re.escape(form) + r"(?!\d)\w*"
    return re.escape(_stem(form)) + r"\w*"


def _same_word(term, form, person=False):
    """Je `term` tvarom slova `form`? Dodyho ~ Dody, Novákovou ~ Nováková, Bélovi ~ Béla; diakritika nerozhoduje."""
    term, form = fold(term), fold(form)
    if person and _short_name(form):
        return re.match("(?:%s)\\Z" % _form_pattern(form, True), term, re.I | re.U) is not None
    stem = _stem(form)
    if term == form:
        return True
    tail = term[len(stem):]     # koncovka pádu: len písmená, nie „Sklad API“ ani „Kráľ A1“
    return len(stem) >= 4 and term.startswith(stem) and len(tail) <= 4 and (not tail or tail.isalpha())


def find_pattern(records, term):
    """Zloží vzor z aliasov. Vráti (regex, zoznam tvarov, slug alebo None).

    Vzor je bez diakritiky: hľadá sa ním v riadku po `fold`."""
    aliases = records.aliases()
    people = records.people_slugs()
    hits = sorted(slug for slug, known in aliases.items()
                  if fold(term) == fold(slug)
                  or any(_same_word(term, form, slug in people) for form in known))
    forms = [(term, False)]
    for slug in hits:
        forms.extend((form, slug in people) for form in [slug] + aliases[slug])
    hit = ", ".join(hits) or None
    uniq = []  # [tvar, je to meno človeka]; hľadaný výraz zhodný s menom sa berie ako meno
    for form, person in forms:
        same = [u for u in uniq if fold(u[0]) == fold(form)]
        if same:
            same[0][1] = same[0][1] or person
        elif form:
            uniq.append([form, person])
    parts = sorted(set(_form_pattern(fold(form), person) for form, person in uniq), key=len, reverse=True)
    regex = re.compile(r"(?<!\w)(?:%s)" % "|".join(parts), re.I | re.U)
    return regex, [form for form, _person in uniq], hit


def _rejected_hits(records, term):
    """Slugy osôb z org vrstvy, ktorých položku pre chybu nepoužívam a ktoré zodpovedajú hľadanému výrazu."""
    return sorted(slug for slug, forms in records.org_rejected_people().items()
                  if fold(term) == fold(slug) or any(_same_word(term, form, True) for form in forms if form))


def _terms(records, term):
    """[(regex, tvary, slug)] pre každé hľadané slovo. Výraz, ktorý je celý menom, aliasom či pojmom
    (`Jana Nováková`), je jedno slovo; inak sa výraz z viacerých slov hľadá po slovách."""
    whole = find_pattern(records, term)
    words = term.split()
    if len(words) < 2 or whole[2]:
        return [whole]
    return [find_pattern(records, word) for word in words]


def find(cfg, term, everything=False, files_only=False, limit=5):
    term = " ".join(term.split())
    if not term:
        raise WikiError("hľadaný výraz je prázdny; zadaj slovo, meno alebo slug, napr. `wiki find sklad`")
    records = Records(cfg)
    terms = _terms(records, term)
    paths = []
    rows, skipped = [], []

    def unreadable(exc):            # priečinok bez práva čítania nepreskočím potichu
        where = getattr(exc, "filename", None)
        rel = os.path.relpath(where, cfg.root).replace(os.sep, "/") if where else None
        parts = (rel or "").split("/")
        if rel and (everything or len(parts) < 2 or parts[1] not in FIND_SKIP):
            skipped.append(rel + "/")
    for folder, dirs, files in os.walk(cfg.wiki, onerror=unreadable):
        dirs.sort()
        for name in sorted(files + [name for name in dirs if name.endswith(".yaml")]):     # register nie je priečinok
            if name.endswith((".md", ".yaml")):
                paths.append(os.path.relpath(os.path.join(folder, name), cfg.root).replace(os.sep, "/"))
    for rel in paths:
        parts = rel.split("/")
        section = parts[1] if len(parts) > 2 else ""
        if not everything and (section in FIND_SKIP or rel in GENERATED
                               or rel in ("wiki/wiki.yaml", "wiki/SCHEMA.md")):
            continue
        try:
            text = read(os.path.join(cfg.root, rel))
        except (OSError, ValueError):       # iné kódovanie alebo bez práva čítania (napr. prevzatá wiki)
            skipped.append(rel)
            continue
        lines = [(n, line, fold(line)) for n, line in enumerate(text.split("\n"), 1)]
        if not all(any(regex.search(low) for _n, _line, low in lines) for regex, _forms, _slug in terms):
            continue            # viac slov: súbor musí obsahovať každé
        hits = [(n, line) for n, line, low in lines if any(regex.search(low) for regex, _forms, _slug in terms)]
        if hits:
            order = FIND_ORDER.index(section) if section in FIND_ORDER else len(FIND_ORDER)
            rows.append((order, rel, hits))
    rows.sort(key=lambda row: (row[0], row[1]))
    slugs = [part for _regex, _forms, hit in terms for part in (hit or "").split(", ") if part]
    slug = ", ".join(sorted(set(slugs), key=slugs.index)) or None
    from_org = sorted(set(slugs) & records.org_only())
    mark = "; z org vrstvy: %s" % ", ".join(from_org) if from_org else ""
    what = " + ".join(" | ".join(forms) for _regex, forms, _slug in terms)
    every = "  (v súbore všetky slová)" if len(terms) > 1 else ""
    out = ["hľadám: %s%s%s" % (what, every, "  (slug %s%s)" % (slug, mark) if slug else "")]
    for _order, rel, hits in rows:
        out.append("%s (%d)" % (rel, len(hits)))
        if files_only:
            continue
        for number, line in hits[:limit]:
            text = " ".join(line.split())
            out.append("  %d: %s" % (number, text if len(text) <= 180 else text[:177] + "…"))
        if len(hits) > limit:
            out.append("  … a %s" % plural(len(hits) - limit, "ďalší %d", "ďalšie %d", "ďalších %d"))     # riadky
    if not rows:
        out.append("nič; skús `--all` (archív, views) alebo iný tvar slova")
        if any(word[-1].isdecimal() for word in ([term] if len(terms) == 1 else term.split())):
            out.append("číslo na konci slova hľadám celé (`P1` nenájde `P10`); zadaj ho celé alebo ho vynechaj")
    rejected_all = []
    for word in [term] + (term.split() if len(terms) > 1 else []):
        rejected_all.extend(r for r in _rejected_hits(records, word) if r not in rejected_all)
    for rejected in rejected_all:
        out.append("pozor: osobu `%s` z org vrstvy som nepoužil, jej položka tam má chybu (pozri `tools/wiki/wiki "
                   "check`); jej meno a aliasy som nehľadal" % rejected)
    out.extend("pozor: %s; mená a aliasy odtiaľ som nehľadal" % line for line in _alias_trouble(records))
    if everything:
        out.extend("pozor: %s: %s" % pair for pair in build.lost_archives(cfg, records))
    if skipped:
        out.append("preskočil som, čo sa nedá prečítať (priečinok bez práva čítania, súbor, ktorý nie je UTF-8 "
                   "text): %s (`wiki check` súbory vypíše)" % ", ".join(skipped))
    return output_text(out)


def _alias_trouble(records):
    """[veta] o registroch projektu a org vrstvy, z ktorých `find` nemá žiadne tvary: chýbajú alebo sa nenačítali."""
    regs = [records.live[name] for name in ("people", "systems", "glossary")]
    out = [line for reg in regs if not (reg.exists and reg.loaded) for line in _register_trouble(reg)]
    org = records.org
    if org is not None:
        unusable = [""] + ["records/%s.yaml" % name for name, loaded in org.loaded.items() if not loaded]
        out += ["%s: %s" % (org.display(rel), msg) for rel, msg in org.problems if rel in unusable]
    return out


def _has(item, field, value):
    got = item.get(field)
    if got is None:
        return False
    return value in got if isinstance(got, list) else got == value


def match_people(term, people):
    """Slugy osôb z `people` (slug -> tvary mena), ktorým výraz zodpovedá. Presná zhoda s celým tvarom má
    prednosť: `Nováková` je Eva Nováková, nie aj Peter Novák, ktorého priezviskom výraz len začína."""
    exact = sorted(slug for slug, forms in people.items()
                   if any(fold(term) == fold(form) for form in [slug] + list(forms)))
    return exact or sorted(slug for slug, forms in people.items()
                           if any(_same_word(term, form, True) for form in forms))


def person_slug(records, value):
    """Slug osoby (aj tímu) podľa slugu, mena, priezviska alebo aliasu, ako `wiki find`.

    Nejednoznačný tvar je chyba so zoznamom kandidátov; neznámy sa nechá, ako je (filter ho odmietne)."""
    people = records.people_slugs()
    if value in people:
        return value
    aliases = records.aliases()
    hits = match_people(value, dict((slug, aliases.get(slug, [])) for slug in people))
    if len(hits) > 1:
        raise WikiError("`%s` je nejednoznačné: %s; zadaj slug" % (value, ", ".join(hits)))
    return hits[0] if hits else value


def similar(term, known):
    """Najviac päť názvov z `known` (názov -> jeho ďalšie tvary) podobných výrazu; diakritika nerozhoduje."""
    names = {}
    for ident, forms in known.items():
        for form in [ident] + list(forms):
            names.setdefault(fold(form), set()).add(ident)
    close = difflib.get_close_matches(fold(term), list(names), n=5, cutoff=0.6)
    return sorted(set(ident for name in close for ident in names[name]), key=natural_key)


def _given(value, option):
    value = value.strip()
    if not value:
        raise WikiError("`%s` má prázdnu hodnotu; zadaj ju, alebo filter vynechaj" % option)
    return value


def _unknown(option, value, what, known, trouble):
    """Chyba filtra. Keď sa zdroj známych hodnôt nedal prečítať celý, netvrdí, že hodnota neexistuje."""
    if trouble:
        return WikiError("`%s %s` neviem overiť: %s; oprav to (`tools/wiki/wiki check`) a skús znova"
                         % (option, value, "; ".join(trouble)))
    close = similar(value, known)
    return WikiError("`%s %s`: %s nepoznám%s" % (option, value, what,
                                               "; podobné: %s" % ", ".join(close) if close else ""))


def _register_trouble(reg, required=True):
    """[veta], keď register chýba, nedá sa načítať alebo má chyby; inak []."""
    if not reg.loaded:
        return ["register %s sa nedá načítať (%s)" % (reg.relpath, "; ".join(reg.fatal) or "neznámy dôvod")]
    if not reg.exists:
        return ["register %s chýba" % reg.relpath] if required else []
    count = reg.error_count()
    return ["register %s má chyby (%d)" % (reg.relpath, count)] if count else []


def _person_filter(records, option, value, items, fields):
    """Slug pre filter osoby. Slug, ktorý niektorá položka naozaj má, platí, aj keď ho register ľudí nepozná."""
    value = _given(value, option)
    slug = person_slug(records, value)
    if slug in records.people_slugs() or any(_has(it, field, slug) for it in items for field in fields):
        return slug
    trouble = _register_trouble(records.live["people"])
    org = records.org
    if org is not None:
        trouble += ["%s: %s" % (org.display(rel), msg) for rel, msg in org.problems
                    if rel in ("", "records/people.yaml")]
    aliases = records.aliases()
    known = dict((slug, aliases.get(slug, [])) for slug in records.people_slugs())
    raise _unknown(option, value, "osobu", known, trouble)


def _gate_filter(cfg, value, items):
    value = _given(value, "--gate")
    if value not in cfg.gate_ids and not any(_has(it, "gate", value) for it in items):
        raise _unknown("--gate", value, "bránu (wiki/wiki.yaml)", dict((gid, []) for gid in cfg.gate_ids), [])
    return value


def _blocks_filter(cfg, records, value, items):
    """Brána alebo ID, ktoré existuje. Archív sa číta, len keď ho nepozná nič živé."""
    value = _given(value, "--blocks")
    known = set(cfg.gate_ids)
    for name in ("tasks", "questions"):
        known.update(records.ids(name, archived=False))
    if value in known or any(_has(it, "blocks", value) for it in items):
        return value
    known.update(ident for ident in map(decision_id, _decision_pages(cfg)) if ident)
    if value in known:
        return value
    trouble = []
    for name in ("tasks", "questions"):
        known.update(records.ids(name))
        trouble += _register_trouble(records.live[name]) + _register_trouble(records.archive[name], required=False)
    if value in known:
        return value
    trouble += ["%s: %s" % pair for pair in build.lost_archives(cfg, records)]
    raise _unknown("--blocks", value, "bránu ani ID", dict((ident, []) for ident in known), trouble)


def _with_archive(records, name):
    """Živé položky a archív. Zhodnú kópiu v oboch súboroch (prerušený build) berie raz, ako `wiki build`."""
    live = records.ids(name, archived=False)
    return records.live[name].items + [it for it in records.archive[name].items if live.get(it["id"]) != it]


def _closed_hint(status, closed, useless):
    """Uzavreté položky sú v archíve: výpis bez `--all` by bez tejto vety vyzeral, že žiadne nie sú.
    `useless`: archív už vo výpise je, alebo uzavreté položky vylúčil `--open`."""
    if status not in closed or useless:
        return ""
    return "; uzavreté položky presúva `wiki build` do archívu, pridaj `--all`"


def _notes(records, name, archived):
    """Riadky za výpisom: ktorý z použitých registrov má chyby, a teda čo vo výpise môže chýbať."""
    regs = [records.live[name]] + ([records.archive[name]] if archived else [])
    out = ["pozor: %s; položky môžu chýbať alebo byť neúplné, spusti `tools/wiki/wiki check`" % line
           for reg in regs for line in _register_trouble(reg, required=False)]
    if name == "tasks":
        out += ["pozor: %s; pri úlohách môžu chýbať otázky, ktoré ich držia" % line
                for line in _register_trouble(records.live["questions"])]
    return out


def wanted_ids(values):
    """`--id` po argparse je zoznam zoznamov; každá hodnota môže byť aj zoznam s čiarkou."""
    out = []
    for group in values or []:
        for value in group if isinstance(group, list) else [group]:
            out.extend(part.strip() for part in value.split(",") if part.strip())
    if values and not out:
        raise WikiError("`--id` neobsahuje žiadne ID; zadaj napr. `--id A1 A2` alebo `--id A1,A2`")
    return out


def _missing(wanted, items, archived):
    found = set(it["id"] for it in items)
    missing = [i for i in wanted if i not in found]
    if not missing:
        return ""
    where = "neexistuje" if archived else "neexistuje, je v archíve — skús --all —"
    return "; bez výsledku: %s (%s alebo ho vylúčil filter)" % (
        ", ".join(sorted(set(missing), key=natural_key)), where)


def _require_loaded(cfg, records, name, archived, what="výpis by bol neúplný"):
    """Register, ktorý chýba alebo sa nedá načítať, nie je prázdny zoznam: výpis by klamal, preto chyba (kód 2).
    Archív chýbať smie, len keď ešte nevznikol (vzniká až pri prvej uzavretej položke). `what`: dôsledok straty
    archívu, ktorý je v poslednom commite."""
    live = records.live[name]
    if not live.exists:
        folder = os.path.dirname(live.path)
        if os.path.isdir(folder) and not os.access(folder, os.X_OK):
            raise WikiError("register %s sa nedá načítať (do priečinka %s sa nedá vojsť: %s); výpis by bol neúplný"
                            % (live.relpath, os.path.dirname(live.relpath), os.strerror(errno.EACCES)))
        raise WikiError("register %s chýba; výpis by bol neúplný, spusti `tools/wiki/wiki check`" % live.relpath)
    regs = [records.live[name]] + ([records.archive[name]] if archived and name in records.archive else [])
    for reg in regs:
        if not reg.loaded:
            raise WikiError("register %s sa nedá načítať (%s); výpis by bol neúplný, spusti `tools/wiki/wiki check`"
                            % (reg.relpath, "; ".join(reg.fatal) or "neznámy dôvod"))
    if archived:
        build.require_archives(cfg, records, what, (name,))


def tasks(cfg, args):
    records = Records(cfg)
    _require_loaded(cfg, records, "tasks", args.all)
    items = _with_archive(records, "tasks") if args.all else list(records.tasks)
    everyone = items
    if args.open:
        items = [t for t in items if t.get("status") not in schema.TASK_CLOSED]
    if args.status:
        items = [t for t in items if t.get("status") == args.status]
    if args.owner is not None:
        owner = _person_filter(records, "--owner", args.owner, everyone, ("owner",))
        items = [t for t in items if t.get("owner") == owner]
    if args.person is not None:
        person = _person_filter(records, "--person", args.person, everyone, ("owner", "with", "waiting_on"))
        items = [t for t in items if any(_has(t, f, person) for f in ("owner", "with", "waiting_on"))]
    if args.waiting_on is not None:
        waiting_on = _person_filter(records, "--waiting-on", args.waiting_on, everyone, ("waiting_on",))
        items = [t for t in items if _has(t, "waiting_on", waiting_on)]
    if args.gate is not None:
        gate = _gate_filter(cfg, args.gate, everyone)
        items = [t for t in items if t.get("gate") == gate]
    if args.priority:
        items = [t for t in items if t.get("priority") == args.priority]
    wanted = wanted_ids(args.id)
    if args.id:
        items = [t for t in items if t["id"] in wanted]
    if args.overdue:
        today = datetime.date.today()
        items = [t for t in items if t.get("due") and t["due"] < today and t.get("status") not in schema.TASK_CLOSED]
    items.sort(key=lambda t: (t.get("priority", 9), natural_key(t["id"])))
    out = []
    for t in items:
        head = "%s  P%s  %s  %s  [%s]" % (t["id"], t.get("priority", "?"), t.get("status", "?"),
                                          t.get("owner", "?"), t.get("gate", "-"))
        out.append("%s  %s" % (head, t.get("title", "")))
        extra = ["termín %s" % t["due"]] if t.get("due") else []
        for field, label in (("with", "s"), ("waiting_on", "čaká na"), ("blocked_by", "drží ju"),
                             ("links", "odkazy"), ("work", "práca"), ("sources", "zdroje")):
            if t.get(field):
                extra.append("%s: %s" % (label, ", ".join(t[field])))
            if field == "blocked_by" and records.holding(t["id"]):
                extra.append("otázky: %s" % ", ".join(records.holding(t["id"])))
        if extra:
            out.append("    " + " · ".join(extra))
        if t.get("note") and (args.id or args.verbose):
            out.append("    poznámka (%s): %s" % (t.get("updated", "?"), " ".join(t["note"].split())))
    out.append("-- %s%s%s" % (plural(len(items), "úloha", "úlohy", "úloh"),
                              _closed_hint(args.status, schema.TASK_CLOSED, args.all or args.open),
                              _missing(wanted, items, args.all)))
    out.extend(_notes(records, "tasks", args.all))
    return output_text(out)


def questions(cfg, args):
    records = Records(cfg)
    _require_loaded(cfg, records, "questions", args.all)
    items = _with_archive(records, "questions") if args.all else list(records.questions)
    everyone = items
    if args.open:
        items = [q for q in items if q.get("status") == "open"]
    if args.status:
        items = [q for q in items if q.get("status") == args.status]
    if args.ask is not None:
        ask = _person_filter(records, "--ask", args.ask, everyone, ("ask",))
        items = [q for q in items if _has(q, "ask", ask)]
    if args.owner is not None:
        owner = _person_filter(records, "--owner", args.owner, everyone, ("owner",))
        items = [q for q in items if q.get("owner") == owner]
    if args.blocks is not None:
        blocks = _blocks_filter(cfg, records, args.blocks, everyone)
        items = [q for q in items if _has(q, "blocks", blocks)]
    wanted = wanted_ids(args.id)
    if args.id:
        items = [q for q in items if q["id"] in wanted]
    items.sort(key=lambda q: natural_key(q["id"]))
    out = []
    for q in items:
        out.append("%s  %s  → %s  %s" % (q["id"], q.get("status", "?"), ", ".join(q.get("ask", [])),
                                         q.get("question", "")))
        extra = []
        if q.get("why"):
            extra.append("prečo: %s" % " ".join(q["why"].split()))
        if q.get("blocks"):
            extra.append("drží: %s" % ", ".join(q["blocks"]))
        if q.get("owner"):
            extra.append("zháňa: %s" % q["owner"])
        extra.append("od %s" % q.get("raised", "?"))
        if q.get("sources") and args.verbose:
            extra.append("zdroje: %s" % ", ".join(q["sources"]))
        out.append("    " + " · ".join(extra))
        if q.get("answer"):
            out.append("    odpoveď: %s" % " ".join(q["answer"].split()))
    out.append("-- %s%s%s" % (plural(len(items), "otázka", "otázky", "otázok"),
                              _closed_hint(args.status, schema.QUESTION_CLOSED, args.all or args.open),
                              _missing(wanted, items, args.all)))
    out.extend(_notes(records, "questions", args.all))
    return output_text(out)


def _decision_pages(cfg):
    return [rel for rel in list_pages(cfg) if rel.startswith("wiki/decisions/")]


def next_id(cfg, prefix):
    """Ďalšie voľné ID: Q (otázky), D (rozhodnutia), iný prefix = úlohy s tým prefixom. Prefix, ktorý už
    úlohy majú, sa použije bez ohľadu na veľkosť písmen: `wiki id p` nezačne vedľa P1 nový rad p1."""
    if not re.match(r"^[A-Za-z][A-Za-z-]*$", prefix):
        raise WikiError("prefix ID sú písmená, napr. `wiki id Q`, `wiki id D` alebo `wiki id P` pre úlohy P1, P2, …")
    prefix = prefix.rstrip("-")
    if prefix.upper() in ("Q", "D"):
        prefix = prefix.upper()
    if prefix == "Q":
        records = Records(cfg)
        # rozbitý register nie je prázdny: Q-001 by bolo zlé
        _require_loaded(cfg, records, "questions", True, "voľné ID neviem určiť")
        used = [int(i[2:]) for i in records.ids("questions") if schema.QUESTION_ID_RE.match(i)]
        return "Q-%03d" % (max(used or [0]) + 1)
    if prefix == "D":
        used = [int(decision_id(rel)[2:]) for rel in _decision_pages(cfg) if decision_id(rel)]
        return "D-%03d" % (max(used or [0]) + 1)
    pattern = re.compile(r"^(%s)(-?)(\d+)$" % re.escape(prefix), re.I)
    records = Records(cfg)
    _require_loaded(cfg, records, "tasks", True, "voľné ID neviem určiť")
    hits = [pattern.match(i) for i in records.ids("tasks")]
    hits = [m for m in hits if m]
    if not hits:
        return "%s1" % prefix
    top = max(hits, key=lambda m: int(m.group(3)))
    used = prefix if any(m.group(1) == prefix for m in hits) else top.group(1)
    return "%s%s%0*d" % (used, top.group(2), len(top.group(3)), int(top.group(3)) + 1)


def recent(cfg, count=15, include_work=False):
    # S `--work` obmedzí počet git (`-n`). Bez neho sa commity `work:` odfiltrujú až tu: `--invert-grep
    # --grep=^work:` by vyradil aj commit, ktorého telo má riadok `work:`, a séria `work:` by zakryla ostatné.
    limit = ["-n", str(count)] if include_work else []
    res = git(["log", "--date=short", "--format=%x1e%h%x1f%ad%x1f%s%x1f%b"] + limit + ["--", "wiki"],
              cfg.root, check=False)
    if res.returncode != 0:
        raise WikiError("git log zlyhal: %s" % res.stderr.strip())
    out = []
    shown = 0
    for chunk in res.stdout.split("\x1e"):
        if not chunk.strip():
            continue
        sha, date, subject, body = (chunk.split("\x1f") + ["", "", ""])[:4]
        if subject.startswith("work:") and not include_work:
            continue
        out.append("%s %s %s" % (date, sha, subject))
        for line in body.strip().split("\n"):
            if line.strip():
                out.append("    " + line.strip())
        shown += 1
        if shown >= count:
            break
    return output_text(out) if out else "žiadne commity vo wiki/"


def _is_glob(path):
    return any(char in path for char in "*?[")


def _in_tree(clone, rev, path):
    """Je cesta (súbor, priečinok alebo vzor ako `tools/*.py`) v strome daného commitu?

    Vzor sa číta rovnako ako v `git diff -- <vzor>`: `*` prejde aj cez lomku.
    """
    if git(["cat-file", "-e", "%s:%s" % (rev, path.rstrip("/"))], clone.path, check=False).returncode == 0:
        return True
    if not _is_glob(path):
        return False
    if rev not in clone.trees:
        listing = git(["ls-tree", "-r", "--name-only", "-z", rev], clone.path, check=False)
        clone.trees[rev] = [name for name in listing.stdout.split("\0") if name]
    return any(fnmatch.fnmatchcase(name, path) for name in clone.trees[rev])


CODE_KEYS = ("repo", "paths", "verified_at")
# Položka `code`: repo (None = predvolené `repo` z wiki.yaml), cesty, commit, prečo sa nedá overiť (None = dá).
CodeItem = collections.namedtuple("CodeItem", "repo paths at why")


def _code_spec(spec):
    """[CodeItem] z hlavičky `code` (mapa alebo zoznam máp), alebo dôvod, prečo sa nedá overiť. Hodnotí len tvar."""
    items = [spec] if isinstance(spec, dict) else spec
    if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
        return "`code` musí byť mapa s `paths` a `verified_at`, alebo zoznam takých máp; oprav hlavičku"
    out = []
    for item in items:
        unknown = [str(key) for key in item if key not in CODE_KEYS]
        if unknown:
            return "`code` má neznámy kľúč `%s` (povolené: %s); oprav hlavičku" % (
                printable(unknown[0]), ", ".join("`%s`" % key for key in CODE_KEYS))
        repo = item.get("repo")
        if "repo" in item and not one_line(repo):
            return ("`code.repo` musí byť neprázdny text v jednom riadku bez riadiacich znakov (`repo` alebo položka "
                    "`repos` z wiki.yaml); oprav `code.repo`")
        paths = item.get("paths")
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
            return ("`code.paths` musí byť neprázdny zoznam ciest (text), napr. `paths: [src/sklad/]`; "
                    "oprav `code.paths`")
        if any("\0" in p for p in paths):       # iné riadiace znaky názov súboru mať smie; s týmto git ani nespustíš
            return "`code.paths` má cestu s nulovým znakom; oprav `code.paths`"
        at = item.get("verified_at")
        if isinstance(at, int) and not isinstance(at, bool):
            at = str(at)                # SHA zo samých číslic prečíta YAML ako číslo
        if not isinstance(at, str) or not at.strip() or at.strip().startswith("-") or "\0" in at:
            return "`code.verified_at` musí byť commit vnoreného repa (SHA); oprav `code.verified_at`"
        out.append(CodeItem(repo.strip() if repo else None, [p.strip() for p in paths], at.strip(), None))
    return out


def code_targets(cfg, items):
    """Položky z `_code_spec` proti wiki.yaml: ([CodeItem s doplneným repom], None), alebo ([], dôvod za celú tému)."""
    allowed = [repo for repo in [cfg.repo] + cfg.repos if repo]
    names = ", ".join("`%s`" % repo for repo in allowed)
    out, seen = [], set()
    for item in items:
        repo = item.repo or cfg.repo
        if repo in seen:
            return [], ("%s; jedno repo má mať v `code` jednu položku" % (
                "`code` má repo `%s` viackrát" % repo if repo else "viac položiek `code` nemá `repo`"))
        seen.add(repo)
        why = None
        if repo is None:
            why = "vo wiki.yaml nie je `repo`, doplň `code.repo`" + (" (povolené: %s)" % names if names else "")
        elif repo not in allowed:
            why = "`code.repo: %s` nie je vo wiki.yaml; %s" % (
                repo, "povolené: " + names if names else "projekt nemá `repo` ani `repos`")
        out.append(item._replace(repo=repo, why=why))
    return out, None


def drift(cfg):
    """Vráti (text, kód): 0 bez driftu, 1 drift, 2 nedá sa overiť."""
    pages = [p for p in load_pages(cfg) if p.section == "topics"]
    # Z chybnej hlavičky sa nedá zistiť ani to, či téma `code` má.
    broken = ["NEOVERENÉ %s: %s" % (p.relpath, "; ".join(p.meta_problems))
              for p in sorted(pages, key=lambda p: p.relpath) if p.meta_problems]
    lines, code = _drift_topics(cfg, [p for p in pages if not p.meta_problems and p.meta.get("code") is not None])
    # názvy stránok, `code`, `repo` aj text gitu: na riadiace znaky stačí jedno miesto
    return output_text(lines + broken), max(code, 2 if broken else 0)


class _Clone(object):
    """Sledované repo: cesta, krátke SHA `HEAD` a prečo sa nedá čítať (`problem`, None = dá)."""

    def __init__(self, cfg, name):
        self.dot = name == "."
        self.path = cfg.root if self.dot else os.path.join(cfg.root, name)
        self.trees = {}         # commit -> súbory
        self.head = None
        self.problem = None
        if not os.path.isdir(self.path):
            self.problem = "repo `%s` tu nie je" % name
            return
        reason = ""
        try:
            top = git(["rev-parse", "--show-toplevel"], self.path, check=False)
            head = git(["rev-parse", "--short", "HEAD"], self.path, check=False)
            # priečinok bez vlastného .git by git čítal ako súčasť repa wiki okolo neho
            if (top.returncode == 0 and head.returncode == 0
                    and os.path.samefile(top.stdout.rstrip("\r\n"), self.path)):
                self.head = head.stdout.strip()
                return
        except OSError:
            pass
        except WikiError as exc:        # priečinok bez práva na čítanie: git sa v ňom ani nespustí
            reason = " (%s)" % exc
        self.problem = ("koreň projektu nie je koreň git repozitára s aspoň jedným commitom" if self.dot
                        else "`%s` nie je git repozitár alebo sa nedá čítať" % name) + reason


def _drift_topics(cfg, topics):
    """(riadky výstupu, kód ako v `drift`) za témy s čitateľnou hlavičkou."""
    if not topics:
        return ["žiadna téma nemá v hlavičke `code`"], 0
    plan = []           # (stránka, položky, dôvod za celú tému)
    several = not cfg.repo and bool(cfg.repos)      # inak výstup ako s jediným repom
    for page in sorted(topics, key=lambda p: p.relpath):
        items = _code_spec(page.meta["code"])
        if isinstance(items, str):
            plan.append((page, [], items))
            continue
        several = several or any(item.repo not in (None, cfg.repo) for item in items)
        plan.append((page,) + code_targets(cfg, items))
    if not several and not cfg.repo:
        return ["vo wiki.yaml nie je `repo`, témy s `code` sa nedajú overiť"], 2
    used = set(item.repo for _page, items, _why in plan for item in items if not item.why)
    clones = dict((name, _Clone(cfg, name)) for name in [cfg.repo] + cfg.repos
                  if name and (name in used or not several and name == cfg.repo))
    if not several and clones[cfg.repo].problem:
        return ["%s; NEOVERENÉ" % clones[cfg.repo].problem], 2
    out = ["repo %s @ %s" % (name, clone.head) for name, clone in clones.items() if not clone.problem]
    code = 0
    for page, items, problem in plan:
        if problem:
            out.append("NEOVERENÉ %s: %s" % (page.relpath, problem))
            code = 2
        for item in items:
            why = item.why or clones[item.repo].problem
            status, text = (2, why) if why else _drift_item(clones[item.repo], item)
            label = page.relpath if item.repo in (None, cfg.repo) else "%s [%s]" % (page.relpath, item.repo)
            out.append(("ok %s (%s)", "DRIFT %s: %s", "NEOVERENÉ %s: %s")[status] % (label, text))
            code = max(code, status)
    return out, code


def _drift_item(clone, item):
    """(0 bez zmeny | 1 drift | 2 neoverené, text) jednej položky `code` v repe, ktoré sa dá čítať."""
    repo, at = clone.path, item.at
    again = "over tému znova a nastav nový `verified_at`"
    resolved = git(["rev-parse", "--verify", "--quiet", at + "^{commit}"], repo, check=False)
    sha = resolved.stdout.strip()
    if resolved.returncode != 0 or not sha:
        return 2, ("commit %s v repe nie je (rebase alebo amend?); %s" % (at, again) if clone.dot
                   else "commit %s v klone nie je; dorovnaj klon" % at)
    ancestor = git(["merge-base", "--is-ancestor", sha, "HEAD"], repo, check=False)
    if ancestor.returncode == 1:
        return 2, ("commit %s nie je predkom HEAD (rebase, amend alebo iná vetva); %s" % (at, again) if clone.dot
                   else "klon je starší než %s alebo je na inej vetve; dorovnaj klon" % at)
    if ancestor.returncode != 0:
        return 2, "git merge-base zlyhal (%s)" % " ".join(ancestor.stderr.split())
    missing = [p for p in item.paths if not _in_tree(clone, sha, p) and not _in_tree(clone, "HEAD", p)]
    if missing:
        what = "; ".join(
            ("vzoru `%s` v repe nič nezodpovedá" if _is_glob(p) else "cesta `%s` v repe nie je") % p
            for p in missing)
        return 2, "%s ani na %s, ani na HEAD; oprav `code.paths`" % (what, at)
    diff = git(["diff", "--name-only", sha, "HEAD", "--"] + item.paths, repo, check=False)
    if diff.returncode != 0:
        return 2, "git diff zlyhal (%s)" % " ".join(diff.stderr.split())
    files = [f for f in diff.stdout.split("\n") if f]
    if files:
        return 1, "od %s sa zmenilo %s" % (at, ", ".join(files))
    return 0, "od %s bez zmeny" % at
