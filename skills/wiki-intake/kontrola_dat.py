#!/usr/bin/env python3
"""Hľadá v podkladoch stopy reálnych údajov a tajomstiev. Vypisuje cesty, druhy a počty, nikdy hodnoty.

Použitie: python3 kontrola_dat.py <súbor alebo priečinok> [...]

Návratový kód:
  0  všetko prezreté, bez nálezu (písma a popisné súbory macOS sa preskočia bez zmienky)
  1  PODOZRENIE: aspoň jeden súbor vyzerá, že má reálne údaje alebo tajomstvo
  2  zlé použitie, alebo sa nedalo prezrieť nič
  3  OVER: slabý nález, alebo sa časť podkladov prezrieť nedala
Ani kód 0 neznamená, že údaje sú vymyslené: to vie potvrdiť len človek (čo skript nevidí, vypíše na konci).
"""
import base64
import binascii
import hashlib
import io
import os
import re
import stat
import sys
import unicodedata
import zipfile
from collections import Counter

sys.dont_write_bytecode = True


def _tool():
    """Priečinok s balíkom `wikitool`: `tools/wiki` projektu, alebo `tool` kitu nad týmto skillom."""
    folder = os.path.dirname(os.path.realpath(__file__))
    while True:
        for rel in (os.path.join("tools", "wiki"), "tool"):
            if os.path.isfile(os.path.join(folder, rel, "wikitool", "sensitive.py")):
                return os.path.join(folder, rel)
        if os.path.dirname(folder) == folder:
            return None
        folder = os.path.dirname(folder)


TOOL = _tool()
if TOOL is None:
    print("Nenašiel som nástroj wiki (tools/wiki); bez neho sa nič neprezrelo.")
    sys.exit(2)
sys.path.insert(0, TOOL)
from wikitool import sensitive  # noqa: E402

LIMIT = 20 * 1024 * 1024            # toľko bajtov sa prezrie z jedného súboru, pri archíve po rozbalení
DEPTH = 3                           # archív v archíve, zakódovaný blok v texte
MANY, FEW = 10, 3                   # od koľkých ľudí je to podozrenie a od koľkých len „over“
SHAPES = 30                         # toľko rôznych „Slovo Slovo“ bez známeho krstného mena je „over“
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
JUNK = {".DS_Store"}
IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".ico", ".tif", ".tiff", ".heic", ".emf", ".wmf")
SILENT = (b"wOFF", b"wOF2", b"OTTO", b"ttcf", b"\0\1\0\0", b"\0\5\x16\7")      # písma a popisné súbory macOS (`._názov`)
TABLES = (".csv", ".tsv")
LISTS = (".txt", ".md", ".markdown", "")                                # tabuľka v texte: riadky musia mať rovnaký tvar
YAML = (".yaml", ".yml")
CONFIG = YAML + LISTS + (".eml", ".log", ".env", ".ini", ".toml", ".conf", ".cfg", ".config", ".properties", ".sh", ".tfvars")
MARKED = (".html", ".htm", ".js", ".json", ".ts", ".tsx", ".jsx")       # kde značka platí; v texte je to len zmienka
FAKE_DOMAINS = ("example.com", "example.org", "example.net", "example", "test", "invalid", "localhost")
FORM_DOMAINS = ("company.com", "yourcompany.com", "domain.com", "acme.com", "email.com")
FORM_NAMES = ("name", "your.name", "yourname", "you", "user", "username", "email", "meno", "jmeno", "vase.meno", "vas", "vas.email", "info",
              "kontakt", "contact", "support", "john.doe", "jane.doe", "jan.novak", "jana.novakova")
CODE_SUFFIX = ("js", "mjs", "cjs", "ts", "tsx", "jsx", "css", "scss", "json", "map", "html", "vue")

GIVEN = frozenset("""
adam adela adrian agata agnes albert alena alexander alexandra alica alzbeta ana andras andrea andrei andrej andrew anetta
anezka anna anton antonin arpad attila balazs barbara barbora bela benjamin blanka blazena bohumil bohuslav boris branislav
bruno catherine charles christian christopher cristian cyril dagmar dalibor dana daniel daniela darina david denis denisa
diana dominik dominika dorota dusan eduard elena eliska elizabeth emil emilia emily emma erik erika ester eszter eva
ferenc filip filomena florin frantisek gabor gabriel gabriela george georgi gergely gheorghe gita gyorgy hana hanna hans
helena henrieta henry ildiko igor ilona ingrid ioana ion irena istvan ivan ivana iveta ivona izabela jakub james jan jana
jane janka janos jaromir jaroslav jaroslava jennifer jessica jindrich jiri john jolana jonas jonathan joseph jozef jozefina
jozsef judit julia juliana julius juraj karel karin karol karolina katalin katarina katerina kevin klara klaudia kristian
kristina krisztina ladislav laszlo laura lenka leo libor libuse linda lubica lubomir lubos lucia lucie ludmila ludovit lukas
magdalena marcel marcela marek margareta maria marian mariana marie marika marina mario marketa maros marta martin martina
mary matej mathias matus matyas michaela michael michal michala mihai milada milan milena miloslav milos miriam miroslav
miroslava monika nada natalia nicolae nikola nikolas nina norbert oldrich oleg olga oliver olivia ondrej oskar otto patricia
patrik paul paula pavel pavla pavol peter petr petra philip radek radka radoslav radovan rastislav rebeca renata richard
robert roland roman romana rudolf samuel sandor sandra sara sarah silvia simon simona sona stanislav stefan stefania steven
susan svetlana sylvia tamara tamas tatiana teodor tereza terezia thomas tibor tomas valentina valeria vaclav vasile vendula
vera veronika viera viktor viktoria vladimir vladimira vlasta vojtech william xenia zbynek zdenek zdenka zdenko zita zlatica
zoltan zsofia zsolt zsuzsanna zuzana
""".split())
TITLES = {"ing", "mgr", "bc", "phdr", "mudr", "judr", "rndr", "doc", "prof", "phd", "csc", "mba", "dr", "mr", "mrs", "ms",
          "dis", "paeddr"}
# Názov poľa alebo stĺpca po `key_name`: ten, čo sám znamená človeka, všeobecné meno, údaj o človeku a z nich taký,
# aký nemá produkt ani pobočka.
WHO = {"meno", "priezvisko", "meno a priezvisko", "cele meno", "jmeno", "prijmeni", "jmeno a prijmeni", "first name",
       "firstname", "last name", "lastname", "surname", "full name", "fullname", "given name", "family name", "employee",
       "employee name", "zamestnanec", "zamestnanci", "vorname", "nachname", "nev", "teljes nev", "vezeteknev",
       "keresztnev", "prenume", "prenom"}
NAMED = {"name", "nume", "nom", "person", "osoba"}
ABOUT = {"mail", "email", "telefon", "phone", "mobil", "plat", "mzda", "salary", "wage", "bonus", "manager", "nadriadeny",
         "nadrizeny", "veduci", "supervisor", "birth", "birthdate", "birthday", "dob", "narodenia", "narozeni", "rodne",
         "rating", "hodnotenie", "hodnoceni", "gehalt", "fizetes", "salariu", "pohlavie", "gender", "employee"}
CONTACT = {"mail", "email", "telefon", "phone", "mobil"}
PRIVATE = ABOUT - CONTACT - {"manager", "rating", "hodnotenie", "hodnoceni"}

SYNTHETIC = re.compile(r"synthetic[\"']?\s{0,5}[:=]\s{0,5}[\"']?true", re.I)
ESCAPED = re.compile(r"(?<!\\)\\{1,8}([\"'`/nrt]|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2})")
ENTITY = re.compile(r"&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|(quot|apos|amp|lt|gt|commat));")
ENTITIES = {"quot": '"', "apos": "'", "amp": "&", "lt": "<", "gt": ">", "commat": "@"}
CONTROL = [chr(code) for code in list(range(1, 9)) + list(range(14, 32))]
SPACE = {"n": "\n", "r": "\n", "t": "\t"}
BLOCK = re.compile(r"(?<![A-Za-z0-9+/=])(?:(?:[A-Za-z0-9+/]{60,76}\n){3,}[A-Za-z0-9+/]*|[A-Za-z0-9+/]{200,})={0,2}")
MARK = re.compile(r"[\s*_#>•·–+-]*(?:\d{1,4}[.)]?\s)?[\s*_]*")          # `- `, `1. `, `**` pred menom v zozname
CUT = re.compile(r"\s+[-–—]\s+|\s{2,}|[*_]{2}|\s(?=\d)|,")
CELL = re.compile(r"[^\"'`<>;:=|\t\r\n(){}\[\]]+")
WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")
FIELD = re.compile(r"(?:\"([^\"\\\n:]{1,40})\"|'([^'\\\n:]{1,40})'|(?<![\w$\"'-])([^\W\d]\w{0,40}))\s{0,5}:\s{0,5}([\"'`][^\"'`])?")
TAG = re.compile(r"<([A-Za-z_][\w.-]{0,40})>(?=[^<\s])")
ROW = re.compile(r"<(?:\w{1,10}:)?(?:tr|table-row)(?=[\s>])|</(?:\w{1,10}:)?(?:tbl|table)>", re.I)
CELL_TEXT = re.compile(r">\s{0,40}([^<>\s][^<>]{0,200})<")
OFFICE_TEXT = re.compile(r"<(?:\w{1,5}:)?t(?:\s[^<>]{0,100})?>([^<]{1,200})<")
SHARED_CELL = re.compile(r"<(?:\w{1,10}:)?c [^<>]{0,100}t=\"s\"[^<>]{0,100}>\s{0,9}<(?:\w{1,10}:)?v>(\d{1,9})<")
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")
IBAN_LENGTH = dict(AT=20, BE=16, BG=22, CH=21, CY=28, CZ=24, DE=22, DK=18, EE=20, ES=24, FI=18, FR=27, GB=22, GR=27, HR=21,
                   HU=28, IE=22, IT=27, LT=20, LU=20, LV=21, MT=31, NL=18, NO=15, PL=28, PT=25, RO=24, SE=24, SI=19, SK=24)
BIRTH = re.compile(r"(?<![\w/.,+-])(\d\d)(\d\d)(\d\d)(/?)(\d{3,4})(?![\w/-]|[.,]\d)")
MONTHS = {month + plus for month in range(1, 13) for plus in (0, 20, 50, 70)}       # žena +50, vyčerpaný deň +20
TOKEN = re.compile(
    r"(?<![\w-])(?:gh[pousr]_[A-Za-z0-9]{30,255}|github_pat_\w{20,255}|glpat-[\w-]{20,255}|A(?:KI|SI)A[A-Z0-9]{16}"
    r"|AIza[\w-]{30,60}|xox[abeoprs]-[\w-]{10,255}|[rs]k_live_[A-Za-z0-9]{16,255}|npm_[A-Za-z0-9]{36}|pat-[a-z0-9]{2,4}-[0-9a-f-]{30,60}"
    r"|eyJ[\w-]{10,2000}\.eyJ[\w-]{10,8000}\.[\w-]{10,2000}|(sk-[\w-]{20,255}))|-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----")
BEARER = re.compile(r"(authorization)[\"'`*_]{0,3}\s{0,3}:[\s\"'`*_]{0,6}(?:bearer|basic) ([\w.~+/=-]{16,2000})", re.I)
CONFIG_SECRET = re.compile(r"(password|passwd|pwd|(?<![a-z])pass|heslo|secret|api[_-]?key|account[_-]?key|access[_-]?key|token)"
                           r"[*_]{0,2}\s{0,5}[:=][*_]{0,2}[ \t]{0,5}([^\s\"'`;,<>(){}\[\]]{6,255})", re.I)
CONNECTION = re.compile(r";\s{0,3}(password|pwd|accountkey|sharedaccesskey)\s?=\s?([^\s\"'`;<>(){}]{6,255})", re.I)
HEADER = re.compile(r"(x-api-key|api-key|authorization)[\"']?\s{0,3}:\s{0,3}[\"']?([\w.~+/=-]{16,2000})[\"']", re.I)
HEADER_LINE = re.compile(r"^[ \t>]{0,20}(x-api-key|api-key|authorization):[ \t]{0,3}([\w.~+/=-]{16,2000})[ \t]{0,20}$",
                         re.I | re.M)
LOGIN_URL = re.compile(r"(?<![\w+.-])[a-z][a-z0-9+.-]{1,20}://[^\s:/@\"'<>]{0,64}:([^\s/@\"'<>]{1,128})@[\w.-]")
SECRET = re.compile(r"(password|passwd|pwd|(?<![a-z])pass|heslo|secret|(?:api|account|access)[_-]?key|token)[\"'`*_]{0,3}\s{0,5}[:=][*_]{0,2}\s{0,5}([\"'`])([^\"'`\s]{6,255})\2",
                    re.I)
REFERENCE = re.compile(r"[$<%\[]|(?:process\.env|import\.meta|os\.environ|config|settings|env|req|request|user|props|state|this|self|form)\b[.\[]")
NOT_SECRET = re.compile(r"[\W\d_]+|(?:sha|md|aes|rsa|utf|hs|rs|es|bcrypt|argon)[-_]?\d{1,4}\w{0,3}", re.I)     # `120/120`, `SHA-256`
SAMPLE = re.compile(r"your[\w-]{0,60}|(?:password|passwd|pass|heslo|secret|postgres|changeme|example|string|demo|test|admin|user|xxx|\*\*\*)"
                    r"[\W_]{0,3}(?:\d{0,4}|[a-z]{0,6})", re.I)


class Finding:
    """Čo sa našlo v jednom súbore: `strong` je podozrenie, `weak` má overiť človek, `unread` sa prezrieť nedalo."""

    def __init__(self):
        self.strong, self.weak, self.unread = Counter(), Counter(), Counter()
        self.read = 0               # koľko častí s textom sa prezrelo
        self.synthetic = False
        self.budget = LIMIT

    def add(self, label, count, many=1, few=1):
        if count >= many:
            self.strong[label] += count
        elif count >= few:
            self.weak[label] += count


# -- text -----------------------------------------------------------------------
def _escape(match):
    code = match.group(1)
    return chr(int(code[1:], 16)) if len(code) > 1 else SPACE.get(code, code)


def _entity(match):
    dec, hexa, name = match.groups()
    if name:
        return ENTITIES[name]
    code = int(dec) if dec else int(hexa, 16)
    return chr(code) if code <= 0x10ffff else " "


def plain(text):
    """Text bez zápisu, ktorý by hodnotu skryl: `\\"` a `\\u00e1` z JSON v reťazci, entity HTML, `%40`, rozložená diakritika."""
    if "\\" in text:
        text = ESCAPED.sub(_escape, text)
    if "&" in text:
        text = ENTITY.sub(_entity, text)
    return sensitive.prepare(text.replace("%40", "@"))


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def key_name(raw):
    """`firstName`, `first_name`, `First name` → `first name`."""
    return " ".join(re.findall(r"[^\W_]+", fold(CAMEL.sub(" ", raw))))


def about(key):
    return any(word in ABOUT for word in key.split())


# -- čo sa hľadá -----------------------------------------------------------------
def _emails(text, out):
    for _pos, address, domain in sensitive.emails(LOGIN_URL.sub(" ", text)):       # `postgres:heslo@db.local` e-mail nie je
        fake = any(domain == d or domain.endswith("." + d) for d in FAKE_DOMAINS)
        if fake or domain.rsplit(".", 1)[1] in CODE_SUFFIX:             # `balik@1.2.3-beta.js`
            continue
        if domain in FORM_DOMAINS or address.rsplit("@", 1)[0].lower() in FORM_NAMES:
            out.weak["e-mail"] += 1                                     # `placeholder="name@company.com"`
        else:
            out.strong["e-mail"] += 1


def _phones(text, out):
    for start, value in sensitive.phones(text):
        end = text.find(value, start) + len(value)
        before, after = text[start - 1:start], text[end:end + 1]
        if (re.fullmatch(r"\+\d{7,10}", value) and before != after        # nie `**+3612…**` ani `|+3612…|`
                and (before in (")", "]") or after in ("&", "|", "^", "*", "%"))):
            continue                # `a[0]+3614090360&b`: výpočet; číslo s predvoľbou má skoro vždy viac číslic
        digits = re.sub(r"\D", "", value)
        form = re.search(r"(\d)\1{5}$", digits) or "123456" in digits
        (out.weak if form else out.strong)["telefón"] += 1


def _iban(value):
    value = value.replace(" ", "")
    size = IBAN_LENGTH.get(value[:2])
    if size is None or len(value) < size:
        return False
    value = value[4:size] + value[:4]
    return int("".join(str(int(c, 36)) for c in value)) % 97 == 1


def _birth_numbers(text):
    """(s lomkou, bez lomky). Bez lomky len desaťmiestne deliteľné 11; čas v sekundách (roky 2017 až 2030) nie je ono."""
    slash, bare = set(), set()
    for match in BIRTH.finditer(text):
        _year, month, day, mark, rest = match.groups()
        if int(month) not in MONTHS or not 1 <= int(day) <= 31:
            continue
        if mark:
            slash.add(match.group(0))
        elif len(rest) == 4 and int(match.group(0)) % 11 == 0 and not 1483228800 <= int(match.group(0)) < 1893456000:
            bare.add(match.group(0))
    return len(slash), len(bare)


def _secret(name, value, label, out):
    """Hodnota priradená heslu: odkaz na premennú nie je nález, ukážka a slovo bez číslice sú na overenie."""
    if REFERENCE.match(value) or "${" in value or "{{" in value or len(re.findall(r"[^\W_]", value)) < 4:
        return
    digit = re.search(r"\d", value)
    if name.lower() == "token" and not (digit and len(value) >= 20 and re.search("[A-Z]", value)
                                        or re.fullmatch(r"(?=\d*[a-f])(?=[a-f]*\d)[0-9a-f]{32,128}", value)):
        return                      # `token: "color-bg-1"`
    sure = digit and value[0] != "/" and not SAMPLE.fullmatch(value) and not NOT_SECRET.fullmatch(value)
    (out.strong if sure else out.weak)[label] += 1


def _secrets(text, ext, out):
    for match in TOKEN.finditer(text):
        key = match.group(1)        # `sk-…`: trieda CSS nemá číslicu aj veľké písmeno
        if key is None or (re.search(r"\d", key) and re.search("[A-Z]", key)):
            out.strong["kľúč alebo token"] += 1
    for match in LOGIN_URL.finditer(text):
        value = match.group(1)
        (out.weak if value[:1] in "${<[" or SAMPLE.fullmatch(value) else out.strong)["heslo v adrese"] += 1
    for match in SECRET.finditer(text):
        _secret(match.group(1), match.group(3), "heslo alebo kľúč v kóde", out)
    seen = set()                    # to isté miesto môže sedieť na dva vzory
    for regex in (CONNECTION, BEARER, HEADER, HEADER_LINE) + ((CONFIG_SECRET,) if ext in CONFIG else ()):
        for match in regex.finditer(text):
            if match.end(2) not in seen:
                seen.add(match.end(2))
                _secret(match.group(1), match.group(2), "heslo alebo kľúč bez úvodzoviek", out)


def _words(cell):
    """Slová bunky bez titulov, ak každé vyzerá ako časť mena; inak None."""
    words = []
    for word in cell.replace(",", " ").split():
        if fold(word.strip(".")) in TITLES:
            continue
        word = word.rstrip(".")
        if not word[:1].isupper() or not WORD.fullmatch(word):
            return None
        words.append(word)
    return words if 1 <= len(words) <= 4 else None


def _names(text, out):
    people, shapes, single = set(), set(), Counter()
    for match in CELL.finditer(text):
        cell = match.group(0)
        cell = cell[MARK.match(cell).end():]
        for piece in {cell, *CUT.split(cell)}:
            piece = piece.strip(" \t*_")
            if not 2 <= len(piece) <= 60 or not piece[0].isupper():
                continue
            words = _words(piece)
            if not words:
                continue
            given = any(fold(word) in GIVEN for word in words)
            if len(words) == 1:
                if given:
                    single[words[0]] += 1
            else:
                (people if given else shapes).add(" ".join(sorted(words)))
    out.add("mená ľudí", len(people), MANY, FEW)
    if len(single) >= FEW:
        out.add("krstné mená", sum(single.values()), MANY, FEW)
    if len(shapes) >= SHAPES:
        out.weak["texty v tvare mena"] += len(shapes)


def _records(text, ext, out):
    """Záznamy `{meno: "…", plat: …}` alebo `<meno>…</meno>`: počíta názvy polí, hodnoty nečíta."""
    named, any_value = Counter(), Counter()
    for match in FIELD.finditer(text):
        raw = match.group(1) or match.group(2) or match.group(3)
        any_value[raw] += 1
        if match.group(4) or ext in YAML:
            named[raw] += 1
    for match in TAG.finditer(text):
        any_value[match.group(1)] += 1
        named[match.group(1)] += 1
    who = generic = person = private = 0
    work = Counter()                # údaje, ktoré nie sú kontakt; `rating` a `ratingCount` je jeden
    for raw, count in named.items():
        key = key_name(raw)
        who = max(who, count) if key in WHO else who
        generic = max(generic, count) if key in NAMED else generic
    for raw, count in any_value.items():
        key = key_name(raw)
        if count >= FEW and about(key):
            person = max(person, count)
            private = max(private, count) if PRIVATE & set(key.split()) else private
            for word in ABOUT.intersection(key.split()) - CONTACT:
                work[word] = max(work[word], count)
    second = sorted(work.values())[-2] if len(work) > 1 else 0
    sure = max(who, min(generic, max(private, second)))
    out.add("záznamy o ľuďoch", sure, MANY, FEW)
    if sure < FEW <= min(generic, person):              # `{name: "Pobočka 1", phone: …}` môže byť aj firma
        out.weak["záznamy o ľuďoch"] += min(generic, person)


def _header(cells):
    """2: hlavička zoznamu ľudí, 1: môže byť (`Name, Rating` má aj produkt), 0: nie je."""
    keys = {key_name(cell) for cell in cells if len(cell) <= 40}
    facts = [key for key in keys if about(key)]
    if keys & WHO or len(facts) > 1:
        return 2
    if keys & NAMED and facts:
        return 2 if keys & {"osoba", "person"} or any(PRIVATE & set(key.split()) for key in facts) else 1
    return 0


def _people_rows(count, level, out, few=FEW):
    if count >= few:
        (out.strong if level == 2 and count >= MANY else out.weak)["riadky tabuľky s ľuďmi"] += count


def _table(text, out, strict):
    """Riadky pod hlavičkou s ľuďmi. V obyčajnom texte (`strict`) len tie s jej oddeľovačom; čiarok aspoň toľko ako
    ona a hlavička nie je veta, lebo čiarky sú aj vo vetách."""
    lines = [line for line in text.split("\n") if line.strip()]
    for number, line in enumerate(lines[:10]):
        for mark in ";\t," if strict else ";\t|,":
            if strict and mark == "," and (": " in line or line.rstrip().endswith(".")):
                continue
            level = _header(line[:4000].split(mark)) if mark in line else 0
            if level:
                need = 0 if not strict else line.count(mark) if mark == "," else 1
                rows = sum(1 for row in lines[number + 1:] if row.count(mark) >= need)
                _people_rows(rows, level, out, FEW if strict else 1)
                if rows or not strict:
                    return          # inak to bola veta s názvami polí, tabuľka môže byť pod ňou
    if strict:
        _drawn_tables(((line.split("|") if "|" in line else None) for line in lines if line.strip(" |:-+=")), out)


def _markup_tables(text, out):
    """Tabuľky HTML, Wordu a ODS. Riadok formulára („Meno“ a pole) má jednu bunku s textom, hlavička aspoň dve."""
    marks = [(match.start(), match.end()) for match in ROW.finditer(text)] + [(len(text), len(text))]
    _drawn_tables(((None if text[begin + 1] == "/" else CELL_TEXT.findall(text[end - 1:min(marks[n + 1][0] + 1, end + 20000)]))
                   for n, (begin, end) in enumerate(marks[:-1])), out)


def _sheets(shared, sheets, out):
    """Hárky XLSX: bunka má text v sebe, alebo číslo textu v spoločnom zozname."""
    texts = [" ".join(OFFICE_TEXT.findall(item)) for item in re.split(r"<(?:\w{1,10}:)?si[ />]", shared)[1:]]

    def rows():
        for sheet in sheets:
            yield None
            for row in re.split(r"<(?:\w{1,10}:)?row[ >]", sheet)[1:]:
                cells = OFFICE_TEXT.findall(row)
                for number in SHARED_CELL.findall(row):
                    cells.append(texts[int(number)] if int(number) < len(texts) else "")
                yield cells
    _drawn_tables(rows(), out, 1)


def _drawn_tables(rows, out, later=0):
    """Spočíta riadky všetkých tabuliek, ktorých hlavička je o ľuďoch. `rows` dáva bunky riadku, None je koniec tabuľky.

    Hlavička je prvý riadok s dvoma bunkami, alebo pod ním (názov exportu, skupiny stĺpcov) jeden z ďalších deviatich, ak
    má aspoň dva názvy o človeku. S jedným („Meno | text“) to býva opis polí: `later` povie, za čo sa má počítať."""
    counts, level, seen = [0, 0, 0], 0, 0
    for cells in rows:
        if cells is None:
            level, seen = 0, 0
            continue
        counts[level] += 1
        if level < 2 and seen < 10 and sum(1 for cell in cells if cell.strip()) > 1:
            found = _header(cells)
            if seen and found == 2 and sum(1 for key in map(key_name, cells) if key in WHO | NAMED or about(key)) < 2:
                found = later
            level, seen = max(level, found), seen + 1
    _people_rows(counts[2], 2, out)
    _people_rows(counts[1], 1, out)


def scan(text, ext, out):
    text = plain(text)
    out.read += 1
    out.synthetic = out.synthetic or (ext in MARKED and bool(SYNTHETIC.search(text)))
    _emails(text, out)
    _phones(text, out)
    out.add("IBAN", sum(1 for match in IBAN.finditer(text) if _iban(match.group(0))))
    slash, bare = _birth_numbers(text)
    out.add("rodné číslo", slash)
    out.add("rodné číslo bez lomky", bare, FEW)
    _secrets(text, ext, out)
    _names(text, out)
    _records(text, ext, out)
    if ext in TABLES + LISTS:
        _table(text, out, ext in LISTS)
    _markup_tables(text, out)


# -- obsah súboru ---------------------------------------------------------------
def _blocks(text, out, depth):
    """Zakódované bloky base64 sa dekódujú a prezrú ako súbor; obrázok či písmo v nich spozná `examine`."""
    for match in BLOCK.finditer(text):
        value = match.group(0).replace("\n", "").rstrip("=")
        try:
            data = base64.b64decode(value + "=" * (-len(value) % 4))
        except (binascii.Error, ValueError):
            data = None
        if data is None or depth >= DEPTH:
            out.unread["zakódované bloky"] += 1
        else:
            examine(data, "", out, depth + 1, "zakódované bloky")


def _archive(data, out, depth):
    """Vnútro ZIP a dokumentu Office."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        shared, sheets = "", []
        for info in archive.infolist():
            name = info.filename
            if info.is_dir() or os.path.basename(name) in JUNK:
                continue
            if info.flag_bits & 1:
                out.unread["súbory pod heslom"] += 1
                continue
            try:
                with archive.open(info) as handle:
                    inner = handle.read(out.budget + 1)
            except Exception:       # poškodená alebo neznáma kompresia
                out.unread["poškodené súbory"] += 1
                continue
            if len(inner) > out.budget:
                out.unread["príliš veľké súbory"] += 1
                continue
            out.budget -= len(inner)
            examine(inner, name, out, depth + 1)
            if name == "xl/sharedStrings.xml":
                shared = plain(sensitive.decode(inner, name)[0])
            elif name.startswith("xl/worksheets/") and name.endswith(".xml"):
                sheets.append(plain(sensitive.decode(inner, name)[0]))
        _sheets(shared, sheets, out)


def _binary(text):
    sample = text[:65536]
    return "\0" in text or sum(map(sample.count, CONTROL)) > len(sample) // 50


def examine(data, name, out, depth=0, kind="iné súbory"):
    """Chyba v jednom súbore či bloku sa ohlási a zvyšok archívu alebo textu sa prezrie."""
    try:
        _examine(data, name, out, depth, kind)
    except Exception:               # text výnimky môže obsahovať kus súboru, preto sa nevypisuje
        out.unread["chyba pri čítaní"] += 1


def _examine(data, name, out, depth, kind):
    """Prezrie bajty jedného súboru a výsledok pridá do `out`; čo prezrieť nevie, zapíše do `out.unread`."""
    ext = os.path.splitext(name)[1].lower()
    if os.path.basename(name).lower().startswith(".env"):               # `.env`, `.env.local`
        ext = ".env"
    if not data or data.startswith(SILENT) and data[4:13] != b"Standard ":      # databáza Access začína ako písmo
        return
    if ext in IMAGES or data.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
        out.unread["obrázky"] += 1
    elif data.startswith(b"%PDF"):
        out.unread["PDF"] += 1
    elif data.startswith(b"PK\x03\x04"):
        if depth >= DEPTH:
            out.unread["archívy v archíve"] += 1
        else:
            _archive(data, out, depth)
    else:
        text, problem, _lines, hidden = sensitive.decode(data, name)
        if _binary(text):
            out.unread[kind] += 1
            return
        if problem and text.count("\ufffd") * 10 > sum(1 for c in text if c > "\x7f"):    # CSV z Excelu, nie UTF-8 s chybou
            text = data.decode("cp1250", "replace")
        if hidden:
            out.unread["prílohy e-mailu"] += len(hidden)
        scan(text, ext, out)
        _blocks(text, out, depth)


def check(path):
    """(Finding, sha256 obsahu alebo None). Chyba pri jednom súbore nezastaví ostatné."""
    out, digest = Finding(), hashlib.sha256()
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            out.unread["nie je súbor"] += 1
            return out, None
        with open(path, "rb") as handle:
            data = handle.read(LIMIT + 1)
            digest.update(data)
            if len(data) > LIMIT:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
                out.unread["príliš veľké súbory"] += 1
                return out, digest.hexdigest()
    except OSError:
        out.unread["nedá sa otvoriť"] += 1
        return out, None
    examine(data, os.path.basename(path), out)
    return out, digest.hexdigest()


# -- výpis ----------------------------------------------------------------------
def files(paths, skipped):
    """(cesta, cesta od zadaného koreňa); čo sa preskočí, pridá do `skipped`."""
    for root in paths:
        if not os.path.isdir(root):
            yield root, os.path.basename(root)
            continue
        for folder, dirs, names in os.walk(root, onerror=lambda exc: skipped.append(exc.filename)):
            for name in sorted(dirs):
                path = os.path.join(folder, name)
                if name in SKIP_DIRS or os.path.islink(path):
                    skipped.append(path)
                    dirs.remove(name)
            dirs.sort()
            for name in sorted(names):
                if name not in JUNK:
                    path = os.path.join(folder, name)
                    yield path, os.path.relpath(path, root)


def show(path):
    """Cesta na výpis: riadiaci znak v názve nesmie vyrobiť nový riadok ani zafarbiť terminál."""
    return "".join(c if c.isprintable() else "\\x%02x" % ord(c) for c in path)


def counts(counter):
    return ", ".join("%s: %d" % item for item in sorted(counter.items()))


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    if not argv or any(not os.path.exists(path) for path in argv):
        print("použitie: kontrola_dat.py <existujúci súbor alebo priečinok> [...]")
        return 2
    skipped, prints = [], []
    seen = strong = weak = unread = read = 0
    for path, rel in files(argv, skipped):
        out, digest = check(path)
        seen += 1
        strong, read = strong + bool(out.strong), read + bool(out.read)
        weak, unread = weak + bool(out.weak), unread + bool(out.unread)
        prints.append("%s\0%s" % (rel, digest))
        notes = [counts(out.strong)] if out.strong else []
        notes += ["over: " + counts(out.weak)] if out.weak else []
        notes += ["neprezreté: " + counts(out.unread)] if out.unread else []
        if notes or out.synthetic:
            notes += ["má značku synthetic (tvrdenie autora)"] if out.synthetic else []
            head = "PODOZRENIE" if out.strong else "OVER" if out.weak or out.unread else "info"
            print("%s %s: %s" % (head, show(path), "; ".join(notes)))
    for path in skipped:
        print("OVER %s: preskočený priečinok%s" % (
            show(path), ", históriu gitu skript nečíta" if os.path.basename(path) == ".git" else ""))
    print("Súborov: %d, s podozrením: %d, na overenie: %d, s neprezretou časťou: %d, preskočených priečinkov: %d."
          % (seen, strong, weak, unread, len(skipped)))
    whole = hashlib.sha256("\n".join(sorted(prints)).encode("utf-8", "surrogateescape")).hexdigest()
    print("Odtlačok podkladov: %s%s" % (whole[:16], " (bez preskočených priečinkov)" if skipped else ""))
    print("Skript nevidí: mená v súvislom texte a menej bežné krstné mená, údaje firiem (názvy, IČO, sumy), adresy, "
          "dátumy narodenia, čísla kariet a dokladov, tabuľky v SQL a v poliach JS, heslá v tabuľkách, HTML, SQL, XML a vo Worde, obsah PDF a obrázkov, šifrované súbory, "
          "históriu gitu. Že sú údaje vymyslené, musí potvrdiť človek.")
    if strong:
        print("Výsledok: PODOZRENIE. Súbory neotváraj, pokračuj podľa podozrenie.md.")
        return 1
    if not read:
        print("Výsledok: nič sa nedalo prezrieť, posúdiť musí človek.")
        return 2
    if weak or unread or skipped:
        print("Výsledok: OVER. Riadky vyššie ukáž vlastníkovi, keď ho žiadaš o potvrdenie.")
        return 3
    print("Výsledok: bez nálezu.")
    return 0


def run(argv):
    try:
        return main(argv)
    except Exception as error:      # pád nesmie vyzerať ako podozrenie ani vypísať obsah
        print("Kontrola zlyhala (%s), nič z nej neplatí." % type(error).__name__)
        return 2


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
