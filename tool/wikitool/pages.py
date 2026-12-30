"""Markdown stránky wiki: hlavička, nadpisy, kotvy, odkazy."""
import bisect
import difflib
import os
import re
import unicodedata
from urllib.parse import unquote

import yaml

from . import schema
from .records import cut_by_hash, strict_load, validate_fields
from .util import WikiError, read, unreadable_reason, words

GENERATED = ("wiki/brief.md", "wiki/catalog.md", "wiki/views/tracker.md", "wiki/views/open-questions.md")
SKIP_DIRS = ("templates", "archive", "views")     # stránky, ktorých tvar sa nekontroluje
SUMMARY_HEADING = "V skratke"
SUMMARY_ALIASES = ("v skratke", "summary", "tl;dr", "tldr")     # anglická stránka smie mať anglický nadpis
FREE_HEADINGS = ("zdroje", "sources")             # sekcie, ktoré nemusia byť vo V skratke
HISTORY_HEADINGS = ("história", "historia", "history")

_CLOSER = re.compile(r"^---[ \t]*$")              # koniec hlavičky: len pomlčky, nie `----` ani `---foo`
_FENCE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_HASHES = re.compile(r"(#{1,6})\s")
_UNDERLINE = re.compile(r" {0,3}(?:=+|-+)[ \t]*$")            # nadpis podčiarknutý pod odsekom (setext)
_RULE = re.compile(r"(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
_TABLE_RULE = re.compile(r"[ \t:-]*\|[ \t:|-]*$")
_MARKER = re.compile(r"(?:[-*+]|\d{1,9}[.)])(?:\s|$)")
_ITEM = re.compile(r"\s*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)+(?=[`~]{3})")      # blok kódu hneď za odrážkou: `- ```sh`
_QUOTE = re.compile(r"(?: {0,3}> ?)+")
_TICKS = re.compile(r"`+")
_UNDERSCORES = re.compile(r"_+")
_NOT_BREAK = re.compile(r"[^\n]")
_NOT_ANCHOR = re.compile(r"[^\w\- ]")
_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")
_HEADING_LINK = re.compile(r"(!?)\[([^\[\]]*)\]\((?:[^()]|\([^()]*\))*\)")
_A_TAG = re.compile(r"<a\s([^<>]*)>", re.I)
_A_NAME = re.compile(r"(?<![\w-])(?:id|name)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+))", re.I)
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
_WIKILINK = re.compile(r"\[\[[^\[\]\n]*\]\]")


def nfc(text):
    return unicodedata.normalize("NFC", text)


def _escaped(text, pos):
    """Stojí pred znakom na `pos` nepárny počet spätných lomiek?"""
    start = pos
    while start and text[start - 1] == "\\":
        start -= 1
    return (pos - start) % 2 == 1


def _code_spans(text, start=0, end=None):
    """[(od, do)] kódu v riadku textu: beh spätných apostrofov uzavrie najbližší rovnako dlhý beh (CommonMark)."""
    runs = [m.span() for m in _TICKS.finditer(text, start, len(text) if end is None else end)]
    by_length = {}
    for pos, (first, last) in enumerate(runs):
        by_length.setdefault(last - first, []).append(pos)
    out, pos = [], 0
    while pos < len(runs):
        first, last = runs[pos]
        first += _escaped(text, first)          # `\`` je obyčajný znak
        same = by_length.get(last - first, [])
        after = bisect.bisect_right(same, pos)
        if after < len(same):
            pos = same[after]
            out.append((first, runs[pos][1]))
        pos += 1
    return out


def _blank(text):
    return _NOT_BREAK.sub(" ", text)


def _no_emphasis(text):
    """Text bez podčiarkovníkov, ktoré robia zvýraznenie (`_slovo_`, `__slovo__`); vnútri slova a nespárované ostanú."""
    opened, drop = {}, []
    for match in _UNDERSCORES.finditer(text):
        start, end = match.span()
        before, after = text[start - 1:start] or " ", text[end:end + 1] or " "
        if before == "\\" or (before.isalnum() and after.isalnum()):
            continue
        if opened.get(end - start) and not before.isspace() and not after.isalnum():
            drop.extend([opened[end - start].pop(), (start, end)])
        elif not after.isspace() and not before.isalnum():
            opened.setdefault(end - start, []).append((start, end))
    out, pos = [], 0
    for start, end in sorted(drop):
        out.append(text[pos:start])
        pos = end
    return "".join(out) + text[pos:]


def anchor_of(heading):
    """Kotva nadpisu tak, ako ju tvorí GitHub: z textu bez zvýraznenia, odkazov a značiek HTML, malými písmenami,
    medzera je pomlčka, z interpunkcie ostane len `-` a `_`."""
    text = nfc(heading)
    for _depth in range(2):         # odznak: obrázok v odkaze
        text = _HEADING_LINK.sub(lambda m: "" if m.group(1) else m.group(2), text)
    parts, pos = [], 0
    for start, end in _code_spans(text):
        parts.append(_TAG.sub("", text[pos:start]))
        parts.append(text[start:end].replace("`", "").replace("_", "\0"))      # v kóde podčiarkovník nezvýrazňuje
        pos = end
    text = _no_emphasis("".join(parts) + _TAG.sub("", text[pos:])).replace("\0", "_")
    return _NOT_ANCHOR.sub("", text.strip().lower()).replace(" ", "-")


def _heading(line):
    """(úroveň, text) nadpisu `## text ##`, alebo None."""
    match = _HASHES.match(line)
    if match is None:
        return None
    text = line[match.end():].strip()
    bare = text.rstrip("#")
    if not bare or bare[-1].isspace():          # koncové mriežky len za medzerou: `## C#`
        text = bare.rstrip()
    return (len(match.group(1)), text) if text else None


class Page(object):
    def __init__(self, root, relpath, text=None):
        """`text`: obsah, ktorý nie je z disku (stránka z commitu)."""
        self.root = root
        self.relpath = relpath
        self.path = os.path.join(root, relpath)
        self.unreadable = None    # prečo sa súbor nedá prečítať (prevzatá wiki: iné kódovanie, práva)
        try:
            self.text = read(self.path) if text is None else text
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
        self._seen = {}           # kotva -> posledné číslo pridané k opakovanému nadpisu
        self.prose = ""           # text bez blokov kódu a HTML komentárov, s rovnakými pozíciami
        self._bare = None
        self._anchors = None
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
        self._breaks = [0]        # začiatky blokov textu: kód v riadku cez ne nesiaha
        fence = None              # (otvárajúci plot bloku kódu, hĺbka citátu, v ktorom stojí), alebo None
        comment = 0               # sem siaha HTML komentár
        self._ahead = {}          # najbližší koniec komentára a prázdny riadok (`_next`)
        paragraph = []            # riadky odseku, z ktorého môže byť nadpis podčiarknutý `===` alebo `---`
        other = False             # zoznam, citát či tabuľka: `---` pod nimi je čiara, nie nadpis
        offset = 0
        for number, line in enumerate(self.text.split("\n"), 1):
            start, offset = offset, offset + len(line) + 1
            if start < self.body_offset:
                out.append(" " * len(line))
                self._breaks.append(offset)
                continue
            quote = _QUOTE.match(line)
            depth = quote.group(0).count(">") if quote else 0
            if fence is not None and fence[1] and depth < fence[1]:
                fence = None        # citát skončil a s ním aj blok kódu v ňom
            if start < comment:
                done = min(comment - start, len(line))
                line = " " * done + line[done:]
            content = line[quote.end():] if quote and (fence is None or depth == fence[1] > 0) else line
            item = _ITEM.match(content) if fence is None else None
            match = _FENCE.match(content[item.end() if item else 0:].strip())
            if fence is not None:
                if match and match.group(1)[0] == fence[0][0] and len(match.group(1)) >= len(fence[0]) \
                        and not match.group(2).strip():
                    fence = None    # CommonMark: ten istý znak, aspoň taký dlhý, bez textu za ním
            elif match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = (match.group(1), depth)
            else:
                match = None
            if match or fence is not None:
                out.append(" " * len(line))
                self._breaks.append(offset)
                paragraph, other = [], False
                continue
            if "<!--" in line:
                line, comment = self._comments(line, start, comment)
            out.append(line)
            plain = line.strip()
            heading = _heading(line)
            marker = _MARKER.match(plain)
            if heading:
                self._add_heading(heading[0], heading[1], number)
            elif paragraph and _UNDERLINE.match(line):
                self._add_heading(1 if plain[0] == "=" else 2, " ".join(paragraph), number - len(paragraph))
                heading = True
            if heading or not plain:
                self._breaks.extend([start, offset])
                paragraph, other = [], False
                continue
            if marker or quote:
                self._breaks.append(start)
            if _RULE.match(plain):
                paragraph, other = [], False
            elif other or marker or quote or plain[0] in "|<" or (not paragraph and line[0].isspace()) \
                    or _TABLE_RULE.match(plain):
                paragraph, other = [], True
            else:
                paragraph.append(plain)
        self.prose = "\n".join(out)

    def _next(self, needle, pos):
        """Najbližší výskyt od `pos` (koniec textu = žiadny). Pýta sa odpredu dozadu, preto text prejde len raz."""
        if self._ahead.get(needle, -1) < pos:
            found = self.text.find(needle, pos)
            self._ahead[needle] = len(self.text) if found < 0 else found
        return self._ahead[needle]

    def _comments(self, line, start, comment):
        """Vybieli HTML komentáre, ktoré sa na riadku začínajú. Vráti (riadok, koniec posledného komentára)."""
        spans, span = _code_spans(line), 0
        pieces, pos, at = [], 0, line.find("<!--")
        while at >= 0:
            while span < len(spans) and spans[span][1] <= at:
                span += 1
            if start + at < comment or (span < len(spans) and spans[span][0] < at):       # v komentári alebo v kóde
                at = line.find("<!--", at + 1)
                continue
            close = self._next("-->", start + at + 4)
            block = at <= 3 and not line[:at].strip()         # na začiatku riadku siaha aj cez prázdne riadky
            if not block and (close == len(self.text) or self._next("\n\n", start + at) < close):
                at = line.find("<!--", at + 1)
                continue
            comment = min(close + 3, len(self.text))
            done = min(comment - start, len(line))
            pieces.extend([line[pos:at], " " * (done - at)])
            pos = done
            at = line.find("<!--", done)
        return "".join(pieces) + line[pos:], comment

    def _add_heading(self, level, title, number):
        base = anchor = anchor_of(title)
        while anchor in self._seen:         # ako GitHub: `A`, `A`, `A-1` sú `a`, `a-1`, `a-1-1`
            self._seen[base] += 1
            anchor = "%s-%d" % (base, self._seen[base])
        self._seen[anchor] = 0
        self.headings.append((level, title, anchor, number))

    @property
    def bare(self):
        """`prose` aj bez kódu v riadku (`` `…` ``, aj cez viac riadkov), s rovnakými pozíciami."""
        if self._bare is None:
            breaks = sorted(set(self._breaks + [len(self.prose)]))
            out, pos = [], 0
            for start, end in zip(breaks, breaks[1:]):
                for first, last in _code_spans(self.prose, start, end):
                    out.extend([self.prose[pos:first], _blank(self.prose[first:last])])
                    pos = last
            self._bare = "".join(out) + self.prose[pos:]
        return self._bare

    @property
    def anchors(self):
        """Kotvy nadpisov a značiek `<a id=…>`, `<a name=…>`."""
        if self._anchors is None:
            self._anchors = set(h[2] for h in self.headings)
            for tag in _A_TAG.finditer(self.bare):
                for match in _A_NAME.finditer(tag.group(1)):
                    self._anchors.add(nfc(next((value for value in match.groups() if value), "")))
            self._anchors.discard("")
        return self._anchors

    def closest_anchor(self, anchor):
        """Veta `; najbližšia je `#…``, keď sa niektorá kotva stránky na hľadanú podobá, inak prázdny text."""
        close = difflib.get_close_matches(anchor.lower(), sorted(self.anchors), 1)
        return "; najbližšia je `#%s`" % close[0] if close else ""

    @property
    def body_words(self):
        return words(self.body)

    def link_targets(self):
        """(cieľ, cesta, kotva, pozícia v texte) pre každý markdown odkaz mimo kódu. Cieľ je bez `<…>`,
        so zrušenými `\\` pred interpunkciou a s dekódovaným `%XX` (`moja%20téma.md`). Schému (`https:`)
        a kotvu za `#` určí cieľ pred dekódovaním, cestu a kotvu dekóduje každú zvlášť: `c%23.md` je
        súbor `c#.md`, `a%3Ab.md` súbor `a:b.md`. Odkaz so schémou má cestu None."""
        out = []
        for match in _LINK.finditer(self.bare):
            if _escaped(self.bare, match.end(1)) or _escaped(self.bare, match.end(2)):      # `\[x](y)`, `[x\](y)`
                continue
            raw = match.group("angle") if match.group("angle") is not None else match.group("plain")
            raw = _ESCAPED.sub(r"\1", raw)
            if not raw:
                continue
            path, _, anchor = raw.partition("#")
            out.append((unquote(raw), None if _SCHEME.match(raw) else unquote(path), nfc(unquote(anchor)),
                        match.start()))
        return out

    def links(self):
        """(cieľ, pozícia v texte) pre každý markdown odkaz mimo kódu; cieľ ako pri `link_targets`."""
        return [(target, pos) for target, _path, _anchor, pos in self.link_targets()]

    def wikilinks(self):
        return [m.start() for m in _WIKILINK.finditer(self.bare) if not _escaped(self.bare, m.start())]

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


def list_pages(cfg, unreadable=None):
    """Všetky .md súbory pod wiki/, zoradené, ako cesty od koreňa projektu.

    Priečinok, ktorý sa nedá prečítať, nie je prázdny: ohlási sa cez `unreadable(cesta, prečo)`, bez neho je to
    WikiError."""
    def onerror(exc):
        rel = os.path.relpath(getattr(exc, "filename", None) or cfg.wiki, cfg.root).replace(os.sep, "/")
        why = "priečinok sa nedá prečítať (%s)" % (exc.strerror or exc.__class__.__name__)
        if unreadable is None:
            raise WikiError("%s: %s; jeho stránky by chýbali" % (rel, why))
        unreadable(rel, why)
    out = []
    for folder, dirs, files in os.walk(cfg.wiki, onerror=onerror):
        dirs.sort()
        for name in sorted(files):
            if name.endswith(".md"):
                out.append(os.path.relpath(os.path.join(folder, name), cfg.root).replace(os.sep, "/"))
    return out


def load_pages(cfg, unreadable=None):
    return [Page(cfg.root, rel) for rel in list_pages(cfg, unreadable)]


def decision_id(relpath):
    match = re.match(r"^(D-\d{3,})(-|\.md$)", os.path.basename(relpath))
    return match.group(1) if match else None
