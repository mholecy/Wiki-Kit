"""`wiki build`: kanonický tvar registrov, archivácia uzavretých položiek, generované prehľady.

Čo sa zapíše, závisí len od obsahu súborov vo wiki. Nikdy nie od dnešného dátumu ani od gitu, inak by kontrola
„sedí s čerstvým vygenerovaním“ padala sama od seba. Posledný commit rozhoduje len o tom, či sa vôbec zapisuje:
archív, ktorý je v ňom a na disku chýba, build zastaví.
"""
import os
import shlex

from . import schema
from .config import RepoPlace, fold_path
from .pages import _code_spans, decision_id, list_pages, load_pages, nfc
from .records import NOT_A_FILE, Records
from .util import WikiError, git, natural_key, plural, unreadable_reason, write, words

MARK = "<!-- GENEROVANÉ príkazom `wiki build`. Neupravuj ručne: zmeň records/, decisions/ alebo wiki.yaml. -->"
BRIEF_CAPS = {"tasks": 12, "questions": 10, "proposed": 8, "work": 10}
BRIEF_MIN = 3


def _more(count, neuter=False):
    """„ďalšia 1“, „ďalšie 2“, „ďalších 5“ (úlohy, otázky, stránky); rozhodnutie: „ďalšie 1“."""
    return plural(count, "ďalšie %d" if neuter else "ďalšia %d", "ďalšie %d", "ďalších %d")


def _label(value):
    return schema.LABELS.get(value, str(value))


def _text(value):
    """Nadpis či otázka v zozname: jeden riadok, hranaté zátvorky nevytvoria odkaz. V kóde (`` `a[]` ``) ostanú, ako sú:
    odkaz v ňom nevznikne a lomka by sa zobrazila."""
    text, out, pos = " ".join(str(value).split()), [], 0
    for start, end in _code_spans(text) + [(len(text), len(text))]:
        out.extend([text[pos:start].replace("[", "\\[").replace("]", "\\]"), text[start:end]])
        pos = end
    return "".join(out)


def _href(relpath):
    """Cieľ odkazu na stránku (cesta od `wiki/`); s medzerou či zátvorkou v `<…>`, inak by odkaz nefungoval."""
    target = relpath[len("wiki/"):].replace("%", "%25").replace("#", "%23").replace("<", "%3C").replace(">", "%3E")
    return "<%s>" % target if any(ch in target for ch in " \t()") else target


def _open_tasks(records):
    return [t for t in records.tasks if t.get("status") not in schema.TASK_CLOSED]


def _open_questions(records):
    return [q for q in records.questions if q.get("status") == "open"]


def _gate_order(cfg):
    order = dict((gid, pos) for pos, gid in enumerate(cfg.gate_ids))
    return lambda item: (order.get(item.get("gate"), len(order)), item.get("priority", 9), natural_key(item["id"]))


def _task_line(task, records):
    bits = ["`%s` %s — %s" % (task["id"], _text(task.get("title", "")), _label(task.get("status"))),
            "vlastník %s" % task.get("owner", "?")]
    if task.get("due"):
        bits.append("termín %s" % task["due"])
    if task.get("waiting_on"):
        bits.append("čaká na %s" % ", ".join(task["waiting_on"]))
    if task.get("blocked_by"):
        bits.append("drží ju %s" % ", ".join(task["blocked_by"]))
    if records.holding(task["id"]):
        bits.append("otázky %s" % ", ".join(records.holding(task["id"])))
    return "- " + " · ".join(bits)


def _decisions(pages):
    out = []
    for page in pages:
        if page.section != "decisions":
            continue
        ident = decision_id(page.relpath)
        if ident is None:
            continue
        meta = page.meta if isinstance(page.meta, dict) else {}
        out.append((ident, page, meta))
    return sorted(out, key=lambda row: natural_key(row[0]))


def brief(cfg, records, pages):
    """Brief v rozpočte slov: keď sa nezmestí, skracuje vždy najdlhší zoznam (deterministicky)."""
    caps = dict(BRIEF_CAPS)
    limit = cfg.limits["brief_words"]
    while True:
        text = _brief(cfg, records, pages, caps)
        longest = max(sorted(caps), key=lambda key: caps[key])
        if words(text) <= limit or caps[longest] <= BRIEF_MIN:
            return text
        caps[longest] -= 1


def _brief(cfg, records, pages, caps):
    tasks = _open_tasks(records)
    questions = _open_questions(records)
    lines = [MARK, "# %s — stav" % cfg.project, ""]
    if cfg.gates:
        lines.append("## Brány")
        for gate in cfg.gates:
            gid = gate["id"]
            mine = [t for t in tasks if t.get("gate") == gid]
            top = [t for t in mine if t.get("priority") == 1]
            # Každá otázka raz: kto drží bránu priamo, nepočíta sa znova cez jej úlohy.
            direct = [q for q in questions if gid in q.get("blocks", [])]
            mine_ids = set(t["id"] for t in mine)
            via = [q for q in questions if q not in direct and mine_ids & set(q.get("blocks", []))]
            lines.append("- **%s** %s — %s · otvorené úlohy %d (s prioritou 1: %d) · otázky, ktoré ju držia: "
                         "priamo %d, cez úlohy %d" % (gid, gate["title"], _label(gate.get("status", "open")),
                                                       len(mine), len(top), len(direct), len(via)))
        lines.append("")
    top = sorted([t for t in tasks if t.get("priority") == 1], key=_gate_order(cfg))
    lines.append("## Úlohy s prioritou 1 (%d)" % len(top))
    lines.extend(_task_line(t, records) for t in top[:caps["tasks"]])
    if len(top) > caps["tasks"]:
        lines.append("- a %s: `wiki tasks --open --priority 1`" % _more(len(top) - caps["tasks"]))
    if not top:
        lines.append("- žiadne")
    lines.append("")
    gates = set(cfg.gate_ids)
    holding = sorted([q for q in questions if gates & set(q.get("blocks", []))], key=lambda q: natural_key(q["id"]))
    lines.append("## Otázky, ktoré držia bránu (%d)" % len(holding))
    for q in holding[:caps["questions"]]:
        chase = "; zháňa %s" % q["owner"] if q.get("owner") else ""
        lines.append("- `%s` → %s: %s (drží %s%s)" % (q["id"], ", ".join(q.get("ask", [])),
                                                     _text(q.get("question", "")),
                                                     ", ".join(q.get("blocks", [])), chase))
    if len(holding) > caps["questions"]:
        lines.append("- a %s: `wiki questions --open`" % _more(len(holding) - caps["questions"]))
    if not holding:
        lines.append("- žiadne")
    lines.append("")
    proposed = [(i, p, m) for i, p, m in _decisions(pages) if m.get("status") == "proposed"]
    lines.append("## Navrhnuté rozhodnutia (%d)" % len(proposed))
    for ident, page, meta in proposed[:caps["proposed"]]:
        lines.append("- [%s](%s) %s" % (ident, _href(page.relpath), _text(meta.get("title", ""))))
    if len(proposed) > caps["proposed"]:
        lines.append("- a %s v [catalog.md](catalog.md)" % _more(len(proposed) - caps["proposed"], neuter=True))
    if not proposed:
        lines.append("- žiadne")
    lines.append("")
    work = sorted([p for p in pages if p.section == "work" and p.meta.get("status") == "open"],
                  key=lambda p: p.relpath)
    lines.append("## Rozrobená práca (%d)" % len(work))
    for page in work[:caps["work"]]:
        lines.append("- [%s](%s) %s" % (_text(os.path.basename(page.relpath)), _href(page.relpath),
                                        _text(page.meta.get("title", ""))))
    if len(work) > caps["work"]:
        lines.append("- a %s v `work/`" % _more(len(work) - caps["work"]))
    if not work:
        lines.append("- žiadna")
    lines.append("")
    by_priority = [len([t for t in tasks if t.get("priority") == p]) for p in (1, 2, 3)]
    lines.append("## Kam ďalej")
    lines.append("- Otvorené úlohy: %d (priorita 1: %d, 2: %d, 3: %d) → `wiki tasks --open`" % (
        len(tasks), by_priority[0], by_priority[1], by_priority[2]))
    lines.append("- Otvorené otázky: %d → `wiki questions --open`" % len(questions))
    lines.append("- Témy a rozhodnutia: [catalog.md](catalog.md) · hľadanie: `wiki find <pojem>` · "
                 "posledné zmeny: `wiki recent`")
    return "\n".join(lines) + "\n"


def catalog(cfg, records, pages):
    lines = [MARK, "# %s — katalóg" % cfg.project, "", "## Témy"]
    topics = sorted([p for p in pages if p.section == "topics"], key=lambda p: p.relpath)
    for page in topics:
        meta = page.meta
        kind = " (rozcestník)" if meta.get("type") == "hub" else ""
        lines.append("- [%s](%s)%s — %s" % (_text(meta.get("title", os.path.basename(page.relpath))),
                                            _href(page.relpath), kind,
                                            " ".join(str(meta.get("summary", "")).split())))
    if not topics:
        lines.append("- žiadne")
    lines.append("")
    lines.append("## Rozhodnutia")
    rows = _decisions(pages)
    for status, title in (("decided", "Platné"), ("proposed", "Navrhnuté"), ("rejected", "Zamietnuté")):
        group = [r for r in rows if r[2].get("status") == status]
        if not group:
            continue
        lines.append("### %s" % title)
        for ident, page, meta in group:
            lines.append("- [%s](%s) %s" % (ident, _href(page.relpath), _text(meta.get("title", ""))))
    replaced = [r for r in rows if r[2].get("status") == "superseded"]
    if replaced:
        lines.append("### Nahradené")
        lines.append("- " + ", ".join("%s → %s" % (i, m.get("superseded_by", "?")) for i, _p, m in replaced))
    if not rows:
        lines.append("- žiadne")
    lines.append("")
    sources = len([p for p in pages if p.section == "sources"])
    lines.append("Zdrojov v `sources/`: %d. Ľudia, systémy a pojmy sú v `records/` (`wiki find <slug>`)." % sources)
    return "\n".join(lines) + "\n"


def _cell(value):
    return " ".join(str(value).split()).replace("|", "\\|")


def tracker(cfg, records, pages):
    tasks = sorted(_open_tasks(records), key=_gate_order(cfg))
    lines = [MARK, "# %s — úlohy" % cfg.project, ""]
    groups = [(g["id"], "%s — %s" % (g["id"], g["title"])) for g in cfg.gates] + [(None, "Bez brány")]
    known = set(cfg.gate_ids)
    for gid, title in groups:
        if gid is None:
            mine = [t for t in tasks if t.get("gate") not in known]
        else:
            mine = [t for t in tasks if t.get("gate") == gid]
        if not mine:
            continue
        lines.append("## %s (%d)" % (title, len(mine)))
        lines.append("| ID | P | Úloha | Vlastník | Stav | Termín | Čaká na | Drží ju | Poznámka |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for t in mine:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                _cell(t["id"]), t.get("priority", ""), _cell(t.get("title", "")), _cell(t.get("owner", "")),
                _label(t.get("status")), t.get("due", ""), _cell(", ".join(t.get("waiting_on", []))),
                _cell("; ".join(filter(None, [", ".join(t.get("blocked_by", [])),
                                             "otázky " + ", ".join(records.holding(t["id"]))
                                             if records.holding(t["id"]) else ""]))),
                _cell(t.get("note", ""))))
        lines.append("")
    if not tasks:
        lines.append("Žiadne otvorené úlohy.")
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def open_questions(cfg, records, pages):
    questions = sorted(_open_questions(records), key=lambda q: natural_key(q["id"]))
    lines = [MARK, "# %s — otvorené otázky" % cfg.project, ""]
    people = sorted(set(slug for q in questions for slug in q.get("ask", [])))
    for slug in people:
        mine = [q for q in questions if slug in q.get("ask", [])]
        lines.append("## %s (%d)" % (slug, len(mine)))
        for q in mine:
            tail = []
            if q.get("why"):
                tail.append("prečo: %s" % " ".join(q["why"].split()))
            if q.get("blocks"):
                tail.append("drží %s" % ", ".join(q["blocks"]))
            if q.get("owner"):
                tail.append("zháňa %s" % q["owner"])
            tail.append("od %s" % q.get("raised", "?"))
            lines.append("- `%s` %s (%s)" % (q["id"], _text(q.get("question", "")), "; ".join(tail)))
        lines.append("")
    if not questions:
        lines.append("Žiadne otvorené otázky.")
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def generate(cfg, records=None, pages=None):
    """Vráti {cesta od koreňa: text} pre všetky generované súbory."""
    records = records or Records(cfg)
    pages = pages if pages is not None else load_pages(cfg)
    return {
        "wiki/brief.md": brief(cfg, records, pages),
        "wiki/catalog.md": catalog(cfg, records, pages),
        "wiki/views/tracker.md": tracker(cfg, records, pages),
        "wiki/views/open-questions.md": open_questions(cfg, records, pages),
    }


def _pool(reg, arch):
    """Položky registra aj jeho archívu; zhodnú kópiu v oboch (prerušený build) berie raz."""
    live = dict((it[reg.key], it) for it in reg.items)
    return reg.items + [it for it in (arch.items if arch else []) if live.get(it[reg.key]) != it]


def register_steps(records):
    """[(cesta od koreňa, text)] v poradí zápisu registrov po úprave a archivácii.

    Súbor, ktorý položky získava, ide pred súbor, ktorý ich stráca: prerušený build tak nechá položku
    nanajvýš v oboch súboroch (zhodnú kópiu, ďalší build ju zlúči), nikdy v žiadnom. Keď build naraz
    archivuje aj vracia položku z archívu, živý register sa zapíše dvakrát: najprv s oboma skupinami,
    nakoniec bez archivovaných."""
    steps = []
    for name, reg in sorted(records.live.items()):
        arch = records.archive.get(name)
        pool = _pool(reg, arch)
        # Uzavreté idú do archívu; položka znovu otvorená v archíve sa vráti medzi živé.
        live = [it for it in pool if not reg.closed(it)]
        closed = [it for it in pool if reg.closed(it)]
        final_live = (reg.relpath, reg.canonical(live))
        if not (arch and (closed or arch.exists)):
            steps.append(final_live)
            continue
        final_arch = (arch.relpath, arch.canonical(closed))
        was_live = set(it[reg.key] for it in reg.items)
        leaving = [it for it in closed if it[reg.key] in was_live]          # records/ -> archive/
        arriving = [it for it in live if it[reg.key] not in was_live]       # archive/ -> records/
        if leaving and arriving:
            steps.extend([(reg.relpath, reg.canonical(live + leaving)), final_arch, final_live])
        elif arriving:
            steps.extend([final_live, final_arch])
        else:
            steps.extend([final_arch, final_live])
    return steps


def planned_registers(records):
    """Vráti {cesta od koreňa: text} registrov po úprave a archivácii (konečný stav)."""
    return dict(register_steps(records))


def missing_register(cfg, reg):
    """Veta o živom registri, ktorý na disku nie je (alebo sa k nemu nedá dostať), alebo None. Chýbajúci register
    nie je prázdny: `build` by ho založil prázdny a stratu by zakryl."""
    if reg.exists:
        return None
    try:
        os.stat(reg.path)
    except FileNotFoundError:
        return ("register chýba; obnov ho z gitu (`%s`), alebo ak má byť naozaj prázdny, založ ho "
                "s obsahom `[]`" % _restore(cfg, [reg.relpath]).get(reg.relpath, "git checkout HEAD -- " + reg.relpath))
    except OSError as exc:
        return unreadable_reason(exc)
    return NOT_A_FILE


def lost_archives(cfg, records, names=None):
    """[(cesta, veta)] archívov registrov, ktoré sú v poslednom commite, ale na disku chýbajú. Archív, ktorý ešte
    nevznikol, ani projekt bez gitu nevadí. `names`: len tieto registre. Archívy nenačíta."""
    rels = [records.archive.relpath(name) for name in (records.archive if names is None else names)]
    gone = [rel for rel in rels if not os.path.lexists(os.path.join(cfg.root, rel))]
    return [(rel, "archív je v poslednom commite, ale na disku chýba; obnov ho z gitu (`%s`), alebo ak ho naozaj "
                  "nechceš, založ ho s obsahom `[]`" % command)
            for rel, command in sorted(_restore(cfg, gone).items())]


def _restore(cfg, rels):
    """{cesta: príkaz, ktorý ju obnoví z posledného commitu} pre tie z `rels`, ktoré v ňom sú.
    Git môže mať priečinok zapísaný inak než disk (`Wiki/`); platí to, len keď disk písmená nerozlišuje. Cestu
    v inom zápise git nenájde, preto príkaz menuje tú z gitu. Projekt v podpriečinku má cestu od koreňa repa (`top`),
    lebo git by k nej pridal priečinok, ako je na disku; `literal`: `[a]` v jeho názve nie je vzor."""
    if not rels:
        return {}
    try:
        place = RepoPlace(cfg.root)
        res = git(["ls-tree", "-r", "-z", "--name-only", "HEAD"], place.top, check=False)
    except WikiError:
        return {}
    known = {}
    for path in res.stdout.split("\0") if res.returncode == 0 else []:
        own = place.own(path)
        if own is not None:
            known.setdefault(fold_path(own), []).append(path)
    out = {}
    for rel in rels:
        exact = place.project + "/" + rel if place.project else rel
        found = known.get(fold_path(rel), [])
        if exact in found or found and _folds_case(cfg.root):
            path = exact if exact in found else found[0]
            # NFD: git na macOS by cestu z príkazového riadka zložil do NFC a v commite ju nenašiel
            out[rel] = "git %scheckout HEAD -- %s" % (
                "-c core.precomposeunicode=false " if path != nfc(path) else "",
                shlex.quote(":(top,literal)" + path if place.project else path))
    return out


def _folds_case(root):
    """Je `WIKI/` na disku ten istý priečinok ako `wiki/`? Archív chýba, preto sa jeho dve cesty porovnať nedajú."""
    try:
        return os.path.samefile(os.path.join(root, "wiki"), os.path.join(root, "WIKI"))
    except OSError:
        return False


def require_archives(cfg, records, what, names=None):
    """Bez strateného archívu by build založil nový a stratu zakryl, `id` by dal použité ID druhýkrát a výpis
    s `--all` by tvrdil, že položka neexistuje: odmietnuť."""
    lost = lost_archives(cfg, records, names)
    if lost:
        raise WikiError("%s:\n%s" % (what, "\n".join("  %s: %s" % pair for pair in lost)))


def require_buildable(cfg, records, new=False):
    """WikiError s dôvodom, keď by build nemal nič zapísať. Pýta sa aj `check`, aby neradil build, ktorý
    odmietne. `new`: wiki práve založil `init`, archív v poslednom commite patril inej."""
    missing = [(reg.relpath, missing_register(cfg, reg)) for reg in records.live.values() if not reg.exists]
    if missing:
        raise WikiError("nič som nezapísal, chýbajúci register nie je prázdny:\n" +
                        "\n".join("  %s: %s" % pair for pair in missing))
    if not new:
        require_archives(cfg, records, "nič som nezapísal, stratený archív by nový zakryl")
    fatal = records.fatal()
    if fatal:
        raise WikiError("registre sa nedajú bezpečne prepísať, najprv oprav:\n" +
                        "\n".join("  %s: %s" % pair for pair in fatal))
    for name in records.archive:
        # Zhodná kópia v oboch súboroch je stopa prerušeného buildu, ten ju dokončí; rôzny obsah nie.
        live = dict((it["id"], it) for it in records.live[name].items)
        clash = set(it["id"] for it in records.archive[name].items if it["id"] in live and live[it["id"]] != it)
        if clash:
            raise WikiError("ID %s je v records/ aj v archive/ s rôznym obsahom; ak položku znova otváraš, zmaž jej "
                            "kópiu vo wiki/archive/%s.yaml, ak sú to dve rôzne položky, jednu premenuj" % (
                                ", ".join(sorted(clash)), name))
    list_pages(cfg)         # nečitateľný priečinok zastaví build skôr, než zapíše registre


def run(cfg, new=False):
    """Vykoná build. Vráti zoznam zmenených súborov (cesty od koreňa). `new` ako v `require_buildable`."""
    records = Records(cfg)
    require_buildable(cfg, records, new)
    changed = set()
    for rel, text in register_steps(records):
        if write(os.path.join(cfg.root, rel), text):
            changed.add(rel)
    # Bez zmeny registrov sú načítané registre presne tie na disku; inak ich treba načítať znova.
    for rel, text in sorted(generate(cfg, None if changed else records).items()):
        if write(os.path.join(cfg.root, rel), text):
            changed.add(rel)
    return sorted(changed)


def brief_words(cfg):
    path = os.path.join(cfg.root, "wiki/brief.md")
    from .util import read
    return words(read(path)) if os.path.isfile(path) else 0
