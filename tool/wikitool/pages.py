"""Markdown stránky wiki: hlavička, nadpisy, kotvy, odkazy."""
import os
import re
from urllib.parse import unquote

import yaml

from . import schema
from .records import cut_by_hash, strict_load, validate_fields
from .util import read, unreadable_reason, words

GENERATED = ("wiki/brief.md", "wiki/catalog.md", "wiki/views/tracker.md", "wiki/views/open-questions.md")
SKIP_DIRS = ("templates", "archive", "views")     # stránky, ktorých tvar sa nekontroluje
SUMMARY_HEADING = "V skratke"
SUMMARY_ALIASES = ("v skratke", "summary", "tl;dr", "tldr")     # anglická stránka smie mať anglický nadpis
FREE_HEADINGS = ("zdroje", "sources")             # sekcie, ktoré nemusia byť vo V skratke
HISTORY_HEADINGS = ("história", "historia", "history")

_CLOSER = re.compile(r"^---[ \t]*$")              # koniec hlavičky: len pomlčky, nie `----` ani `---foo`
_FENCE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
# Cieľ odkazu podľa CommonMark: `<…>` (smie mať medzery a zátvorky, `<` a `>` len s `\`), alebo bez medzier,
# nezačína `<` a zátvorky má v pároch (`x_(y).md`, najviac dve úrovne); za ním voliteľný titulok v úvodzovkách,
# apostrofoch alebo zátvorkách (oddeľovač smie byť v titulku s `\`). Text odkazu bez `[`, cieľ aj titulok
# bez dvojznačných alternatív: čas ostáva lineárny aj na patologickom riadku (`[[[[…`, `[a](xxxx…`).
_LINK = re.compile(
    r"(!?)\[([^\[\]\n]*)\]\(\s*"
    r"(?:<(?P<angle>(?:[^<>\n\\]|\\.)*)>"
    r"|(?!<)(?P<plain>(?:[^\s()\\]|\\.|\((?:[^\s()\\]|\\.|\((?:[^\s()\\]|\\.)*\))*\))+))"
    r"(?:\s+(?:\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|\((?:[^()\\\n]|\\.)*\)))?\s*\)")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_WIKILINK = re.compile(r"\[\[[^\]\n]*\]\]")


def anchor_of(heading):
    """Kotva nadpisu tak, ako ju tvoria bežné prehliadače markdownu."""
    text = re.sub(r"[`*_]", "", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
    return text.replace(" ", "-")


class Page(object):
    def __init__(self, root, relpath):
        self.root = root
        self.relpath = relpath
        self.path = os.path.join(root, relpath)
        self.unreadable = None    # prečo sa súbor nedá prečítať (prevzatá wiki: iné kódovanie, práva)
        try:
            self.text = read(self.path)
        except (OSError, ValueError) as exc:
            self.text = ""
            self.unreadable = unreadable_reason(exc)
        parts = relpath.split("/")
        self.section = parts[1] if len(parts) > 2 else ""       # decisions, topics, …
        self.meta = {}
        self.meta_problems = [self.unreadable] if self.unreadable else []
        self.cut = []             # (riadok, kľúč, hodnota) odrezané mriežkou v hlavičke
        self.has_frontmatter = False
        self.body = self.text
        self.body_offset = 0
        self._split()
        self.headings = []        # (level, title, anchor, line)
        self.prose = ""           # text bez blokov kódu, s rovnakými pozíciami
        self._scan()

    def _split(self):
        if not self.text.startswith("---\n"):
            return
        # Koniec hlavičky hľadá riadok po riadku od druhého riadku: `---\n---\n` je prázdna hlavička.
        end = None
        pos = 4
        while pos <= len(self.text):
            nl = self.text.find("\n", pos)
            line_end = len(self.text) if nl < 0 else nl
            if _CLOSER.match(self.text[pos:line_end]):
                end = pos
                self.body_offset = len(self.text) if nl < 0 else nl + 1
                break
            if nl < 0:
                break
            pos = nl + 1
        if end is None:
            self.meta_problems.append("hlavička nie je ukončená riadkom ---")
            return
        self.has_frontmatter = True
        self.body = self.text[self.body_offset:]
        head = self.text[4:end]
        try:
            data = strict_load(head)
        except (yaml.YAMLError, ValueError) as exc:
            self.meta_problems.append("hlavička sa nedá prečítať (YAML): %s" % " ".join(str(exc).split()))
            return
        self.cut = cut_by_hash(head, first_line=2)
        if isinstance(data, dict):
            self.meta = data
        elif data is not None:
            self.meta_problems.append("hlavička musí byť mapa")

    def _scan(self):
        out = []
        seen = {}
        fence = None              # otvárajúci plot bloku kódu (``` alebo ~~~ danej dĺžky), alebo None
        offset = 0
        for number, line in enumerate(self.text.split("\n"), 1):
            in_body = offset >= self.body_offset
            match = _FENCE.match(line.strip()) if in_body else None
            if match and fence is None and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = match.group(1)
                out.append(" " * len(line))
            elif match and fence is not None and match.group(1)[0] == fence[0] \
                    and len(match.group(1)) >= len(fence) and not match.group(2).strip():
                fence = None    # CommonMark: ten istý znak, aspoň taký dlhý, bez textu za ním
                out.append(" " * len(line))
            elif fence is not None or not in_body:
                out.append(" " * len(line))
            else:
                out.append(line)
                match = _HEADING.match(line)
                if match:
                    anchor = anchor_of(match.group(2))
                    count = seen.get(anchor, 0)
                    seen[anchor] = count + 1
                    if count:
                        anchor = "%s-%d" % (anchor, count)
                    self.headings.append((len(match.group(1)), match.group(2), anchor, number))
            offset += len(line) + 1
        self.prose = "\n".join(out)

    @property
    def anchors(self):
        return set(h[2] for h in self.headings)

    @property
    def body_words(self):
        return words(self.body)

    def link_targets(self):
        """(cieľ, cesta, kotva, pozícia v texte) pre každý markdown odkaz mimo kódu. Cieľ je bez `<…>`,
        so zrušenými `\\` pred interpunkciou a s dekódovaným `%XX` (`moja%20téma.md`). Schému (`https:`)
        a kotvu za `#` určí cieľ pred dekódovaním, cestu a kotvu dekóduje každú zvlášť: `c%23.md` je
        súbor `c#.md`, `a%3Ab.md` súbor `a:b.md`. Odkaz so schémou má cestu None."""
        text = _INLINE_CODE.sub(lambda m: " " * len(m.group(0)), self.prose)
        out = []
        for match in _LINK.finditer(text):
            raw = match.group("angle") if match.group("angle") is not None else match.group("plain")
            raw = _ESCAPED.sub(r"\1", raw)
            if not raw:
                continue
            path, _, anchor = raw.partition("#")
            out.append((unquote(raw), None if _SCHEME.match(raw) else unquote(path), unquote(anchor),
                        match.start()))
        return out

    def links(self):
        """(cieľ, pozícia v texte) pre každý markdown odkaz mimo kódu; cieľ ako pri `link_targets`."""
        return [(target, pos) for target, _path, _anchor, pos in self.link_targets()]

    def wikilinks(self):
        text = _INLINE_CODE.sub(lambda m: " " * len(m.group(0)), self.prose)
        return [m.start() for m in _WIKILINK.finditer(text)]

    def section_lines(self, title):
        """Riadky sekcie druhej úrovne s daným názvom (alebo s jedným z názvov v n-tici), alebo None."""
        titles = tuple(t.lower() for t in ((title,) if isinstance(title, str) else title))
        lines = self.prose.split("\n")
        start = None
        for level, name, _anchor, number in self.headings:
            if start is not None and level <= 2:
                return lines[start:number - 1]
            if start is None and level == 2 and name.strip().lower() in titles:
                start = number
        return lines[start:] if start is not None else None

    def h2(self):
        return [h for h in self.headings if h[0] == 2]

    def validate_meta(self):
        """Skontroluje hlavičku podľa typu daného priečinkom. Vráti (mapa, vety)."""
        kind = schema.DIR_TYPES.get(self.section)
        if kind is None:
            return dict(self.meta), list(self.meta_problems)
        if not self.has_frontmatter:
            return {}, list(self.meta_problems) or ["chýba hlavička (--- … ---)"]
        if self.meta_problems:
            return {}, list(self.meta_problems)
        meta, problems = validate_fields(schema.PAGES[kind]["fields"], self.meta)
        return meta, list(self.meta_problems) + problems


def list_pages(cfg):
    """Všetky .md súbory pod wiki/, zoradené, ako cesty od koreňa projektu."""
    out = []
    for folder, dirs, files in os.walk(cfg.wiki):
        dirs.sort()
        for name in sorted(files):
            if name.endswith(".md"):
                out.append(os.path.relpath(os.path.join(folder, name), cfg.root).replace(os.sep, "/"))
    return out


def load_pages(cfg):
    return [Page(cfg.root, rel) for rel in list_pages(cfg)]


def decision_id(relpath):
    match = re.match(r"^(D-\d{3,})(-|\.md$)", os.path.basename(relpath))
    return match.group(1) if match else None
