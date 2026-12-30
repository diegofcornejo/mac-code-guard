"""Pruebas de src/lib/list_update.py: preparar las listas nuevas sin permisos y aplicarlas como root.

Sin red: `download` es simulado. Todo pasa en carpetas temporales y con una raíz de mac-code-guard inventada.
"""
import contextlib
import errno
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/lib")]

import lists_store  # noqa: E402
import list_update  # noqa: E402
from lists_store import LISTS  # noqa: E402

PROGRAM = ROOT / "src/lib/list_update.py"
DATA = ROOT / "src/repos/data"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
OLD_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"
DATES = dict.fromkeys(LISTS, "2026-12-29")
API = "https://api.github.com/repos/diegofcornejo/mac-code-guard/commits/main"


def raw_url(name, commit=COMMIT):
    return f"https://raw.githubusercontent.com/diegofcornejo/mac-code-guard/{commit}/src/repos/data/{name}"


def write_lists(folder, changes=None):
    """Las cinco listas en `folder`; `changes` trae las que son distintas de las del repositorio."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in LISTS:
        raw = (DATA / name).read_bytes()
        if changes and name in changes:
            raw = changes[name]
        (folder / name).write_bytes(raw)
    return folder


def manifest_bytes(folder, changes=None):
    """El manifiesto de las listas de `folder`, con los cambios que diga `changes` en sus entradas."""
    document = lists_store.manifest(str(folder), DATES)
    for name, found in (changes or {}).items():
        document["lists"][name].update(found)
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


class FakeDownload:
    """`download` sin red: solo responde las URLs que se prepararon."""

    def __init__(self, answers):
        self.answers = dict(answers)
        self.calls = []

    def __call__(self, url, body, timeout, limit, accept="*/*", same_server=False):
        self.calls.append(url)
        if body is not None:
            raise AssertionError("download no debe recibir un cuerpo")
        if url not in self.answers:
            raise list_update.NotFound()
        data = self.answers[url]
        if len(data) > limit:
            raise list_update.TooBig()
        return data


def answers(manifest, files=None, commit=COMMIT):
    found = {API: json.dumps({"sha": commit}).encode("utf-8"), raw_url("lists.json", commit): manifest}
    found.update((raw_url(name, commit), data) for name, data in (files or {}).items())
    return found


def snapshot(root):
    """Lo que hay en etc/lists y etc/lists.json, con sus permisos y bytes."""
    etc = Path(root) / "etc"
    found = {}
    lists = etc / "lists"
    if lists.is_symlink():
        found["lists"] = ("link", os.readlink(lists))
    elif lists.is_dir():
        found["lists"] = tuple(sorted((path.name, stat.S_IMODE(path.stat().st_mode), path.read_bytes())
                                      for path in lists.iterdir()))
    elif lists.exists():
        found["lists"] = ("other", lists.read_bytes())
    manifest = etc / "lists.json"
    if manifest.is_symlink():
        found["lists.json"] = ("link", os.readlink(manifest))
    elif manifest.is_file():
        found["lists.json"] = (stat.S_IMODE(manifest.stat().st_mode), manifest.read_bytes())
    elif manifest.exists():
        found["lists.json"] = ("other",)
    return found


class PrepareTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.parent = self.base / "temporal"
        self.parent.mkdir()
        self.old = write_lists(self.base / "nuevas_old")
        self.old_known = (self.old / "known.txt").read_bytes()
        self.new_known = self.old_known + b"nuevo.example\n"
        self.new = write_lists(self.base / "nuevas_new", {"known.txt": self.new_known})
        self.manifest = manifest_bytes(self.new)
        self.known_manifest = manifest_bytes(self.new)
        self.root = self.base / "root"
        write_lists(self.root / "repos/data")
        self.before_count = lists_store.validate("known.txt", self.old_known)["count"]
        self.after_count = lists_store.validate("known.txt", self.new_known)["count"]

    def prepare(self, names, table, **options):
        fake = FakeDownload(table)
        with mock.patch.object(list_update, "download", fake):
            result = list_update.prepare(names, data_dir=str(self.root / "repos/data"),
                                         overlay=str(self.root / "etc/lists"), parent=str(self.parent), **options)
        return result, fake

    def test_prepare_downloads_validates_and_keeps_a_stage(self):
        result, fake = self.prepare(["known.txt"], answers(self.manifest, {"known.txt": self.new_known}))
        self.assertTrue(result["ok"], result)
        self.assertEqual(set(result), {"ok", "stage", "changed", "message"})
        self.assertEqual(result["changed"], {"known.txt": {"before": self.before_count, "after": self.after_count}})
        self.assertIn("known.txt", result["message"])
        stage = Path(result["stage"])
        self.assertTrue(stage.is_dir(), stage)
        self.assertEqual((stage / "lists/known.txt").read_bytes(), self.new_known)
        saved = json.loads((stage / "lists.json").read_text("utf-8"))
        self.assertEqual(saved["commit"], COMMIT)
        self.assertEqual(saved["selected"], ["known.txt"])
        self.assertEqual(saved["lists"], json.loads(self.manifest)["lists"])
        self.assertIsNone(lists_store.manifest_errors(saved))
        self.assertEqual(fake.calls, [API, raw_url("lists.json"), raw_url("known.txt")])

    def test_prepare_without_names_looks_at_all_five_and_only_downloads_what_changed(self):
        result, fake = self.prepare(None, answers(self.manifest, {"known.txt": self.new_known}))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["changed"], {"known.txt": {"before": self.before_count, "after": self.after_count}})
        self.assertEqual(fake.calls, [API, raw_url("lists.json"), raw_url("known.txt")])

    def test_prepare_without_changes_does_not_need_a_stage(self):
        old_manifest = manifest_bytes(self.old)
        result, fake = self.prepare(None, answers(old_manifest, {}))
        self.assertEqual(result, {"ok": True, "stage": "", "changed": {}, "message": "No hay listas nuevas."})
        self.assertEqual(fake.calls, [API, raw_url("lists.json")])
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_a_list_that_does_not_validate_does_not_leave_a_stage(self):
        bad = b"malo.com\nno vale!\n"
        manifest = manifest_bytes(self.new, {"known.txt": {"sha256": hashlib.sha256(bad).hexdigest(), "count": 1}})
        result, _ = self.prepare(["known.txt"], answers(manifest, {"known.txt": bad}))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertIn("no se entiende", result["message"])
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_a_file_that_does_not_match_the_manifest_does_not_leave_a_stage(self):
        other = self.new_known + b"otro.example\n"
        result, _ = self.prepare(["known.txt"], answers(self.manifest, {"known.txt": other}))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertIn("no coincide", result["message"])
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_a_manifest_that_is_not_one_of_ours_is_refused(self):
        document = json.loads(self.manifest)
        document["lists"]["otra.txt"] = dict(document["lists"]["known.txt"])
        result, fake = self.prepare(["known.txt"], answers(json.dumps(document).encode("utf-8"), {}))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertIn("no es una de las cinco listas", result["message"])
        self.assertEqual(fake.calls, [API, raw_url("lists.json")])

    def test_a_name_outside_the_five_lists_is_refused_before_downloading(self):
        result, fake = self.prepare(["otra.txt"], answers(self.manifest, {}))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertIn("no es una de las cinco listas", result["message"])
        self.assertEqual(fake.calls, [])

    def test_a_network_error_is_explained(self):
        class Broken:
            calls = []

            def __call__(self, *args, **kwargs):
                raise OSError("sin red")

        with mock.patch.object(list_update, "download", Broken()):
            result = list_update.prepare(["known.txt"], data_dir=str(self.root / "repos/data"),
                                         overlay=str(self.root / "etc/lists"), parent=str(self.parent))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertTrue(result["message"])
        self.assertNotIn("Traceback", result["message"])
        self.assertIn("No se pudieron consultar las listas nuevas: no hay conexión", result["message"])
        self.assertNotIn("OSError", result["message"])

    def test_a_timeout_is_explained_without_the_name_of_the_exception(self):
        class Slow:
            def __call__(self, *args, **kwargs):
                raise TimeoutError()

        with mock.patch.object(list_update, "download", Slow()):
            result = list_update.prepare(["known.txt"], data_dir=str(self.root / "repos/data"),
                                         overlay=str(self.root / "etc/lists"), parent=str(self.parent))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertIn("No se pudieron consultar las listas nuevas: la conexión tardó demasiado", result["message"])
        self.assertNotIn("TimeoutError", result["message"])

    def test_a_list_that_cannot_be_downloaded_is_explained_without_the_name_of_the_exception(self):
        class Failing(FakeDownload):
            def __call__(self, url, body, timeout, limit, accept="*/*", same_server=False):
                if url == raw_url("known.txt"):
                    raise OSError("sin red")
                return super().__call__(url, body, timeout, limit, accept=accept, same_server=same_server)

        fake = Failing(answers(self.manifest))
        with mock.patch.object(list_update, "download", fake):
            result = list_update.prepare(["known.txt"], data_dir=str(self.root / "repos/data"),
                                         overlay=str(self.root / "etc/lists"), parent=str(self.parent))
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["changed"]), ("", {}))
        self.assertIn("No se pudo bajar una lista: no hay conexión", result["message"])
        self.assertNotIn("OSError", result["message"])
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_a_damaged_installed_list_is_replaced(self):
        overlay = self.root / "etc/lists"
        overlay.mkdir(parents=True)
        (overlay / "known.txt").write_bytes(b"no vale!\n")
        result, _ = self.prepare(["known.txt"], answers(self.manifest, {"known.txt": self.new_known}))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["changed"], {"known.txt": {"before": 0, "after": self.after_count}})


class ApplyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.parent = self.base / "temporal"
        self.parent.mkdir()
        self.root = self.base / "root"
        self.root.mkdir()
        self.old = write_lists(self.base / "old")
        self.old_known = (self.old / "known.txt").read_bytes()
        self.new_known = self.old_known + b"nuevo.example\n"
        self.new = write_lists(self.base / "new", {"known.txt": self.new_known})
        self.manifest = manifest_bytes(self.new)

    def make_stage(self, names=None, files=None, manifest=None, commit=COMMIT):
        names = list(names or ["known.txt"])
        table = answers(manifest if manifest is not None else self.manifest, files, commit)
        fake = FakeDownload(table)
        with mock.patch.object(list_update, "download", fake):
            result = list_update.prepare(names, data_dir=str(self.old), overlay=str(self.base / "nada"),
                                         parent=str(self.parent))
        self.assertTrue(result["ok"], result)
        return Path(result["stage"])

    def run_apply(self, stage, root=None):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = list_update.apply(str(stage), str(root or self.root))
        return code, said.getvalue()

    def old_root(self, entries):
        etc = self.root / "etc"
        lists = etc / "lists"
        lists.mkdir(parents=True, exist_ok=True)
        document = {"version": 1, "updated": "2026-01-01T10:00:00-03:00", "lists": {}}
        for name, (raw, when) in entries.items():
            (lists / name).write_bytes(raw)
            info = lists_store.validate(name, raw)
            document["lists"][name] = {"sha256": info["sha256"], "count": info["count"], "date": when,
                                       "version": info["version"], "commit": OLD_COMMIT}
        (etc / "lists.json").write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", "utf-8")
        return document

    def test_apply_writes_the_list_and_the_manifest(self):
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 0, said)
        self.assertIn("known.txt", said)
        self.assertNotIn("Traceback", said)
        etc = self.root / "etc"
        self.assertEqual((etc / "lists/known.txt").read_bytes(), self.new_known)
        self.assertEqual(stat.S_IMODE((etc / "lists").stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((etc / "lists/known.txt").stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE((etc / "lists.json").stat().st_mode), 0o644)
        saved = json.loads((etc / "lists.json").read_text("utf-8"))
        self.assertEqual(saved["version"], 1)
        self.assertEqual(list(saved["lists"]), ["known.txt"])
        entry = saved["lists"]["known.txt"]
        info = lists_store.validate("known.txt", self.new_known)
        self.assertEqual(entry["sha256"], info["sha256"])
        self.assertEqual(entry["count"], info["count"])
        self.assertEqual(entry["commit"], COMMIT)
        self.assertIsNone(entry["version"])
        when = datetime.fromisoformat(entry["date"])
        self.assertIsNotNone(when.tzinfo)
        self.assertLess(abs(datetime.now().astimezone() - when), timedelta(minutes=2))
        self.assertEqual(saved["updated"], entry["date"])
        for leftover in ("lists.new", "lists.old", "lists.json.new"):
            self.assertFalse((etc / leftover).exists() or (etc / leftover).is_symlink(), leftover)

    def test_apply_changes_only_the_list_chosen_and_keeps_the_dates_of_the_others(self):
        pass_through = (self.old / "pass_through.txt").read_bytes()
        before = self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00"),
                                "pass_through.txt": (pass_through, "2025-12-20T08:30:00-03:00")})
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 0, said)
        etc = self.root / "etc"
        self.assertEqual((etc / "lists/known.txt").read_bytes(), self.new_known)
        self.assertEqual((etc / "lists/pass_through.txt").read_bytes(), pass_through)
        saved = json.loads((etc / "lists.json").read_text("utf-8"))
        self.assertEqual(list(saved["lists"]), ["known.txt", "pass_through.txt"])
        self.assertEqual(saved["lists"]["pass_through.txt"], before["lists"]["pass_through.txt"])
        self.assertEqual(saved["lists"]["known.txt"]["commit"], COMMIT)
        self.assertNotEqual(saved["lists"]["known.txt"]["date"], before["lists"]["known.txt"]["date"])
        self.assertEqual(saved["updated"], saved["lists"]["known.txt"]["date"])
        self.assertEqual(saved["lists"]["pass_through.txt"]["date"], "2025-12-20T08:30:00-03:00")

    def test_a_corrupt_manifest_is_rebuilt_from_the_lists(self):
        pass_through = (self.old / "pass_through.txt").read_bytes()
        for corrupt in (b"{ esto no es json\n", b"\xff\xfe", b"[]\n", b'{"version": 1, "lists": []}\n'):
            with self.subTest(corrupt=corrupt):
                shutil.rmtree(self.root, ignore_errors=True)
                self.root.mkdir()
                self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00"),
                               "pass_through.txt": (pass_through, "2025-12-20T08:30:00-03:00")})
                etc = self.root / "etc"
                (etc / "lists.json").write_bytes(corrupt)
                path = etc / "lists/pass_through.txt"
                when = 1767323045.0  # 2026-01-02 UTC
                os.utime(path, (when, when))
                expected = datetime.fromtimestamp(path.stat().st_mtime).astimezone().replace(
                    microsecond=0).isoformat()
                stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
                code, said = self.run_apply(stage)
                self.assertEqual(code, 0, said)
                saved = json.loads((etc / "lists.json").read_text("utf-8"))
                self.assertEqual(list(saved["lists"]), ["known.txt", "pass_through.txt"])
                entry = saved["lists"]["pass_through.txt"]
                info = lists_store.validate("pass_through.txt", pass_through)
                self.assertEqual(entry["date"], expected)
                self.assertEqual((entry["sha256"], entry["count"], entry["version"]), (info["sha256"], info["count"], None))
                self.assertEqual(entry["commit"], "")
                self.assertEqual((etc / "lists/pass_through.txt").read_bytes(), pass_through)
                self.assertEqual(saved["lists"]["known.txt"]["date"], saved["updated"])

    def test_an_unknown_name_in_the_manifest_is_ignored_and_the_siblings_are_kept(self):
        pass_through = (self.old / "pass_through.txt").read_bytes()
        before = self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00"),
                                "pass_through.txt": (pass_through, "2025-12-20T08:30:00-03:00")})
        etc = self.root / "etc"
        document = json.loads((etc / "lists.json").read_text("utf-8"))
        document["lists"]["otra.txt"] = dict(before["lists"]["known.txt"])
        (etc / "lists.json").write_text(json.dumps(document), "utf-8")
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 0, said)
        saved = json.loads((etc / "lists.json").read_text("utf-8"))
        self.assertEqual(list(saved["lists"]), ["known.txt", "pass_through.txt"])
        self.assertEqual(saved["lists"]["pass_through.txt"], before["lists"]["pass_through.txt"])
        self.assertNotIn("otra.txt", saved["lists"])

    def test_a_manifest_of_another_version_is_rebuilt_from_the_lists(self):
        pass_through = (self.old / "pass_through.txt").read_bytes()
        self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00"),
                       "pass_through.txt": (pass_through, "2025-12-20T08:30:00-03:00")})
        etc = self.root / "etc"
        document = json.loads((etc / "lists.json").read_text("utf-8"))
        document["version"] = 2
        (etc / "lists.json").write_text(json.dumps(document), "utf-8")
        path = etc / "lists/pass_through.txt"
        when = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc).timestamp()
        os.utime(path, (when, when))
        expected = datetime.fromtimestamp(path.stat().st_mtime).astimezone().replace(microsecond=0).isoformat()
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 0, said)
        saved = json.loads((etc / "lists.json").read_text("utf-8"))
        self.assertEqual(saved["version"], 1)
        self.assertEqual(list(saved["lists"]), ["known.txt", "pass_through.txt"])
        entry = saved["lists"]["pass_through.txt"]
        self.assertEqual(entry["date"], expected)
        self.assertNotEqual(entry["date"], "2025-12-20T08:30:00-03:00")
        self.assertEqual(entry["commit"], "")

    def test_a_link_in_place_of_the_manifest_is_refused(self):
        self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00")})
        etc = self.root / "etc"
        other = self.base / "otro.json"
        other.write_bytes((etc / "lists.json").read_bytes())
        (etc / "lists.json").unlink()
        (etc / "lists.json").symlink_to(other)
        before = (etc / "lists/known.txt").read_bytes()
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 1, said)
        self.assertEqual((etc / "lists/known.txt").read_bytes(), before)
        self.assertTrue((etc / "lists.json").is_symlink())

    def test_a_bad_stage_changes_nothing(self):
        def copied():
            target = self.base / f"copia-{len(list(self.base.glob('copia-*')))}"
            shutil.copytree(self.make_stage(["known.txt"], {"known.txt": self.new_known}), target, symlinks=True)
            return target

        def extra(stage):
            (stage / "lists/otra.txt").write_bytes(self.new_known)

        def outside(stage):
            document = json.loads((stage / "lists.json").read_text("utf-8"))
            document["selected"] = ["otra.txt"]
            (stage / "lists.json").write_text(json.dumps(document), "utf-8")

        def link(stage):
            (stage / "lists/known.txt").unlink()
            (stage / "lists/known.txt").symlink_to(stage / "lists.json")

        def invalid(stage):
            bad = b"malo.com\nno vale!\n"
            (stage / "lists/known.txt").write_bytes(bad)
            document = json.loads((stage / "lists.json").read_text("utf-8"))
            document["lists"]["known.txt"].update(sha256=hashlib.sha256(bad).hexdigest(), count=1)
            (stage / "lists.json").write_text(json.dumps(document), "utf-8")

        def missing(stage):
            (stage / "lists/known.txt").unlink()

        def mismatch(stage):
            (stage / "lists/known.txt").write_bytes(self.new_known + b"otro.example\n")

        cases = {"extra": extra, "outside": outside, "link": link, "invalid": invalid, "missing": missing,
                 "mismatch": mismatch}
        for name, change in cases.items():
            with self.subTest(case=name):
                shutil.rmtree(self.root, ignore_errors=True)
                self.root.mkdir()
                self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00")})
                before = snapshot(self.root)
                stage = copied()
                change(stage)
                code, said = self.run_apply(stage)
                self.assertEqual(code, 1, said)
                self.assertTrue(said.strip())
                self.assertNotIn("Traceback", said)
                self.assertEqual(snapshot(self.root), before)
                etc = self.root / "etc"
                for leftover in ("lists.new", "lists.old", "lists.json.new"):
                    self.assertFalse((etc / leftover).exists(), leftover)

    def test_a_link_where_the_lists_go_changes_nothing(self):
        target = self.base / "otro"
        target.mkdir()
        (target / "known.txt").write_bytes(self.old_known)
        etc = self.root / "etc"
        etc.mkdir()
        (etc / "lists").symlink_to(target)
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 1, said)
        self.assertEqual((target / "known.txt").read_bytes(), self.old_known)
        self.assertTrue((etc / "lists").is_symlink())
        self.assertFalse((etc / "lists.json").exists())

    def test_a_list_nobody_put_in_the_five_is_refused(self):
        self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00")})
        (self.root / "etc/lists/otra.txt").write_bytes(b"malo.example\n")
        before = snapshot(self.root)
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage)
        self.assertEqual(code, 1, said)
        self.assertEqual(snapshot(self.root), before)

    def test_a_denied_permission_changes_nothing(self):
        self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00")})
        etc = self.root / "etc"
        lock = etc / "own-list.lock"
        lock.write_bytes(b"")
        before = snapshot(self.root)
        original = stat.S_IMODE(etc.stat().st_mode)
        os.chmod(etc, 0o555)
        try:
            stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
            code, said = self.run_apply(stage)
        finally:
            os.chmod(etc, original)
        self.assertEqual(code, 3, said)
        self.assertIn("Todo quedó como estaba", said)
        self.assertEqual(snapshot(self.root), before)
        for leftover in ("lists.new", "lists.old", "lists.json.new"):
            self.assertFalse((etc / leftover).exists(), leftover)

    def test_if_the_last_change_fails_everything_goes_back(self):
        self.old_root({"known.txt": (self.old_known, "2026-01-01T10:00:00-03:00")})
        before = snapshot(self.root)
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        with mock.patch.object(list_update.os, "replace", side_effect=OSError(errno.EACCES, "no se puede")):
            code, said = self.run_apply(stage)
        self.assertEqual(code, 3, said)
        self.assertIn("Todo quedó como estaba", said)
        self.assertEqual(snapshot(self.root), before)
        etc = self.root / "etc"
        for leftover in ("lists.new", "lists.old", "lists.json.new"):
            self.assertFalse((etc / leftover).exists(), leftover)

    def test_a_missing_root_is_not_created(self):
        missing = self.base / "no-existe"
        stage = self.make_stage(["known.txt"], {"known.txt": self.new_known})
        code, said = self.run_apply(stage, missing)
        self.assertEqual(code, 1, said)
        self.assertFalse(missing.exists())


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.parent = self.base / "temporal"
        self.parent.mkdir()
        self.root = self.base / "root"
        self.root.mkdir()

    def run_cli(self, *arguments):
        return subprocess.run(["/usr/bin/python3", "-I", "-B", str(PROGRAM), *arguments], capture_output=True,
                              text=True, timeout=120)

    def test_usage_and_bad_arguments(self):
        for arguments in ((), ("nada",), ("apply", "solo-uno"), ("apply", "a", "b", "c")):
            with self.subTest(arguments=arguments):
                done = self.run_cli(*arguments)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("Uso:", done.stderr)

    def test_prepare_answers_goes_in_one_line_of_json(self):
        done = self.run_cli("prepare", "otra.txt")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(len(done.stdout.splitlines()), 1, done.stdout)
        result = json.loads(done.stdout)
        self.assertEqual(set(result), {"ok", "stage", "changed", "message"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "")
        self.assertIn("cinco listas", result["message"])

    def test_apply_says_what_it_did(self):
        old = write_lists(self.base / "old")
        old_known = (old / "known.txt").read_bytes()
        new_known = old_known + b"nuevo.example\n"
        new = write_lists(self.base / "new", {"known.txt": new_known})
        stage = self.base / "stage"
        stage.mkdir()
        (stage / "lists").mkdir()
        (stage / "lists/known.txt").write_bytes(new_known)
        (stage / "lists.json").write_text(json.dumps({
            "version": 1, "commit": COMMIT, "selected": ["known.txt"],
            "lists": json.loads(manifest_bytes(new))["lists"],
        }), "utf-8")
        done = self.run_cli("apply", str(stage), str(self.root))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("known.txt", done.stdout)
        self.assertEqual((self.root / "etc/lists/known.txt").read_bytes(), new_known)


if __name__ == "__main__":
    unittest.main()
