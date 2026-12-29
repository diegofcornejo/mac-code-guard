"""Listas inventadas y herramientas en memoria; no se invoca ningún programa."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

from guest.packages import Entry, Scan, inventory
from protocol import Run

MANIFEST = b'{"scripts":{"install":"dato"},"dependencies":{"uno":"1.0.0"}}'


def result(path, ecosystem="npm"):
    first = Entry(ecosystem, "uno", "1.0.0", True, "registry", path, ())
    other = Entry(ecosystem, "dos", "2.0.0", False, "registry", path, ("install",))
    return Scan(path, (first, other), (("uno", "1.0.0", True), ("dos", "2.0.0", False)), True)


class Fake:
    cancelled = False
    verified = True
    equivalent = True

    def __init__(self):
        self.files = {"package.json": MANIFEST}
        self.scans = {}
        self.calls = []
        self.run = Run("fake", time.monotonic() + 60, {}, lambda: self.cancelled)

    def paths(self, root, run):
        return tuple(self.files)

    def manifest(self, root, path, run):
        return self.files[path]

    def pinned(self, program, version, run):
        self.calls.append(("pin", program, version))
        return self.verified if program != "osv-scanner" else True

    def scan(self, root, path, run):
        self.calls.append(("scan", path))
        return self.scans[path]

    def resolve_copy(self, manager, data, run):
        self.calls.append(("copy", manager, data))
        return self.scans.get("package.json", result("package.json"))._replace(complete=self.equivalent)

    def check(self):
        return inventory("tree", self, self.run)


class Packages(unittest.TestCase):
    def test_transitive_without_lock(self):
        tools = Fake()
        found = tools.check()
        self.assertFalse(found.missing)
        self.assertEqual(found.entries, result("package.json").entries)
        self.assertEqual(tools.calls[-1], ("copy", "npm", {"dependencies": {"uno": "1.0.0"}}))
        self.assertEqual(tools.files, {"package.json": MANIFEST})

    def test_usual_metadata_does_not_block(self):
        """Los metadatos normales de un package.json real (autor, motores, herramientas) no impiden resolver."""
        tools = Fake()
        tools.files["package.json"] = (
            b'{"name":"is-number","version":"7.0.0","author":"Alguien","engines":{"node":">=0.12"},'
            b'"keywords":["numero"],"homepage":"https://ejemplo.example","eslintConfig":{},'
            b'"dependencies":{"uno":"1.0.0"}}')
        found = tools.check()
        self.assertFalse(found.missing)
        self.assertEqual(tools.calls[-1], ("copy", "npm", {"dependencies": {"uno": "1.0.0"}}))

    def test_unsafe_config(self):
        for config in (".pnpmfile.cjs", ".yarnrc.yml", ".npmrc", "bunfig.toml", "pnpm-workspace.yaml"):
            tools = Fake()
            tools.files[config] = b"dato"
            self.assertTrue(tools.check().missing)
            self.assertFalse(any(call[0] == "copy" for call in tools.calls))
        tools = Fake()
        tools.files["package.json"] = b'{"packageManager":"pnpm@9.0.0"}'
        tools.verified = False
        self.assertTrue(tools.check().missing)
        self.assertEqual(tools.calls[-1], ("pin", "pnpm", "9.0.0"))

    def test_not_equivalent(self):
        for raw in (b'{"workspaces":[]}', b'{"dependencies":{"uno":"file:otro"}}',
                    b'{"packageManager":"otro@1.0.0"}', b'{"dependencies":{},"dependencies":{}}', b'{'):
            tools = Fake()
            tools.files["package.json"] = raw
            self.assertTrue(tools.check().missing)
            self.assertFalse(any(call[0] == "copy" for call in tools.calls))
        tools = Fake()
        tools.equivalent = False
        self.assertTrue(tools.check().missing)

    def test_lists(self):
        tools = Fake()
        tools.files.clear()
        for name, ecosystem in (("package-lock.json", "npm"), ("pnpm-lock.yaml", "npm"),
                                ("yarn.lock", "npm"), ("bun.lock", "npm"), ("uv.lock", "PyPI"),
                                ("go.sum", "Go"), ("Cargo.lock", "crates.io"), ("composer.lock", "Packagist"),
                                ("Gemfile.lock", "RubyGems"), ("gradle.lockfile", "Maven"),
                                ("packages.lock.json", "NuGet")):
            path = name + "/" + name
            tools.files[path] = b"lista"
            tools.scans[path] = result(path, ecosystem)
        found = tools.check()
        self.assertFalse(found.missing)
        self.assertCountEqual(found.entries, [e for scan in tools.scans.values() for e in scan.entries])

    def check_lists(self, manifest, paths):
        tools = Fake()
        tools.files["package.json"] = manifest
        for path in paths:
            tools.files[path] = b"lista"
            tools.scans[path] = result(path)
        found = tools.check()
        self.assertCountEqual(found.entries, [entry for path in paths for entry in result(path).entries])
        self.assertFalse(any(call[0] == "copy" for call in tools.calls))
        return found

    def test_compatible_manager(self):
        manifest = b'{"packageManager":"yarn@1.0.0","dependencies":{"uno":"1.0.0"}}'
        self.assertFalse(self.check_lists(manifest, ("yarn.lock",)).missing)

    def test_incompatible_manager(self):
        manifest = b'{"packageManager":"bun@1.0.0","dependencies":{"uno":"1.0.0"}}'
        self.assertTrue(self.check_lists(manifest, ("yarn.lock",)).missing)

    def test_conflicting_lists_without_manager(self):
        manifest = b'{"dependencies":{"uno":"1.0.0"}}'
        self.assertTrue(self.check_lists(manifest, ("yarn.lock", "package-lock.json")).missing)

    def test_incomplete(self):
        path = "yarn.lock"
        good = result(path)
        for scan in (None, good._replace(complete=False), good._replace(manifest="otro"),
                     good._replace(entries=good.entries[:1]), good._replace(entries=good.entries[:1] * 2),
                     good._replace(expected=None), good._replace(entries=good.entries * 10001,
                                                                expected=good.expected * 10001)):
            tools = Fake()
            tools.files = {path: b"lista", "otro/Cargo.lock": b"lista"}
            tools.scans = {path: scan, "otro/Cargo.lock": result("otro/Cargo.lock", "crates.io")}
            found = tools.check()
            self.assertTrue(found.missing)
            self.assertIn(tools.scans["otro/Cargo.lock"].entries[1], found.entries)

    def test_direct_missing(self):
        tools = Fake()
        good = result("package.json")
        tools.scans["package.json"] = good._replace(entries=(), expected=())
        self.assertTrue(tools.check().missing)

    def test_unknown_and_cancelled(self):
        tools = Fake()
        tools.files["otro.lock"] = b"dato"
        self.assertTrue(tools.check().missing)
        for cancelled in (True, False):
            tools = Fake()
            tools.cancelled = cancelled
            if not cancelled:
                tools.run.deadline = 0
            self.assertTrue(tools.check().missing)
            self.assertFalse(tools.calls)

    def test_uncovered_manifest(self):
        for path in ("Cargo.toml", "pyproject.toml", "sub/package.json", "sub/uno.csproj"):
            tools = Fake()
            tools.files[path] = MANIFEST
            self.assertTrue(tools.check().missing)

    def test_locked_direct_missing(self):
        tools = Fake()
        path = "package-lock.json"
        tools.files[path] = b"lista"
        tools.scans[path] = Scan(path, (), (), True)
        self.assertTrue(tools.check().missing)

    def test_unverified_scanner(self):
        tools = Fake()
        tools.pinned = lambda *args: False
        self.assertTrue(tools.check().missing)
        self.assertFalse(tools.calls)

    def test_nested_manager(self):
        tools = Fake()
        path = "sub/package.json"
        tools.files = {path: b'{"packageManager":"yarn@4.0.0","dependencies":{"uno":"^1.0.0"}}'}
        found = tools.check()
        self.assertFalse(found.missing)
        self.assertEqual(found.entries, result(path).entries)
        self.assertIn(("pin", "yarn", "4.0.0"), tools.calls)
