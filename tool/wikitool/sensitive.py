"""Text súboru z jeho bajtov, a čo je v ňom e-mail a čo telefónne číslo. Bez nálezov: tie robí `check`.

Hľadá sa v texte, ktorý prešiel cez `prepare`. Všetky vzory majú na dlhom riadku lineárny čas: opakovanie je
ohraničené, alebo ho ukončí znak, na ktorom sa začína ďalší pokus.
"""
import binascii
import email
import email.errors
import email.header
import os
import quopri
import re
import unicodedata

SCAN_EXT = (".md", ".markdown", ".yaml", ".yml", ".txt", ".eml", ".vcf", ".vtt", ".srt", ".csv", ".tsv", ".json",
            ".xml", ".html", ".htm", ".log", ".rtf")

# Medzery a pomlčky z Wordu, PDF a webu na obyčajné; neviditeľné znaky (kontakt skopírovaný z telefónu) preč.
_CLEAN = dict.fromkeys([0xa0, 0x1680, 0x202f, 0x205f, 0x3000] + list(range(0x2000, 0x200b)), " ")
_CLEAN.update(dict.fromkeys([0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212, 0xfe58, 0xfe63, 0xff0d], "-"))
_CLEAN.update(dict.fromkeys([0xad, 0xfeff] + list(range(0x200b, 0x2010)) + list(range(0x202a, 0x202f)) +
                            list(range(0x2060, 0x2070)), None))
_DIRTY = re.compile("[%s]" % "".join(map(chr, _CLEAN)))
_NBSP = re.compile(r"&(?:nbsp|#160|#xa0);", re.I)
_TEXT_DASH = re.compile(r"(?<=\s)[\u2013\u2014](?=\s)")       # „123 – 10 ks“: pomlčka vo vete, nie v čísle


def prepare(text):
    """Text na hľadanie; riadky ostávajú, pozície v riadku nie."""
    if "&" in text:
        text = _NBSP.sub(" ", text)
    if text.isascii():
        return text
    text = _TEXT_DASH.sub(";", unicodedata.normalize("NFC", text))
    return _DIRTY.sub(lambda match: _CLEAN[ord(match.group(0))] or "", text)


def scannable(name):
    return name.lower().endswith(SCAN_EXT)


# -- text z bajtov ------------------------------------------------------------
def _wide(data):
    """Kódovanie so 16 či 32 bitmi na znak: podľa BOM, bez neho podľa toho, kde sú nulové bajty; inak None."""
    if data.startswith((b"\xff\xfe\0\0", b"\0\0\xfe\xff")):
        return "utf-32"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    sample = data[:4096]
    half = len(sample) // 2
    even, odd = sample[0::2].count(0), sample[1::2].count(0)
    if half and max(even, odd) > 0.4 * half and min(even, odd) < 0.05 * half:
        return "utf-16-le" if odd > even else "utf-16-be"
    return None


def _characters(data):
    wide = _wide(data)
    if wide:
        return data.decode(wide, "replace"), None
    try:
        return data.decode("utf-8-sig"), None
    except UnicodeDecodeError as exc:
        return data.decode("utf-8", "replace"), exc


_MAIL_ERRORS = (ValueError, LookupError, TypeError, AttributeError, RecursionError, email.errors.MessageError)


def _header(value):
    try:
        return str(email.header.make_header(email.header.decode_header(value)))
    except _MAIL_ERRORS:
        return str(value)


_NESTED_MAIL = 8          # toľko správ v prílohách správ rozbalím; hlbšie ohlásim ako neprehľadané


def _attachment_kind(part, name):
    """Čo povedať o prílohe, ktorá sa prehľadať nedá: prípona, inak typ (nikdy nie celý názov súboru)."""
    match = re.search(r"\.[A-Za-z0-9]{1,5}$", name)
    return "príloha %s" % (match.group(0).lower() if match else part.get_content_type())


def _payload_text(part, payload, name):
    """Text časti e-mailu, alebo None, keď je binárna (PDF, obrázok)."""
    if part.get_content_maintype() == "text" or scannable(name):
        try:
            return payload.decode(part.get_content_charset() or "utf-8")
        except (LookupError, UnicodeError):
            return _characters(payload)[0]
    text, problem = _characters(payload)
    return None if problem or "\0" in text or payload.startswith(b"%PDF") else text


def _mail(text, depth=0):
    """(text, neprehľadané prílohy): hlavičky, telá, preambula a epilóg všetkých častí e-mailu po dekódovaní (RFC 2047,
    base64, quoted-printable), aj správ v prílohách. Text je None, keď nič kódované nie je a platí surový text."""
    parts, hidden, encoded, broken = [], [], "=?" in text, False
    try:
        for part in email.message_from_bytes(text.encode("utf-8", "surrogatepass")).walk():
            broken = broken or bool(part.defects)
            parts.extend("%s: %s" % (name, _header(value)) for name, value in part.items())
            parts.extend(str(extra) for extra in (part.preamble, part.epilogue) if extra)
            coding = str(part.get("Content-Transfer-Encoding", "")).strip().lower()
            coded = coding in ("base64", "quoted-printable")
            encoded = encoded or coded
            name = _header(part.get_filename() or "").strip()
            message = part.get_content_maintype() == "message"
            if part.is_multipart() and not (message and coded):
                continue            # správu v prílohe bez kódovania rozoberie walk() sám
            if message and coded:   # RFC to nedovoľuje, programy to robia: knižnica rozobrala nedekódovaný text
                raw = part.get_payload(0).as_bytes() if part.is_multipart() else (part.get_payload() or "").encode()
                payload = binascii.a2b_base64(raw) if coding == "base64" else quopri.decodestring(raw)
            else:
                payload = part.get_payload(decode=True) or b""
            if message or name.lower().endswith(".eml"):
                inner = _characters(payload)[0].replace("\r\n", "\n")
                if depth >= _NESTED_MAIL:
                    hidden.append(_attachment_kind(part, name))
                    continue
                decoded, more = _mail(inner, depth + 1)
                parts.append(inner if decoded is None else decoded)
                hidden.extend(more)
                continue
            body = _payload_text(part, payload, name)
            if body is None:
                hidden.append(_attachment_kind(part, name))
            else:
                parts.append(body)
    except _MAIL_ERRORS:
        broken = True
    if not encoded:
        return None, hidden
    return "\n".join(parts + ([text] if broken else [])), hidden      # chybný e-mail: radšej aj surový text


def decode(data, name):
    """(text na hľadanie, chyba dekódovania alebo None, či riadky textu sú riadky súboru, neprehľadané prílohy).

    Jediné miesto, kde sa bajty menia na text: platí pre súbor na disku aj pre obsah pripravený na commit. Neplatné
    UTF-8 sa nahradí (e-mail a číslo sú ASCII, nález sa nestratí)."""
    text, problem = _characters(data)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    kind = os.path.splitext(name)[1].lower()
    if kind == ".rtf":              # `\~` je v RTF tvrdá medzera, `\_` tvrdá pomlčka
        text = text.replace("\\~", " ").replace("\\_", "-")
    mail, hidden = _mail(text) if kind == ".eml" else (None, [])
    return (text, problem, True, hidden) if mail is None else (mail, problem, False, hidden)


# -- e-mail -----------------------------------------------------------------
_LOCAL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._%+-"
_DOMAIN = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_IMAGE = re.compile(r"(.*)\.(?:png|jpe?g|gif|svg|webp|avif|bmp|ico|tiff?|heic)", re.I)
_SCALE = re.compile(r"\d+(?:\.\d+)?x(?:\.|$)", re.I)          # `logo@2x.png`
_GIT_PATH = re.compile(r":[^\s:]")                            # `git@host:cesta`
_DOT_GIT = re.compile(r":[^\s:\"'`<>()]{1,300}?\.git(?![\w-])")


def emails(text):
    """(pozícia, adresa, doména malými písmenami). Názov obrázka (`logo@2x.png`) ani adresa repa (`git@host:cesta`,
    `ucet@host:cesta.git`) e-mail nie je; adresa hneď vedľa nich áno."""
    end = 0         # sem siaha to, čo už je rozhodnuté
    at = text.find("@")
    while at >= 0:
        match = _DOMAIN.match(text, at + 1)
        before = text[end:at]
        local = before[len(before.rstrip(_LOCAL)):]
        if match is None or not local:
            end = at + 1
        else:
            domain, end = match.group(0), match.end()
            image = _IMAGE.fullmatch(domain)
            if image:       # `podpis-jana@firma.sk.png` adresu obsahuje, `logo@2x.png` nie
                domain = "" if _SCALE.match(image.group(1)) else (_DOMAIN.fullmatch(image.group(1)) or [""])[0]
            repo = local == "git" and _GIT_PATH.match(text, end) or _DOT_GIT.match(text, end)
            if domain and not repo:
                yield at - len(local), "%s@%s" % (local, domain), domain.lower()
        at = text.find("@", max(end, at + 1))


# -- telefón ----------------------------------------------------------------
# Dátum pri čísle: číslice sa pred hľadaním prekryjú, takže dátum nie je číslo ani číslo neskryje.
_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d\d(?P<a>[-./])(?:0?[1-9]|1[0-2])(?P=a)(?:0[1-9]|[12]\d|3[01]|[1-9])"
    r"|(?:0?[1-9]|[12]\d|3[01])(?P<b>[-./]) ?(?:0?[1-9]|1[0-2])(?P=b) ?(?:19|20)\d\d)(?!\d)")
# Otváracie hodiny za číslom: `905 123 456 (8.00-16.00)`.
_HOURS = re.compile(r"(?<![\d.])(?:[01]?\d|2[0-4])\.[0-5]\d ?- ?(?:[01]?\d|2[0-4])\.[0-5]\d(?![\d.])")
_NUMBER = r"(\(?\+?\(?\d[\d ()/.\-]{5,}\d)"
_WORD = (r"(?<![^\W_])(?:tel|telef[oó]n[^\W\d_]{0,20}|teleph[^\W\d_]{0,20}|phone(?:s|no|num|_?numbers?)?"
         r"|mobil[^\W\d_]{0,20}|mob)(?!_?id(?![^\W_]))")
# Ďalšie číslo za tým istým popisom. Za bodkočiarkou bez medzery (bunka CSV) a pri mene v zátvorke
# (`905…, (Jana) 911…`) len v slovenskom tvare: inak to býva suma či IČO.
_SLOVAK = r"(?=9\d\d[ -]?\d{3}[ -]?\d{3}(?![\w.]\w)(?!\w)|0\d{1,2}/\d)"
_NEXT = r"(?:[,;] {1,3}|;" + _SLOVAK + r")"
_NAME = r"(?: ?\([^\W\d_][^()\n\d]{0,30}\))"
# Popis a hneď za ním číslo. Medzi nimi smie byť skratka „č.“, zvýraznenie, bunka tabuľky, úvodzovka či značka.
_GLUE = r"[ \t*_:=|\"'`>.;\[]"
_PHONE_LABEL = re.compile(
    r"(?i)" + _WORD + _GLUE + r"{0,80}(?:(?<![^\W_])(?:č|c|čísl[^\W\d_]{0,6}|cisl[^\W\d_]{0,6}|numbers?|nr|num|no)"
    r"(?![^\W\d_])" + _GLUE + r"{0,20})?(?:\[vynechan[^\]\n\d]{0,40}\]" + _NEXT + r")?" + _NUMBER)
# Popis, pár slov (alebo značky HTML) a oddeľovač: „Mobil (súkromný): 905…“,
# `<phone type="m">905…`, `Tel.</td><td>02/…`.
_PHONE_FIELD = re.compile(
    r"(?i)" + _WORD + r"(?:\.?[^\n\d+.:=|<>,;]{0,40}[:=|]"
    r"|\.?:?(?:\s?<[^<>\n]{0,80}>){1,4}|(?:\s{1,3}[\w:-]{1,30}=\"[^\"<>\n]{0,40}\"){1,4}\s?>)" +
    _GLUE + r"{0,80}" + _NUMBER)
_PHONE_VCARD = re.compile(r"(?im)(?:^|(?<=\.))TEL(?:;[^:\n]{0,200})?:(?:tel:)? ?" + _NUMBER)
_PHONE_NEXT = re.compile(r"(?:\)?" + _NEXT + r"|" + _NAME + r"?(?:;|, ) {0,3}" + _NAME + r"?:? {0,3}" + _SLOVAK + r")" +
                         _NUMBER)
_STRONG = re.compile(r" +- +| */ *| {2,}| *(?=\()")           # medzi dvoma číslami v jednom behu
_RUN = re.compile(r"\d+")
_PHONE_INTL = re.compile(r"(?<![\w+])(\+\(?\d[\d ()/.\-]{6,}\d)")
_PHONE_ZERO = re.compile(r"(?<![\w.,/+#=&%@-])(00 ?[1-9][\d ()/.\-]{7,}\d)(?!\w)")
_SEP = r"(?: {1,3}(?:[-/.] {0,3})?|[-/.] {0,3})"
_PHONE_MOBILE = re.compile(
    r"(?<![\w.+#=&%@-])(\(?09\d\d\)?(?:" + _SEP + r"?\d{6}|" + _SEP + r"?\d{3}" + _SEP + r"\d{3}|" +
    _SEP + r"\d\d" + _SEP + r"\d\d" + _SEP + r"\d\d))(?!\w)")
_ANY_DIGITS = re.compile(r"\d[\d ()/.\-]{5,}\d")              # bez toho v texte číslo byť nemôže
_COMPACT_TAIL = re.compile(r"[-.]\w|/\d{4}(?![\d ])")         # koniec tokenu: `…-7`, `….78`, `….jpg`, účet `…/0200`
_EUROPE = re.compile(r"00 ?(?:3[0-469]|4[013-9]|35\d|37\d|38\d|42[013])[ ()/.\-]")
_MONEY = re.compile(r"(?i)(?:,\d+)?[ -]?(?:[€$£%]|"
                    r"(?:eur[aáo]?|usd|czk|gbp|huf|pln|kč|kc|skk?|korún|korun|dolárov)(?!\w))")
_UNIT = re.compile(r"(?i)(?:,\d+)?[ -]?(?:ks|kus|mil|tis|mld|[kmgt]?b|km|ms|používateľ|použivatel|uživatel|zákazník"
                   r"|klient|riadk|záznam|users|rows)(?:ov|och|u|y)?(?!\w)")
_CENTS = re.compile(r",\d\d?(?!\d)")
_GROUPED = re.compile(r"\+?\d{1,3}(?:([ .])\d{3})(?:\1\d{3})*")
_IPV4 = re.compile(r"(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)")
_NOUNS = ("tel", "telefón", "telefon", "telefónu", "telefonu", "telefóny", "telefony", "telephone", "mobil", "mobile",
          "mobilu", "mobily", "mob")


def _hide(match):
    return "\0" * len(match.group(0))


_NOT_DIGIT = re.compile(r"\D+")


def _digits(value):
    return _NOT_DIGIT.sub("", value)


def _amount(value, text, end):
    """`120 000 000`, `1 234 567 používateľov`: suma či počet, nie telefón. Sumou môže byť len číslo po tisícoch alebo
    bez medzier; jednotka (`ks`, `mil`) rozhodne len pri kratšom, aké zahraničné telefónne číslo nebýva."""
    grouped = _GROUPED.fullmatch(value)
    if not (grouped or re.fullmatch(r"\+?\d+", value)):
        return False
    size = len(_digits(value))
    if _MONEY.match(text, end) or (_UNIT.match(text, end) and size <= 10):
        return True
    if not grouped:
        return False
    if _CENTS.match(text, end):         # `+1 234 567 890,12`
        return True
    groups = re.split(r"[ .]", value.lstrip("+"))
    return groups[-1] == "000" and (groups[-2] == "000" or size < 9)


def _labelled(value, text, end, head, near):
    """Je číslo za popisom telefón? `head` je popis, `near`: stojí hneď pri čísle, nie cez pár slov."""
    digits = _digits(value)
    if re.fullmatch(r"0\.\d+", value):      # desatinné číslo
        return False
    if re.match(r"[(+]*[+0]", value):       # +421…, 00421…, 0905…, (02) …
        return len(digits) >= (7 if near else 9) and not (value[0] == "+" and _amount(value, text, end))
    if text[end:end + 1].isalnum() or (len(digits) > 13 and not near):       # `Mobil IMEI: 356938035643809`
        return False
    word = re.match(r"[^\W\d_]+", head).group(0).lower()
    if not near and head[len(word):len(word) + 1] == "_" and word.startswith("mobil"):
        return False        # `mobile_sessions: 125000000`
    numbered = re.search(r"(?i)[\s_.](?:č|c|čísl\w*|cisl\w*)(?!\w)", head)
    if not (word in _NOUNS or word.startswith("phone") or numbered):       # mobilných, telefonický, telefónov
        return False
    groups = re.split(r"\D+", value.strip("()"))
    if (_IPV4.fullmatch(value) or all(re.fullmatch(r"(?:19|20)\d\d", group) for group in groups)
            or re.fullmatch(r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])", value)):
        return False        # IP adresa, roky, dátum 20261215
    if near and re.fullmatch(r"9\d{8}", digits) and not digits.endswith("000000"):
        return True         # `Mobil 905 123 456 mil.`: slovenské číslo bez nuly
    if _amount(value, text, end) or (len(groups[0]) == 1 and _GROUPED.fullmatch(value)):
        return False
    return len(digits) >= (7 if near else 9)


def _international(value, text, end, _head, _near):
    digits = _digits(value)
    if len(digits) < 9:
        return False
    if len(digits) == 12 and digits.startswith(("4219", "4212", "420")):
        return True
    return not (_amount(value, text, end) or (len(digits) < 11 and re.fullmatch(r"\+\d{1,3}\.\d+", value)))


def _zero_prefix(value, _text, _end, _head, _near):
    """`00421 905 123 456`. Beh číslic bez medzier len so slovenskou a českou predvoľbou: `0012…` býva číslo dokladu."""
    digits = _digits(value)
    if digits.startswith(("00421", "00420")):
        return len(digits) >= 14 and (len(digits) == 14 or value != digits)
    return bool(_EUROPE.match(value)) and 11 <= len(digits) <= 15


def _mobile(text, start, end, found):
    """Slovenské mobilné číslo bez popisu. Beh číslic nesmie byť kus dlhšieho tokenu,
    čísla účtu či desatinného čísla. Hneď za lomkou len ako druhé z dvojice: `0905123456/0911222333`."""
    value, before = text[start:end], text[max(0, start - 2):start]
    if before.endswith("/") and not before[:1].isspace() and start - 1 not in found.values():
        return False
    if not value.isdigit():
        return True
    if _COMPACT_TAIL.match(text, end):
        return False
    return not (before.endswith(",") and before[:1].isdigit() and text[end:end + 1] not in (",", ";"))


# (vzor, posúdenie, popis je hneď pri čísle, bez čoho v texte vzor nič nenájde: lacný test pred regexom)
_LABELS = ("tel", "mob", "phone")
_PHONES = ((_PHONE_VCARD, _labelled, True, _LABELS), (_PHONE_LABEL, _labelled, True, _LABELS),
           (_PHONE_FIELD, _labelled, False, _LABELS), (_PHONE_INTL, _international, True, ("+",)),
           (_PHONE_ZERO, _zero_prefix, True, ("00",)))


def _numbers(text, start, end):
    """Rozdelí beh číslic na čísla: [(od, do)]. Delí ho lomka, pomlčka s medzerami, zátvorka a dve medzery, ale len keď
    sú na oboch stranách celé čísla: `0905/123 456` aj `(02) 1234 5678` je jedno. Rovnako dlhá dvojica oddelená jednou
    medzerou (`905 123 456 911 222 333`) sú dve."""
    chunks, pos = [], start
    for match in _STRONG.finditer(text, start, end):
        if match.start() > pos:
            chunks.append((pos, match.start()))
        pos = match.end()
    chunks.append((pos, end))
    sizes = [len(_digits(text[first:last])) for first, last in chunks]
    out, size = [list(chunks[0])], sizes[0]
    for number in range(1, len(chunks)):
        first, last = chunks[number]
        prefix = number + 1 < len(chunks) and text[first:last].startswith(("0", "(0"))      # `… / 02/1234 5678`
        if size < 7 or (sizes[number] < 7 and size + sizes[number] <= 13 and not prefix):
            out[-1][1] = last
            size += sizes[number]
        else:
            out.append([first, last])
            size = sizes[number]
    pairs = []
    for first, last in out:
        total, count, half = len(_digits(text[first:last])), 0, None
        if total > 13 and total % 2 == 0 and not text.startswith(("+", "00"), first):
            for match in _RUN.finditer(text, first, last):
                if count >= total // 2:
                    half = match.start() if count == total // 2 else None
                    break
                count += len(match.group(0))
        pairs.extend([(first, last)] if half is None else [(first, half), (half, last)])
    return [(first, first + len(text[first:last].rstrip(" ()/.-"))) for first, last in pairs]


def _without_token(text, start, end):
    """`905 123 456 24h`: za číslom hneď písmeno, takže posledná skupina číslic patrí k nemu, nie k číslu. Vráti nový
    koniec; pri počte po tisícoch (`12 345 678 900MB`), desatinnom čísle a UUID ostáva pôvodný."""
    value = text[start:end]
    if not text[end:end + 1].isalpha() or value.lstrip("(").startswith(("+", "0")) or _GROUPED.fullmatch(value):
        return end
    rest = value.rstrip("0123456789")
    number = rest.rstrip(" ()/.-")
    return start + len(number) if number and re.search("[ /]", rest[len(number):]) else end


def allowed_phone(value, allow):
    """Je číslo povolené? Aj keď sa k nemu z textu prilepil krátky token (`0800 123 456 24h`, `… 24/7`): povolená
    hodnota je na začiatku, končí sa celou skupinou číslic a zvyšok má najviac tri. Povolená hodnota musí byť celé
    číslo (aspoň 9 číslic), inak by `0905 123` povolilo každé, ktoré tak začína."""
    return value in allow or any(
        value.startswith(known) and not value[len(known)].isdigit() and len(_digits(known)) >= 9
        and len(_digits(value[len(known):])) <= 3 for known in allow)


def phones(text):
    """[(pozícia, číslo)] v poradí textu; jedno miesto v texte dá najviac jedno číslo."""
    if not _ANY_DIGITS.search(text):
        return []
    text = _HOURS.sub(_hide, _DATE.sub(_hide, text))
    found = {}          # začiatok -> koniec
    taken = bytearray(len(text))
    low = text.lower()

    def judge(span, accept, head, near):
        """Posúdi čísla v behu číslic; vráti, či je v ňom telefón."""
        hits, spans = 0, _numbers(text, *span)
        if accept is _labelled:
            first, end = spans[-1]
            cut = _without_token(text, first, end)
            if cut != end:
                spans[-1:] = _numbers(text, first, cut)
        for start, end in spans:
            if not any(taken[start:end]) and accept(text[start:end], text, end, head, near):
                taken[start:end] = b"\1" * (end - start)
                found[start] = end
                hits += 1
        return hits > 0

    for regex, accept, near, needs in _PHONES:
        wanted = any(need in low for need in needs)
        pos = 0
        while wanted:
            match = regex.search(text, pos)
            if match is None:
                break
            pos = match.end(1)
            head = text[match.start():match.start(1)]
            hit = judge(match.span(1), accept, head, near)
            while hit and accept is _labelled:      # `Tel: 905 123 456, 911 222 333`: popis platí aj pre ďalšie číslo
                match = _PHONE_NEXT.match(text, pos)
                if match is None:
                    break
                pos = match.end(1)
                hit = judge(match.span(1), accept, head, near)
    for match in _PHONE_MOBILE.finditer(text) if "09" in text else ():
        start, end = match.span(1)
        if not any(taken[start:end]) and _mobile(text, start, end, found):
            taken[start:end] = b"\1" * (end - start)
            found[start] = end
    out = []
    for start in sorted(found):
        value = text[start:found[start]].strip()
        if value.startswith("(") and value.count("(") > value.count(")"):
            value = value[1:]
        out.append((start, value))
    return out
