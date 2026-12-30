"""`wiki invariants`: dlhodobé otázky, na ktoré musí wiki odpovedať stále rovnako.

Bez prepínača vypíše otázky pre čistého agenta (bez kmeňov slov, aby ich nevidel).
`--grade <súbor>` vyhodnotí jeho odpovede a výsledok zapíše do `checks/last-audit.yaml`.
"""
import os
import re
import unicodedata

import yaml

from .records import _scalar, cut_by_hash, cut_message, strict_load, to_date
from .util import WikiError, git, output_text, read, unreadable_reason, write

INVARIANTS = "wiki/checks/invariants.yaml"
LAST_AUDIT = "wiki/checks/last-audit.yaml"
FIELDS = ("id", "question", "must_contain", "must_not_contain", "depends", "reviewed")
AUDIT_FIELDS = ("date", "commit", "previous_commit", "passed", "failed")
AUDIT_OPTIONAL = ("previous_commit",)       # v 0.1.6 pred review 1 ho súbor ešte nemal


def parse(text):
    """Vráti (položky s textovým `id`, vety o chybách). Položky bez `id` sa vynechajú."""
    try:
        data = strict_load(text) or []
    except (yaml.YAMLError, ValueError) as exc:
        return [], ["YAML sa nedá prečítať: %s" % " ".join(str(exc).split())]
    if not isinstance(data, list):
        return [], ["súbor musí byť zoznam"]
    items, problems, seen = [], [], set()
    # Otázka či kmeň odrezaný na ` #` by sa vypísal skrátený, prípadne invariant ticho zoslabol.
    for line, key, value, kind in cut_by_hash(text):
        problems.append("riadok %d: %s" % (line, cut_message(key, value, kind)))
    for pos, item in enumerate(data, 1):
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            problems.append("položka č. %d nemá `id`" % pos)
            continue
        ident = item["id"]
        if ident in seen:
            problems.append("%s je uvedený dvakrát" % ident)
        seen.add(ident)
        items.append(item)
        extra = set(item) - set(FIELDS)
        if extra:
            problems.append("%s: neznáme pole %s" % (ident, ", ".join(sorted(str(key) for key in extra))))
        if not isinstance(item.get("question"), str) or not item.get("question").strip():
            problems.append("%s: chýba `question`" % ident)
        for field in ("must_contain", "must_not_contain", "depends"):
            value = item.get(field, [])
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                problems.append("%s: `%s` musí byť zoznam textov" % (ident, field))
            elif field != "depends" and any(not fold(v) for v in value):
                problems.append("%s: `%s` obsahuje prázdny kmeň (zhodoval by sa s každou odpoveďou)"
                                % (ident, field))
        if not item.get("must_contain"):
            problems.append("%s: `must_contain` nesmie byť prázdne" % ident)
        if to_date(item.get("reviewed")) is None:
            problems.append("%s: `reviewed` musí byť dátum YYYY-MM-DD" % ident)
    return items, problems


def load(cfg):
    """Platné invarianty projektu. Chybný súbor je WikiError; chýbajúci súbor je prázdny zoznam."""
    path = os.path.join(cfg.root, INVARIANTS)
    if not os.path.isfile(path):
        return []
    try:
        text = read(path)
    except (OSError, ValueError) as exc:
        raise WikiError("%s: %s; oprav ho (`wiki check`)" % (INVARIANTS, unreadable_reason(exc))) from None
    items, problems = parse(text)
    if problems:
        raise WikiError("%s má chyby, najprv ich oprav (`wiki check`):\n%s"
                        % (INVARIANTS, "\n".join("  " + p for p in problems)))
    return items


def fold(text):
    """Text na porovnanie: bez diakritiky, malými písmenami, medzery zlúčené."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


def has_stem(text, stem):
    """Je kmeň v texte od začiatku slova? Text už prešiel cez `fold`, kmeň prejde tu."""
    stem = fold(stem)
    start = r"(?<!\w)" if stem[:1].isalnum() else ""
    return re.search(start + re.escape(stem), text) is not None


def judge(item, answer):
    """Vráti zoznam dôvodov, prečo odpoveď neprešla (prázdny = prešla)."""
    if answer is None:
        return ["chýba odpoveď"]
    have = fold(answer)
    out = ["chýba `%s`" % stem for stem in item.get("must_contain", []) if not has_stem(have, stem)]
    out += ["obsahuje zakázané `%s`" % stem for stem in item.get("must_not_contain", []) if has_stem(have, stem)]
    return out


def questions(cfg):
    items = load(cfg)
    if not items:
        return "žiadne invarianty v %s" % INVARIANTS
    out = ["Odpovedz na každú otázku stručne, len aktuálnym stavom podľa wiki (čítaj ako na začiatku práce).",
           "Odpovede vráť ako YAML mapu `ID: \"text odpovede\"`, jeden riadok na otázku.",
           ""]
    for item in items:
        out.append("%s: %s" % (item["id"], " ".join(item["question"].split())))
    return output_text(out)


def _answers(path):
    try:
        text = read(path)
    except (OSError, UnicodeDecodeError) as exc:
        raise WikiError("súbor s odpoveďami %s sa nedá prečítať: %s" % (path, exc)) from None
    try:
        data = strict_load(text)
    except (yaml.YAMLError, ValueError) as exc:
        raise WikiError("súbor s odpoveďami %s nie je YAML: %s" % (path, " ".join(str(exc).split()))) from None
    if not isinstance(data, dict):
        raise WikiError("súbor s odpoveďami %s musí byť YAML mapa `ID: text odpovede`" % path)
    cut = cut_by_hash(text)
    if cut:
        line, key, value, kind = cut[0]
        raise WikiError("v %s, riadok %d: %s" % (path, line, cut_message(key, value, kind)))
    for key, value in data.items():
        if not isinstance(key, str):
            raise WikiError("v %s: kľúč `%s` nie je ID invariantu (text)" % (path, key))
        if not isinstance(value, str):
            raise WikiError("v %s: odpoveď na %s musí byť text (daj ju do úvodzoviek)" % (path, key))
    return data


def _head(cfg):
    try:
        res = git(["rev-parse", "--short", "HEAD"], cfg.root, check=False)
    except WikiError:
        return None
    if res.returncode != 0:
        return None
    return res.stdout.strip() or None


def _previous_commit(cfg, today):
    """(commit predošlého auditu alebo None, upozornenie alebo None) z doterajšieho last-audit.yaml.

    `--grade` v ten istý deň patrí k tomu istému auditu (oprava a nové vyhodnotenie), takže
    prevezme `previous_commit` doterajšieho súboru; to isté platí pre dátum pred dátumom v súbore.
    Inak je predošlým auditom jeho `commit`. Chýbajúci súbor znamená prvý audit; chybný súbor
    sa prepíše, ale s upozornením, lebo predošlý audit potom nie je známy.
    """
    path = os.path.join(cfg.root, LAST_AUDIT)
    if not os.path.isfile(path):
        return None, None
    try:
        text = read(path)
        problems = audit_problems(text)
    except (OSError, ValueError) as exc:
        problems = [unreadable_reason(exc)]
    if problems:
        return None, ("pozor: predošlý %s sa nedal prečítať (%s); prepisujem ho a previous_commit je preto "
                      "prázdny, zmenené témy hľadaj od posledného auditu podľa histórie gitu" % (LAST_AUDIT, problems[0]))
    data = strict_load(text)
    if today <= to_date(data["date"]):
        return data.get("previous_commit"), None
    return data["commit"], None


def grade(cfg, path, today):
    """Vyhodnotí odpovede a zapíše last-audit.yaml. Vráti (text, návratový kód)."""
    items = load(cfg)
    if not items:
        raise WikiError("v %s nie sú žiadne invarianty, nie je čo vyhodnotiť" % INVARIANTS)
    answers = _answers(path)
    out, passed, failed = [], [], []
    for item in items:
        reasons = judge(item, answers.get(item["id"]))
        if reasons:
            failed.append(item["id"])
            out.append("NEPREŠIEL %s: %s" % (item["id"], "; ".join(reasons)))
        else:
            passed.append(item["id"])
            out.append("ok        %s" % item["id"])
    known = set(item["id"] for item in items)
    for key in answers:
        if key not in known:
            out.append("pozor: %s nie je v %s, odpoveď som nehodnotil" % (key, INVARIANTS))
    previous, warning = _previous_commit(cfg, today)
    if warning:
        out.append(warning)
    text = ("# Výsledok posledného `wiki invariants --grade`. Zapisuje nástroj, ručne neupravuj.\n"
            "# previous_commit: commit predošlého auditu (iný deň), od neho sa hľadajú zmenené témy.\n"
            "date: %s\ncommit: %s\nprevious_commit: %s\npassed: %s\nfailed: %s\n"
            % (_scalar(today), _scalar(_head(cfg)), _scalar(previous), _scalar(passed), _scalar(failed)))
    write(os.path.join(cfg.root, LAST_AUDIT), text)
    out.append("invarianty: prešlo %d z %d; výsledok je v %s" % (len(passed), len(items), LAST_AUDIT))
    return output_text(out), 0 if not failed else 1


def audit_problems(text):
    """Vety o chybnom tvare last-audit.yaml (prázdny zoznam = v poriadku)."""
    try:
        data = strict_load(text)
    except (yaml.YAMLError, ValueError) as exc:
        return ["YAML sa nedá prečítať: %s" % " ".join(str(exc).split())]
    if not isinstance(data, dict):
        return ["súbor musí byť mapa s poľami %s" % ", ".join(AUDIT_FIELDS)]
    out = []
    extra = set(data) - set(AUDIT_FIELDS)
    if extra:
        out.append("neznáme pole %s" % ", ".join(sorted(str(k) for k in extra)))
    missing = [f for f in AUDIT_FIELDS if f not in data and f not in AUDIT_OPTIONAL]
    if missing:
        out.append("chýba pole %s" % ", ".join(missing))
    if "date" in data and to_date(data["date"]) is None:
        out.append("`date` musí byť dátum YYYY-MM-DD")
    for field in ("commit", "previous_commit"):
        commit = data.get(field)
        if commit is not None and not (isinstance(commit, str) and commit.strip()):
            out.append("`%s` musí byť text alebo null" % field)
    for field in ("passed", "failed"):
        value = data.get(field, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            out.append("`%s` musí byť zoznam ID" % field)
    return out
