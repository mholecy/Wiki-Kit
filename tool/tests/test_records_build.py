# -*- coding: utf-8 -*-
"""Audit WS-A: registre (kanonický zápis, komentáre, validácia, YAML), build (poradie zápisu,
prehľady, čo a koľkokrát sa číta) a util.write.

Spustenie: cd tool/tests && python3 -m unittest test_records_build -v
"""
import os
import random
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TOPIC_HEAD, WORK_HEAD, Base, OrgBase, read, yaml  # noqa: E402

from wikitool import build, config, records, util  # noqa: E402
from wikitool.util import write  # noqa: E402

TASK = "- id: A1\n  title: x\n  priority: 1\n  status: todo\n  owner: it-tim\n  updated: 2026-01-05\n"
ROW = "- {id: %s, title: T, priority: 2, status: %s, owner: it-tim, updated: 2026-01-02}\n"
TASKS = "wiki/records/tasks.yaml"
ARCHIVE = "wiki/archive/tasks.yaml"


def _register(tmp, name, text):
    path = os.path.join(tmp, "%s.yaml" % name)
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))
    return records.Register(name, path, "wiki/records/%s.yaml" % name)


class _Boom(Exception):
    pass


# ---------------------------------------------------------------------------------------------- B1


class CanonicalCommentTest(Base):
    """B1: build nesmie otráviť vlastný výstup ani ticho zahodiť komentár."""

    def test_multiline_value_with_hash_line_survives_two_builds(self):
        self.put(TASKS, TASK + '  note: " lead\\n# second"\n')
        self.build()
        self.assertEqual(self.build().strip(), "build hotový, zmenených súborov: 0")
        text = read(self.path(TASKS))
        self.assertIn('  note: " lead\\n# second"\n', text)
        self.assertEqual(yaml.safe_load(text)[0]["note"], " lead\n# second")
        self.assertClean()

    def test_register_poisoned_by_old_build_loads(self):
        self.put(TASKS, TASK + "  note: ' lead\n\n    # second'\n")
        self.build()
        self.assertEqual(yaml.safe_load(read(self.path(TASKS)))[0]["note"], " lead\n# second")
        self.assertClean()

    def test_comment_equal_to_value_text_is_not_dropped(self):
        body = TASK + "  note: 'pozri # TODO'\n\n# TODO\n" + TASK.replace("A1", "A2")
        self.put(TASKS, body)
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("komentár mimo hlavičky súboru by sa pri zápise stratil: # TODO", out)
        self.assertEqual(read(self.path(TASKS)), body)

    def test_block_lines_starting_with_hash_stay_a_block(self):
        self.put(TASKS, TASK + "  note: |-\n    # nadpis\n    text\n")
        self.build()
        self.assertEqual(self.build().strip(), "build hotový, zmenených súborov: 0")
        self.assertIn("  note: |-\n    # nadpis\n    text\n", read(self.path(TASKS)))

    def test_comment_after_block_scalar_is_fatal(self):
        self.put(TASKS, "- id: A1\n  title: x\n  priority: 1\n  status: todo\n  owner: it-tim\n"
                        "  note: |-\n    a\n  # komentár\n  updated: 2026-01-05\n")
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("komentár mimo hlavičky", out)

    def test_scalar_is_always_one_line(self):
        for value in (" lead\n# x", ["a\n", "b"], "a\x85b", "a\u2028b", "a\u2029b", "x \ny", "\n"):
            out = records._scalar(value)
            self.assertNotIn("\n", out, repr(value))
            self.assertEqual(yaml.safe_load(out), value, repr(value))

    def test_single_line_values_keep_their_form(self):
        # bez zmeny tvaru pre hodnoty bez zalomenia (žiadny šum v existujúcich registroch)
        self.assertEqual(records._scalar("Prvá: s dvojbodkou # a mriežkou"), "'Prvá: s dvojbodkou # a mriežkou'")
        self.assertEqual(records._scalar("obyčajný text"), "obyčajný text")
        self.assertEqual(records._scalar(["a", "b c"]), "[a, b c]")

    def test_canonical_output_reloads_clean_fuzz(self):
        rnd = random.Random(1)
        alpha = ["a", "b", " ", " ", "\n", "\n", "#", "# ", ":", ": ", "-", "- ", "'", '"', "\\", "\t", "|", ">",
                 "[", "]", "{", "}", ",", "č", "✓", "\x85", "\u2028", "\r", "\x00", "\ufeff", "%", "@", "!", "&",
                 "*", "?", "0", "1", "~", "null", "true", "---", "...", "# TODO", "\n# x", "\n  # x"]

        def val():
            return "".join(rnd.choice(alpha) for _ in range(rnd.randint(1, 12)))

        done = 0
        for i in range(500):
            role, alias, note = val().strip("\n"), val().strip(), val().strip()
            if not role.strip() or not alias or not note:
                continue
            item = {"slug": "p%d" % i, "name": "N", "kind": "person", "role": role, "aliases": [alias, note],
                    "notes": [note, alias]}
            text = records.canonical_text("people", ["# h"], [item])
            reg = _register(self.tmp, "people", text)
            self.assertEqual((reg.fatal, reg.problems), ([], []), repr(item))
            self.assertEqual(reg.items, [item], repr(item))
            self.assertEqual(reg.canonical(), text, repr(item))
            done += 1
        self.assertGreater(done, 300)


# ---------------------------------------------------------------------------------------------- B2


class WriteTest(Base):
    """B2: util.write je atómový, nepíše cez symbolický odkaz a zvládne súbor, ktorý nie je UTF-8."""

    def test_write_replaces_symlink_instead_of_following(self):
        outside = os.path.join(self.tmp, "mimo.txt")
        write(outside, "x\n")
        link = self.path("odkaz.txt")
        os.symlink(outside, link)
        self.assertTrue(write(link, "y\n"))
        self.assertFalse(os.path.islink(link))
        self.assertEqual(read(link), "y\n")
        self.assertEqual(read(outside), "x\n")
        dangling = self.path("visi.txt")
        os.symlink(os.path.join(self.tmp, "nie.txt"), dangling)
        self.assertTrue(write(dangling, "z\n"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nie.txt")))
        self.assertEqual(read(dangling), "z\n")

    def test_write_over_non_utf8_file(self):
        path = self.path("zle.txt")
        with open(path, "wb") as fh:
            fh.write(b"\xff\xfe")
        self.assertTrue(write(path, "ok\n"))
        self.assertEqual(read(path), "ok\n")

    @unittest.skipIf(os.name == "nt", "práva súborov")
    def test_write_keeps_mode_and_leaves_no_temp(self):
        path = self.path("skript.sh")
        write(path, "a\n")
        os.chmod(path, 0o755)
        self.assertTrue(write(path, "b\n"))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o755)
        self.assertEqual([f for f in os.listdir(self.root) if f.endswith(".tmp")], [])
        inode = os.stat(path).st_ino
        self.assertFalse(write(path, "b\n"))
        self.assertEqual(os.stat(path).st_ino, inode)

    def test_failed_write_keeps_old_file(self):
        path = self.path("stary.txt")
        write(path, "starý\n")
        with mock.patch.object(util.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                write(path, "nový\n")
        self.assertEqual(read(path), "starý\n")
        self.assertEqual([f for f in os.listdir(self.root) if f.endswith(".tmp")], [])

    def test_write_creates_missing_folder(self):
        path = self.path("nove/hlboko/subor.txt")
        self.assertTrue(write(path, "a\n"))
        self.assertEqual(read(path), "a\n")


class BuildOrderTest(Base):
    """B2: build prerušený pri ktoromkoľvek zápise nestratí položku a ďalší build ho dokončí."""

    def task_ids(self):
        out = {}
        for where, rel in (("records", TASKS), ("archive", ARCHIVE)):
            path = self.path(rel)
            out[where] = [it["id"] for it in (yaml.safe_load(read(path)) or [])] if os.path.isfile(path) else []
        return out

    def scenario(self, live, arch, final):
        """Pre n = 0, 1, … preruší build na n-tom zápise súboru úloh; vráti n úplného buildu."""
        real = build.write
        everything = sorted(ident for ident, _status in live + arch)
        n = 0
        while True:
            self.put(TASKS, "".join(ROW % row for row in live))
            self.put(ARCHIVE, "".join(ROW % row for row in arch))
            calls = [0]

            def flaky(path, text, limit=n):
                if path.endswith("tasks.yaml"):
                    if calls[0] == limit:
                        raise _Boom()
                    calls[0] += 1
                return real(path, text)

            with mock.patch.object(build, "write", flaky):
                try:
                    build.run(config.load(self.root))
                    crashed = False
                except _Boom:
                    crashed = True
            got = self.task_ids()
            self.assertEqual(sorted(set(got["records"] + got["archive"])), everything, (n, got))
            if not crashed:
                self.assertEqual(got, final)
                return n
            self.build()
            self.assertEqual(self.task_ids(), final, n)
            self.assertClean()
            n += 1

    def test_interrupted_reopen_loses_nothing(self):
        self.scenario([("A2", "todo")], [("A0", "done"), ("A1", "todo")],
                      {"records": ["A1", "A2"], "archive": ["A0"]})

    def test_interrupted_archive_and_reopen_loses_nothing(self):
        writes = self.scenario([("A2", "todo"), ("A3", "done")], [("A0", "done"), ("A1", "todo")],
                               {"records": ["A1", "A2"], "archive": ["A0", "A3"]})
        self.assertEqual(writes, 3)

    def test_interrupted_archive_is_finished_by_next_build(self):
        self.scenario([("A1", "done"), ("A2", "todo")], [("A0", "done")],
                      {"records": ["A2"], "archive": ["A0", "A1"]})

    def test_same_id_with_different_content_is_still_refused(self):
        self.put(TASKS, ROW % ("A1", "todo"))
        self.put(ARCHIVE, ROW % ("A1", "done"))
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("aj v archive/", out)

    def test_build_lists_a_twice_written_file_once(self):
        self.put(TASKS, ROW % ("A2", "todo") + ROW % ("A3", "done"))
        self.put(ARCHIVE, ROW % ("A0", "done") + ROW % ("A1", "todo"))
        changed = build.run(config.load(self.root))
        self.assertEqual(len(changed), len(set(changed)), changed)
        self.assertEqual(changed, sorted(changed))
        self.assertIn(TASKS, changed)
        self.assertIn(ARCHIVE, changed)

    def test_planned_registers_is_the_final_state(self):
        self.put(TASKS, ROW % ("A2", "todo") + ROW % ("A3", "done"))
        self.put(ARCHIVE, ROW % ("A0", "done") + ROW % ("A1", "todo"))
        planned = build.planned_registers(records.Records(config.load(self.root)))
        self.assertEqual([it["id"] for it in yaml.safe_load(planned[TASKS])], ["A1", "A2"])
        self.assertEqual([it["id"] for it in yaml.safe_load(planned[ARCHIVE])], ["A0", "A3"])


# ---------------------------------------------------------------------------------------------- B4


class FieldValidationTest(Base):
    """B4: hodnota len z medzier je prázdna; enum neprijme bool (True == 1)."""

    def refused(self, body, needle):
        self.put(TASKS, body)
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn(needle, out)

    def test_priority_true_is_refused(self):
        self.refused(TASK.replace("priority: 1", "priority: true"), "`priority: True` nie je z [1 | 2 | 3]")

    def test_priority_float_is_refused(self):
        self.refused(TASK.replace("priority: 1", "priority: 1.0"), "`priority: 1.0` nie je z [1 | 2 | 3]")

    def test_whitespace_only_required_value_is_missing(self):
        self.refused(TASK.replace("owner: it-tim", "owner: '   '"), "chýba povinné pole `owner`")
        self.refused(TASK.replace("title: x", "title: ' '"), "chýba povinné pole `title`")

    def test_whitespace_only_id_is_missing(self):
        self.refused(TASK.replace("id: A1", "id: '  '"), "chýba povinné pole `id`")

    def test_whitespace_only_optional_value_is_like_empty(self):
        fields = dict((f.name, f) for f in records.schema.REGISTERS["tasks"]["fields"])
        out, problems = records.validate_fields([fields["id"], fields["gate"]], {"id": "A1", "gate": "  "})
        self.assertEqual((out, problems), ({"id": "A1"}, []))


# ---------------------------------------------------------------------------------------------- B12


class ViewEscapingTest(Base):
    """B12: odkazy v prehľadoch na cesty s medzerou a zátvorkou, nadpisy bez zalomení a bez [ ]."""

    def test_links_and_titles_in_brief_and_catalog(self):
        self.put("wiki/decisions/D-001-sklad (nový).md",
                 '---\ntitle: "Sklad [beta]\\n  v   cloude"\ntype: decision\nstatus: proposed\n'
                 "date: 2026-01-01\n---\n# D-001\n")
        self.put("wiki/topics/moja téma.md", TOPIC_HEAD.replace("title: Sklad", 'title: "Sklad [hlavný]"')
                 + "# Sklad\n\nText.\n")
        self.put("wiki/work/práca (1).md", WORK_HEAD.replace("title: Práca", 'title: "Práca\\n[druhá]"')
                 % "2026-01-05")
        self.build()
        catalog = read(self.path("wiki/catalog.md"))
        brief = read(self.path("wiki/brief.md"))
        self.assertIn("- [D-001](<decisions/D-001-sklad (nový).md>) Sklad \\[beta\\] v cloude\n", catalog)
        self.assertIn("- [Sklad \\[hlavný\\]](<topics/moja téma.md>) — ", catalog)
        self.assertIn("- [D-001](<decisions/D-001-sklad (nový).md>) Sklad \\[beta\\] v cloude\n", brief)
        self.assertIn("- [práca (1).md](<work/práca (1).md>) Práca \\[druhá\\]\n", brief)

    def test_plain_paths_keep_their_form(self):
        self.put("wiki/decisions/D-001-sklad.md", "---\ntitle: Sklad\ntype: decision\nstatus: decided\n"
                 "date: 2026-01-01\n---\n# D-001\n")
        self.build()
        self.assertIn("- [D-001](decisions/D-001-sklad.md) Sklad\n", read(self.path("wiki/catalog.md")))

    def test_questions_and_task_titles_are_one_line(self):
        self.put(TASKS, TASK.replace("title: x", 'title: "Prvý\\n riadok [x]"'))
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [jana-novakova], question: \"Kto\\n  [podpíše]?\", blocks: [brana-a],"
                 " status: open, raised: 2026-01-03}\n")
        self.build()
        brief = read(self.path("wiki/brief.md"))
        self.assertIn("- `A1` Prvý riadok \\[x\\] — ", brief)
        self.assertIn("- `Q-001` → jana-novakova: Kto \\[podpíše\\]? (drží brana-a)", brief)
        self.assertIn("- `Q-001` Kto \\[podpíše\\]? (", read(self.path("wiki/views/open-questions.md")))

    def test_brackets_in_code_stay_as_written(self):
        # V kóde je `\\` obyčajný znak a zobrazil by sa; odkaz z neho nevznikne.
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-001, ask: [jana-novakova], question: 'Čo s `errors[].input` a [x](y)? ``a`[b]`` \\`[c]\\`"
                 " a `[d]', blocks: [brana-a], status: open, raised: 2026-01-03}\n")
        self.build()
        shown = "Čo s `errors[].input` a \\[x\\](y)? ``a`[b]`` \\`\\[c\\]\\` a `\\[d\\]"
        self.assertIn(shown, read(self.path("wiki/brief.md")))
        self.assertIn(shown, read(self.path("wiki/views/open-questions.md")))


# ---------------------------------------------------------------------------------------------- B14a


class BomTest(Base):
    """B14a: BOM na začiatku súboru nezmaže hlavičku registra ani hlavičku stránky."""

    def test_read_drops_bom(self):
        path = self.path("bom.txt")
        with open(path, "wb") as fh:
            fh.write("\ufeffahoj\n".encode("utf-8"))
        self.assertEqual(util.read(path), "ahoj\n")

    def test_register_with_bom_keeps_header_comment(self):
        with open(self.path(TASKS), "wb") as fh:
            fh.write(("\ufeff# Úlohy projektu\n" + TASK).encode("utf-8"))
        self.build()
        with open(self.path(TASKS), "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"# \xc3\x9alohy projektu\n\n- id: A1\n"), data[:40])

    def test_page_with_bom_has_frontmatter(self):
        with open(self.path("wiki/topics/sklad.md"), "wb") as fh:
            fh.write(("\ufeff" + TOPIC_HEAD + "# Sklad\n\nText.\n").encode("utf-8"))
        self.build()
        self.assertNotIn("chýba hlavička", "\n".join(f.render() for f in self.findings()))


# ---------------------------------------------------------------------------------------------- S6


class StrictYamlTest(Base):
    """S6: kotvy a aliasy sú chyba (aliasová bomba), hlboké vnorenie je chyba YAML, nie traceback."""

    def test_strict_load_rejects_alias_and_anchor(self):
        for text in ("a: &x 1\nb: *x\n", "a: &x [1]\n", "b: *x\n"):
            with self.assertRaises(yaml.YAMLError) as ctx:
                records.strict_load(text)
            self.assertIn("kotvy a aliasy", str(ctx.exception), text)

    def test_strict_load_rejects_alias_bomb_fast(self):
        bomb = "a: &a [x, x, x, x, x, x, x, x, x]\n" + "".join(
            "%s: &%s [*%s, *%s, *%s, *%s, *%s, *%s, *%s, *%s, *%s]\n" % ((chr(c), chr(c)) + (chr(c - 1),) * 9)
            for c in range(ord("b"), ord("j")))
        with self.assertRaises(yaml.YAMLError):
            records.strict_load(bomb)

    def test_strict_load_deep_nesting_is_yaml_error(self):
        with self.assertRaises(yaml.YAMLError) as ctx:
            records.strict_load("[" * 3000 + "]" * 3000)
        self.assertIn("vnoren", str(ctx.exception))

    def test_strict_load_keeps_duplicate_key_check(self):
        with self.assertRaises(yaml.YAMLError) as ctx:
            records.strict_load("a: 1\na: 2\n")
        self.assertIn("dvakrát", str(ctx.exception))
        self.assertEqual(records.strict_load("a: [1, {b: c}]\n"), {"a": [1, {"b": "c"}]})

    def test_register_with_alias_is_refused(self):
        self.put(TASKS, TASK.replace("title: x", "title: &t x") + TASK.replace("A1", "A2").replace("title: x",
                                                                                                    "title: *t"))
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("kotvy a aliasy", out)

    def test_deeply_nested_register_is_refused_without_traceback(self):
        self.put(TASKS, "[" * 3000 + "]" * 3000 + "\n")
        code, out = self.wiki("build")
        self.assertEqual(code, 2, out)
        self.assertIn("YAML sa nedá prečítať", out)


# ---------------------------------------------------------------------------------------------- P2, P3


class RecordsIndexTest(Base):
    """P2: ids(), people_slugs() a holding() sa počítajú raz; výsledok je ten istý ako predtým."""

    def test_indexes_match_registers(self):
        self.put(TASKS, TASK + TASK.replace("A1", "A10") + TASK.replace("A1", "A2"))
        self.put("wiki/records/questions.yaml",
                 "- {id: Q-010, ask: [jana-novakova], question: a, blocks: [A1], status: open, raised: 2026-01-03}\n"
                 "- {id: Q-002, ask: [jana-novakova], question: b, blocks: [A1, A2], status: open,"
                 " raised: 2026-01-03}\n"
                 "- {id: Q-003, ask: [jana-novakova], question: c, blocks: [A1], status: answered, answer: x,"
                 " raised: 2026-01-03}\n")
        recs = records.Records(config.load(self.root))
        self.assertEqual(recs.holding("A1"), ["Q-002", "Q-010"])
        self.assertEqual(recs.holding("A2"), ["Q-002"])
        self.assertEqual(recs.holding("A10"), [])
        recs.holding("A1").append("zmena")
        self.assertEqual(recs.holding("A1"), ["Q-002", "Q-010"])
        self.assertEqual(sorted(recs.ids("tasks")), ["A1", "A10", "A2"])
        self.assertIs(recs.ids("tasks"), recs.ids("tasks"))
        self.assertEqual(sorted(recs.ids("questions", archived=False)), ["Q-002", "Q-003", "Q-010"])
        self.assertEqual(set(recs.people_slugs()), {"jana-novakova", "peter-kral", "it-tim"})
        self.assertIs(recs.people_slugs(), recs.people_slugs())


class BuildLoadsOnceTest(Base):
    """P3: build bez zmeny registrov nenačítava registre ani stránky druhý raz."""

    def test_unchanged_registers_are_loaded_once(self):
        self.build()
        with mock.patch.object(build, "Records", wraps=records.Records) as recs, \
                mock.patch.object(build, "load_pages", wraps=build.load_pages) as pages:
            self.assertEqual(build.run(config.load(self.root)), [])
        self.assertEqual(recs.call_count, 1)
        self.assertEqual(pages.call_count, 1)

    def test_changed_registers_reload_for_views(self):
        self.put(TASKS, ROW % ("A1", "todo"))
        self.put(ARCHIVE, ROW % ("A0", "todo"))      # znovu otvorená v archíve: prehľad ju musí ukázať
        self.build()
        self.assertIn("| A0 |", read(self.path("wiki/views/tracker.md")))


HASH = ROW.replace("title: T", "title: 'PR #2'")
SCANNER = yaml.scanner.Scanner


class LazyArchiveTest(OrgBase):
    """Audit 0.1.10, B8: archív sa číta, len keď treba.

    Časy sa nemerajú (závisia od stroja): počíta sa, čo sa načítalo a koľkokrát bežal YAML scanner."""

    def setUp(self):
        super(LazyArchiveTest, self).setUp()
        self.put(TASKS, ROW % ("A1", "todo"))
        self.put(ARCHIVE, ROW % ("A7", "done"))
        self.make_org()
        self.build()

    def loaded(self, *args):
        """(kód, výstup, načítané archívy) príkazu."""
        seen = []
        real = records.Register.__init__

        def init(reg, name, path, relpath):
            seen.append(relpath)
            real(reg, name, path, relpath)
        with mock.patch.object(records.Register, "__init__", init):
            code, out = self.wiki(*args)
        return code, out, [rel for rel in seen if rel.startswith("wiki/archive/")]

    READERS = (["tasks"], ["tasks", "--open"], ["tasks", "--status", "done"], ["tasks", "--id", "A7"],
               ["tasks", "--owner", "it-tim"], ["questions"], ["questions", "--blocks", "A1"], ["find", "A7"],
               ["find", "A7", "--all"], ["agenda", "it-tim"])
    NEED_ARCHIVE = (["id", "A"], ["tasks", "--all"], ["check"], ["build"], ["questions", "--blocks", "A7"])

    def test_readers_do_not_load_the_archive(self):
        for args in self.READERS:
            code, out, archives = self.loaded(*args)
            self.assertEqual((code, archives), (0, []), (args, out))

    def test_commands_that_depend_on_the_archive_load_it(self):
        for args in self.NEED_ARCHIVE:
            code, out, archives = self.loaded(*args)
            self.assertEqual(code, 0, (args, out))
            self.assertIn(ARCHIVE, archives, args)

    def test_archive_is_loaded_once_and_not_again_for_views(self):
        self.put(TASKS, ROW % ("A1", "todo") + ROW % ("A2", "done"))
        self.assertEqual(self.loaded("build")[2].count(ARCHIVE), 1)
        self.assertEqual(self.loaded("check")[2].count(ARCHIVE), 1)

    def test_archive_error_is_not_hidden(self):
        for text in ("a: [\n", "- bez mapy\n"):
            self.put(ARCHIVE, text)
            self.assertEqual(self.wiki("tasks", "--open")[0], 0)
            for args, code in ((["check"], 1), (["build"], 2)):
                got, out = self.wiki(*args)
                self.assertEqual(got, code, (args, out))
                self.assertIn(ARCHIVE, out)
        self.put(ARCHIVE, "a: [\n")
        for args in (["id", "A"], ["tasks", "--all"]):
            code, out = self.wiki(*args)
            self.assertEqual(code, 2, (args, out))
            self.assertIn(ARCHIVE, out)

    def test_missing_id_points_to_the_archive(self):
        out = self.wiki("tasks", "--id", "A7")[1]
        self.assertIn("bez výsledku: A7 (neexistuje, je v archíve — skús --all", out)

    def test_records_archive_behaves_like_a_dict(self):
        recs = records.Records(config.load(self.root))
        with mock.patch.object(records, "Register", wraps=records.Register) as made:
            self.assertEqual(list(recs.archive), ["tasks", "questions"])
            self.assertEqual(len(recs.archive), 2)
            self.assertIn("tasks", recs.archive)
            self.assertNotIn("people", recs.archive)
            self.assertIsNone(recs.archive.get("people"))
            self.assertEqual(made.call_count, 0)
            self.assertIs(recs.archive["tasks"], recs.archive.get("tasks"))
            self.assertEqual([reg.relpath for reg in recs.archive.values()],
                             [ARCHIVE, "wiki/archive/questions.yaml"])
            self.assertEqual([name for name, _reg in recs.archive.items()], ["tasks", "questions"])
            self.assertEqual(made.call_count, 2)
        with self.assertRaises(KeyError):
            recs.archive["people"]
        self.assertEqual([it["id"] for it in recs.archive["tasks"].items], ["A7"])
        self.assertEqual(len(recs.all_registers()), 7)


class ScanOnceTest(Base):
    """Audit 0.1.10, B8: text registra sa skenuje najviac raz."""

    def scans(self, func):
        """Texty, nad ktorými sa spustil YAML scanner."""
        seen = []
        real = SCANNER.fetch_stream_start

        def start(scanner):
            seen.append(scanner.buffer.rstrip("\0"))
            real(scanner)
        with mock.patch.object(SCANNER, "fetch_stream_start", start):
            func()
        return seen

    def test_register_text_is_scanned_once(self):
        for text in ("# hlavička\n\n" + ROW % ("A1", "todo"), HASH % ("A1", "todo"),
                     ROW % ("A1", "todo") + "# komentár mimo\n", HASH.replace("'", "") % ("A1", "todo")):
            self.put(TASKS, text)
            seen = self.scans(lambda: records.Register("tasks", self.path(TASKS), TASKS))
            self.assertEqual(len(seen), 1, text)

    def test_unchanged_registers_are_scanned_once_in_check_and_build(self):
        self.put(TASKS, "# hlavička\n\n" + HASH % ("A1", "todo") + ROW % ("A2", "done"))
        self.build()
        with open(self.path(TASKS), encoding="utf-8") as handle:
            text = handle.read()
        for command in ("check", "build"):
            seen = self.scans(lambda: self.assertEqual(self.wiki(command)[0], 0))
            self.assertEqual(seen.count(text), 1, command)

    def test_page_header_without_hash_is_not_scanned_again(self):
        self.assertEqual(self.scans(lambda: records.cut_by_hash("title: a\nupdated: 2026-01-01\n")), [])


class RoundTripGuardTest(Base):
    """Audit 0.1.10, B8: kontrola vernosti kanonického zápisu ostáva, aj keď sa zhodný text nečíta druhý raz."""

    def register(self, text):
        self.put(TASKS, text)
        return records.Register("tasks", self.path(TASKS), TASKS)

    def test_unfaithful_text_is_refused(self):
        reg = self.register(ROW % ("A1", "todo") + ROW % ("A2", "todo"))
        text = reg.canonical()
        with mock.patch.object(records, "_emit_field", lambda name, value, kind, pad: ["%s%s: x" % (pad, name)]):
            with self.assertRaises(AssertionError):
                reg.canonical()
        reg = self.register(text)
        self.assertEqual(reg.canonical(), text)
        changed = [dict(reg.items[0], title="iná"), reg.items[1]]
        real = records._emit_field

        def lose_change(name, value, kind, pad):        # zápis zahodí zmenu a vyrobí text zhodný so súborom
            return real(name, "T" if name == "title" else value, kind, pad)
        with mock.patch.object(records, "_emit_field", lose_change):
            with self.assertRaises(AssertionError):
                reg.canonical(changed)

    def test_scalars_with_equal_hash_are_not_mixed_up(self):
        self.assertEqual([records._scalar(v) for v in (1, True, 1.0, "1", [1], ["1"], [True])],
                         ["1", "true", "1.0", "'1'", "[1]", "['1']", "[true]"])


def reference(text):
    """(riadky komentárov za hodnotou, vety o komentároch mimo hlavičky), spočítané nezávisle od `records`:
    vlastný sken a prechod znak po znaku. Kľúč, hodnotu a druh nálezu overuje `test_cut_details`."""
    lines = text.split("\n")
    first = 0
    while first < len(lines) and (lines[first].startswith("#") or not lines[first].strip()):
        first += 1
    tokens = list(yaml.scan(text, Loader=yaml.SafeLoader))
    spans = [(t.start_mark.index, t.end_mark.index) for t in tokens if isinstance(t, yaml.ScalarToken)]
    breaks = "\n\r\x85\u2028\u2029"
    cut, stray, offset = [], [], 0
    for token in tokens:        # komentár za `|` či `>` je súčasťou skalára
        if isinstance(token, yaml.ScalarToken) and token.style in ("|", ">"):
            start = end = token.start_mark.index
            while end < len(text) and text[end] not in breaks:
                end += 1
            if "#" in text[start:end]:
                cut.append(text[:start].count("\n") + 1)
    for number, line in enumerate(lines):
        for piece in re.split("[%s]" % breaks, line):
            for col, char in enumerate(piece):
                if char != "#" or (col and piece[col - 1] not in " \t"):
                    continue
                if any(start <= offset + col < end for start, end in spans):
                    continue
                if piece[:col].strip(" \t"):
                    cut.append(number + 1)
                elif number >= first and number not in stray:
                    stray.append(number)
                break
            offset += len(piece) + 1
    return sorted(cut), ["komentár mimo hlavičky súboru by sa pri zápise stratil: %s" % lines[n].strip()[:60]
                         for n in stray]


class SameFindingsTest(Base):
    """Audit 0.1.10, B8: jeden sken nájde to isté, čo nezávislý prechod textom."""

    PIECES = ["- id: A1\n", "  title: x\n", "  note: a # b\n", "  note: 'a # b'\n",
              "  note: \"a # b\\\n    c\" # d\n",
              "  note: |-\n    # x\n    y\n", "  note: | # z\n    x\n", "# hore\n", "  # dnu\n", "\n",
              "  links: [a#b, c] # e\n", "  title: #22 x\n", "  title: x\u2028# y\n", "# h\u2028x: 1\n", "\u00a0\n",
              "- id: A2\n",
              "  note: >\n    a\n    # b\n",
              "#\n", "  with:\n  - a # b\n", "\t# tab\n", "  note: a#b\n", "  note: a#b # c\n",
              "  title: x\x85  # y\n", "# h\x85# i\n",
              "---\n", "...\n"]

    def check_text(self, text):
        path = os.path.join(self.tmp, "r.yaml")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        reg = records.Register("tasks", path, TASKS)
        try:
            records.strict_load(reg.text)
        except yaml.YAMLError:
            return False
        cut, stray = reference(reg.text)
        self.assertEqual([found[0] for found in reg.cut], cut, repr(text))
        if reg.loaded:
            self.assertEqual([m for m in reg.fatal if m.startswith("komentár mimo")], stray, repr(text))
        return reg.loaded

    def test_cut_details(self):
        for line, expected in (
                ('links: ["x#y"] # dôležité', ("links", None, "comment")),
                ("links: [a#b, 'c # d'] # e", ("links", None, "comment")),
                ("note: a#b #c", ("note", "a#b", "cut")),
                ("note: 'a # b' # c", ("note", None, "comment")),
                ("note: #22 x", ("note", None, "empty")),
                ("note: | # z\n    a # b", ("note", None, "comment")),
                ("note: https://x.sk/#a", None), ("note: 'a # b'", None)):
            self.put(TASKS, "# hlavička #1\n- id: A1\n  %s\n" % line)
            reg = records.Register("tasks", self.path(TASKS), TASKS)
            self.assertEqual(reg.cut, [(3,) + expected] if expected else [], line)

    def test_handcrafted(self):
        for text in ("", "#\n", "# a\n# b\n", "# a\u2028- id: A1 # x\n", "# a\n\n- id: A1\n  title: 'x'\n",
                     "[]\n# koniec\n",
                     "- id: A1\n  title: a#b\n", "- id: A1\n  note: |\n    a\n# von\n", "\u00a0\n# a\n",
                     "# a\n - id: A1 #\n"):
            self.check_text(text)

    def test_random(self):
        rnd = random.Random(8)
        loaded = sum(self.check_text("".join(rnd.choice(self.PIECES) for _ in range(rnd.randint(1, 8))))
                     for _ in range(3000))
        self.assertGreater(loaded, 200)


if __name__ == "__main__":
    unittest.main()
