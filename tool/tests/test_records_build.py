# -*- coding: utf-8 -*-
"""Audit WS-A: registre (kanonický zápis, komentáre, validácia, YAML), build (poradie zápisu,
prehľady) a util.write.

Spustenie: cd tool/tests && python3 -m unittest test_records_build -v
"""
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TOPIC_HEAD, WORK_HEAD, Base, read, yaml  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
