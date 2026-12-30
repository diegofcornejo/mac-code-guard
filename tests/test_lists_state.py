"""Pruebas de src/lib/lists_state.py: qué listas nuevas hay y qué se guarda de la última búsqueda.

Todo pasa en carpetas temporales, con una raíz de mac-code-guard inventada. La red es simulada con
`list_update.download`.
"""
import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/lib")]

import lists_state  # noqa: E402
import lists_store  # noqa: E402
import list_update  # noqa: E402
from lists_store import LISTS  # noqa: E402

PROGRAM = ROOT / "src/lib/lists_state.py"
REPO_DATA = ROOT / "src/repos/data"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
DATES = dict.fromkeys(LISTS, "2026-12-29")
API = "https://api.github.com/repos/diegofcornejo/mac-code-guard/commits/main"
EMPTY = {"checked": None, "commit": "", "available": {}, "error": None}


def grown(name, line=b"nuevo.example\n"):
    """La lista del repositorio con una entrada más."""
    return (REPO_DATA / name).read_bytes() + line


def write_lists(folder, changes=None):
    """Las cinco listas en `folder`; `changes` trae las que son distintas de las del repositorio."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in LISTS:
        raw = (REPO_DATA / name).read_bytes()
        if changes and name in changes:
            raw = changes[name]
        (folder / name).write_bytes(raw)
    return folder


def raw_url(name, commit=COMMIT):
    return f"https://raw.githubusercontent.com/diegofcornejo/mac-code-guard/{commit}/src/repos/data/{name}"


class Probe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.data = self.base / "data"
        self.data.mkdir()
        self.root = self.base / "root"
        self.candidate = write_lists(self.base / "candidatas")
        self.manifest = self.base / "lists.json"
        self.save_manifest(self.candidate)

    def save_manifest(self, folder, entries=None, dates=DATES):
        document = lists_store.manifest(str(folder), dates)
        for name, found in (entries or {}).items():
            document["lists"][name].update(found)
        self.manifest.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", "utf-8")
        return document

    def install(self, changes=None):
        """Las listas de fábrica de la raíz instalada."""
        return write_lists(self.root / "repos/data", changes)

    def apply(self, changes):
        """Las listas que la persona ya actualizó, en etc/lists."""
        return write_lists(self.root / "etc/lists", changes)

    def check(self, commit=COMMIT):
        return lists_state.check(str(self.data), str(self.manifest), str(self.root), commit)

    def saved(self):
        path = self.data / "lists-check.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else None


class CheckTest(Probe):
    def test_equal_lists_leave_nothing_available(self):
        self.install()
        state = self.check()
        self.assertEqual(state["commit"], COMMIT)
        self.assertEqual(state["available"], {})
        self.assertIsNone(state["error"])
        self.assertIsNotNone(datetime.datetime.fromisoformat(state["checked"]).tzinfo)
        self.assertEqual(self.saved(), state)
        self.assertEqual(sorted(state), ["available", "checked", "commit", "error"])

    def test_the_available_list_says_what_will_come(self):
        self.install()
        new = write_lists(self.base / "nuevas", {"known.txt": grown("known.txt")})
        self.save_manifest(new)
        state = self.check()
        entry = json.loads(self.manifest.read_text("utf-8"))["lists"]["known.txt"]
        self.assertEqual(state["available"], {"known.txt": entry})
        info = state["available"]["known.txt"]
        self.assertEqual(set(info), {"sha256", "count", "date", "version"})
        self.assertEqual(info["sha256"], hashlib.sha256(grown("known.txt")).hexdigest())
        self.assertEqual(info["count"], lists_store.validate("known.txt", grown("known.txt"))["count"])
        self.assertIsNone(info["version"])
        self.assertIsNone(state["error"])

    def test_the_version_of_the_source_comes_with_the_list(self):
        self.install()
        new = write_lists(self.base / "nuevas", {"suffixes.txt": grown("suffixes.txt", b"nuevo\n")})
        self.save_manifest(new)
        info = self.check()["available"]["suffixes.txt"]
        self.assertEqual(info, json.loads(self.manifest.read_text("utf-8"))["lists"]["suffixes.txt"])
        self.assertRegex(info["version"], r"^\d{4}-\d\d-\d\d_")

    def test_a_list_updated_in_etc_lists_is_not_available(self):
        self.install()
        new = write_lists(self.base / "nuevas", {"known.txt": grown("known.txt")})
        self.save_manifest(new)
        self.apply({"known.txt": grown("known.txt")})
        self.assertEqual(self.check()["available"], {})

    def test_a_damaged_or_missing_list_is_available_again(self):
        self.install({"known.txt": b"esto no es una lista\n"})
        (self.root / "repos/data/pass_through.txt").unlink()
        state = self.check()
        self.assertEqual(sorted(state["available"]), ["known.txt", "pass_through.txt"])
        self.assertIsNone(state["error"])

    # Una lista que en etc/lists no es un archivo normal se ignora: vale la de fábrica, que es la misma de antes.
    def test_an_overlay_entry_that_is_not_a_file_falls_back_to_the_factory_list(self):
        self.install()
        (self.root / "etc/lists").mkdir(parents=True)
        os.symlink("/etc/passwd", self.root / "etc/lists/shared_hosting.txt")
        (self.root / "etc/lists/suffixes.txt").mkdir()
        state = self.check()
        self.assertEqual(state["available"], {})
        self.assertIsNone(state["error"])

    def test_a_list_that_cannot_be_read_does_not_break_the_check(self):
        self.install()
        (self.root / "repos/data/rdap.txt").unlink()
        os.symlink("/etc/passwd", self.root / "repos/data/rdap.txt")
        (self.root / "repos/data/suffixes.txt").unlink()
        (self.root / "repos/data/suffixes.txt").mkdir()
        state = self.check()
        self.assertEqual(sorted(state["available"]), ["rdap.txt", "suffixes.txt"])
        self.assertIsNone(state["error"])

    def test_a_root_without_lists_makes_every_list_available(self):
        self.root.mkdir()
        self.assertEqual(sorted(self.check()["available"]), sorted(LISTS))

    def test_a_failure_keeps_what_was_known(self):
        self.install()
        new = write_lists(self.base / "nuevas", {"known.txt": grown("known.txt")})
        self.save_manifest(new)
        good = self.check()
        state = lists_state.failed(str(self.data), "read")
        self.assertEqual(state, {**good, "error": lists_state.REASONS["read"]})
        self.assertEqual(self.saved(), state)

    def test_a_reason_that_is_not_a_key_is_left_in_one_line(self):
        self.install()
        state = lists_state.failed(str(self.data), "El manifiesto de listas\nno se entiende.\x1b[2J")
        self.assertEqual(state["error"], "El manifiesto de listas no se entiende. [2J")
        self.assertIsNone(state["checked"])
        self.assertEqual(state["available"], {})
        self.assertEqual(lists_state.failed(str(self.data), "")["error"], lists_state.REASONS["other"])

    def test_a_damaged_state_counts_as_empty(self):
        path = self.data / "lists-check.json"
        for raw in (b"", b"{", b"[1, 2]", b"null", b"{}", b"\xff\xfe"):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                self.assertEqual(lists_state.load(str(self.data)), EMPTY)
                self.assertEqual(lists_state.load(str(self.base / "no-existe")), EMPTY)

    def test_only_well_formed_parts_of_the_state_are_used(self):
        lists = json.loads(self.manifest.read_text("utf-8"))["lists"]
        (self.data / "lists-check.json").write_text(json.dumps({
            "checked": "ayer", "commit": "nada", "error": "  ",
            "available": {
                "known.txt": lists["known.txt"],
                "suffixes.txt": {**lists["suffixes.txt"], "count": 0},
                "otra.txt": lists["known.txt"],
                "rdap.txt": "x",
            },
        }), "utf-8")
        state = lists_state.load(str(self.data))
        self.assertIsNone(state["checked"])
        self.assertEqual(state["commit"], "")
        self.assertIsNone(state["error"])
        self.assertEqual(state["available"], {"known.txt": lists["known.txt"]})

    def test_a_manifest_that_does_not_work_is_an_error(self):
        self.install()
        self.check()
        before = (self.data / "lists-check.json").read_text("utf-8")
        document = json.loads(self.manifest.read_text("utf-8"))
        cases = {
            "roto": b"{ esto no es json",
            "sin una lista": json.dumps({**document, "lists": {
                name: entry for name, entry in document["lists"].items() if name != "known.txt"}}).encode(),
            "otra version": json.dumps({**document, "version": 2}).encode(),
            "una lista que no existe": json.dumps({**document, "lists": {
                **document["lists"], "otra.txt": document["lists"]["known.txt"]}}).encode(),
        }
        for said, raw in cases.items():
            with self.subTest(said=said):
                self.manifest.write_bytes(raw)
                with self.assertRaises(ValueError) as caught:
                    self.check()
                self.assertIn("manifiesto de listas", str(caught.exception).lower())
                self.assertEqual((self.data / "lists-check.json").read_text("utf-8"), before)

    def test_a_missing_or_huge_manifest_is_an_error(self):
        self.install()
        real = self.manifest.read_bytes()
        self.manifest.unlink()
        with self.assertRaises(ValueError) as caught:
            self.check()
        self.assertEqual(str(caught.exception), lists_state.REASONS["read"])
        self.assertIsNone(self.saved())
        (self.base / "candidatas/lists.json").write_bytes(real)
        os.symlink(self.base / "candidatas/lists.json", self.manifest)
        with self.assertRaises(ValueError) as caught:
            self.check()
        self.assertEqual(str(caught.exception), lists_state.REASONS["read"])
        self.manifest.unlink()
        self.manifest.write_bytes(b" " * (70 * 1024) + real)
        with self.assertRaises(ValueError) as caught:
            self.check()
        self.assertEqual(str(caught.exception), lists_state.REASONS["read"])
        self.assertIsNone(self.saved())


class PrepareTest(Probe):
    def test_prepare_asks_only_for_the_lists_that_are_available(self):
        self.install()
        new = write_lists(self.base / "nuevas", {"known.txt": grown("known.txt")})
        document = self.save_manifest(new)
        manifest = self.manifest.read_bytes()
        state = self.check()
        self.assertEqual(sorted(state["available"]), ["known.txt"])

        answers = {API: json.dumps({"sha": COMMIT}).encode("utf-8"), raw_url("lists.json"): manifest,
                   raw_url("known.txt"): grown("known.txt")}
        calls = []

        def fake(url, body, timeout, limit, accept="*/*", same_server=False):
            calls.append(url)
            if url not in answers:
                raise list_update.NotFound()
            return answers[url]

        parent = self.base / "temporal"
        parent.mkdir()
        with mock.patch.object(list_update, "download", fake):
            result = list_update.prepare(list(state["available"]), data_dir=str(self.root / "repos/data"),
                                         overlay=str(self.root / "etc/lists"), parent=str(parent))
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(result["changed"], {"known.txt": {
            "before": lists_store.validate("known.txt", (self.root / "repos/data/known.txt").read_bytes())["count"],
            "after": document["lists"]["known.txt"]["count"],
        }})
        self.assertEqual(sorted(calls), sorted([API, raw_url("lists.json"), raw_url("known.txt")]))
        self.assertEqual((Path(result["stage"]) / "lists/known.txt").read_bytes(), grown("known.txt"))


class CommandLineTest(Probe):
    def setUp(self):
        super().setUp()
        self.install()
        new = write_lists(self.base / "nuevas", {"known.txt": grown("known.txt")})
        self.save_manifest(new)

    def run_cli(self, *arguments):
        return subprocess.run(["/usr/bin/python3", "-I", "-B", str(PROGRAM), *arguments], capture_output=True,
                              text=True, timeout=120)

    def test_check_saves_the_state_and_says_nothing(self):
        done = self.run_cli("check", str(self.data), str(self.manifest), str(self.root), COMMIT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "")
        state = self.saved()
        self.assertEqual(state["commit"], COMMIT)
        self.assertEqual(sorted(state["available"]), ["known.txt"])
        self.assertIsNone(state["error"])
        done = self.run_cli("check", str(self.data), str(self.manifest), str(self.root))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.saved()["commit"], "")

    def test_a_bad_manifest_says_why_in_one_line(self):
        self.manifest.write_text("{ roto", "utf-8")
        done = self.run_cli("check", str(self.data), str(self.manifest), str(self.root))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
        self.assertIn("manifiesto de listas", done.stderr)
        self.assertIsNone(self.saved())

    def test_failed_keeps_the_previous_search(self):
        self.run_cli("check", str(self.data), str(self.manifest), str(self.root), COMMIT)
        before = self.saved()
        done = self.run_cli("failed", str(self.data), "read")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertEqual(self.saved(), {**before, "error": lists_state.REASONS["read"]})

    def test_usage(self):
        for arguments in ((), ("nada",), ("check", "a", "b"), ("check", "a", "b", "c", "d", "e"),
                          ("check", "-x", "b", "c"), ("failed", "solo"), ("failed", "a", "-x")):
            with self.subTest(arguments=arguments):
                done = self.run_cli(*arguments)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("Uso: lists_state.py", done.stderr)


if __name__ == "__main__":
    unittest.main()
