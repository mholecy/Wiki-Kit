"""`wiki check`: nič nemení, len overuje. Blokujúce chyby závisia len od obsahu súborov."""
import datetime
import hashlib
import os
import re
import shlex
import subprocess
from urllib.parse import unquote

from . import build, invariants, query, scaffold, schema
from .config import RepoPlace, fold_path, path_inside, paths_overlap
from .pages import (FREE_HEADINGS, GENERATED, HISTORY_HEADINGS, SKIP_DIRS, SUMMARY_ALIASES, SUMMARY_HEADING, Page,
                    decision_id, load_pages, nfc)
from .records import Records, cut_message, to_date
from .sensitive import _PHONE_LABEL, allowed_phone, decode, emails, phones, prepare, scannable  # noqa: F401 (_PHONE_LABEL: testy)
from .util import Finding, WikiError, decode_text, git, line_of, plural, read, unreadable_reason, version_key, words

BASELINE = "wiki/checks/baseline.txt"
# Nálezy, ktoré baseline nikdy neskrýva: opraví ich `wiki build` alebo hovoria, že kontrola niečo neoverila.
NEVER_KNOWN = ("generated-stale", "not-canonical", "raw-dirs", "staged", "unreadable", "unscanned")
WIKI_DIRS = tuple(schema.DIR_TYPES) + SKIP_DIRS + ("records", "checks")
LOOSE_PAGES = GENERATED + ("wiki/SCHEMA.md",)
INVARIANTS = invariants.INVARIANTS

_HASH = re.compile(r"`((?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40})`")
_SAME = re.compile(r"`([^`\n]+)`\s*(?:→|->|=>)\s*`\1`")
_BULLET = re.compile(r"^[-*]\s+\S")
_NESTED = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s")
_ANCHOR_LINK = re.compile(r"\]\(\s*#([^()\s]+)\s*\)")
_ANY_LINK = re.compile(r"\]\(\s*(?:<[^<>\n]*>|[^)\s]+)")
_DATED = re.compile(r"(\b\d{4}-\d{2}-\d{2}\b|^aktualiz)", re.I)


def _mask(value):
    value = value.strip()
    return value[:3] + "…" + value[-2:] if len(value) > 6 else "…"


def _digest(value):
    return hashlib.sha1(value.strip().encode("utf-8")).hexdigest()[:10]


def _bullets(lines):
    """[(prvý riadok, celý text)] odrážok prvej úrovne aj s riadkami, na ktoré je odrážka zalomená: po prázdny riadok
    alebo ďalšiu (aj vnorenú) odrážku."""
    out, open_ = [], False
    for line in lines:
        if _BULLET.match(line):
            out.append((line, [line]))
            open_ = True
        elif not line.strip() or _NESTED.match(line):
            open_ = False
        elif open_:
            out[-1][1].append(line)
    return [(first, "\n".join(parts)) for first, parts in out]


class Checker(object):
    def __init__(self, cfg, today=None):
        self.cfg = cfg
        self.today = today or datetime.date.today()
        self.out = []
        self.records = Records(cfg)
        self._lost = []           # (priečinok wiki, prečo sa nedá prečítať)
        self.pages = load_pages(cfg, lambda rel, why: self._lost.append((rel, why)))
        self.decisions = {}
        self._local = False
        self._fix = "spusti `wiki build`"       # rada pri súbore, ktorý opraví build
        self._unscanned = {}      # cesta -> prípona súboru, v ktorom sa e-maily a telefóny hľadať nedajú
        self._walked = set()      # súbory, na ktoré sken disku naozaj narazil (`sensitive_staged`)
        self._repo_place = None   # `_place`
        self._targets = {}        # cesta odkazu -> `_resolved`
        self._real_root = os.path.realpath(cfg.root)
        self._by_real = dict((os.path.realpath(p.path), p) for p in self.pages)   # kotvy iných stránok

    # -- pomocné ---------------------------------------------------------
    def err(self, code, path, msg, line=None, detail=None):
        self._add(Finding("error", code, path, msg, line, detail))

    def warn(self, code, path, msg, line=None, detail=None):
        self._add(Finding("warning", code, path, msg, line, detail))

    def _add(self, finding):
        finding.local = self._local
        self.out.append(finding)

    @staticmethod
    def _plain(rel):
        """Cesta bez `..`, `.` a bez začiatku v koreni disku. `sources/../wiki.yaml` začína správnym
        priečinkom, a predsa z neho vychádza, preto neplatí, aj keby na disku niekam viedla."""
        parts = rel.replace("\\", "/").rstrip("/").split("/")
        return not os.path.isabs(rel) and not any(part in ("", ".", "..") for part in parts)

    def _wiki_path_exists(self, rel):
        return self._plain(rel) and os.path.isfile(os.path.join(self.cfg.wiki, rel))

    def _link_problem(self, value):
        """Odkaz z registra: cesta od `wiki/`, voliteľne s kotvou. Vráti vetu, alebo None."""
        path, _, anchor = value.partition("#")
        if not path or not self._wiki_path_exists(path):
            return "neexistuje"
        if anchor:
            page = self._by_real.get(os.path.realpath(os.path.join(self.cfg.wiki, path)))
            if page is not None and nfc(anchor) not in page.anchors:
                return "kotva `#%s` na stránke nie je%s" % (anchor, page.closest_anchor(anchor))
        return None

    def _read(self, rel, level=None, consequence=""):
        """Text súboru (cesta od koreňa alebo absolútna). Nečitateľný súbor (právo, nie UTF-8) vráti False
        a pri `level` ho ohlási ako nález `unreadable` namiesto pádu kontroly."""
        try:
            return read(os.path.join(self.cfg.root, rel))
        except (OSError, ValueError) as exc:
            if level:
                self._unreadable(level, rel, "%s; %s" % (unreadable_reason(exc), consequence))
            return False

    def _unreadable(self, level, rel, msg):
        """Nečitateľný súbor ohlási raz, aj keď ho číta viac krokov (napr. brief.md sken aj rozpočet).
        Ak neskorší krok kvôli nemu niečo neoveril (chyba), skoršie upozornenie sa zmení na chybu."""
        existing = next((f for f in self.out if f.code == "unreadable" and f.path == rel), None)
        if existing is None:
            (self.err if level == "error" else self.warn)("unreadable", rel, msg, detail="unreadable")
        elif level == "error" and existing.level != "error":
            existing.level, existing.msg = "error", msg

    # -- kroky -----------------------------------------------------------
    def run(self, staged=False):
        self.config()
        for rel, why in self._lost:
            self._unreadable("error", rel, "%s; jeho stránky ani citlivé údaje som nekontroloval" % why)
        self.unknown_dirs()
        self.index_decisions()
        self.registers()
        self.references()
        self._local = True
        for page in self.pages:
            self.page(page)
        self._local = False
        self.sensitive()
        self.generated()
        self.invariants()
        self.budgets()
        self.kit()
        self.skills()
        self.org()
        self.baseline()
        if staged:
            entries, reason = self._staged_entries()
            scanned = self.sensitive_staged(entries) if entries is not None else False
            if not scanned:
                self.err("staged", "wiki", "git nevie vydať súbory pripravené na commit (%s); citlivé údaje "
                         "v obsahu commitu som neskontroloval" % (reason or "git cat-file zlyhal"), detail="staged")
            if entries is not None:
                self.staged(entries)
        self.unscanned()
        return self.out

    def config(self):
        for problem in self.cfg.problems():
            self.err("config", "wiki/wiki.yaml", problem)
        for problem in self.cfg.raw_dirs_problems:
            self.err("raw-dirs", "wiki/wiki.yaml", problem)

    def unknown_dirs(self):
        """Stránky mimo priečinkov wiki: nemajú typ, tvar sa im nekontroluje a `catalog.md` ich neuvedie."""
        found = {}
        for page in self.pages:
            if page.section not in WIKI_DIRS and page.relpath not in LOOSE_PAGES:
                found.setdefault(("wiki/" + page.section).rstrip("/"), []).append(page.relpath)
        for folder, pages in sorted(found.items()):
            self.warn("unknown-dir", folder, "%s mimo priečinkov wiki (napr. %s): tvar im nekontrolujem a catalog.md "
                      "ich neuvedie; presuň ich do %s" % (
                          plural(len(pages), "stránka", "stránky", "stránok"), pages[0],
                          ", ".join("%s/" % name for name in sorted(schema.DIR_TYPES))), detail="unknown-dir")

    def index_decisions(self):
        for page in self.pages:
            if page.section != "decisions":
                continue
            ident = decision_id(page.relpath)
            if ident is None:
                self.err("decision-name", page.relpath, "súbor rozhodnutia sa musí volať D-NNN-<slug>.md")
            elif ident in self.decisions:
                self.err("decision-name", page.relpath, "%s už existuje: %s" % (ident, self.decisions[ident].relpath),
                         detail=ident)
            else:
                self.decisions[ident] = page

    def registers(self):
        recs = self.records
        for reg in recs.all_registers():
            cut = dict((reg.cut_text(*c), c) for c in reg.cut)
            for msg in reg.fatal:
                if msg in cut:
                    line, key, value, kind = cut[msg]
                    self.err("hash-comment", reg.relpath, cut_message(key, value, kind, register=True), line,
                             detail="%s %s" % (key, value))
                else:
                    self.err("register", reg.relpath, msg)
            for ident, msg in reg.problems:
                self.err("register", reg.relpath, "%s: %s" % (ident, msg))
        lost = dict(build.lost_archives(self.cfg, recs))
        for rel, problem in sorted(lost.items()):
            self.warn("register", rel, problem, detail="archive-missing")
        for reg in recs.live.values():
            problem = build.missing_register(self.cfg, reg)
            if problem:
                self.err("not-canonical", reg.relpath, problem, detail="not-canonical")
        if recs.fatal():
            return
        merge = known = "spusti `wiki build`, ten ich zlúči"
        try:
            build.require_buildable(self.cfg, recs)
        except WikiError:           # príčina je medzi nálezmi a build ju povie tiež
            self._fix = merge = "`wiki build` to opraví, teraz by však odmietol a povedal prečo"
        for name in recs.archive:
            live = dict((it["id"], it) for it in recs.live[name].items)
            archived = dict((it["id"], it) for it in recs.archive[name].items)
            for ident in sorted(set(live) & set(archived)):
                # Zhodná kópia je stopa prerušeného buildu a build ju zlúči; rôzny obsah rozrieši človek.
                msg = "%s je v records/ aj v archive/" % ident
                if live[ident] == archived[ident]:
                    msg += " (zhodná kópia po prerušenom builde; %s)"
                    self.err("register", recs.live[name].relpath, msg % merge, detail=msg % known)   # stály kľúč
                else:
                    self.err("register", recs.live[name].relpath, msg)
        for rel, text in sorted(build.planned_registers(recs).items()):
            path = os.path.join(self.cfg.root, rel)
            if not os.path.isfile(path) and rel.startswith("wiki/records/"):
                continue            # chýbajúci živý register je ohlásený vyššie, `wiki build` ho nezaloží
            if rel in lost:
                continue            # aj stratený archív
            current = self._read(rel, "error", "kanonický tvar som neoveril") if os.path.isfile(path) else None
            if current is False:
                continue
            if current != text:
                why = "obsahuje uzavreté položky alebo nie je v kanonickom tvare" if current is not None else "chýba"
                self.err("not-canonical", rel, "%s; %s" % (why, self._fix), detail="not-canonical")

    def _ref_ok(self, ref, allow_gate=False, allow_ext=False):
        if allow_ext and ref.startswith(schema.EXT_PREFIX):
            return True
        if allow_gate and ref in self.cfg.gate_ids:
            return True
        if ref in self.decisions:
            return True
        return ref in self.records.ids("tasks") or ref in self.records.ids("questions")

    def _closed(self, ref):
        task = self.records.ids("tasks").get(ref)
        if task is not None:
            return task.get("status") in schema.TASK_CLOSED
        question = self.records.ids("questions").get(ref)
        if question is not None:
            return question.get("status") in schema.QUESTION_CLOSED
        return False

    def _paths(self, rel, ident, field, values, prefix):
        for value in values:
            if prefix and not value.startswith(prefix):
                self.err("broken-ref", rel, "%s: `%s` má byť cesta od `wiki/` začínajúca `%s`" % (ident, value, prefix),
                         detail="%s %s %s" % (ident, field, value))
            elif not self._wiki_path_exists(value):
                self.err("broken-ref", rel, "%s: `%s: %s` neexistuje" % (ident, field, value),
                         detail="%s %s %s" % (ident, field, value))

    def references(self):
        people = self.records.people_slugs()
        gates = set(self.cfg.gate_ids)
        rel = self.records.live["tasks"].relpath
        for task in self.records.tasks:
            ident = task["id"]
            for field in ("owner", "with", "waiting_on"):
                value = task.get(field, [])
                for slug in ([value] if isinstance(value, str) else value):
                    if slug not in people:
                        self.unknown_person(rel, "%s: `%s: %s`" % (ident, field, slug), slug,
                                            "%s %s %s" % (ident, field, slug))
            if task.get("gate") and task["gate"] not in gates:
                self.err("unknown-gate", rel, "%s: brána `%s` nie je vo wiki.yaml" % (ident, task["gate"]),
                         detail="%s %s" % (ident, task["gate"]))
            for ref in task.get("blocked_by", []):
                if not self._ref_ok(ref, allow_ext=True):
                    self.err("unknown-id", rel, "%s: `blocked_by: %s` nie je úloha, otázka, rozhodnutie ani `ext: …`"
                             % (ident, ref), detail="%s blocked_by %s" % (ident, ref))
                elif schema.QUESTION_ID_RE.match(ref):
                    self.warn("blocked-by-question", rel, "%s: otázku `%s` do `blocked_by` nepíš; väzbu drží pole "
                              "`blocks` pri otázke a nástroj ju pri úlohe ukáže sám" % (ident, ref),
                              detail="%s %s" % (ident, ref))
                elif self._closed(ref):
                    self.warn("blocked-by-closed", rel, "%s drží `%s`, ktoré je už uzavreté" % (ident, ref),
                              detail="%s %s" % (ident, ref))
            if (task.get("status") == "blocked" and not task.get("blocked_by") and not task.get("waiting_on")
                    and not self.records.holding(ident)):
                self.warn("blocked-without-reason", rel, "%s je blokovaná, ale nemá `blocked_by`, `waiting_on` ani otázku, ktorá ju drží"
                          % ident, detail=ident)
            for link in task.get("links", []):
                if schema.DECISION_ID_RE.match(link):
                    if link not in self.decisions:
                        self.err("broken-ref", rel, "%s: rozhodnutie `%s` neexistuje" % (ident, link),
                                 detail="%s links %s" % (ident, link))
                else:
                    problem = self._link_problem(link)
                    if problem:
                        self.err("broken-ref", rel, "%s: `links: %s` %s" % (ident, link, problem),
                                 detail="%s links %s" % (ident, link))
            self._paths(rel, ident, "work", task.get("work", []), "work/")
            self._paths(rel, ident, "sources", task.get("sources", []), "sources/")
        rel = self.records.live["questions"].relpath
        closed_gates = set(g["id"] for g in self.cfg.gates if g.get("status") == "closed")
        for q in self.records.questions:
            ident = q["id"]
            for field in ("ask", "owner"):
                value = q.get(field, [])
                for slug in ([value] if isinstance(value, str) else value):
                    if slug not in people:
                        self.unknown_person(rel, "%s: `%s: %s`" % (ident, field, slug), slug,
                                            "%s %s %s" % (ident, field, slug))
            for ref in q.get("blocks", []):
                if not self._ref_ok(ref, allow_gate=True):
                    self.err("unknown-id", rel, "%s: `blocks: %s` nie je úloha, brána ani rozhodnutie" % (ident, ref),
                             detail="%s blocks %s" % (ident, ref))
                elif q.get("status") not in schema.QUESTION_CLOSED and (self._closed(ref) or ref in closed_gates):
                    self.warn("blocks-closed", rel, "%s je otvorená, ale `%s`, ktoré má blokovať, je už uzavreté; "
                              "zapíš odpoveď alebo otázku uzavri ako `obsolete`" % (ident, ref),
                              detail="%s %s" % (ident, ref))
            self._paths(rel, ident, "sources", q.get("sources", []), "sources/")

    # -- stránky ---------------------------------------------------------
    def page(self, page):
        if page.relpath in GENERATED or page.section in SKIP_DIRS:
            return
        meta, problems = page.validate_meta()
        for problem in problems:
            self.err("frontmatter", page.relpath, problem)
        for line, key, value, kind in page.cut:
            self.err("hash-comment", page.relpath, cut_message(key, value, kind), line,
                     detail="%s %s" % (key, value))
        self.links(page)
        for pos in page.wikilinks():
            self.warn("wikilink", page.relpath, "odkaz v tvare [[…]] nikam nevedie; použi [text](cesta.md)",
                      line_of(page.text, pos))
        for match in _SAME.finditer(page.prose):
            self.warn("same-sides", page.relpath, "zápis `%s` → `%s` má na oboch stranách to isté; "
                      "prečítaj riadok späť zo súboru" % (match.group(1), match.group(1)),
                      line_of(page.text, match.start()), detail=match.group(1))
        if page.section in schema.DIR_TYPES and page.has_frontmatter:
            for value in meta.get("sources", []):
                if not value.startswith("sources/") or not self._wiki_path_exists(value):
                    self.err("broken-ref", page.relpath, "`sources: %s` neexistuje (cesta od `wiki/`)" % value,
                             detail="sources %s" % value)
        handler = getattr(self, "page_" + schema.DIR_TYPES.get(page.section, "other"), None)
        if handler and page.has_frontmatter:
            handler(page, meta)

    def _resolved(self, path):
        """(skutočná cesta, či existuje); na tú istú stránku vedie veľa odkazov, súborový systém sa pýta raz."""
        if path not in self._targets:
            full = os.path.realpath(path)
            self._targets[path] = (full, os.path.exists(full))
        return self._targets[path]

    def links(self, page):
        base = os.path.dirname(page.path)
        root = self._real_root
        for target, path, anchor, pos in page.link_targets():
            line = line_of(page.text, pos)
            if path is None:            # URL so schémou (`https:`, `mailto:`)
                continue
            # Do hlášok `%00`; kľúč nálezu a porovnanie berú naozajstný nulový znak: `#k%2500m` je iný odkaz.
            raw, target, anchor = target, target.replace("\0", "%00"), anchor or ""
            shown = anchor.replace("\0", "%00")
            if not path:
                if anchor and anchor not in page.anchors:
                    self.err("broken-anchor", page.relpath, "kotva `#%s` na stránke nie je%s" % (
                        shown, page.closest_anchor(anchor)), line,
                             detail=anchor)
                continue
            if "\0" in path:            # taký súbor nejestvuje a Python 3.12 by na ceste spadol
                self.err("broken-link", page.relpath, "odkaz `%s` nikam nevedie" % target, line, detail=raw)
                continue
            full, exists = self._resolved(os.path.join(base, path))
            if not (full + os.sep).startswith(root + os.sep):
                self.err("broken-link", page.relpath, "odkaz `%s` vedie mimo projektu" % target, line, detail=raw)
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel.startswith("outbox/"):
                self.warn("outbox-link", page.relpath, "wiki nemá odkazovať na `outbox/` (%s)" % target, line,
                          detail=raw)
            # config.clean_repo: bez lomky na konci; `.` je projekt sám, tam odkaz smie viesť
            if any(rel.startswith(repo + "/") for repo in [self.cfg.repo] + self.cfg.repos if repo not in (None, ".")):
                self.warn("repo-link", page.relpath, "na repo odkazuj cestou v spätných apostrofoch, nie odkazom (%s)"
                          % target, line, detail=raw)
                continue
            if not exists:
                self.err("broken-link", page.relpath, "odkaz `%s` nikam nevedie" % target, line, detail=raw)
                continue
            if anchor and full.endswith(".md") and os.path.isfile(full):
                other = self._by_real.get(full)
                if other is not None and anchor not in other.anchors:
                    self.err("broken-anchor", page.relpath, "kotva `#%s` v `%s` nie je%s" % (
                        shown, path, other.closest_anchor(anchor)), line,
                             detail=raw)

    def page_decision(self, page, meta):
        if meta.get("status") == "superseded":
            target = meta.get("superseded_by")
            if not target:
                self.err("frontmatter", page.relpath, "nahradené rozhodnutie musí mať `superseded_by: D-NNN`")
            elif target == decision_id(page.relpath):
                self.err("frontmatter", page.relpath, "`superseded_by: %s` ukazuje na samo seba; napíš ID nového "
                         "rozhodnutia" % target)
            elif target not in self.decisions:
                self.err("broken-ref", page.relpath, "`superseded_by: %s` neexistuje" % target, detail=target)
        people = self.records.people_slugs()
        for field in ("proposed_by", "decided_by"):
            value = meta.get(field)
            if isinstance(value, str) and value.strip() and value.strip() not in people:
                self.warn("unknown-person", page.relpath, "`%s: %s` nie je slug osoby, tímu ani roly z people.yaml%s; "
                          "`wiki agenda` takéto rozhodnutie nikomu neukáže, napíš slug%s" % (
                              field, value.strip(), " ani z org vrstvy" if self.records.org is not None else "",
                              self._slug_hint(value.strip())), detail="%s %s" % (field, value.strip()))

    def _slug_hint(self, value):
        """`, napr. `jana-novakova`` keď hodnota je meno či alias práve jednej osoby, inak prázdny text."""
        try:
            slug = query.person_slug(self.records, value)
        except WikiError:               # nejednoznačné meno: slug musí vybrať človek
            return ""
        return ", napr. `%s`" % slug if slug != value else ""

    def page_source(self, page, meta):
        people = self.records.people_slugs()
        for slug in meta.get("actors", []):
            if slug not in people:
                self.unknown_person(page.relpath, "`actors: %s`" % slug, slug, slug)
        folders = ["`%s/`" % folder for folder in ["raw"] + self.cfg.raw_dirs]
        where = " alebo ".join([", ".join(folders[:-1]), folders[-1]] if len(folders) > 1 else folders)
        for value in meta.get("raw", []):
            if not ((value.startswith("raw/") or self.cfg.in_raw_dirs(value)) and self._plain(value)
                    and os.path.exists(os.path.join(self.cfg.root, value))):
                self.err("broken-ref", page.relpath, "`raw: %s` neexistuje (cesta od koreňa projektu, v %s)"
                         % (value, where), detail="raw %s" % value)

    def page_work(self, page, meta):
        for ref in meta.get("tasks", []):
            if ref not in self.records.ids("tasks"):
                self.err("unknown-id", page.relpath, "`tasks: %s` nie je v tasks.yaml ani v archíve" % ref, detail=ref)
        updated = meta.get("updated")
        limit = self.cfg.limits["work_stale_days"]
        if meta.get("status") == "open" and updated and (self.today - updated).days > limit:
            self.warn("work-stale", page.relpath, "otvorená práca bez zmeny od %s (viac než %s); "
                      "dokonči ju alebo zavri" % (updated, plural(limit, "deň", "dni", "dní")), detail="work-stale")
        if meta.get("review", {}).get("state") == "approved" and not meta.get("verified"):
            self.warn("approved-unverified", page.relpath, "review je approved, ale `verified` je prázdne: "
                      "napíš, čo bežalo a na ktorom commite", detail="approved-unverified")

    def page_topic(self, page, meta):
        limits = self.cfg.limits
        if page.body_words > limits["page_words"]:
            self.warn("page-long", page.relpath, "%s (hranica %d): denník presuň do `work/`, viac tém rozdeľ "
                      "na podstránky" % (plural(page.body_words, "slovo", "slová", "slov"), limits["page_words"]), detail="page-long")
        if len(str(meta.get("summary", "")).split()) > 40:
            self.warn("summary-long", page.relpath, "`summary` má byť jedna veta do 40 slov", detail="summary-long")
        for _level, title, _anchor, number in page.headings:
            plain = re.sub(r"[`*_]", "", title).strip()
            if plain.lower() in HISTORY_HEADINGS:
                self.warn("history-section", page.relpath, "téma opisuje len aktuálny stav; staré hodnoty ostávajú "
                          "v gite a v `sources/`", number, detail="history-section")
            elif _DATED.search(plain):
                self.warn("dated-section", page.relpath, "datovaná sekcia „%s“: priebeh patrí do `work/`, "
                          "téma opisuje stav" % plain, number, detail=plain)
        for match in _HASH.finditer(page.prose):
            self.warn("hash-in-topic", page.relpath, "commit `%s` v texte témy; verzia kódu patrí do hlavičky "
                      "(`code.verified_at`)" % match.group(1), line_of(page.text, match.start()),
                      detail=match.group(1))
        # To isté, čo číta `wiki drift`: surová hodnota, aj keď ju hlavička brala ako prázdnu (`code: {}`).
        if page.meta.get("code") is not None:
            problem = self._code_problem(page.meta["code"])
            if problem:
                self.warn("topic-code", page.relpath, problem, detail="topic-code")
        self.shape(page)

    def _code_problem(self, spec):
        """Čo z `code` témy `wiki drift` neoverí a prečo (jedna veta), alebo None."""
        items = query._code_spec(spec)
        targets, problem = ([], items) if isinstance(items, str) else query.code_targets(self.cfg, items)
        if problem:
            return "%s; `wiki drift` túto tému neoverí" % problem
        # projekt bez `repo` aj `repos` kód nesleduje: téma bez `code.repo` v ňom nie je chyba
        why = [t.why for t in targets if t.why and (t.repo is not None or self.cfg.repos)]
        if why:
            return "%s; `wiki drift` %s neoverí" % ("; ".join(why), "túto položku" if len(why) == 1 else "tieto položky")
        return None

    def shape(self, page):
        limits = self.cfg.limits
        lines = page.section_lines(SUMMARY_ALIASES)
        if lines is None:
            if page.body_words > limits["shape_min_words"]:
                self.err("shape-missing", page.relpath, "téma nad %s musí mať hneď pod nadpisom sekciu "
                         "`## %s` s 3 až 7 krátkymi odrážkami" % (plural(limits["shape_min_words"], "slovo", "slová",
                                                                         "slov"), SUMMARY_HEADING),
                         detail="shape-missing")
            return
        h2 = page.h2()
        title = next(h[1].strip() for h in h2 if h[1].strip().lower() in SUMMARY_ALIASES)
        if h2[0][1].strip().lower() not in SUMMARY_ALIASES:
            self.warn("shape-order", page.relpath, "sekcia `%s` má byť prvá" % title, detail="shape-order")
        bullets = _bullets(lines)
        if not 3 <= len(bullets) <= 7:
            self.warn("shape-count", page.relpath, "`%s` má %s, má ich mať 3 až 7" % (
                title, plural(len(bullets), "odrážku", "odrážky", "odrážok")), detail="shape-count")
        others = [h for h in h2 if h[1].strip().lower() not in SUMMARY_ALIASES
                  and h[1].strip().lower() not in FREE_HEADINGS]
        for first, bullet in bullets:
            start = " ".join(first.split()[1:6])
            if words(bullet) > 41:
                self.warn("shape-long", page.relpath, "odrážka vo `%s` má viac než 40 slov: „%s…“" % (
                    title, start), detail=start)
            if others and not _ANY_LINK.search(bullet):
                self.warn("shape-nolink", page.relpath, "odrážka vo `%s` neodkazuje na detail: „%s…“" % (
                    title, start), detail=start)
        linked = set(nfc(unquote(anchor)) for anchor in _ANCHOR_LINK.findall("\n".join(lines)))
        for _level, heading, anchor, number in others:
            if anchor not in linked:
                self.warn("shape-uncovered", page.relpath, "sekcia „%s“ nie je spomenutá vo `%s`" % (
                    heading, title), number, detail=heading)

    # -- citlivé údaje ---------------------------------------------------
    def sensitive(self):
        # Nečitateľnú stránku a register hlási ich vlastná kontrola; ostatné súbory hlási sken.
        self._reported = set(p.relpath for p in self.pages if p.relpath not in GENERATED
                             and p.section not in SKIP_DIRS)
        self._reported.update(reg.relpath for reg in self.records.all_registers())
        # Text je už v pamäti; s nulami je to UTF-16 bez BOM, ten dekóduje až `decode`.
        loaded = dict((p.relpath, p) for p in self.pages if p.unreadable is None and "\0" not in p.text)
        for rel in self._sensitive_scope():
            if rel in loaded:
                self.sensitive_text(loaded[rel].text, rel, self.err)
            else:
                self._note_attachments(rel, self.sensitive_file(os.path.join(self.cfg.root, rel), rel))

    def _sensitive_scope(self):
        """Cesty od koreňa súborov na disku, v ktorých sa hľadajú e-maily a telefóny, zoradené. Každý súbor si poznačí
        do `_walked`, a ten, v ktorom sa hľadať nedá, aj do `_unscanned`."""
        def unreadable(exc):
            rel = os.path.relpath(getattr(exc, "filename", None) or self.cfg.wiki, self.cfg.root).replace(os.sep, "/")
            self._unreadable("error", rel, "priečinok sa nedá prečítať (%s); citlivé údaje v jeho súboroch som "
                             "nekontroloval" % (exc.strerror or exc))
        for top in ["wiki", "raw"] + self.cfg.raw_dirs if self.cfg.scan_raw else ["wiki"]:
            for folder, dirs, files in os.walk(os.path.join(self.cfg.root, top), onerror=unreadable):
                dirs.sort()
                base = os.path.relpath(folder, self.cfg.root).replace(os.sep, "/")
                for name in dirs:           # os.walk do nich nevojde
                    if os.path.islink(os.path.join(folder, name)):
                        self._note_unscanned("%s/%s" % (base, name), "symlink na priečinok")
                for name in sorted(files):
                    rel = "%s/%s" % (base, name)
                    self._walked.add(rel)
                    if scannable(name):
                        yield rel
                    else:
                        self._note_unscanned(rel)

    def _in_sensitive_scope(self, rel, link=False):
        """Kontrolujú sa e-maily a telefóny v `rel` (wiki/ a originály zdrojov, nie outbox/ ani zvyšok projektu)?
        Cesta je z gitu, preto platí aj `Wiki/…`: na disku, ktorý písmená nerozlišuje, je to ten istý priečinok, a inde
        je falošný nález menšie zlo než únik. Symlink (`link`) môže byť aj celý priečinok: `raw/` v cloude."""
        if link:
            folders = ["wiki"] + (["raw"] + self.cfg.raw_dirs if self.cfg.scan_raw else [])
            return any(paths_overlap(rel, folder) for folder in folders)
        return path_inside(rel, "wiki") or self.cfg.scan_raw and self.cfg.is_original(rel)

    def _note_unscanned(self, rel, kind=None):
        if not any(part.startswith(".") for part in rel.split("/")):      # .gitkeep, .DS_Store
            self._unscanned[rel] = kind or os.path.splitext(rel)[1].lower() or "bez prípony"

    def _note_attachments(self, rel, kinds):
        for number, kind in enumerate(kinds, 1):
            self._note_unscanned("%s#%d" % (rel, number), kind)

    def unscanned(self):
        """Jedno upozornenie za všetky súbory, v ktorých sa citlivé údaje hľadať nedajú (PDF, obrázky, …)."""
        if self._unscanned:
            self._warn_unscanned(self._unscanned.values(), min(rel.split("/")[0] for rel in self._unscanned))

    def _warn_unscanned(self, found, path, layer=""):
        kinds = {}
        for kind in found:
            kinds[kind] = kinds.get(kind, 0) + 1
        shown = ", ".join("%s: %d" % pair for pair in sorted(kinds.items(), key=lambda pair: (-pair[1], pair[0])))
        self.warn("unscanned", path, "v %s neviem hľadať e-maily a telefóny (%s); prejdi ich sám, alebo k nim ulož "
                  "textový prepis%s" % (plural(len(found), "%d súbore", "%d súboroch", "%d súboroch"), shown, layer),
                  detail="unscanned")

    def sensitive_file(self, path, rel=None, report=None, unreadable=False):
        """E-maily a telefóny v súbore. `report(code, rel, veta, riadok, detail)` mení úroveň nálezu
        (org vrstva hlási len upozornenia); predvolene je to chyba projektu. `unreadable`: súbor, ktorý
        sa nedá prečítať alebo nie je UTF-8, ohlási cez `report` (org vrstva). Súbor, ktorý nie je UTF-8, sa
        prehľadá aj tak; v projekte je nečitateľný súbor mimo stránok a registrov chyba. Vráti druhy príloh,
        v ktorých sa hľadať nedá."""
        rel = rel or os.path.relpath(path, self.cfg.root).replace(os.sep, "/")
        if rel == BASELINE:
            return []
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            text, problem, mapped, hidden = decode(data, rel)
        except OSError as exc:
            text, problem, mapped, hidden = None, exc, True, []
        if unreadable and text is not None and problem is None:
            try:                        # org vrstvu číta nástroj len ako UTF-8, aj UTF-16 je v nej chyba
                data.decode("utf-8")
            except UnicodeDecodeError as exc:
                problem = exc
        if problem is not None and unreadable:
            if text is None:
                report("unreadable", rel, "súbor sa nedá prečítať (%s), citlivé údaje v ňom som nekontroloval"
                       % (getattr(problem, "strerror", None) or problem), None, rel)
            else:
                report("unreadable", rel, "nie je to UTF-8 text; e-maily a telefóny som hľadal len v znakoch, ktoré sa "
                       "dali prečítať", None, rel)
        if problem is not None and report is None and rel not in getattr(self, "_reported", ()):
            if text is None:
                self._unreadable("error", rel, "%s, citlivé údaje v ňom som nekontroloval" % unreadable_reason(problem))
            else:
                self._unreadable("warning", rel, "%s; e-maily a telefóny som hľadal len v znakoch, ktoré sa dali "
                                 "prečítať" % unreadable_reason(problem))
        if text is not None:
            self.sensitive_text(text, rel, report or self.err, mapped)
        return hidden

    def _allowed_values(self):
        allow = set(prepare(v).lower() for v in self.cfg.allow_sensitive)
        # E-maily, ktoré projekt sám nastavil ako autora commitov, sú povolené vždy.
        allow.update(v.lower() for v in (self.cfg.commit_email, self.cfg.guard.get("email")) if isinstance(v, str))
        return allow

    def sensitive_text(self, text, rel, report, mapped=True):
        """`mapped`: riadky textu sú riadky súboru. Dekódovaný e-mail ich nemá: nález je bez čísla riadku a tá istá
        hodnota (v texte aj v HTML časti) sa hlási raz."""
        if not mapped:
            once, seen = report, set()

            def report(code, path, msg, line, detail):
                if (code, detail) not in seen:
                    seen.add((code, detail))
                    once(code, path, msg, None, detail)
        allowed = self.cfg.allowed_domains
        allow = self._allowed_values()
        fix = ("vynechaj ho a miesto v snímke označ" if self.cfg.is_original(rel) else "odstráň ho")
        fix += ", alebo ho povoľ vo `wiki.yaml: allow_sensitive`"
        text = prepare(text)
        for start, value, domain in emails(text):
            if value.lower() in allow or any(domain == d or domain.endswith("." + d) for d in allowed):
                continue
            report("email", rel, "e-mail mimo povolených domén (%s); %s" % (_mask(value), fix),
                   line_of(text, start), _digest(value))
        for start, value in phones(text):
            if not allowed_phone(value, allow):
                report("phone", rel, "vyzerá to ako telefónne číslo (%s); %s" % (_mask(value), fix),
                       line_of(text, start), _digest(value))

    # -- obsah pripravený na commit (`--staged`) ---------------------------
    def _place(self):
        """`RepoPlace` projektu; zisťuje sa raz, a len keď sa niečo pýta na obsah gitu."""
        if self._repo_place is None:
            self._repo_place = RepoPlace(self.cfg.root)
        return self._repo_place

    def _staged_entries(self):
        """Súbory pripravené na commit: ([(stav, režim, id objektu, cesta)], None), alebo (None, prečo).
        `--no-renames`: premenovanie je vždy D + A, každý záznam má jednu cestu. Cesty sú od koreňa projektu, aj keď
        je projekt priečinok väčšieho repa; ten môže byť v indexe zapísaný inak než na disku, preto ho z ciest
        neodreže git (`--relative` porovnáva presne). Zmena samotných práv má stav `m`."""
        place = self._place()
        if place.problem:
            return None, place.problem
        res = git(["diff", "--cached", "--raw", "-z", "--no-abbrev", "--no-renames", "--relative"], place.top,
                  check=False)
        if res.returncode != 0:
            return None, " ".join(res.stderr.split()) or "git diff --cached zlyhal"
        parts = res.stdout.split("\0")
        out = []
        for i in range(0, len(parts) - 1, 2):
            meta = parts[i].lstrip(":").split(" ")
            if len(meta) < 5 or not meta[4]:
                return None, "nečakaný výstup git diff --cached"
            status = "m" if meta[4][0] == "M" and meta[2] == meta[3] else meta[4][0]
            path = place.own(parts[i + 1])
            if path is not None:
                out.append((status, meta[1], meta[3], path))
        return out, None

    def _blobs(self, shas):
        """Obsah objektov podľa id jedným `git cat-file --batch` (bajty), alebo None pri chybe. Skutočný obsah, nie
        ten z `git replace`: commit nesie pôvodný objekt."""
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1")
        try:
            res = subprocess.run(["git", "cat-file", "--batch"], cwd=self._place().top, env=env,
                                 input="".join(sha + "\n" for sha in shas).encode("ascii"),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError:
            return None
        if res.returncode != 0:
            return None
        data, pos, out = res.stdout, 0, {}
        for sha in shas:
            end = data.find(b"\n", pos)
            head = data[pos:end].split(b" ") if end >= 0 else []
            if len(head) != 3 or head[1] != b"blob" or not head[2].isdigit():
                return None
            size = int(head[2])
            if data[end + 1 + size:end + 2 + size] != b"\n":       # skrátený výstup: radšej chyba
                return None
            out[sha] = data[end + 1:end + 1 + size]
            pos = end + 1 + size + 1
        return out

    def _walked_paths(self, paths):
        """{cesta z indexu: cesta, ktorou na ten istý súbor narazil sken disku} pre súbory, ktoré git zapisuje inak než
        disk (veľkosť písmen, NFD). Chýba tu každá cesta, pri ktorej to nie je isté: jej nálezy ostanú pod cestou
        z indexu, lebo dvojité hlásenie je menšie zlo než únik skrytý baseline iného súboru."""
        other = [path for path in paths if path not in self._walked]
        if not other:
            return {}
        place = self._place()
        res = git(["ls-files", "-z"], place.top, check=False)
        if res.returncode != 0:
            return {}
        walked, tracked = {}, {}
        for path in self._walked:
            walked.setdefault(fold_path(path), []).append(path)
        for path in res.stdout.split("\0"):
            path = place.own(path)
            if path is not None:
                tracked.setdefault(fold_path(path), []).append(path)
        out, listed = {}, {}
        for path in other:
            fold = fold_path(path)
            if tracked.get(fold) == [path]:         # dva záznamy v indexe sú dva súbory, aj keď ich disk nerozlíši
                out.update((path, known) for known in walked.get(fold, ()) if self._same_entry(path, known, listed))
        return out

    def _same_entry(self, one, two, listed):
        """Vedú obe cesty, rovnaké podľa `fold_path`, k jednému záznamu na disku, ktorý ich nerozlišuje? Pevný odkaz
        a symlink majú vlastný záznam, preto samotné `samefile` nestačí. `listed`: už prečítané priečinky."""
        folder = self.cfg.root
        try:
            for name, other in zip(one.split("/"), two.split("/")):
                if name != other:
                    if folder not in listed:
                        listed[folder] = set(os.listdir(folder))
                    if {name, other} <= listed[folder]:
                        return False
                folder = os.path.join(folder, other)
            return os.path.samefile(os.path.join(self.cfg.root, one), folder)
        except OSError:
            return False

    def _git_add(self, path):
        """Príkaz, ktorý po skopírovaní naozaj obnoví záznam `path` v indexe. Priečinok z `raw_dirs` sa smie začínať
        pomlčkou a cestu v NFD by git na macOS sám zapísal v NFC, teda ako ďalší súbor."""
        return "git %sadd %s%s" % ("-c core.precomposeunicode=false " if path != nfc(path) else "",
                                   "-- " if path.startswith("-") else "", shlex.quote(path))

    def sensitive_staged(self, entries):
        """Pre-commit číta súbory z disku, commit ale berie obsah z indexu. Súbor v rozsahu skenu, ktorého
        verzia pripravená na commit sa líši od disku, sa prehľadá z indexu s rovnakými pravidlami a kľúčmi. Symlink
        nesie v commite text svojho cieľa (aj `…/GoogleDrive-meno@firma.sk/…`); ten sken disku nevidí.
        Vráti False, keď git obsah nevydal (volajúci to ohlási ako chybu), inak True."""
        files = [(sha, path, mode == "120000") for status, mode, sha, path in entries
                 if status != "D" and mode in ("100644", "100755", "120000") and sha.strip("0")
                 and self._in_sensitive_scope(path, mode == "120000")]
        walked = self._walked_paths([path for _sha, path, _link in files])
        wanted = []
        for sha, staged, link in files:
            rel = walked.get(staged, staged)
            if rel == BASELINE and not link:
                continue
            if link or scannable(rel):
                wanted.append((sha, staged, rel, link))
            else:
                self._note_unscanned(rel)
        if not wanted:
            return True
        blobs = self._blobs(sorted(set(item[0] for item in wanted)))
        if blobs is None:
            return False
        seen = set(f.key for f in self.out)
        for sha, staged, rel, link in wanted:
            same = False
            if not link:            # za symlinkom môže byť veľké video alebo súbor, ktorý by sa musel stiahnuť
                try:
                    with open(os.path.join(self.cfg.root, rel), "rb") as handle:
                        same = handle.read() == blobs[sha]
                except OSError:
                    pass
            # Rovnaký obsah už prehľadal sken disku, ale len vtedy, keď na ten súbor naozaj narazil: do priečinka,
            # ktorý je symlink, nevojde a obsah za ním sa číta tiež rovnaký.
            if same and rel in self._walked:
                continue
            # Príkaz menuje cestu z indexu, nález cestu z disku: tú má aj baseline.
            note = ("; nález je v cieli symlinku pripraveného na commit" if link else "" if same else
                    "; nález je vo verzii pripravenej na commit, nie v súbore na disku: po oprave spusti `%s`"
                    % self._git_add(staged))

            def report(code, path, msg, line, detail, note=note):
                finding = Finding("error", code, path, msg + note, line, detail)
                if finding.key not in seen:
                    seen.add(finding.key)
                    self._add(finding)
            text, _problem, mapped, hidden = decode(blobs[sha], "" if link else rel)      # cieľ je cesta, nie dokument
            self._note_attachments(rel, hidden)
            self.sensitive_text(text, rel, report, mapped and not link)
        return True

    # -- generované súbory, invarianty, rozpočty --------------------------
    def generated(self):
        if self.records.fatal() or self._lost or not all(reg.exists for reg in self.records.live.values()):
            return          # z neúplných údajov by prehľady vyšli iné; príčina je ohlásená
        for rel, text in sorted(build.generate(self.cfg, self.records, self.pages).items()):
            path = os.path.join(self.cfg.root, rel)
            if not os.path.isfile(path) or self._read(rel) != text:    # nečitateľný súbor build prepíše
                self.err("generated-stale", rel, "nesedí s čerstvým vygenerovaním; %s" % self._fix,
                         detail="generated-stale")

    def invariants(self):
        path = os.path.join(self.cfg.root, INVARIANTS)
        audit = os.path.join(self.cfg.root, invariants.LAST_AUDIT)
        text = (self._read(invariants.LAST_AUDIT, "error", "posledný audit som neoveril")
                if os.path.isfile(audit) else None)
        if isinstance(text, str):
            for problem in invariants.audit_problems(text):
                self.err("last-audit", invariants.LAST_AUDIT, problem)
        text = self._read(INVARIANTS, "error", "invarianty som neoveril") if os.path.isfile(path) else None
        if not isinstance(text, str):
            return
        items, problems = invariants.parse(text)
        for problem in problems:
            self.err("invariants", INVARIANTS, problem)
        for item in items:
            ident = item["id"]
            reviewed = to_date(item.get("reviewed"))
            depends = item.get("depends") or []
            for dep in depends if isinstance(depends, list) else []:
                if not isinstance(dep, str):
                    continue
                page = self.decisions.get(dep)
                if page is None:
                    self.err("invariants", INVARIANTS, "%s: `depends: %s` neexistuje" % (ident, dep))
                    continue
                changed = to_date(page.meta.get("updated")) or to_date(page.meta.get("date"))
                if reviewed and changed and changed > reviewed:
                    self.warn("invariant-stale", INVARIANTS, "%s: %s sa zmenilo %s, invariant bol overený %s; "
                              "prejdi ho znova" % (ident, dep, changed, reviewed), detail="%s %s" % (ident, dep))

    def budgets(self):
        limits = self.cfg.limits
        brief_path = os.path.join(self.cfg.root, "wiki/brief.md")
        brief = (self._read("wiki/brief.md", "warning", "jeho dĺžku som nezmeral")
                 if os.path.isfile(brief_path) else None)
        brief_words = words(brief) if isinstance(brief, str) else 0
        if brief_words > limits["brief_words"]:
            self.warn("brief-long", "wiki/brief.md", "%s (hranica %d): zníž počet úloh s prioritou 1 alebo "
                      "otázok, ktoré držia bránu" % (plural(brief_words, "slovo", "slová", "slov"),
                                                    limits["brief_words"]), detail="brief-long")
        total = brief_words
        for rel in ("wiki/SCHEMA.md", "CLAUDE.md"):
            path = os.path.join(self.cfg.root, rel)
            text = self._read(rel, "warning", "jeho dĺžku som nezmeral") if os.path.isfile(path) else None
            if isinstance(text, str):
                total += words(text)
        if total > limits["l0_words"]:
            self.warn("l0-long", "CLAUDE.md", "úvodné čítanie (SCHEMA.md + CLAUDE.md + brief.md) má %s, "
                      "hranica je %d" % (plural(total, "slovo", "slová", "slov"), limits["l0_words"]), detail="l0-long")

    def kit(self):
        if not self.cfg.kit:
            return
        kit_version = os.path.join(self.cfg.kit, "tool", "VERSION")
        mine = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "VERSION")
        if not (os.path.isfile(kit_version) and os.path.isfile(mine)):
            return
        theirs, ours = self._read(kit_version, "warning", "verziu kitu som neoveril"), \
            self._read(mine, "warning", "verziu nástroja som neoveril")
        if not (isinstance(theirs, str) and isinstance(ours, str)):
            return
        theirs, ours = theirs.strip(), ours.strip()
        if version_key(theirs) and version_key(ours) and version_key(theirs) > version_key(ours):
            self.warn("kit-behind", "wiki/wiki.yaml", "projekt má nástroj %s, kit je na %s; spusti `wiki upgrade`"
                      % (ours, theirs), detail="kit-behind")

    def skills(self):
        """Skilly z kitu chýbajú alebo sa líšia (napr. upgrade starším nástrojom ich nepreniesol)."""
        kit = scaffold.kit_root(self.cfg.kit) if self.cfg.kit and self.cfg.skills else None
        if kit is None:
            return
        missing, differ = scaffold.skills_state(kit, self.cfg.root)
        parts = (["chýba %s" % ", ".join(missing)] if missing else []) + \
                (["líši sa %s" % ", ".join(differ)] if differ else [])
        if parts:
            self.warn("skills", ".claude/skills", "skilly z kitu: %s; spusti `tools/wiki/wiki upgrade` (lokálnu "
                      "úpravu odloží ako .orig), alebo ak ich v projekte nechceš, nastav `skills: false` vo "
                      "wiki/wiki.yaml" % "; ".join(parts), detail="skills")

    # -- org vrstva -------------------------------------------------------
    def unknown_person(self, rel, what, slug, detail):
        """Slug osoby, ktorý projekt nepozná. Chyba, ak ho nepozná ani prečítaný register ľudí org vrstvy;
        keď sa ten register (alebo položka slugu v ňom) pre chybu nepoužil, je to len upozornenie.
        Hodnota, ktorá nemá tvar slugu, je chyba vždy: v žiadnom registri byť nemôže."""
        org = self.records.org
        if org is None:
            self.err("unknown-slug", rel, "%s nie je v people.yaml" % what, detail=detail)
        elif not (isinstance(slug, str) and schema.SLUG_RE.match(slug)):
            self.err("unknown-slug", rel, "%s nie je slug (malé písmená bez diakritiky, číslice a pomlčky), preto "
                     "nemôže byť v people.yaml projektu ani v org vrstve" % what, detail=detail)
        elif not org.loaded["people"] or slug in org.rejected["people"]:
            why = ("jeho položka v org vrstve má chybu" if org.loaded["people"]
                   else "register ľudí org vrstvy sa nedá použiť")
            self.warn("org-unknown-slug", rel, "%s nie je v people.yaml projektu a %s (pozri upozornenia `org`); "
                      "kým sa org vrstva neopraví, slug neviem overiť" % (what, why), detail=detail)
        else:
            self.err("unknown-slug", rel, "%s nie je v people.yaml ani v org vrstve" % what, detail=detail)

    def org(self):
        """Org vrstva: chyby v nej sú upozornenia (nesmú zablokovať commit projektu), konflikt slugu je chyba."""
        org = self.records.org
        if org is None:
            return
        for rel, msg in org.problems:
            self.warn("org", org.display(rel), msg, detail="%s %s" % (rel, msg))
        if org.readable and not org.lists(self.cfg.root):
            self.warn("org", org.display("org.yaml"), "`projects` v org.yaml neuvádza tento projekt (%s); "
                      "`wiki agenda` ho z inde neuvidí" % self.cfg.root, detail="unlisted")
        self.org_conflicts(org)
        if os.path.isdir(org.path):
            def report(code, rel, msg, line, detail):
                self.warn("org", rel, "%s (org vrstva)" % msg, line, detail="%s %s" % (code, detail))
            known = set(rel for rel, _msg in org.problems)
            files = org.text_files()
            unscanned = list(org.unscanned)
            for path in files:
                rel = os.path.relpath(path, org.path).replace(os.sep, "/")
                unscanned.extend(self.sensitive_file(path, org.display(rel), report, unreadable=rel not in known))
            if unscanned:
                # vlastný kód, nie `org`: PDF v org vrstve nie je problém, ktorý má hook pripomínať pri každom commite
                self._warn_unscanned(unscanned, org.path, " (org vrstva)")
            for rel, msg in org.unreadable:
                if rel.replace(os.sep, "/") not in known:
                    self.warn("org", org.display(rel), msg, detail="unreadable %s" % rel)

    def org_conflicts(self, org):
        for name in ("people", "systems"):
            theirs = dict((it["slug"], it) for it in org.items(name))
            rel = self.records.live[name].relpath
            for it in self.records.live[name].items:
                other = theirs.get(it["slug"])
                if other is not None and other.get("name", "").strip() != it.get("name", "").strip():
                    self.err("org-conflict", rel, "`%s` je v projekte „%s“ a v org vrstve „%s“; jeden slug je jedna "
                             "osoba či systém: zjednoť meno, alebo v projekte použi iný slug" % (
                                 it["slug"], it.get("name", ""), other.get("name", "")),
                             detail="%s %s" % (it["slug"], name))

        def forms(item):            # {tvar, ako ho porovnáva agenda: ako je napísaný}; samotné priezvisko nie
            return dict((query.fold(f.strip()), f.strip())
                        for f in [item.get("name", "")] + item.get("aliases", []) if f.strip())
        org_people = org.items("people")
        rel = self.records.live["people"].relpath
        for it in self.records.live["people"].items:
            mine = forms(it)
            for other in org_people:
                same = sorted(set(mine) & set(forms(other)))
                if other["slug"] != it["slug"] and same:
                    self.warn("org-duplicate", rel, "`%s` má meno alebo alias „%s“, ktoré v org vrstve patrí `%s`; "
                              "agenda by túto osobu pod jedným slugom nenašla: použi slug z org vrstvy" % (
                                  it["slug"], mine[same[0]], other["slug"]),
                              detail="%s %s" % (it["slug"], other["slug"]))

    def baseline(self):
        if os.path.isfile(os.path.join(self.cfg.root, BASELINE)):
            self._read(BASELINE, "error", "známe nálezy sa preto neskrývajú; `wiki check --update-baseline` ho "
                       "zapíše znova")

    def staged(self, entries):
        # Počítajú sa len upravené existujúce stránky: nové stránky a registre k ingestu patria.
        files = [path for status, _mode, _sha, path in entries if status == "M" and path_inside(path, "wiki")
                 and path.endswith(".md") and fold_path(path) not in GENERATED
                 and not path_inside(path, "wiki/archive")]
        limit = self.cfg.limits["max_files_per_commit"]
        if len(files) > limit:
            self.warn("many-files", "wiki", "commit mení %s wiki (hranica %d): fakt má byť "
                      "zapísaný raz, na jednej stránke" % (plural(len(files), "existujúcu stránku",
                                                                 "existujúce stránky", "existujúcich stránok"), limit), detail="many-files")
        links = None
        for status, _mode, _sha, path in entries:
            if status not in "MDT" or os.path.basename(path).startswith("."):       # raw/.gitkeep
                continue
            if self.cfg.in_raw_dirs(path):      # aj živé dokumenty: nemenné je len to, na čo ukazuje stránka zdroja
                links = self._committed_raw() if links is None else links
                pages = sorted(set("`%s`" % page for page, value in links
                                   if fold_path(value) == fold_path(path) or path_inside(path, value)))
                if pages:
                    self.warn("immutable", path, "commit %s originál, na ktorý ukazuje %s; uložený zdroj sa po "
                              "zapísaní nemení (výnimka: vynechanie citlivého údaja), opravu zapíš do témy alebo ako "
                              "nový zdroj" % ("maže" if status == "D" else "mení", ", ".join(pages)),
                              detail="immutable")
            elif path_inside(path, "raw") or path_inside(path, "wiki/sources"):
                self.warn("immutable", path, "commit %s uložený zdroj; `raw/` a `sources/` sa po zapísaní nemenia "
                          "(výnimka: vynechanie citlivého údaja), opravu zapíš do témy alebo ako nový zdroj"
                          % ("maže" if status == "D" else "mení"), detail="immutable")

    def _committed_raw(self):
        """[(stránka zdroja, cesta)] polí `raw:` do `raw_dirs` v poslednom commite. Nie z disku ani z indexu: stránka
        pridaná spolu s originálom ho ešte nechráni, premenovaná či zmazaná v tom istom commite áno."""
        place = self._place()
        res = git(["ls-tree", "-r", "-z", "HEAD"], place.top, check=False)
        files = []
        for line in res.stdout.split("\0"):
            info, _tab, rel = line.partition("\t")
            rel = place.own(rel)
            if rel is not None and info.startswith(("100644 ", "100755 ")) and rel.endswith(".md") \
                    and path_inside(rel, "wiki/sources"):       # nie symlink ani submodul
                files.append((info.split(" ")[2], rel))
        blobs = self._blobs(sorted(set(sha for sha, _rel in files))) if res.returncode == 0 else None
        if blobs is None:
            self.warn("staged", "wiki", "git nevie vydať stránky z `wiki/sources/` v poslednom commite; či commit mení "
                      "originál, na ktorý ukazujú, som neoveril", detail="staged-sources")
            return []
        out = []
        for sha, rel in files:
            try:
                raw = Page(self.cfg.root, rel, decode_text(blobs[sha])).meta.get("raw")
            except ValueError:          # nie je UTF-8: takú stránku hlási `unreadable`
                continue
            if isinstance(raw, list) and all(isinstance(value, str) for value in raw):
                values = [value.strip().rstrip("/") for value in raw]
                out += [(rel, value) for value in values if self._plain(value) and self.cfg.in_raw_dirs(value)]
        return out


def org_summary(warnings):
    """Jeden riadok pre `check --quiet` (hook pre-commit), keď má org vrstva problém, alebo None.

    Upozornenia commit neblokujú, preto ich hook inak nevypíše; dôsledok (slugy, ktoré sa neoverili)
    ale nemá ostať neviditeľný."""
    org = [f for f in warnings if f.code == "org"]
    unverified = [f for f in warnings if f.code == "org-unknown-slug"]
    if not org and not unverified:
        return None
    # prečo: najprv problém celej vrstvy alebo registra ľudí, potom ostatné
    first = sorted(org, key=lambda f: (not (f.path.endswith("records/people.yaml") or "org vrstva" in f.msg)))
    why = (" ".join(first[0].msg.split()) if first else "položka slugu v org vrstve má chybu")
    if unverified:
        count = len(set((f.detail or "").split(" ")[-1] for f in unverified))     # detail končí slugom
        words_ = plural(count, "slug ostal neoverený", "slugy ostali neoverené", "slugov ostalo neoverených")
        head = "org vrstva sa nepoužila celá, %s" % words_
    else:
        head = "org vrstva má %s" % plural(len(org), "upozornenie", "upozornenia", "upozornení")
    return ("pozor: %s (%s); commit to neblokuje, podrobnosti vypíše `tools/wiki/wiki check`" % (head, why))


def immutable_summary(warnings):
    """Jeden riadok pre `check --staged --quiet` (hook pre-commit) o zmenených uložených zdrojoch, alebo None."""
    paths = [f.path for f in warnings if f.code == "immutable"]
    if not paths:
        return None
    shown = ", ".join(paths[:3]) + (", …" if len(paths) > 3 else "")
    return ("pozor: commit mení alebo maže %s (%s), ktoré majú ostať nemenné; commit to neblokuje, podrobnosti vypíše "
            "`tools/wiki/wiki check --staged`" % (plural(len(paths), "uložený zdroj", "uložené zdroje",
                                                        "uložených zdrojov"), shown))


def unverified_summary(warnings):
    """Riadok pre `check --staged --quiet` (hook pre-commit), keď git nevydal stránky zdrojov z posledného commitu,
    alebo None: bez neho by mlčanie o zmenených origináloch vyzeralo ako overené."""
    found = [f.msg for f in warnings if f.code == "staged"]
    return "pozor: %s; commit to neblokuje" % found[0] if found else None


def load_baseline(cfg):
    path = os.path.join(cfg.root, BASELINE)
    if not os.path.isfile(path):
        return set()
    try:
        text = read(path)
    except (OSError, ValueError):       # `Checker.baseline` to ohlási; skryť sa nedá nič
        return set()
    return set(line for line in text.split("\n") if line and not line.startswith("#")
               and line.split("|")[0] not in NEVER_KNOWN)


def not_stored(findings):
    """Veta o nálezoch, ktoré `--update-baseline` nezapísal, alebo None."""
    skipped = [f.code for f in findings if f.code in NEVER_KNOWN]
    if not skipped:
        return None
    return ("%s som nezapísal (%s): baseline ich neskrýva; pusti `wiki build`, ostatné vypíše `wiki check`"
            % (plural(len(skipped), "nález", "nálezy", "nálezov"), ", ".join(sorted(set(skipped)))))


def save_baseline(cfg, findings):
    keys = sorted(set(f.key for f in findings if f.code not in NEVER_KNOWN))
    path = os.path.join(cfg.root, BASELINE)
    try:
        read(path)
    except ValueError:                  # nie UTF-8: zápis by ho najprv čítal; súbor sa celý prepíše
        os.remove(path)
    except OSError:
        pass
    head = ("# Známe nálezy `wiki check`, ktoré sa neohlasujú (stav pri prevzatí staršej wiki).\n"
            "# Zapisuje `wiki check --update-baseline`. Cieľ je prázdny súbor.\n")
    from .util import write
    write(path, head + "".join(k + "\n" for k in keys))
    return len(keys)


def unchanged_files(cfg):
    """Funkcia (cesta od koreňa projektu) -> je súbor podľa gitu rovnaký ako v poslednom commite? None, keď git zlyhal.
    `--changed` smie skryť len nález na takom súbore: stránku, o ktorej git nič nevie (ignorovaná, vo vnorenom repe),
    radšej ukáže zbytočne."""
    # -z: cesty sú doslovné (aj s diakritikou) a oddelené nulou
    tracked = git(["ls-files", "-s", "-v", "-z"], cfg.root, check=False)
    status = git(["status", "--porcelain", "--untracked-files=all", "-z", "--", "."], cfg.root, check=False)
    prefix = git(["rev-parse", "--show-prefix"], cfg.root, check=False)
    if tracked.returncode != 0 or status.returncode != 0 or prefix.returncode != 0:
        return None
    top = len(fold_path(prefix.stdout[:-1]))        # projekt v podpriečinku repa: `sub/`, na konci je nový riadok
    # Pri premenovaní nasleduje pôvodná cesta ako samostatný záznam: bez stavu je z nej zvyšok, ktorý nič neskryje.
    changed = set(fold_path(entry[3:])[top:] for entry in status.stdout.split("\0"))
    # `H 100…`: obyčajný súbor, ktorý git naozaj porovnáva; nie symlink ani súbor s `--assume-unchanged`
    known = {}
    for line in tracked.stdout.split("\0"):
        if line.startswith("H 100"):
            path = line.partition("\t")[2]
            known.setdefault(fold_path(path), []).append(path)

    def same_file(one, two):
        try:
            return os.path.samestat(*(os.lstat(os.path.join(cfg.root, path)) for path in (one, two)))
        except OSError:
            return False

    def unchanged(rel):
        """Git môže cestu zapisovať inak než disk; inde sú to dva súbory a nezmenený je len jeden z nich."""
        if fold_path(rel) in changed:
            return False
        paths = known.get(fold_path(rel), [])
        return rel in paths or any(same_file(path, rel) for path in paths)
    return unchanged
