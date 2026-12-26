"""`wiki agenda <slug>`: čo človek dlží a čo naňho čaká, naprieč projektmi org vrstvy.

Len číta: žiadny zápis, žiadny `wiki build`. Projekt, ktorý sa nedá prečítať, agendu nezhodí.
"""
import datetime

from . import config, schema
from .org import Org
from .pages import Page, decision_id, list_pages
from .query import match_people, similar
from .records import Records
from .util import WikiError, natural_key, plural

GROUPS = ("Dlží", "Čaká sa naňho", "Spolupracuje", "Zháňa odpoveď", "Rozhoduje")


class Unavailable(Exception):
    pass


def _load_project(path):
    """(cfg, records, poznámky), alebo Unavailable s dôvodom (chýba, sandbox, register sa nedá načítať,
    staršia schéma). Register, ktorý sa načítal, ale má chyby, projekt nevyradí: je to poznámka."""
    try:
        cfg = config.load(path)
        recs = Records(cfg)
    except WikiError as exc:
        raise Unavailable(str(exc))
    except (OSError, ValueError) as exc:
        raise Unavailable(getattr(exc, "strerror", None) or str(exc))
    remarks = []
    for name in ("tasks", "questions"):
        reg = recs.live[name]
        if not reg.exists:
            raise Unavailable("chýba %s (staršia schéma wiki?)" % reg.relpath)
        if not reg.loaded:
            raise Unavailable("register %s sa nedá načítať (%s); spusti tam `wiki check`"
                              % (reg.relpath, "; ".join(reg.fatal)))
        count = reg.error_count()
        if count:
            remarks.append("register %s má chyby (%d); položky vypisujem, ale niektoré môžu chýbať alebo byť "
                           "neúplné; spusti tam `wiki check`" % (reg.relpath, count))
    return cfg, recs, remarks


def _people(org, loaded):
    """slug -> (meno, tvary pre hľadanie); org vrstva má prednosť pred projektmi."""
    out = {}
    sources = [org.items("people")] if org is not None else []
    sources += [recs.live["people"].items for _name, _cfg, recs, _decisions in loaded]
    for items in sources:
        for it in items:
            name = it.get("name", "")
            surname = name.split()[-1:] if it.get("kind") == "person" and len(name.split()) > 1 else []
            slug_forms = out.setdefault(it["slug"], (name, []))[1]
            slug_forms.extend(f for f in [name] + it.get("aliases", []) + surname if f and f not in slug_forms)
    return out


def resolve(term, people):
    """Slug podľa slugu, mena alebo aliasu (ako `wiki find`). Neznámy je chyba s návrhom podobných."""
    if term in people:
        return term
    known = dict((slug, forms) for slug, (_name, forms) in people.items())
    hits = match_people(term, known)
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise WikiError("`%s` je nejednoznačné: %s; zadaj slug" % (term, ", ".join(hits)))
    close = similar(term, known)
    raise WikiError("`%s` nepoznám (ľudia z org vrstvy a projektov)%s" % (
        term, "; podobné: %s" % ", ".join(close) if close else "; podobný slug nie je"))


def _projects(cfg, org_path):
    """(org alebo None, [(názov, cesta)], poznámky, z nich tie, ktoré hovoria, čo sa nedalo prečítať či použiť).

    Org vrstva sa použije aj čiastočne: bez čitateľného `org.yaml` agenda číta len aktuálny projekt,
    ale ľudí z prečítaných registrov org vrstvy pozná. Každý problém org vrstvy je poznámka.
    """
    notes, trouble = [], []
    org = None
    if org_path:
        org = Org(org_path)
        if not org.readable:
            raise WikiError("org vrstva %s sa nedá prečítať: %s" % (org.path, "; ".join(m for _r, m in org.problems)))
    elif cfg is not None and cfg.org:
        org = Org(cfg.org)
    if org is not None:
        trouble.extend("org vrstva: %s%s" % (org.display(rel) + ": " if rel else "", msg) for rel, msg in org.problems)
    if org is None or not org.readable:
        if cfg is None:
            raise WikiError("agenda potrebuje projekt alebo --org <cesta k org vrstve>")
        if org is None and cfg.data.get("org") is not None:
            trouble.append("`org` vo wiki/wiki.yaml nie je cesta k org vrstve (%r), je to chybná konfigurácia "
                           "(pozri `wiki check`); agenda len z projektu %s" % (cfg.data.get("org"), cfg.project))
        elif org is None:
            notes.append("bez org vrstvy: agenda len z projektu %s" % cfg.project)
        else:
            trouble.append("projekty z org.yaml nepoznám; agenda len z projektu %s" % cfg.project)
        return org, [(cfg.project, cfg.root)], trouble + notes, trouble
    projects = list(org.projects)
    if cfg is not None and not org.lists(cfg.root):
        projects.insert(0, (cfg.project, cfg.root))
        notes.append("projekt %s nie je v org.yaml; čítam ho tiež" % cfg.project)
    return org, projects, trouble + notes, trouble


def run(cfg, term, org_path=None, verbose=False, today=None):
    """Vráti (text, kód): 0 = aspoň jeden projekt prečítaný, 1 = žiadny."""
    today = today or datetime.date.today()
    org, projects, notes, trouble = _projects(cfg, org_path)
    loaded, missing = [], []
    for name, path in projects:
        try:
            pcfg, recs, remarks = _load_project(path)
        except Unavailable as exc:
            missing.append("nedostupné: %s (%s)" % (name, " ".join(str(exc).split())))
            continue
        notes.extend("poznámka: %s: %s" % (name, remark) for remark in remarks)
        people_reg = recs.live["people"]
        if people_reg.exists and not people_reg.loaded:         # mená a aliasy odtiaľ by chýbali potichu
            line = ("%s: register %s sa nedá načítať (%s); ľudí z neho nepoznám, spusti tam `wiki check`"
                    % (name, people_reg.relpath, "; ".join(people_reg.fatal) or "neznámy dôvod"))
            notes.append("poznámka: %s" % line)
            trouble.append(line)
        try:
            decisions, broken = _open_decisions(pcfg)
        except (WikiError, OSError) as exc:         # nečitateľný priečinok nesmie zhodiť celú agendu
            decisions, broken = [], []
            line = "%s: rozhodnutia sa nedajú prečítať (%s); v agende chýbajú" % (
                name, getattr(exc, "strerror", None) or exc)
            notes.append("poznámka: %s" % line)
            trouble.append(line)
        if broken:
            notes.append("poznámka: %s: %s s chybnou hlavičkou som vynechal (%s); spusti tam `wiki check`"
                         % (name, plural(len(broken), "rozhodnutie", "rozhodnutia", "rozhodnutí"), ", ".join(broken)))
        loaded.append((name, pcfg, recs, decisions))
    people = _people(org, loaded)
    try:
        slug = resolve(term, people)
    except WikiError as exc:
        if not (trouble or missing):
            raise
        raise WikiError("%s\nčo sa nepodarilo prečítať alebo použiť:\n%s" % (
            exc, "\n".join("  " + line for line in trouble + missing))) from None
    display = people[slug][0] or slug
    groups = dict((title, []) for title in GROUPS)
    for order, (name, pcfg, recs, decisions) in enumerate(loaded):
        gates = set(pcfg.gate_ids)
        for t in recs.tasks:
            if t.get("status") in schema.TASK_CLOSED:
                continue
            key = (t.get("priority", 9), order, natural_key(t["id"]))
            if t.get("owner") == slug:
                groups["Dlží"].append((0,) + key + (_task(t, name, today, verbose),))
            elif slug in t.get("waiting_on", []):
                groups["Čaká sa naňho"].append(key + (_task(t, name, today, verbose),))
            elif slug in t.get("with", []):
                groups["Spolupracuje"].append(key + (_task(t, name, today, verbose),))
        for q in recs.questions:
            if q.get("status") != "open":
                continue
            key = (order, natural_key(q["id"]))
            if slug in q.get("ask", []):
                groups["Dlží"].append((1, 9) + key + (_question(q, name, gates, verbose),))
            elif q.get("owner") == slug:
                groups["Zháňa odpoveď"].append(key + (_question(q, name, gates, verbose),))
        for ident, meta in decisions:
            # Kto má rozhodnúť; kým to nik neurčil, rozhodnutie drží ten, kto ho navrhol.
            who = meta.get("decided_by") or meta.get("proposed_by")
            if isinstance(who, str) and who.strip() == slug:
                groups["Rozhoduje"].append((order, natural_key(ident), _decision(ident, meta, name)))
    out = ["agenda: %s (%s) · projekty: %s" % (display, slug, ", ".join(n for n, *_r in loaded) or "žiadny")]
    out.extend(notes)
    out.extend(missing)
    for title in GROUPS:
        rows = sorted(groups[title], key=lambda row: row[:-1])
        if not rows:
            continue
        out.append("")
        out.append(title)
        for row in rows:
            out.extend(row[-1])
    counts = ", ".join("%s %d" % (title.lower(), len(groups[title])) for title in GROUPS if groups[title])
    total = sum(len(rows) for rows in groups.values())
    out.append("")
    out.append("-- spolu %d%s" % (total, ": %s" % counts if counts else ""))
    return "\n".join(out), 0 if loaded else 1


def _open_decisions(cfg):
    """([(D-NNN, hlavička)] navrhnutých rozhodnutí projektu, [stránky rozhodnutí s chybnou hlavičkou])."""
    out, broken = [], []
    for relpath in list_pages(cfg):         # číta len stránky rozhodnutí, nie celú wiki (ako `wiki id D`)
        ident = decision_id(relpath)
        if ident is None or not relpath.startswith("wiki/decisions/"):
            continue
        meta, problems = Page(cfg.root, relpath).validate_meta()
        if problems:
            broken.append(ident)
        elif meta.get("status") == "proposed":
            out.append((ident, meta))
    return out, broken


def _decision(ident, meta, project):
    parts = ["%s  %s" % (ident, meta.get("title", "")), project, "navrhnuté %s" % meta.get("date", "?")]
    if not meta.get("decided_by"):
        parts.append("kto rozhodne (`decided_by`), nie je určené, preto podľa `proposed_by`")
    return ["  " + " · ".join(parts)]


def _task(t, project, today, verbose):
    parts = ["%s  P%s  %s" % (t["id"], t.get("priority", "?"), t.get("title", "")), project]
    if t.get("gate"):
        parts.append("brána %s" % t["gate"])
    if t.get("due"):
        parts.append("termín %s%s" % (t["due"], " po termíne" if t["due"] < today else ""))
    lines = ["  " + " · ".join(parts)]
    if verbose and t.get("note"):
        lines.append("      poznámka: %s" % " ".join(t["note"].split()))
    return lines


def _question(q, project, gates, verbose):
    parts = ["%s  %s" % (q["id"], q.get("question", "")), project]
    held = [ref for ref in q.get("blocks", []) if ref in gates]
    if held:
        parts.append("brána %s" % ", ".join(held))
    lines = ["  " + " · ".join(parts)]
    if verbose and q.get("why"):
        lines.append("      prečo: %s" % " ".join(q["why"].split()))
    return lines
