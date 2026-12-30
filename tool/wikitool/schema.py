"""Jediná definícia polí registrov a hlavičiek stránok.

Z tohto súboru vychádza validácia, kanonický zápis aj `wiki schema`, takže
dokumentácia polí sa nemôže rozísť s tým, čo nástroj naozaj kontroluje.
"""
import re

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
QUESTION_ID_RE = re.compile(r"^Q-\d+$")
DECISION_ID_RE = re.compile(r"^D-\d{3,}$")
EXT_PREFIX = "ext:"

TASK_STATUS = ("todo", "in_progress", "blocked", "done", "cancelled")
TASK_CLOSED = ("done", "cancelled")
QUESTION_STATUS = ("open", "answered", "obsolete")
QUESTION_CLOSED = ("answered", "obsolete")
PEOPLE_KIND = ("person", "team", "role", "external")
DECISION_STATUS = ("proposed", "decided", "rejected", "superseded")
WORK_STATUS = ("open", "closed")
REVIEW_STATE = ("none", "in_review", "changes_requested", "approved")

LABELS = {
    "todo": "čaká", "in_progress": "beží", "blocked": "blokované", "done": "hotové",
    "cancelled": "zrušené", "open": "otvorené", "answered": "zodpovedané",
    "obsolete": "prekonané", "proposed": "navrhnuté", "decided": "rozhodnuté",
    "rejected": "zamietnuté", "superseded": "nahradené", "closed": "uzavreté",
}


class Field(object):
    def __init__(self, name, kind, doc, required=False, enum=None):
        self.name = name
        self.kind = kind
        self.doc = doc
        self.required = required
        self.enum = enum


def F(name, kind, doc, required=False, enum=None):
    return Field(name, kind, doc, required, enum)


# kind: id | str | text | int | enum | date | slug | slugs | gate | refs | links | paths | strs | items
REGISTERS = {
    "tasks": {
        "key": "id",
        "what": "úlohy: kto je zodpovedný, v akom stave a čo ju drží",
        "closed": ("status", TASK_CLOSED),
        "fields": [
            F("id", "id", "krátky prefix oblasti a číslo, napr. P3; ďalšie voľné dá `wiki id P`; nemení sa", True),
            F("title", "str", "čo treba urobiť, jedna veta", True),
            F("gate", "gate", "brána z `wiki.yaml`, ku ktorej úloha patrí"),
            F("priority", "enum", "1 = drží bránu alebo ľudí, 2 = bežná, 3 = niekedy", True, (1, 2, 3)),
            F("status", "enum", "stav úlohy", True, TASK_STATUS),
            F("due", "date", "termín, ak bol dohodnutý"),
            F("owner", "slug", "práve jeden zodpovedný: osoba, tím alebo rola z people.yaml; "
                               "ak ho zdroj neurčil, odhadni a napíš to do `note`", True),
            F("with", "slugs", "kto spolupracuje"),
            F("waiting_on", "slugs", "na koho sa čaká"),
            F("blocked_by", "refs", "ID úlohy alebo rozhodnutia, prípadne text `ext: …`; otázku sem nepíš, väzbu drží jej pole `blocks`"),
            F("note", "text", "jedna až dve vety aktuálneho stavu; prepisuje sa, nepripisuje"),
            F("links", "links", "`D-NNN` alebo cesta od `wiki/`, napr. topics/auth.md"),
            F("work", "paths", "pracovné súbory, napr. work/auth-pr.md"),
            F("updated", "date", "dátum poslednej zmeny položky", True),
            F("sources", "paths", "stránky v sources/, z ktorých úloha vzišla"),
        ],
    },
    "questions": {
        "key": "id",
        "what": "otázky bez odpovede: koho sa pýtať a čo otázka drží",
        "closed": ("status", QUESTION_CLOSED),
        "fields": [
            F("id", "id", "Q-NNN; ďalšie voľné dá `wiki id Q`", True),
            F("ask", "slugs", "kto vie odpovedať (aspoň jeden)", True),
            F("owner", "slug", "kto odpoveď zháňa, ak to niekto prevzal"),
            F("question", "str", "otázka tak, ako sa má položiť", True),
            F("why", "text", "čo sa bez odpovede nedá urobiť"),
            F("blocks", "refs", "ID úloh, brán alebo rozhodnutí, ktoré otázka drží"),
            F("status", "enum", "stav otázky", True, QUESTION_STATUS),
            F("raised", "date", "kedy otázka vznikla", True),
            F("sources", "paths", "stránky v sources/, kde otázka vznikla"),
            F("answer", "text", "odpoveď a kto ju dal; povinná pri `answered`"),
        ],
    },
    "people": {
        "key": "slug",
        "what": "osoby, tímy, roly a externé strany",
        "fields": [
            F("slug", "id", "`meno-priezvisko`, pri tíme alebo role krátky názov", True),
            F("kind", "enum", "druh", True, PEOPLE_KIND),
            F("name", "str", "celé meno alebo názov", True),
            F("role", "text", "rola v projekte"),
            F("aliases", "strs", "krátke tvary a prezývky, podľa ktorých hľadá `wiki find`"),
            F("notes", "items", "trvalé overené fakty o osobe (napr. čo znamená jej „ok“)"),
        ],
    },
    "systems": {
        "key": "slug",
        "what": "systémy a služby",
        "fields": [
            F("slug", "id", "krátky názov malými písmenami", True),
            F("name", "str", "názov", True),
            F("what", "str", "čo to je, jedna veta", True),
            F("aliases", "strs", "iné názvy, podľa ktorých hľadá `wiki find`"),
            F("facts", "items", "overené prevádzkové fakty: adresy, vlastník, obmedzenia; tvrdenia patria do témy"),
        ],
    },
    "glossary": {
        "key": "term",
        "what": "pojmy projektu",
        "fields": [
            F("term", "id", "pojem ako slug", True),
            F("meaning", "str", "význam, jedna až dve vety", True),
            F("aliases", "strs", "tvary v oboch jazykoch, podľa ktorých hľadá `wiki find`"),
        ],
    },
}
ARCHIVED = ("tasks", "questions")

PAGES = {
    "decision": {
        "dir": "decisions",
        "what": "jedno rozhodnutie = jeden súbor D-NNN-<slug>.md; nemaže sa, len nahrádza",
        "fields": [
            F("title", "str", "rozhodnutie jednou vetou", True),
            F("type", "enum", "typ stránky", True, ("decision",)),
            F("status", "enum", "stav rozhodnutia", True, DECISION_STATUS),
            F("date", "date", "kedy sa rozhodlo alebo navrhlo", True),
            F("proposed_by", "str", "kto rozhodnutie navrhol"),
            F("decided_by", "str", "kto rozhodol; pri `proposed` kto má rozhodnúť"),
            F("superseded_by", "str", "D-NNN, ktoré toto nahradilo; povinné pri `superseded`"),
            F("updated", "date", "posledná zmena stránky"),
            F("sources", "paths", "stránky v sources/"),
        ],
    },
    "topic": {
        "dir": "topics",
        "what": "aktuálny stav jednej témy; bez denníka a bez datovaných sekcií",
        "fields": [
            F("title", "str", "názov témy", True),
            F("type", "enum", "topic, alebo hub pri rozcestníku", True, ("topic", "hub")),
            F("summary", "str", "jedna veta: čo na stránke je (ide do catalog.md)", True),
            F("updated", "date", "posledná zmena stránky", True),
            F("sources", "paths", "stránky v sources/"),
            F("code", "code", "{paths: [...], verified_at: <commit>}: kód, o ktorom stránka tvrdí; cesta je súbor, priečinok alebo vzor (tools/*.py); kód v inom repe než `repo` z wiki.yaml: pridaj `repo: <položka z `repos`>`; viac repozitárov: zoznam takých máp, každé repo raz"),
        ],
    },
    "source": {
        "dir": "sources",
        "what": "nemenné zhrnutie jednej udalosti: kto čo tvrdil; nie aktuálny stav",
        "fields": [
            F("title", "str", "čo to bolo", True),
            F("type", "enum", "typ stránky", True, ("source",)),
            F("date", "date", "kedy sa udalosť stala", True),
            F("actors", "slugs", "kto v zdroji vystupuje"),
            F("raw", "rootpaths", "originály v raw/ alebo v priečinku z `raw_dirs` vo wiki.yaml (cesta od koreňa projektu)"),
            F("url", "str", "adresa originálu; povinná pri externom zdroji, inak pole vynechaj"),
        ],
    },
    "work": {
        "dir": "work",
        "what": "pracovná pamäť rozrobenej práce; nie je pravda, kým ju niekto neoverí",
        "fields": [
            F("title", "str", "čo sa robí", True),
            F("type", "enum", "typ stránky", True, ("work",)),
            F("status", "enum", "open, kým práca beží", True, WORK_STATUS),
            F("updated", "date", "posledná zmena", True),
            F("tasks", "refs", "ID úloh, ku ktorým práca patrí"),
            F("review", "review", "{state: none|in_review|changes_requested|approved, by: kto}", True),
            F("verified", "verified", "zoznam {what: čo bežalo, at: commit alebo dátum}", True),
            F("not_verified", "strs", "čo overené nebolo (napr. sada testov z CI)", True),
        ],
    },
}
DIR_TYPES = dict((spec["dir"], name) for name, spec in PAGES.items())


def describe(name):
    """Text pre `wiki schema <name>`."""
    spec = REGISTERS.get(name) or PAGES.get(name)
    if spec is None:
        return None
    place = "wiki/records/%s.yaml" % name if name in REGISTERS else "wiki/%s/*.md (hlavička)" % spec["dir"]
    lines = ["%s — %s" % (place, spec["what"]), ""]
    for field in spec["fields"]:
        flag = "povinné" if field.required else "nepovinné"
        enum = " [%s]" % " | ".join(str(v) for v in field.enum) if field.enum else ""
        lines.append("  %-14s %-9s %s%s" % (field.name, flag, field.doc, enum))
    return "\n".join(lines)
