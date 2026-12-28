"""Imagen del sandbox, con archivos inertes y sin red. Rechaza antes de cargar y no sustituye una imagen válida."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

from image import BadImage, Image, prepare_image, verify_image

ARCH = "amd64"
OTHER = "arm64"
GUARD = "1.1.0"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(root: str, data: bytes) -> str:
    path = os.path.join(root, "archivo")
    with open(path, "wb") as f:
        f.write(data)
    return path


def manifest(guard: str = GUARD, images: dict = None, **extra) -> bytes:
    value = {"v": 1, "guard": guard, "images": {ARCH: digest(b"imagen correcta")} if images is None else images}
    value.update(extra)
    return json.dumps(value, sort_keys=True).encode()


class Log:
    def __init__(self):
        self.calls = []

    def report(self, done: int, total: int, used: int) -> None:
        self.calls.append((done, total, used))


class FakeSource:
    """Origen simulado: el manifiesto queda fijo, la descarga se puede corromper."""

    def __init__(self, root: str, guard: str = GUARD, data: dict = None):
        self.root = root
        self.guard = guard
        self.data = data if data is not None else {ARCH: b"imagen amd64"}
        self._manifest = json.dumps(
            {"v": 1, "guard": guard, "images": {a: digest(d) for a, d in self.data.items()}},
            sort_keys=True).encode()
        self.fetched = []
        self.cache_calls = []

    def manifest(self) -> bytes:
        return self._manifest

    def fetch(self, arch: str, progress) -> bytes:
        self.fetched.append(arch)
        data = self.data[arch]
        progress.report(0, len(data), 0)
        progress.report(len(data), len(data), len(data))
        return data

    def cache(self, version: str) -> str:
        self.cache_calls.append(version)
        return os.path.join(self.root, "cache", version)


class ImageChecks(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="imagen-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def test_verify_ok(self):
        data = b"imagen de prueba"
        path = write(self.root, data)
        image = verify_image(path, manifest(images={ARCH: digest(data)}), ARCH)
        self.assertEqual(image, Image(ARCH, GUARD, digest(data)))

    def test_wrong_image(self):
        good = b"imagen correcta"
        path = write(self.root, b"imagen corregida")  # un byte distinto
        # byte cambiado
        with self.assertRaises(BadImage):
            verify_image(path, manifest(images={ARCH: digest(good)}), ARCH)
        # arquitectura equivocada
        path = write(self.root, good)
        with self.assertRaises(BadImage):
            verify_image(path, manifest(images={ARCH: digest(good)}), OTHER)
        with self.assertRaises(BadImage):
            verify_image(path, manifest(images={}), ARCH)
        # versión sin fijar
        for guard in ("", "latest", "1.1", ">=1.0.0", "1.1.0-beta", "v1.1.0", "1.1.0 "):
            with self.assertRaises(BadImage):
                verify_image(path, manifest(guard=guard, images={ARCH: digest(good)}), ARCH)
        # manifiesto de datos de usuario
        for bad in (b"hola", b"[]", b"{}", b"null", b"12",
                    b'{"guard": "1.1.0", "images": {}}',
                    b'{"v": 1, "guard": "1.1.0", "images": {}, "extra": 1}',
                    b'{"v": 2, "guard": "1.1.0", "images": {"amd64": "%s"}}' % digest(good).encode(),
                    b'{"v": true, "guard": "1.1.0", "images": {}}',
                    b'{"v": 1, "guard": 123, "images": {}}',
                    b'{"v": 1, "guard": "1.1.0", "images": ["amd64"]}',
                    b'{"v": 1, "guard": "1.1.0", "images": {"amd64": "corto"}}',
                    b'{"v": 1, "guard": "1.1.0", "images": {"amd64": "Z" * 64}}',
                    b'{"v": 1, "guard": "1.1.0", "images": {"amd64": "%s", "amd64": "%s"}}' % (digest(good).encode(), digest(good).encode()),
                    b"x" * 70000):
            with self.assertRaises(BadImage):
                verify_image(path, bad, ARCH)

    def test_missing_archive(self):
        with self.assertRaises(BadImage):
            verify_image(os.path.join(self.root, "no-existe"), manifest(), ARCH)

    def test_lockfile_fields(self):
        good = b"imagen correcta"
        full = json.dumps({
            "v": 1, "guard": GUARD,
            "base": "debian:bookworm-slim@sha256:" + "a" * 64,
            "tools": {"node": {"version": "26.15.1", "sha256": {"amd64": "b" * 64}}},
            "images": {ARCH: digest(good)},
        }, sort_keys=True).encode()
        self.assertEqual(verify_image(write(self.root, good), full, ARCH), Image(ARCH, GUARD, digest(good)))
        # huella sin fijar: rechazo
        empty = full.replace(digest(good).encode(), b"")
        with self.assertRaises(BadImage):
            verify_image(write(self.root, good), empty, ARCH)

    def test_private_cache_per_version(self):
        one = FakeSource(self.root, guard="1.0.0", data={ARCH: b"imagen uno"})
        two = FakeSource(self.root, guard="1.1.0", data={ARCH: b"imagen dos"})
        prepare_image(one, ARCH, Log())
        prepare_image(two, ARCH, Log())
        self.assertEqual(one.cache_calls, ["1.0.0"])
        self.assertEqual(two.cache_calls, ["1.1.0"])
        first = os.path.join(self.root, "cache", "1.0.0", ARCH)
        second = os.path.join(self.root, "cache", "1.1.0", ARCH)
        self.assertTrue(os.path.isfile(first))
        self.assertTrue(os.path.isfile(second))
        self.assertNotEqual(Path(first).read_bytes(), Path(second).read_bytes())

    def test_atomic_write(self):
        prepare_image(FakeSource(self.root), ARCH, Log())
        directory = os.path.join(self.root, "cache", GUARD)
        self.assertEqual(os.listdir(directory), [ARCH])  # sin temporales
        self.assertEqual(Path(os.path.join(directory, ARCH)).read_bytes(), b"imagen amd64")

    def test_corruption_does_not_replace(self):
        source = FakeSource(self.root)
        prepare_image(source, ARCH, Log())
        cache = os.path.join(self.root, "cache", GUARD, ARCH)
        before = Path(cache).read_bytes()
        source.data[ARCH] = b"corrompida"  # la descarga cambia; la caché válida se reutiliza y no se pisa
        image = prepare_image(source, ARCH, Log())
        self.assertEqual(Path(cache).read_bytes(), before)
        self.assertEqual(image.fingerprint, digest(before))
        self.assertEqual(source.fetched, [ARCH])  # no se volvió a descargar

    def test_truncated_download(self):
        source = FakeSource(self.root)
        source.data[ARCH] = b"imagen"  # cortada; el manifiesto describe la imagen completa
        with self.assertRaises(BadImage):
            prepare_image(source, ARCH, Log())
        self.assertFalse(os.path.exists(os.path.join(self.root, "cache", GUARD, ARCH)))

    def test_corrupted_cache_recovers(self):
        source = FakeSource(self.root)
        prepare_image(source, ARCH, Log())
        cache = os.path.join(self.root, "cache", GUARD, ARCH)
        Path(cache).write_bytes(b"basura en el disco")  # la caché se corrompió
        image = prepare_image(source, ARCH, Log())
        self.assertEqual(image.fingerprint, digest(b"imagen amd64"))
        self.assertEqual(Path(cache).read_bytes(), b"imagen amd64")
        self.assertEqual(source.fetched, [ARCH, ARCH])  # bajó de nuevo y la reparó

    def test_cache_reused(self):
        source = FakeSource(self.root)
        prepare_image(source, ARCH, Log())
        prepare_image(source, ARCH, Log())
        self.assertEqual(source.fetched, [ARCH])  # la segunda vez no descarga

    def test_recipe_copies_reader_and_does_not_pin_git(self):
        # La receta y el manifiesto del sandbox real deben decir lo mismo: el lector trae todas sus
        # dependencias internas, y git no reclama una versión exacta que la receta no impone.
        sandbox = Path(__file__).resolve().parents[1] / "src/repos/sandbox"
        recipe = (sandbox / "Containerfile").read_text()
        lock = json.loads((sandbox / "image.lock").read_text())

        # Important 1: lockfiles.py (que importa el lector) se copia junto a specs.py.
        self.assertIn("COPY src/npm-guard/lockfiles.py /opt/mac-code-guard/src/npm-guard/lockfiles.py", recipe)

        # Important 2: git queda por serie bookworm y firma de Debian, sin pin de versión exacta.
        git = lock["tools"]["git"]
        self.assertIs(git["pinned"], False)
        self.assertNotIn("git=", recipe)  # la receta no fija git con apt pin


if __name__ == "__main__":
    unittest.main()
