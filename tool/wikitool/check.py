"""`wiki check`: nič nemení, len overuje. Blokujúce chyby závisia len od obsahu súborov."""
import datetime
import hashlib
import os
import re
import shlex
import subprocess

from . import build, invariants, query, scaffold, schema
from .pages import (FREE_HEADINGS, GENERATED, HISTORY_HEADINGS, SKIP_DIRS, SUMMARY_ALIASES, SUMMARY_HEADING,
                    decision_id, load_pages)
from .records import Records, cut_message, to_date
from .util import Finding, WikiError, git, line_of, plural, read, unreadable_reason, version_key, words

BASELINE = "wiki/checks/baseline.txt"
INVARIANTS = invariants.INVARIANTS
TEXT_EXT = (".md", ".yaml", ".yml", ".txt")
RAW_EXT = TEXT_EXT + (".eml", ".vtt", ".srt", ".csv", ".json", ".html", ".htm")

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
_PHONE_INTL = re.compile(r"(?<![\w+])\+\d[\d ()/.\-]{6,}\d")
# Medzery len v riadku ([ \t]*) a každá skupina medzier za niečím povinným: inak by tri `\s*` za sebou
# pri dlhom rade medzier skúšali všetky rozdelenia (kubický čas) a popis by siahal po číslach o riadky nižšie.
_PHONE_LABEL = re.compile(
    r"(?i)(?<!\w)(?:tel|telef[oó]n\w*|phone|mobil\w*|mob)\.?[ \t]*(?:(?:č\.|c\.|number|no\.?)[ \t]*)?"
    r"(?:[:=][ \t]*)?(\+?\d[\d ()/.\-]{5,}\d)")
_HASH = re.compile(r"`((?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40})`")
_SAME = re.compile(r"`([^`\n]+)`\s*(?:→|->|=>)\s*`\1`")
_BULLET = re.compile(r"^[-*]\s+\S")
_ANCHOR_LINK = re.compile(r"\]\(\s*#([^)\s]+)\s*\)")
_ANY_LINK = re.compile(r"\]\(\s*(?:<[^<>\n]*>|[^)\s]+)")
_DATED = re.compile(r"(\b\d{4}-\d{2}-\d{2}\b|^aktualiz)", re.I)
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def _mask(value):
    value = value.strip()
    return value[:3] + "…" + value[-2:] if len(value) > 6 else "…"


def _digest(value):
    return hashlib.sha1(value.strip().encode("utf-8")).hexdigest()[:10]


class Checker(object):
    def __init__(self, cfg, today=None):
        self.cfg = cfg
        self.today = today or datetime.date.today()
        self.out = []
        self.records = Records(cfg)
        self.pages = load_pages(cfg)
        self.decisions = {}
        self._local = False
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
            if page is not None and anchor not in page.anchors:
                return "kotva `#%s` na stránke nie je" % anchor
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
        return self.out

    def config(self):
        for problem in self.cfg.problems():
            self.err("config", "wiki/wiki.yaml", problem)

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
            fatal_text = set(reg.fatal)
            for ident, msg in reg.problems:
                if "%s: %s" % (ident, msg) in fatal_text:
                    continue
                self.err("register", reg.relpath, "%s: %s" % (ident, msg))
        if recs.fatal():
            return
        for name in recs.archive:
            live = dict((it["id"], it) for it in recs.live[name].items)
            archived = dict((it["id"], it) for it in recs.archive[name].items)
            for ident in sorted(set(live) & set(archived)):
                # Zhodná kópia je stopa prerušeného buildu a build ju zlúči; rôzny obsah rozrieši človek.
                fix = (" (zhodná kópia po prerušenom builde; spusti `wiki build`, ten ich zlúči)"
                       if live[ident] == archived[ident] else "")
                self.err("register", recs.live[name].relpath, "%s je v records/ aj v archive/%s" % (ident, fix))
        for rel, text in sorted(build.planned_registers(recs).items()):
            path = os.path.join(self.cfg.root, rel)
            current = self._read(rel, "error", "kanonický tvar som neoveril") if os.path.isfile(path) else None
            if current is False:
                continue
            if current != text:
                why = "obsahuje uzavreté položky alebo nie je v kanonickom tvare" if current is not None else "chýba"
                self.err("not-canonical", rel, "%s; spusti `wiki build`" % why, detail="not-canonical")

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

    def links(self, page):
        base = os.path.dirname(page.path)
        root = self._real_root
        for target, path, anchor, pos in page.link_targets():
            line = line_of(page.text, pos)
            if path is None:            # URL so schémou (`https:`, `mailto:`)
                continue
            if not path:
                if anchor and anchor not in page.anchors:
                    self.err("broken-anchor", page.relpath, "kotva `#%s` na stránke nie je" % anchor, line,
                             detail=anchor)
                continue
            full = os.path.realpath(os.path.join(base, path))
            if not (full + os.sep).startswith(root + os.sep):
                self.err("broken-link", page.relpath, "odkaz `%s` vedie mimo projektu" % target, line, detail=target)
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel.startswith("outbox/"):
                self.warn("outbox-link", page.relpath, "wiki nemá odkazovať na `outbox/` (%s)" % target, line,
                          detail=target)
            if self.cfg.repo and rel.startswith(self.cfg.repo + "/"):     # config.clean_repo: bez lomky na konci
                self.warn("repo-link", page.relpath, "na repo odkazuj cestou v spätných apostrofoch, nie odkazom (%s)"
                          % target, line, detail=target)
                continue
            if not os.path.exists(full):
                self.err("broken-link", page.relpath, "odkaz `%s` nikam nevedie" % target, line, detail=target)
                continue
            if anchor and full.endswith(".md") and os.path.isfile(full):
                other = self._by_real.get(full)
                if other is not None and anchor not in other.anchors:
                    self.err("broken-anchor", page.relpath, "kotva `#%s` v `%s` nie je" % (anchor, path), line,
                             detail=target)

    def page_decision(self, page, meta):
        if meta.get("status") == "superseded":
            target = meta.get("superseded_by")
            if not target:
                self.err("frontmatter", page.relpath, "nahradené rozhodnutie musí mať `superseded_by: D-NNN`")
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
        for value in meta.get("raw", []):
            if not (value.startswith("raw/") and self._plain(value)
                    and os.path.exists(os.path.join(self.cfg.root, value))):
                self.err("broken-ref", page.relpath, "`raw: %s` neexistuje (cesta od koreňa projektu, v `raw/`)" % value,
                         detail="raw %s" % value)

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
            problem = query._code_spec(page.meta["code"])
            if isinstance(problem, str):
                self.warn("topic-code", page.relpath, "%s; `wiki drift` túto tému neoverí" % problem,
                          detail="topic-code")
        self.shape(page)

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
        bullets = [line for line in lines if _BULLET.match(line)]
        if not 3 <= len(bullets) <= 7:
            self.warn("shape-count", page.relpath, "`%s` má %s, má ich mať 3 až 7" % (
                title, plural(len(bullets), "odrážku", "odrážky", "odrážok")), detail="shape-count")
        others = [h for h in h2 if h[1].strip().lower() not in SUMMARY_ALIASES
                  and h[1].strip().lower() not in FREE_HEADINGS]
        for bullet in bullets:
            start = " ".join(bullet.split()[1:6])
            if words(bullet) > 41:
                self.warn("shape-long", page.relpath, "odrážka vo `%s` má viac než 40 slov: „%s…“" % (
                    title, start), detail=start)
            if others and not _ANY_LINK.search(bullet):
                self.warn("shape-nolink", page.relpath, "odrážka vo `%s` neodkazuje na detail: „%s…“" % (
                    title, start), detail=start)
        linked = set(_ANCHOR_LINK.findall("\n".join(lines)))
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
        loaded = dict((p.relpath, p) for p in self.pages if p.unreadable is None)     # text je už v pamäti
        for rel in self._sensitive_scope():
            if rel in loaded:
                self.sensitive_text(loaded[rel].text, rel, self.err)
            else:
                self.sensitive_file(os.path.join(self.cfg.root, rel), rel)

    def _sensitive_scope(self):
        """Cesty od koreňa súborov na disku, v ktorých sa hľadajú e-maily a telefóny, zoradené."""
        places = [(self.cfg.wiki, TEXT_EXT)]
        if self.cfg.scan_raw:
            places.append((os.path.join(self.cfg.root, "raw"), RAW_EXT))
        for top, extensions in places:
            for folder, dirs, files in os.walk(top):
                dirs.sort()
                for name in sorted(files):
                    if name.endswith(extensions):
                        yield os.path.relpath(os.path.join(folder, name), self.cfg.root).replace(os.sep, "/")

    def _in_sensitive_scope(self, rel):
        if rel == BASELINE:
            return False
        if rel.startswith("wiki/") and rel.endswith(TEXT_EXT):
            return True
        return self.cfg.scan_raw and rel.startswith("raw/") and rel.endswith(RAW_EXT)

    @staticmethod
    def _decode(data):
        """Text na hľadanie: neplatné UTF-8 sa nahradí (e-mail a číslo sú ASCII, nález sa nestratí);
        konce riadkov ako pri `read`. Vráti (text, chyba dekódovania alebo None)."""
        try:
            text, problem = data.decode("utf-8"), None
        except UnicodeDecodeError as exc:
            text, problem = data.decode("utf-8", "replace"), exc
        return text.replace("\r\n", "\n").replace("\r", "\n"), problem

    def sensitive_file(self, path, rel=None, report=None, unreadable=False):
        """E-maily a telefóny v súbore. `report(code, rel, veta, riadok, detail)` mení úroveň nálezu
        (org vrstva hlási len upozornenia); predvolene je to chyba projektu. `unreadable`: súbor, ktorý
        sa nedá prečítať, ohlási cez `report` a nekontroluje ho (org vrstva). V projekte sa súbor, ktorý
        nie je UTF-8, prehľadá aj tak a nečitateľný súbor mimo stránok a registrov je chyba."""
        rel = rel or os.path.relpath(path, self.cfg.root).replace(os.sep, "/")
        if rel == BASELINE:
            return
        try:
            with open(path, "rb") as handle:
                text, problem = self._decode(handle.read())
        except OSError as exc:
            text, problem = None, exc
        if problem is not None and unreadable:
            why = getattr(problem, "strerror", None) or "nie je to UTF-8 text"
            report("unreadable", rel, "súbor sa nedá prečítať (%s), citlivé údaje v ňom som nekontroloval"
                   % why, None, rel)
            return
        if problem is not None and report is None and rel not in getattr(self, "_reported", ()):
            if text is None:
                self._unreadable("error", rel, "%s, citlivé údaje v ňom som nekontroloval" % unreadable_reason(problem))
            else:
                self._unreadable("warning", rel, "%s; e-maily a telefóny som hľadal len v znakoch, ktoré sa dali "
                                 "prečítať" % unreadable_reason(problem))
        if text is not None:
            self.sensitive_text(text, rel, report or self.err)

    def _allowed_values(self):
        allow = set(v.lower() for v in self.cfg.allow_sensitive)
        # E-maily, ktoré projekt sám nastavil ako autora commitov, sú povolené vždy.
        allow.update(v.lower() for v in (self.cfg.commit_email, self.cfg.guard.get("email")) if isinstance(v, str))
        return allow

    def sensitive_text(self, text, rel, report):
        allowed = self.cfg.allowed_domains
        allow = self._allowed_values()
        fix = ("vynechaj ho a miesto v snímke označ" if rel.startswith("raw/") else "odstráň ho")
        fix += ", alebo ho povoľ vo `wiki.yaml: allow_sensitive`"
        for match in _EMAIL.finditer(text):
            domain = match.group(1).lower()
            if match.group(0).lower() in allow or any(domain == d or domain.endswith("." + d) for d in allowed):
                continue
            report("email", rel, "e-mail mimo povolených domén (%s); %s" % (_mask(match.group(0)), fix),
                   line_of(text, match.start()), _digest(match.group(0)))
        seen = set()
        for regex, group, minimum in ((_PHONE_LABEL, 1, 7), (_PHONE_INTL, 0, 9)):
            for match in regex.finditer(text):
                value = match.group(group).strip()
                if value.lower() in allow or len(re.sub(r"\D", "", value)) < minimum or _ISO_DATE.search(value):
                    continue
                where = match.start(group)
                if any(abs(where - other) < 3 for other in seen):
                    continue
                seen.add(where)
                report("phone", rel, "vyzerá to ako telefónne číslo (%s); %s" % (_mask(value), fix),
                       line_of(text, where), _digest(value))

    # -- obsah pripravený na commit (`--staged`) ---------------------------
    def _staged_entries(self):
        """Súbory pripravené na commit: ([(stav, režim, id objektu, cesta)], None), alebo (None, prečo).
        `--no-renames`: premenovanie je vždy D + A, každý záznam má jednu cestu."""
        res = git(["diff", "--cached", "--raw", "-z", "--no-abbrev", "--no-renames"], self.cfg.root, check=False)
        if res.returncode != 0:
            return None, " ".join(res.stderr.split()) or "git diff --cached zlyhal"
        parts = res.stdout.split("\0")
        out = []
        for i in range(0, len(parts) - 1, 2):
            meta = parts[i].lstrip(":").split(" ")
            if len(meta) < 5 or not meta[4]:
                return None, "nečakaný výstup git diff --cached"
            out.append((meta[4][0], meta[1], meta[3], parts[i + 1]))
        return out, None

    def _blobs(self, shas):
        """Obsah objektov podľa id jedným `git cat-file --batch` (bajty), alebo None pri chybe."""
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        try:
            res = subprocess.run(["git", "cat-file", "--batch"], cwd=self.cfg.root, env=env,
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

    def sensitive_staged(self, entries):
        """Pre-commit číta súbory z disku, commit ale berie obsah z indexu. Súbor v rozsahu skenu, ktorého
        verzia pripravená na commit sa líši od disku, sa prehľadá z indexu s rovnakými pravidlami a kľúčmi.
        Vráti False, keď git obsah nevydal (volajúci to ohlási ako chybu), inak True."""
        wanted = [(sha, path) for status, mode, sha, path in entries
                  if status != "D" and mode in ("100644", "100755") and sha.strip("0")
                  and self._in_sensitive_scope(path)]
        if not wanted:
            return True
        blobs = self._blobs(sorted(set(sha for sha, _path in wanted)))
        if blobs is None:
            return False
        seen = set(f.key for f in self.out)
        for sha, rel in wanted:
            try:
                with open(os.path.join(self.cfg.root, rel), "rb") as handle:
                    if handle.read() == blobs[sha]:
                        continue            # rovnaký obsah už prehľadal sken disku
            except OSError:
                pass
            note = ("; nález je vo verzii pripravenej na commit, nie v súbore na disku: po oprave spusti "
                    "`git add %s`" % shlex.quote(rel))

            def report(code, path, msg, line, detail, note=note):
                finding = Finding("error", code, path, msg + note, line, detail)
                if finding.key not in seen:
                    seen.add(finding.key)
                    self._add(finding)
            self.sensitive_text(self._decode(blobs[sha])[0], rel, report)
        return True

    # -- generované súbory, invarianty, rozpočty --------------------------
    def generated(self):
        if self.records.fatal():
            return
        for rel, text in sorted(build.generate(self.cfg, self.records, self.pages).items()):
            path = os.path.join(self.cfg.root, rel)
            if not os.path.isfile(path) or self._read(rel) != text:    # nečitateľný súbor build prepíše
                self.err("generated-stale", rel, "nesedí s čerstvým vygenerovaním; spusti `wiki build`",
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
            for path in org.text_files():
                rel = os.path.relpath(path, org.path).replace(os.sep, "/")
                self.sensitive_file(path, org.display(rel), report, unreadable=rel not in known)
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

        def forms(item):
            return set(f.strip().lower() for f in [item.get("name", "")] + item.get("aliases", []) if f.strip())
        org_people = org.items("people")
        rel = self.records.live["people"].relpath
        for it in self.records.live["people"].items:
            mine = forms(it)
            for other in org_people:
                same = sorted(mine & forms(other))
                if other["slug"] != it["slug"] and same:
                    self.warn("org-duplicate", rel, "`%s` má meno alebo alias „%s“, ktoré v org vrstve patrí `%s`; "
                              "agenda by túto osobu pod jedným slugom nenašla: použi slug z org vrstvy" % (
                                  it["slug"], same[0], other["slug"]),
                              detail="%s %s" % (it["slug"], other["slug"]))

    def baseline(self):
        if os.path.isfile(os.path.join(self.cfg.root, BASELINE)):
            self._read(BASELINE, "error", "známe nálezy sa preto neskrývajú; `wiki check --update-baseline` ho "
                       "zapíše znova")

    def staged(self, entries):
        # Počítajú sa len upravené existujúce stránky: nové stránky a registre k ingestu patria.
        files = [path for status, _mode, _sha, path in entries if status == "M" and path.startswith("wiki/")
                 and path.endswith(".md") and path not in GENERATED and not path.startswith("wiki/archive/")]
        limit = self.cfg.limits["max_files_per_commit"]
        if len(files) > limit:
            self.warn("many-files", "wiki", "commit mení %s wiki (hranica %d): fakt má byť "
                      "zapísaný raz, na jednej stránke" % (plural(len(files), "existujúcu stránku",
                                                                 "existujúce stránky", "existujúcich stránok"), limit), detail="many-files")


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


def load_baseline(cfg):
    path = os.path.join(cfg.root, BASELINE)
    if not os.path.isfile(path):
        return set()
    try:
        text = read(path)
    except (OSError, ValueError):       # `Checker.baseline` to ohlási; skryť sa nedá nič
        return set()
    return set(line for line in text.split("\n") if line and not line.startswith("#"))


def save_baseline(cfg, findings):
    keys = sorted(set(f.key for f in findings if not (f.code == "unreadable" and f.path == BASELINE)))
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


def changed_files(cfg):
    # -z: cesty sú doslovné (aj s diakritikou) a oddelené nulou; pri premenovaní nasleduje pôvodná cesta.
    res = git(["status", "--porcelain", "--untracked-files=all", "-z"], cfg.root, check=False)
    if res.returncode != 0:
        return None
    out = set()
    entries = res.stdout.split("\0")
    pos = 0
    while pos < len(entries):
        entry = entries[pos]
        pos += 1
        if len(entry) > 3:
            out.add(entry[3:])
            if entry[0] in "RC":
                pos += 1
    return out
