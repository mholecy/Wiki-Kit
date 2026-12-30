"""Registre v `wiki/records/` a `wiki/archive/`: načítanie, validácia, kanonický zápis."""
import bisect
import collections.abc
import datetime
import functools
import os
import re

import yaml

from . import schema
from .util import natural_key, one_line, read, unreadable_reason

LIST_KINDS = ("slugs", "refs", "links", "paths", "rootpaths", "strs", "items")
BLOCK_LIST_KINDS = ("items",)


# Čím PyYAML padne nad hodnotou, ktorá nesedí so značkou či tvarom (`!!timestamp x`, `!!bool x`, `!!int ''`,
# `2026-13-45`, `"\UFFFFFFFF"`): konštruktor ani scanner to na YAMLError neprekladá.
_VALUE_ERRORS = (AttributeError, LookupError, TypeError, ValueError, ArithmeticError)
_SURROGATE = re.compile("[\ud800-\udfff]")


def _value_error(exc):
    """`ValueError` hovorí, čo je zle (`month must be in 1..12`); text ostatných
    výnimiek je o vnútre Pythonu (`'NoneType' object has no …`), preto ho nahradí veta."""
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, ArithmeticError):
        return "hodnota je mimo rozsahu"
    return "hodnota nesedí so svojou značkou (`!!…`)"


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader, ktorý odmietne dvakrát uvedený kľúč (PyYAML by inak prvú hodnotu ticho zahodil)
    a kotvy s aliasmi (`&x`, `*x`): wiki ich nepoužíva a aliasová bomba by načítanie zahltila."""

    def construct_object(self, node, deep=False):
        try:
            return super(_StrictLoader, self).construct_object(node, deep)
        except _VALUE_ERRORS as exc:
            raise yaml.constructor.ConstructorError(None, None, _value_error(exc), node.start_mark) from None

    def scan_flow_scalar_non_spaces(self, double, start_mark):
        """Znak mimo rozsahu Unicode (`"\\U00110000"`) dá scanner priamo do `chr()`. Druh výnimky aj jej text
        závisia od verzie Pythonu, preto vetu dostane tu, kde iná príčina nie je, a aj s riadkom."""
        try:
            return super(_StrictLoader, self).scan_flow_scalar_non_spaces(double, start_mark)
        except (OverflowError, ValueError):
            raise yaml.scanner.ScannerError(None, None, "hodnota je mimo rozsahu", self.get_mark()) from None

    def construct_scalar(self, node):
        """Dvojicu náhradných znakov z JSON (`\\ud83d\\ude00`) spojí na jeden znak; samotný náhradný znak
        sa do súboru zapísať nedá, preto je to chyba YAML."""
        value = super(_StrictLoader, self).construct_scalar(node)
        if isinstance(value, str) and _SURROGATE.search(value):
            try:
                return value.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            except UnicodeDecodeError:
                raise yaml.constructor.ConstructorError(None, None, "text má náhradný znak Unicode bez dvojice "
                                                        "(`\\ud800` až `\\udfff`)", node.start_mark) from None
        return value

    def compose_node(self, parent, index):
        event = self.peek_event()
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
            raise yaml.composer.ComposerError(None, None, "kotvy a aliasy (`&meno`, `*meno`) wiki nepoužíva; "
                                              "napíš hodnotu celú", event.start_mark)
        return super(_StrictLoader, self).compose_node(parent, index)


def _strict_mapping(loader, node):
    seen = set()
    for key_node, _value in node.value:
        key = loader.construct_object(key_node, deep=True)
        if isinstance(key, (str, int, float, bool)) or key is None:
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, "kľúč `%s` je v položke dvakrát" % key,
                                                        key_node.start_mark)
            seen.add(key)
    return loader.construct_mapping(node, deep=True)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _strict_mapping)


class _RecordingLoader(_StrictLoader):
    """Popri načítaní si zapíše tokeny, aby kontrola mriežok nemusela ten istý text skenovať znova.
    Po úspešnom načítaní sú to tie isté tokeny, aké dá `yaml.scan`."""

    def __init__(self, stream, recorded):
        self.recorded = recorded
        super(_RecordingLoader, self).__init__(stream)

    def get_token(self):
        token = super(_RecordingLoader, self).get_token()
        self.recorded.append(token)
        return token


def strict_load(text, tokens=None):
    """YAML z wiki: bez dvakrát uvedeného kľúča, bez kotiev a aliasov. Každá chyba je `yaml.YAMLError`
    (aj priveľmi hlboké vnorenie, neplatný dátum či hodnota, ktorá nesedí so svojou značkou, ktoré by inak
    skončili inou výnimkou). Do zoznamu `tokens` doplní tokeny textu pre `cut_by_hash`."""
    def loader(stream):
        return _StrictLoader(stream) if tokens is None else _RecordingLoader(stream, tokens)

    try:
        return yaml.load(text, Loader=loader)  # noqa: S506 - odvodený od SafeLoader
    except RecursionError:
        raise yaml.YAMLError("YAML je vnorený priveľmi hlboko") from None
    except _VALUE_ERRORS as exc:
        raise yaml.YAMLError(_value_error(exc)) from None


_BLOCK_COMMENT = re.compile(r"[|>][-+0-9]*[ \t]+#")


def _scalar_spans(tokens):
    return [(t.start_mark.index, t.end_mark.index) for t in tokens if isinstance(t, yaml.ScalarToken)]


_OTHER_BREAKS = "\r\x85\u2028\u2029"        # YAML na nich tiež zalomí riadok; čísla riadkov ostávajú podľa `\n`
_SUBLINE = re.compile("[%s]" % _OTHER_BREAKS)


def _comments(text, spans, own_line=False):
    """Pozície komentárov, ktoré nestoja na vlastnom riadku (pri `own_line` naopak len tých na vlastnom
    riadku): [(index v texte, číslo riadku od 0 podľa `\\n`)]. Mriežka vnútri skalára (aj viacriadkového)
    komentár nie je. Kúsok riadku za `\\x85`, `\\u2028` či `\\u2029` je pre YAML nový riadok: komentár
    končí pred ním a mriežka hneď za ním začína komentár ako na začiatku riadku."""
    out = []
    starts = [start for start, _end in spans]
    offset = 0
    for number, line in enumerate(text.split("\n")):
        if "#" not in line:
            offset += len(line) + 1
            continue
        for piece in _SUBLINE.split(line):
            col = piece.find("#")
            while col >= 0:
                pos = offset + col
                inside = bisect.bisect_right(starts, pos) - 1        # skaláre idú v texte po sebe
                if (not col or piece[col - 1] in " \t") and not (inside >= 0 and pos < spans[inside][1]):
                    if bool(piece[:col].strip(" \t")) != own_line:
                        out.append((pos, number))
                    break       # zvyšok kúska riadku je komentár
                col = piece.find("#", col + 1)
            offset += len(piece) + 1        # kúsky delí jeden znak, za posledným je `\n`
    return out


_OPEN = (yaml.BlockMappingStartToken, yaml.BlockSequenceStartToken, yaml.FlowMappingStartToken,
         yaml.FlowSequenceStartToken)
_CLOSE = (yaml.BlockEndToken, yaml.FlowMappingEndToken, yaml.FlowSequenceEndToken)
_VALUE_START = _OPEN + (yaml.ScalarToken, yaml.AnchorToken, yaml.AliasToken, yaml.TagToken)


def _starts_value(token, after):
    """Začína za komentárom hodnota kľúča či položky, ktorú `token` (`:` alebo `-`) otvoril?

    `code: # x` a pod ním odsadená mapa, alebo `links: # x` a pod ním zoznam (aj neodsadený,
    `- a` hneď pod kľúčom), majú hodnotu celú; prázdna je len vtedy, keď za komentárom ide
    ďalší kľúč, ďalšia položka alebo koniec.
    """
    if isinstance(after, _VALUE_START):
        return True
    return isinstance(token, yaml.ValueToken) and isinstance(after, yaml.BlockEntryToken)


def cut_by_hash(text, first_line=1, comments=False, tokens=None):
    """Hodnoty, z ktorých YAML na tom istom riadku odrezal ` #` a všetko za ním.

    YAML číta ` #` ako začiatok komentára, takže `title: PR #22 sa dokončí` dá len `PR`,
    `title: PR #` tiež len `PR` a `note: #22 je hotové` nedá nič; zvyšok riadku ticho zahodí.
    Vráti [(číslo riadku, kľúč alebo None, načítaná hodnota alebo None, druh)], druh je
    `cut` (hodnota odrezaná), `empty` (mriežka hneď za `:` alebo `-` a hodnota je naozaj prázdna)
    alebo, len keď `comments`, `comment` (komentár za hodnotou v úvodzovkách, za `]`, `}`, za `|`
    alebo za kľúčom, ktorého hodnota začína na ďalšom riadku; hodnota je celá, ale kanonický
    zápis registra by komentár zahodil).
    Mriežka v úvodzovkách, v bloku (`|`, `>`), bez medzery pred ňou (URL s kotvou)
    a komentár na vlastnom riadku nevadia. `tokens` sú tokeny textu zo `strict_load`, ak ich volajúci má.
    """
    if "#" not in text:
        return []
    try:
        tokens = list(yaml.scan(text, Loader=yaml.SafeLoader)) if tokens is None else tokens
    except (yaml.YAMLError,) + _VALUE_ERRORS:
        return []       # nečitateľný YAML hlási ten, kto ho načítava
    keyed = []          # (token, kľúč, ktorému patrí, je to sám kľúč)
    key, want_key, owners = None, False, []
    for token in tokens:
        is_key = isinstance(token, yaml.ScalarToken) and want_key
        if is_key:
            key = token.value
        want_key = isinstance(token, yaml.KeyToken)
        keyed.append((token, key, is_key))
        if isinstance(token, _OPEN):        # vnorená mapa či zoznam patrí kľúču, ktorý ho otvoril
            owners.append(key)
        elif isinstance(token, _CLOSE) and owners:
            key = owners.pop()
    spans = _scalar_spans(tokens)
    out = []
    ahead = 0           # prvý token za komentárom; komentáre aj tokeny idú v texte po sebe
    for pos, number in _comments(text, spans):
        while ahead < len(keyed) and keyed[ahead][0].end_mark.index <= pos:
            ahead += 1
        if not ahead:
            continue
        token, owner, is_key = keyed[ahead - 1]
        after = keyed[ahead][0] if ahead < len(keyed) else None
        if isinstance(token, yaml.ScalarToken) and token.plain and not is_key:
            out.append((number + first_line, owner, token.value, "cut"))
        elif isinstance(token, (yaml.ValueToken, yaml.BlockEntryToken)) and not _starts_value(token, after):
            out.append((number + first_line, owner, None, "empty"))
        elif comments:
            out.append((number + first_line, owner, None, "comment"))
    if comments:        # komentár za `|` či `>` je pre scanner súčasťou bloku
        for token, owner, _is_key in keyed:
            start = token.start_mark
            # podľa indexu, nie start.line: YAML počíta riadky aj na \x85, \u2028, \u2029, wiki len na \n
            if (isinstance(token, yaml.ScalarToken) and token.style in ("|", ">")
                    and _BLOCK_COMMENT.match(text, start.index)):
                out.append((text.count("\n", 0, start.index) + first_line, owner, None, "comment"))
        out.sort(key=lambda cut: cut[0])
    return out


def cut_message(key, value, kind="cut", register=False):
    """Veta k nálezu z `cut_by_hash`. V registri komentár patrí len do hlavičky súboru."""
    own_line = ("presuň ho na vlastný riadok do hlavičky súboru (pred prvú položku) alebo ho zmaž" if register
                else "presuň ho na vlastný riadok alebo ho zmaž")
    if kind == "comment":
        where = "za `%s`" % key if key else "na tomto riadku"
        return "komentár %s sa pri `wiki build` stratí; %s" % (where, own_line)
    where = "`%s`" % key if key else "bez kľúča"
    advice = ("ak je text za mriežkou súčasťou hodnoty, daj celú hodnotu do úvodzoviek; ak je to komentár, %s"
              % own_line)
    if kind == "empty":
        return "hodnota %s začína ` #` (YAML ju načíta ako prázdnu a text za mriežkou zahodí); %s" % (where, advice)
    shown = " ".join(value.split())
    shown = shown if len(shown) <= 40 else shown[:39] + "…"
    return ("hodnota %s končí pred ` #` (YAML načíta len `%s`, zvyšok riadku berie ako komentár a zahodí); %s"
            % (where, shown, advice))


def to_date(value):
    """Vráti datetime.date, alebo None, keď hodnota nie je dátum YYYY-MM-DD."""
    if isinstance(value, datetime.datetime):
        return None
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return datetime.datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def _code_ok(item):
    return (isinstance(item, dict) and set(item) <= {"repo", "paths", "verified_at"}
            and isinstance(item.get("paths"), list) and bool(item["paths"])
            and all(isinstance(p, str) for p in item["paths"])
            and isinstance(item.get("verified_at"), str) and bool(item["verified_at"])
            and not any("\0" in text for text in item["paths"] + [item["verified_at"]])
            and ("repo" not in item or one_line(item["repo"])))


def validate_fields(fields, data):
    """Skontroluje typy a povinnosť polí. Vráti (normalizovaná mapa, zoznam viet)."""
    problems = []
    out = {}
    known = set(f.name for f in fields)
    for key in data:
        if key not in known:
            problems.append("neznáme pole `%s`" % key)
    for field in fields:
        raw = data.get(field.name)
        # Text len z medzier je prázdny ako "" (po strip() by z neho ostalo "" a pole by vyzeralo vyplnené).
        empty = raw is None or (isinstance(raw, str) and not raw.strip()) or raw == [] or raw == {}
        if empty:
            if field.required and field.kind not in ("strs", "verified"):
                problems.append("chýba povinné pole `%s`" % field.name)
            elif field.required:
                if field.name not in data:
                    problems.append("chýba povinné pole `%s` (môže byť prázdny zoznam)" % field.name)
                else:
                    out[field.name] = []
            continue
        kind = field.kind
        if kind in ("id", "str", "slug", "gate"):
            if not isinstance(raw, str):
                problems.append("`%s` musí byť text (číslo daj do úvodzoviek)" % field.name)
                continue
            value = raw.strip()
            if kind == "id" and not schema.ID_RE.match(value):
                problems.append("`%s: %s` nie je platné ID (písmená, číslice, . _ -)" % (field.name, value))
                continue
            out[field.name] = value
        elif kind == "text":
            if not isinstance(raw, str):
                problems.append("`%s` musí byť text" % field.name)
                continue
            out[field.name] = raw.strip("\n")
        elif kind == "enum":
            # Typ musí sedieť: `true` nie je 1 a `1.0` nie je 1, hoci sa rovnajú.
            if not any(type(raw) is type(v) and raw == v for v in field.enum):
                problems.append("`%s: %s` nie je z [%s]" % (field.name, raw, " | ".join(str(v) for v in field.enum)))
                continue
            out[field.name] = raw
        elif kind == "date":
            value = to_date(raw)
            if value is None:
                problems.append("`%s: %s` nie je dátum YYYY-MM-DD" % (field.name, raw))
                continue
            out[field.name] = value
        elif kind in LIST_KINDS:
            if not isinstance(raw, list) or not all(isinstance(v, str) and v.strip() for v in raw):
                problems.append("`%s` musí byť zoznam textov (čísla daj do úvodzoviek)" % field.name)
                continue
            out[field.name] = [v.strip() for v in raw]
        elif kind == "code":
            if not all(_code_ok(item) for item in (raw if isinstance(raw, list) else [raw])):
                problems.append("`code` musí byť {paths: [cesty v repe], verified_at: \"<commit>\"}, pri inom repe aj "
                                "s `repo: <položka z repos>`, alebo zoznam takých máp")
                continue
            out[field.name] = raw
        elif kind == "review":
            ok = isinstance(raw, dict) and set(raw) <= {"state", "by"} and raw.get("state") in schema.REVIEW_STATE
            if not ok:
                problems.append("`review` musí byť {state: %s, by: kto}" % " | ".join(schema.REVIEW_STATE))
                continue
            if raw["state"] != "none" and not (isinstance(raw.get("by"), str) and raw["by"].strip()):
                problems.append("`review.by` je povinné, keď je `review.state` iné než none: napíš, kto reviewoval")
                continue
            out[field.name] = {"state": raw["state"], "by": raw.get("by")}
        elif kind == "verified":
            ok = isinstance(raw, list) and all(
                isinstance(v, dict) and set(v) == {"what", "at"} and isinstance(v["what"], str) and v["what"].strip()
                and v["at"] not in (None, "") for v in raw)
            if not ok:
                problems.append("`verified` musí byť zoznam {what: čo bežalo, at: commit alebo dátum}")
                continue
            out[field.name] = [{"what": v["what"], "at": str(v["at"])} for v in raw]
        else:  # pragma: no cover - chyba v schéme
            raise AssertionError("neznámy druh poľa %s" % kind)
    return out, problems


NOT_A_FILE = "na mieste registra nie je súbor"


class Register(object):
    """Jeden súbor registra."""

    def __init__(self, name, path, relpath):
        self.name = name
        self.path = path
        self.relpath = relpath
        self.spec = schema.REGISTERS[name]
        self.key = self.spec["key"]
        self.exists = os.path.isfile(path)
        self.header = []
        self.items = []          # normalizované položky
        self.fatal = []          # chyby súboru alebo celej položky; ani s `problems` sa súbor nesmie prepísať
        self.problems = []       # (id, veta) o poli položky; každá chyba je len v jednom z oboch zoznamov
        self.cut = []            # (riadok, kľúč, hodnota) odrezané mriežkou
        self.loaded = False      # súbor sa prečítal ako zoznam položiek (aj keď niektoré majú chybu)
        self._data = None        # čo YAML načítal zo súboru, pred normalizáciou
        try:
            self.text = read(path) if self.exists else ""
        except (OSError, ValueError) as exc:
            self.text = ""
            self.fatal.append(unreadable_reason(exc))
            return
        self._load()

    @staticmethod
    def cut_text(line, key, value, kind):
        return "riadok %d: %s" % (line, cut_message(key, value, kind, register=True))

    def _load(self):
        lines = self.text.split("\n")
        idx = 0
        while idx < len(lines) and (lines[idx].startswith("#") or not lines[idx].strip()):
            if lines[idx].startswith("#"):
                self.header.append(lines[idx].rstrip())
            idx += 1
        # Za hlavičkou bez mriežky niet čo hľadať. Zalomenie, ktoré pozná len YAML, môže mať hodnotu aj v hlavičke.
        tokens = [] if any("#" in line for line in lines[idx:]) or _SUBLINE.search("\n".join(lines[:idx])) else None
        try:
            data = self._data = strict_load(self.text, tokens)
        except (yaml.YAMLError, ValueError) as exc:
            self.fatal.append("YAML sa nedá prečítať (text s dvojbodkou, mriežkou alebo otáznikom daj do "
                              "úvodzoviek): %s" % " ".join(str(exc).split()))
            return
        # Odrezanú hodnotu by kanonický zápis uložil skrátenú a zvyšok textu by zmizol.
        self.cut = cut_by_hash(self.text, comments=True, tokens=tokens) if tokens is not None else []
        for cut in self.cut:
            self.fatal.append(self.cut_text(*cut))
        if data is None:
            data = []
        if not isinstance(data, list):
            self.fatal.append("register musí byť zoznam položiek")
            return
        self.loaded = True
        seen = set()
        for pos, raw in enumerate(data, 1):
            if not isinstance(raw, dict):
                self.fatal.append("položka č. %d nie je mapa" % pos)
                continue
            ident = raw.get(self.key)
            item, problems = validate_fields(self.spec["fields"], raw)
            # `"A1 "` a `A1` je tá istá položka: do registra sa zapíše bez medzier okolo
            label = (ident.strip() or ident) if isinstance(ident, str) else None
            if label is None:
                self.fatal.append("položka č. %d nemá textové `%s`" % (pos, self.key))
                continue
            if label in seen:
                self.fatal.append("`%s` je v súbore dvakrát" % label)
                continue
            seen.add(label)
            problems.extend(self._extra(item))
            for problem in problems:
                self.problems.append((label, problem))
            item.setdefault(self.key, label)
            self.items.append(item)
        if tokens is not None:
            self._stray_comments(idx, tokens)

    def _extra(self, item):
        out = []
        ident = item.get(self.key, "")
        if self.name == "questions":
            if ident and not schema.QUESTION_ID_RE.match(ident):
                out.append("ID otázky musí mať tvar Q-NNN")
            if item.get("status") == "answered" and not item.get("answer"):
                out.append("otázka v stave answered musí mať `answer`")
        if self.name in ("people", "systems", "glossary") and ident and not schema.SLUG_RE.match(ident):
            out.append("`%s` musí byť slug: malé písmená bez diakritiky, číslice a pomlčky" % ident)
        return out

    def _stray_comments(self, first, tokens):
        """Komentár na vlastnom riadku za hlavičkou (od riadku `first`) by kanonický zápis zahodil.

        Rozhoduje poloha mriežky voči skalárom, nie text: `# x` vnútri bloku `|-` či viacriadkovej hodnoty
        v úvodzovkách je obsah, rovnaký text na vlastnom riadku mimo hodnoty je komentár."""
        lines = self.text.split("\n")
        reported = set()        # riadok s viacerými komentármi (za `\u2028` a pod.) stačí uviesť raz
        for _pos, number in _comments(self.text, _scalar_spans(tokens), own_line=True):
            if number >= first and number not in reported:
                reported.add(number)
                self.fatal.append("komentár mimo hlavičky súboru by sa pri zápise stratil: %s"
                                  % lines[number].strip()[:60])

    def error_count(self):
        """Počet chýb v súbore, toľko ich vypíše `wiki check`."""
        return len(self.fatal) + len(self.problems)

    def closed(self, item):
        rule = self.spec.get("closed")
        return bool(rule) and item.get(rule[0]) in rule[1]

    def canonical(self, items=None):
        return canonical_text(self.name, self.header, self.items if items is None else items,
                              known=(self.text, self._data))


_BREAKS = "\n\x85\u2028\u2029"       # zalomenia riadku podľa YAML


class _Dumper(yaml.SafeDumper):
    """Text so zalomením zapíše v dvojitých úvodzovkách s `\\n`, teda na jeden riadok: inak by PyYAML
    rozložil hodnotu na viac riadkov a riadok začínajúci `#` by ďalšie načítanie vzalo za komentár."""


def _represent_str(dumper, value):
    style = '"' if any(ch in value for ch in _BREAKS) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _represent_str)


def _scalar(value):
    """Zápis hodnoty na jeden riadok. Opakované hodnoty (vlastník, stav, dátum) sa pamätajú."""
    if type(value) is list and all(type(v) is str for v in value):
        return _scalar_text(tuple(value))
    return _scalar_text(value) if type(value) in (str, int, datetime.date) else _dump_scalar(value)


@functools.lru_cache(maxsize=4096)
def _scalar_text(value):
    return _dump_scalar(list(value) if type(value) is tuple else value)


def _dump_scalar(value):
    out = yaml.dump(value, Dumper=_Dumper, default_flow_style=True, allow_unicode=True, width=10 ** 9)
    if out.endswith("\n...\n"):
        out = out[:-5]
    out = out.rstrip("\n")
    if "\n" in out:  # pragma: no cover - poistka
        raise AssertionError("kanonický zápis hodnoty má viac riadkov; nahlás chybu nástroja")
    return out


def _block_ok(text):
    lines = text.split("\n")
    return (len(lines) > 1 and text == text.strip("\n") and lines[0] == lines[0].lstrip()
            and all(line == line.rstrip() for line in lines)
            and all(ch.isprintable() for line in lines for ch in line))


def _emit_field(name, value, kind, pad):
    if kind in BLOCK_LIST_KINDS:
        return ["%s%s:" % (pad, name)] + ["%s  - %s" % (pad, _scalar(v)) for v in value]
    if isinstance(value, str) and "\n" in value and _block_ok(value):
        body = ["%s  %s" % (pad, line) if line else "" for line in value.split("\n")]
        return ["%s%s: |-" % (pad, name)] + body
    return ["%s%s: %s" % (pad, name, _scalar(value))]


def canonical_text(name, header, items, known=(None, None)):
    """Jediný povolený tvar registra: pevné poradie polí, položky podľa ID.

    Text sa vždy overí: čo z neho YAML načíta, musia byť presne `items`. `known` je (text, čo z neho YAML
    načítal); zhodný text dá to isté, preto sa nečíta druhý raz."""
    spec = schema.REGISTERS[name]
    key = spec["key"]
    blocks = []
    for item in sorted(items, key=lambda it: natural_key(it[key])):
        lines = []
        for field in spec["fields"]:
            if field.name not in item:
                continue
            lines.extend(_emit_field(field.name, item[field.name], field.kind, "  "))
        lines[0] = "- " + lines[0][2:]
        blocks.append("\n".join(lines))
    head = "\n".join(header) + "\n\n" if header else ""
    text = head + ("\n\n".join(blocks) if blocks else "[]") + "\n"
    back = (known[1] if text == known[0] else yaml.safe_load(text)) or []
    expect = sorted(items, key=lambda it: natural_key(it[key]))
    if back != [_plain(it) for it in expect]:
        raise AssertionError("kanonický zápis registra %s nie je verný; nahlás chybu nástroja" % name)
    return text


def _plain(item):
    return dict(item)


class _Archive(collections.abc.Mapping):
    """Archívne registre ako slovník (názov -> `Register`). Súbor sa načíta až pri prvom použití: archív len
    rastie a väčšina príkazov ho nepotrebuje."""

    def __init__(self, cfg):
        self._root = cfg.root
        self._loaded = {}

    @staticmethod
    def relpath(name):
        """Cesta archívu od koreňa; súbor sa nečíta."""
        return "wiki/archive/%s.yaml" % name

    def __getitem__(self, name):
        if name not in schema.ARCHIVED:
            raise KeyError(name)
        if name not in self._loaded:
            rel = self.relpath(name)
            reg = self._loaded[name] = Register(name, os.path.join(self._root, rel), rel)
            if not reg.exists and os.path.lexists(reg.path):        # archív, ktorý ešte nevznikol, nevadí
                reg.loaded = False
                reg.fatal.append(NOT_A_FILE)
        return self._loaded[name]

    def __contains__(self, name):       # predvolené `in` by register načítalo
        return name in schema.ARCHIVED

    def __iter__(self):
        return iter(schema.ARCHIVED)

    def __len__(self):
        return len(schema.ARCHIVED)


class Records(object):
    """Všetky registre projektu s indexmi na overovanie odkazov.

    Registre sa po načítaní nemenia, preto sa indexy (`ids`, `people_slugs`, `holding`) počítajú raz.
    Živé registre sa načítajú hneď, archív až keď ho niekto použije; `fatal()` a `all_registers()` ho
    načítajú vždy, takže jeho chyba sa pri `build` a `check` nestratí."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.live = {}
        self.archive = _Archive(cfg)
        self._ids = {}
        self._people = None
        self._holding = None
        for name in schema.REGISTERS:
            rel = "wiki/records/%s.yaml" % name
            self.live[name] = Register(name, os.path.join(cfg.root, rel), rel)

    def all_registers(self):
        return list(self.live.values()) + list(self.archive.values())

    def fatal(self):
        """Všetko, čo bráni prepisu registrov.

        Patrí sem aj každá chyba poľa: validácia chybnú hodnotu vynechá, takže
        kanonický zápis by ju ticho zmazal.
        """
        out = []
        for reg in self.all_registers():
            out.extend((reg.relpath, msg) for msg in reg.fatal)
            out.extend((reg.relpath, "%s: %s" % pair) for pair in reg.problems)
        return out

    def ids(self, name, archived=True):
        """ID -> položka (živé majú prednosť pred archívom). Spoločný slovník: volajúci ho nemení."""
        if (name, archived) not in self._ids:
            out = dict((it[self.live[name].key], it) for it in self.live[name].items)
            if archived and name in self.archive:
                for it in self.archive[name].items:
                    out.setdefault(it[self.archive[name].key], it)
            self._ids[(name, archived)] = out
        return self._ids[(name, archived)]

    @property
    def tasks(self):
        return self.live["tasks"].items

    @property
    def questions(self):
        return self.live["questions"].items

    @property
    def org(self):
        """Org vrstva projektu (len na čítanie), alebo None. Načíta sa až pri prvom použití."""
        if not hasattr(self, "_org"):
            from . import org as orglayer        # org importuje records
            self._org = orglayer.for_config(self.cfg)
        return self._org

    def org_items(self, name):
        return self.org.items(name) if self.org is not None else []

    def org_only(self):
        """Slugy ľudí a systémov, ktoré sú len v org vrstve, nie v projekte."""
        own = set(it["slug"] for name in ("people", "systems") for it in self.live[name].items)
        return set(it["slug"] for name in ("people", "systems") for it in self.org_items(name)) - own

    def people_slugs(self):
        """Slugy ľudí z projektu a z org vrstvy (ak sa dá použiť)."""
        if self._people is None:
            self._people = frozenset(it["slug"] for it in self.live["people"].items + self.org_items("people"))
        return self._people

    def holding(self, ident):
        """Otvorené otázky, ktoré držia úlohu. Väzba je zapísaná len pri otázke (`blocks`)."""
        if self._holding is None:
            index = {}
            for q in self.live["questions"].items:
                if q.get("status") not in schema.QUESTION_CLOSED:
                    for ref in set(q.get("blocks", [])):
                        index.setdefault(ref, []).append(q["id"])
            self._holding = dict((ref, sorted(qids, key=natural_key)) for ref, qids in index.items())
        return list(self._holding.get(ident, []))

    def org_rejected_people(self):
        """slug -> tvary mena osôb, ktorých položku v org vrstve pre chybu nepoužívam (pre `wiki find`)."""
        org = self.org
        if org is None or not org.loaded["people"]:
            return {}
        reg = org.registers["people"]
        own = set(it["slug"] for it in self.live["people"].items)        # osobu pozná projekt sám
        out = dict((slug, []) for slug in org.rejected["people"] if slug not in own)
        for it in reg.items:
            slug = it.get(reg.key)
            if slug in out:
                out[slug] += [f for f in person_forms(it) if f and f not in out[slug]]
        return out

    def aliases(self):
        """slug/pojem -> zoznam tvarov, podľa ktorých hľadá `wiki find`; aj ľudia a systémy z org vrstvy."""
        out = {}
        for it in self.live["people"].items + self.org_items("people"):
            forms = person_forms(it)
            out[it["slug"]] = out.get(it["slug"], []) + [f for f in forms if f not in out.get(it["slug"], [])]
        for it in self.live["systems"].items + self.org_items("systems"):
            forms = [it.get("name", ""), it["slug"]] + it.get("aliases", [])
            out[it["slug"]] = out.get(it["slug"], []) + [f for f in forms if f not in out.get(it["slug"], [])]
        for it in self.live["glossary"].items:
            out[it["term"]] = [it["term"]] + it.get("aliases", [])
        return dict((k, [a for a in v if a]) for k, v in out.items())


def person_forms(it):
    """Meno, aliasy a priezvisko osoby. Priezvisko áno, krstné meno nie: zdieľa ho priveľa ľudí;
    kto sa volá krstným menom, má ho v aliases."""
    name = it.get("name", "") if isinstance(it.get("name"), str) else ""
    surname = name.split()[-1:] if it.get("kind") == "person" and len(name.split()) > 1 else []
    aliases = [a for a in it.get("aliases", []) if isinstance(a, str)] if isinstance(it.get("aliases"), list) else []
    return [name] + aliases + surname
