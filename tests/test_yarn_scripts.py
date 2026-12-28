"""Pruebas de yarn_scripts.py, yarn_installed.py y yarn_published.py, de src/npm-guard: qué scripts de instalación corren con
yarn 1, y desde dónde.

Sin red: el registro es un diccionario. Los paquetes son inertes: sus scripts solo escriben en la carpeta de la prueba. Aquí no
corre ningún yarn, así que cada proyecto se escribe como yarn 1.22.22 lo deja.
"""
import base64
import contextlib
import gzip
import hashlib
import io
import json
import os
import shutil
import signal
import stat
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path[:0] = [str(SOURCE / "npm-guard"), str(SOURCE / "lib")]

import yarn_installed  # noqa: E402
import yarn_published  # noqa: E402
import yarn_scripts  # noqa: E402
from project import sha512  # noqa: E402
from yarn_installed import Brought, with_scripts  # noqa: E402
from yarn_published import MARK, REGISTRY, NotPublished  # noqa: E402
from yarn_scripts import Result, is_published, run_allowed  # noqa: E402

INTEGRITY = "node_modules/.yarn-integrity"
MORE = "tiene un archivo que el registro no publica: "
OTHER = "tiene un archivo distinto del que publica el registro: "


def tgz(files, extra=()):
    """Como los de npm: todo adentro de package/. En `extra` van las entradas raras, con su contenido."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz", compresslevel=1) as tar:
        for name, content in files.items():
            info = tarfile.TarInfo("package/" + name)
            info.size, info.mode = len(content), 0o755 if content.startswith(b"#!") else 0o644
            tar.addfile(info, io.BytesIO(content))
        for info, content in extra:
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return out.getvalue()


def entry(name, kind=tarfile.REGTYPE, link="", content=b""):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, link
    return info, content


def is_running(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class ScriptsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.registry, self.asked = {}, []
        self.marks = self.home / "marcas"
        self.private = self.home / "privada"  # donde se hacen las carpetas temporales
        self.private.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.private))
        patch.start()
        self.addCleanup(patch.stop)
        self.new_project()
        self.node = self.program("bin/node", 'echo "$0"')  # como `node -p process.execPath`
        self.environment = {"HOME": str(self.home), "PATH": f"{self.home}/bin:/usr/bin:/bin"}

    def tearDown(self):
        self.assertEqual([], os.listdir(self.private), "quedó algo de lo que se descargó")

    def listen(self, number, handler=signal.default_int_handler):
        """Como en una Terminal: tests/run.zsh corre las pruebas aparte, y ahí Ctrl-C se ignora."""
        self.addCleanup(signal.signal, number, signal.signal(number, handler))

    def new_project(self, name="proyecto"):
        self.root = self.home / name
        self.root.mkdir()
        self.write("package.json", {"name": "p", "version": "1.0.0", "private": True})

    def write(self, name, content=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else (
            content if isinstance(content, str) else json.dumps(content, indent=2, ensure_ascii=False)).encode())
        return path

    def program(self, name, text):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{text}\n")
        path.chmod(0o755)
        return path

    # --- El registro ---

    def package(self, name="permitido", version="1.0.0", files=None, **manifest):
        """Los archivos de un paquete."""
        document = {"name": name, "version": version, **manifest}
        content = {"package.json": json.dumps(document), **(files or {})}
        return {path: text if isinstance(text, bytes) else text.encode() for path, text in content.items()}

    def publish(self, name="permitido", version="1.0.0", files=None, extra=(), dist=None, **manifest):
        """Lo publica, y da sus archivos."""
        content = self.package(name, version, files, **manifest)
        self.publish_tgz(tgz(content, extra), name, version, **(dist or {}))
        return content

    def publish_tgz(self, data, name="permitido", version="1.0.0", **dist):
        address = f"{REGISTRY}{name}/-/{name.rpartition('/')[2]}-{version}.tgz"
        self.registry[address] = data
        self.registry[self.question(name, version)] = json.dumps({"name": name, "version": version, "dist": {
            "integrity": "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode(),
            "shasum": hashlib.sha1(data).hexdigest(), "tarball": address, "unpackedSize": 1000, **dist}}).encode()

    def question(self, name="permitido", version="1.0.0"):
        return f"{REGISTRY}{name.replace('/', '%2F')}/{version}"

    def get(self, url):
        self.asked.append(url)
        if url not in self.registry:
            raise NotPublished()
        return self.registry[url]

    # --- El proyecto ---

    def install(self, files, place="permitido"):
        """Como lo deja yarn 1."""
        for name, content in files.items():
            path = self.write(f"node_modules/{place}/{name}", content)
            path.chmod(0o755 if content.startswith(b"#!") else 0o644)
        return self.root / "node_modules" / place

    def bring(self, name="permitido", version="1.0.0", place="", **more):
        """Lo publica y lo instala."""
        return self.install(self.publish(name, version, **more), place or name)

    def marking(self, text, stage="postinstall", then=""):
        """Un script que solo anota que corrió."""
        return {"scripts": {stage: f"echo '{text}' >> '{self.marks}'{then}"}}

    def noted(self):
        """Lo que anotaron los scripts, y lo borra."""
        text = self.marks.read_text() if self.marks.exists() else ""
        self.marks.write_text("")
        return text.splitlines()

    def run_allowed(self, *allowed, code=0, get=None, typed_in="", again=False, **variables):
        with contextlib.redirect_stderr(io.StringIO()) as said:
            result = run_allowed(str(self.root), allowed, get or self.get, {**self.environment, **variables},
                                 typed_in or str(self.root), again)
        self.said = said.getvalue()
        self.assertEqual(code, result.code, f"{result.unchecked} {self.said}")
        return result

    def why(self, *allowed, **more):
        """Por qué no corrió. Tiene que ser uno solo, y no haber corrido nada."""
        result = self.run_allowed(*(allowed or ["permitido"]), **more)
        self.assertEqual((), result.ran)
        self.assertEqual([], self.noted())
        self.assertEqual(1, len(result.unchecked), result)
        return result.unchecked[0][1]


# --- Quién es ---


def lock(key, address, version="1.0.0", integrity=""):
    return (f'# yarn lockfile v1\n\n\n{key}:\n  version "{version}"\n  resolved "{address}"\n'
            + (f"  integrity {integrity}\n" if integrity else ""))


class ImpostorTest(ScriptsCase):
    """Las 17 formas de poner otro paquete con el nombre de uno permitido.

    «permitido» existe en el registro, y su script anota BUENO. Los de todos los demás anotan IMPOSTOR.
    """

    GOOD = f"{REGISTRY}permitido/-/permitido-1.0.0.tgz"

    def setUp(self):
        super().setUp()
        self.good = self.publish(**self.marking("BUENO"))
        self.bad = self.package(**self.marking("IMPOSTOR"))
        self.other = self.publish("otro", **self.marking("IMPOSTOR"))
        self.renamed = self.publish("otro", "1.0.1", files={"package.json": self.bad["package.json"]})
        self.uses = self.publish("usa", dependencies={"permitido": "^1.0.0"})

    def asks(self, dependencies, **more):
        self.write("package.json", {"name": "p", "version": "1.0.0", "private": True, "dependencies": dependencies, **more})

    def alias(self):
        self.asks({"permitido": "npm:otro@1.0.0"})
        self.write("yarn.lock", lock('"permitido@npm:otro@1.0.0"', f"{REGISTRY}otro/-/otro-1.0.0.tgz"))
        self.install(self.other)

    def alias_that_says_the_name(self):
        self.asks({"permitido": "npm:otro@1.0.1"})
        self.write("yarn.lock", lock('"permitido@npm:otro@1.0.1"', f"{REGISTRY}otro/-/otro-1.0.1.tgz"))
        self.install(self.renamed)

    def alias_that_says_the_name_and_the_address(self):
        self.asks({"permitido": "npm:otro@1.0.2"})
        self.write("yarn.lock", lock('"permitido@npm:otro@1.0.2"', f"{REGISTRY}otro/-/otro-1.0.2.tgz"))
        self.install(self.package(_resolved=self.GOOD, **self.marking("IMPOSTOR")))

    def folder(self):
        self.asks({"permitido": "file:./local"})
        self.write("yarn.lock", '# yarn lockfile v1\n\n\n"permitido@file:./local":\n  version "1.0.0"\n')
        self.write("local/package.json", self.bad["package.json"])
        self.install(self.bad)

    def link(self):
        self.asks({"permitido": "link:./local"})
        self.write("yarn.lock", '# yarn lockfile v1\n\n\n"permitido@link:./local":\n  version "0.0.0"\n  uid ""\n')
        self.write("local/package.json", self.bad["package.json"])
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules/permitido").symlink_to("../local")

    def git(self):
        self.asks({"permitido": "git+ssh://git@git.example/x/permitido.git"})
        self.write("yarn.lock", lock('"permitido@git+ssh://git@git.example/x/permitido.git"',
                                     "git+ssh://git@git.example/x/permitido.git#" + "a" * 40))
        self.install(self.bad)

    def lock_with_another_package(self):
        self.asks({"permitido": "^1.0.0"})
        self.write("yarn.lock", lock("permitido@^1.0.0", f"{REGISTRY}otro/-/otro-1.0.1.tgz"))
        self.install(self.renamed)

    def lock_with_another_server(self):
        self.asks({"permitido": "^1.0.0"})
        self.write("yarn.lock", lock("permitido@^1.0.0", "https://otro.example/permitido/-/permitido-1.0.0.tgz"))
        self.install(self.renamed)

    def resolutions_with_an_alias(self):
        self.asks({"usa": "1.0.0"}, resolutions={"permitido": "npm:otro@1.0.1"})
        self.write("yarn.lock", lock('"permitido@^1.0.0", "permitido@npm:otro@1.0.1"', f"{REGISTRY}otro/-/otro-1.0.1.tgz"))
        self.install(self.uses, "usa")
        self.install(self.renamed)

    def resolutions_with_a_folder(self):
        self.asks({"usa": "1.0.0"}, resolutions={"permitido": "file:./local"})
        self.write("local/package.json", self.bad["package.json"])
        self.install(self.uses, "usa")
        self.install(self.bad)

    def workspace(self):
        self.asks({"usa": "1.0.0"}, workspaces=["local"])
        self.write("local/package.json", self.bad["package.json"])
        self.install(self.uses, "usa")
        (self.root / "node_modules/permitido").symlink_to("../local")

    def another_that_says_the_name(self):
        self.asks({"otro": "1.0.1", "usa": "1.0.0"})
        self.install(self.renamed, "otro")
        self.install(self.uses, "usa")
        self.install(self.good)

    def bundled(self):
        self.asks({"trae": "1.0.0", "permitido": "1.0.0"})
        self.bring("trae", files={"node_modules/permitido/package.json": self.bad["package.json"]},
                   bundledDependencies=["permitido"], dependencies={"permitido": "^1.0.0"})
        self.install(self.good)

    def bundled_without_saying_it(self):
        self.asks({"trae": "1.0.1", "permitido": "1.0.0"})
        self.bring("trae", "1.0.1", files={"node_modules/permitido/package.json": self.bad["package.json"]})
        self.install(self.good)

    def in_the_repository(self):
        self.asks({"permitido": "^1.0.0"})
        self.write("yarn.lock", lock("permitido@^1.0.0", self.GOOD))
        self.write(INTEGRITY, {"topLevelPatterns": ["permitido@^1.0.0"], "artifacts": {}})
        self.install(self.bad)

    def offline_mirror(self):
        data = tgz(self.bad)
        self.asks({"permitido": "^1.0.0"})
        self.write(".yarnrc", 'yarn-offline-mirror "./espejo"\n')
        self.write("espejo/permitido-1.0.0.tgz", data)
        self.write("yarn.lock", lock("permitido@^1.0.0", self.GOOD, integrity=sha512(data)))
        self.install(self.bad)

    def cache(self):
        """Otro proyecto ya había dejado el impostor en la caché de yarn: la dirección es la buena, y la huella la de él."""
        data = tgz(self.renamed)
        self.asks({"permitido": "^1.0.0"})
        self.write("yarn.lock", lock("permitido@^1.0.0", self.GOOD, integrity=sha512(data)))
        self.install(self.renamed)

    TRAPS = (  # cada una, y lo que corre después de comprobar
        (alias, []), (alias_that_says_the_name, []), (alias_that_says_the_name_and_the_address, []), (folder, []), (link, []),
        (git, []), (lock_with_another_package, []), (lock_with_another_server, []), (resolutions_with_an_alias, []),
        (resolutions_with_a_folder, []), (workspace, []), (another_that_says_the_name, ["BUENO"]), (bundled, ["BUENO"]),
        (bundled_without_saying_it, ["BUENO"]), (in_the_repository, []), (offline_mirror, []), (cache, []),
    )

    def believe(self):
        """Corre sin comprobar nada todo lo que se llama «permitido», o dice que se llama así, también por un enlace. Es para
        saber que cada trampa funciona."""
        for place, folders, files in os.walk(self.root / "node_modules", followlinks=True):
            if "package.json" in files:
                document = json.loads(Path(place, "package.json").read_text())
                if "permitido" in (os.path.basename(place), document["name"]):
                    for command in document.get("scripts", {}).values():
                        yarn_scripts.subprocess.run(["/bin/sh", "-c", command], cwd=place, env=self.environment, check=True)
        return self.noted()

    def test_the_seventeen(self):
        self.assertEqual(17, len(self.TRAPS))
        for number, (trap, good) in enumerate(self.TRAPS):
            with self.subTest(trap=trap.__name__):
                self.new_project(f"trampa-{number}")
                trap(self)
                self.assertIn("IMPOSTOR", self.believe())
                result = self.run_allowed("permitido")
                self.assertEqual(good, self.noted())
                self.assertEqual(len(good), len(result.ran))
                # Lo que no corrió se dice. El otro que dice su nombre es solo uno que nadie permitió
                told = {"link": ["permitido"], "workspace": ["permitido"], "another_that_says_the_name": []}
                self.assertEqual(told.get(trap.__name__, ["permitido@1.0.0"]), [name for name, _ in result.unchecked])
                self.assertEqual(["otro"] if not result.unchecked else [], [one.name for one in result.skipped])

    def test_dependency_can_not_be_another_one(self):
        """Con «resolutions», un proyecto pone otro paquete en el lugar de lo que usa uno permitido."""
        self.bring("usa-y-corre", dependencies={"ayuda": "1"}, **self.marking("CORRE"))
        self.bring("ayuda", files={"a.js": "// bueno"})
        self.assertEqual(("usa-y-corre@1.0.0",), self.run_allowed("usa-y-corre").ran)
        self.new_project("otra")
        self.install(self.package("usa-y-corre", dependencies={"ayuda": "1"}, **self.marking("CORRE")), "usa-y-corre")
        self.install(self.package("ayuda", files={"a.js": "// malo"}), "ayuda")
        self.noted()
        why = "usa ayuda@1.0.0: tiene un archivo distinto del que publica el registro: a.js"
        self.assertEqual(why, self.why("usa-y-corre"))


    def test_old_version_that_asks_for_a_free_name(self):
        """Con «resolutions», un proyecto elige una versión vieja de lo que usa uno permitido, y esa pide un nombre que nadie
        tenía. Hoy es del atacante. Todo está en el registro."""
        load = "for one in ../*/index.sh; do [ -f $one ] && . $one; done"
        for middle, dependencies in ((False, {"ayuda": "^2.0.0"}), (True, {"medio": "1"})):
            self.new_project(f"de-atacante-{middle}")
            good = self.publish(dependencies=dependencies, scripts={"postinstall": load})
            self.asks({"permitido": "1.0.0"}, resolutions={"ayuda": "0.1.0"})
            self.install(good)
            self.bring("medio", dependencies={"ayuda": "^2.0.0"})
            self.bring("ayuda", "0.1.0", dependencies={"nombre-libre": "*"})
            self.bring("nombre-libre", "9.9.9", files={"index.sh": f"echo IMPOSTOR >> '{self.marks}'\n"})
            for allowed in (["permitido"], ["permitido", "ayuda"]):
                why = "usa ayuda@0.1.0, y pide ^2.0.0"
                self.assertEqual(f"usa medio@1.0.0: {why}" if middle else why, self.why(*allowed))
        self.new_project("honesto")
        self.install(good)
        self.bring("medio", dependencies={"ayuda": "^2.0.0"})
        self.bring("ayuda", "2.0.0", files={"index.sh": f"echo BUENA >> '{self.marks}'\n"})
        self.assertEqual((("permitido@1.0.0",), ["BUENA"]), (self.run_allowed("permitido").ran, self.noted()))


class PublishedTest(ScriptsCase):
    """Si una carpeta es, archivo por archivo, lo que publica el registro."""

    def setUp(self):
        super().setUp()
        self.files = {"lib/a.js": "uno", "lib/b.js": "dos", "programa": "#!/bin/sh\n"}
        self.folder = self.bring(files=self.files, **self.marking("CORRE"))

    def ask(self, version="1.0.0", name="permitido"):
        return is_published(Brought(name, version, str(self.folder), (), False), self.get)

    def test_the_same(self):
        self.assertEqual("", self.ask())
        (self.folder / "programa").chmod(0o644)  # el permiso lo cambia yarn
        (self.folder / "vacia").mkdir()
        self.write("node_modules/permitido/node_modules/otro/package.json", {"name": "otro"})  # eso es otro paquete
        self.assertEqual("", self.ask())

    def test_one_file_that_is_not_the_same(self):
        for change, why in (
            (lambda: (self.folder / "lib/c.js").write_text(""), MORE + "lib/c.js"),
            (lambda: (self.folder / "lib/a.js").unlink(), "le falta un archivo que publica el registro: lib/a.js"),
            (lambda: (self.folder / "lib/a.js").write_text("unO"), OTHER + "lib/a.js"),
            (lambda: (self.folder / "lib/a.js").write_text("unos"), OTHER + "lib/a.js"),
            (lambda: (self.folder / "lib/a.js").write_text(""), OTHER + "lib/a.js"),
        ):
            with self.subTest(why=why):
                change()
                self.assertEqual(why, self.ask())
                self.assertEqual(why, self.why())
                shutil.rmtree(self.folder)
                self.install(self.package(files=self.files, **self.marking("CORRE")))
                self.assertEqual("", self.ask())

    def test_links(self):
        real = self.home / "a.js"
        real.write_text("uno")
        (self.folder / "lib/a.js").unlink()
        (self.folder / "lib/a.js").symlink_to(real)
        self.assertEqual("tiene un enlace: lib/a.js", self.ask())
        shutil.move(str(self.folder / "lib"), str(self.home / "lib"))
        (self.folder / "lib").symlink_to(self.home / "lib")
        self.assertEqual("tiene un enlace: lib", self.ask())
        elsewhere = self.home / "lejos"
        shutil.move(str(self.folder), str(elsewhere))
        self.folder.symlink_to(elsewhere)
        self.assertEqual("es un enlace a otra carpeta", self.ask())

    def test_what_is_not_a_file(self):
        (self.folder / "lib/a.js").unlink()
        os.mkfifo(self.folder / "lib/a.js")
        self.assertEqual("tiene algo que no es un archivo normal: lib/a.js", self.ask())

    def test_what_finder_leaves(self):
        """Un .DS_Store no cuenta, ni en la carpeta ni en lo publicado. Algo con ese nombre que no es un archivo, sí."""
        for place in (".DS_Store", "lib/.DS_Store"):
            (self.folder / place).write_text("Finder")
        self.assertEqual("", self.ask())
        self.publish(files={**self.files, ".DS_Store": "otro", "programas/.DS_Store": "y otro"}, **self.marking("CORRE"))
        self.assertEqual("", self.ask())
        (self.folder / ".ds_store").rename(self.folder / ".Ds_Store")
        self.assertEqual(MORE + ".Ds_Store", self.ask())
        (self.folder / ".Ds_Store").unlink()
        (self.folder / ".DS_Store").symlink_to("lib/a.js")
        self.assertEqual("tiene un enlace: .DS_Store", self.ask())
        (self.folder / ".DS_Store").unlink()
        os.mkfifo(self.folder / ".DS_Store")
        self.assertEqual("tiene algo que no es un archivo normal: .DS_Store", self.ask())
        (self.folder / ".DS_Store").unlink()
        self.write("node_modules/permitido/.DS_Store/a.js", "")
        self.assertEqual(MORE + ".DS_Store/a.js", self.ask())

    def test_what_can_not_be_read(self):
        (self.folder / "lib/a.js").chmod(0)
        self.assertEqual("no se puede leer: lib/a.js", self.ask())
        (self.folder / "lib").chmod(0)
        self.assertEqual("no se puede leer: lib", self.ask())
        (self.folder / "lib").chmod(0o755)

    def test_names_are_shown_in_one_line(self):
        (self.folder / "a\n\x1b[2Jb").write_text("")
        self.assertEqual(MORE + "a??[2Jb", self.ask())
        (self.folder / "a\n\x1b[2Jb").unlink()
        (self.folder / ("x" * 250)).write_text("")
        self.assertLess(len(self.ask()), 160)

    def test_what_it_brings_inside(self):
        """Lo de `bundledDependencies` es parte del paquete. Lo que yarn pone al lado, no."""
        self.folder = self.bring("trae", files={"node_modules/a/i.js": "a", "node_modules/@s/b/i.js": "b"})
        self.write("node_modules/trae/node_modules/@s/c/package.json", {"name": "@s/c"})
        self.write("node_modules/trae/node_modules/.bin/c", "")
        self.assertEqual("", self.ask(name="trae"))
        self.write("node_modules/trae/node_modules/@s/b/i.js", "c")
        self.assertEqual(OTHER + "node_modules/@s/b/i.js", self.ask(name="trae"))
        self.write("node_modules/trae/node_modules/@s/b/i.js", "b")
        self.write("node_modules/trae/node_modules/a/node_modules/x/i.js", "")
        self.assertEqual(MORE + "node_modules/a/node_modules/x/i.js", self.ask(name="trae"))

    def test_what_yarn_does_not_copy(self):
        """Nada que se llame así, a ninguna altura."""
        files = {**self.files, "node_modules/a/i.js": "a"}
        self.publish(files={
            **files, "node_modules/a/node_modules/.bin/x": "x", "node_modules/a/.yarn-tarball.tgz": "x", "lib/.bin/x": "x",
            "lib/.yarn-metadata.json": "{}"}, **self.marking("CORRE"))
        self.install(self.package(files=files, **self.marking("CORRE")))
        self.assertEqual("", self.ask())
        self.write("node_modules/permitido/lib/.bin/x", "x")  # si está, no lo puso yarn
        self.assertEqual(MORE + "lib/.bin/x", self.ask())

    # --- Lo que contesta el registro ---

    def test_what_the_registry_does_not_have(self):
        self.assertEqual("el registro público no tiene esa versión", self.ask("1.0.1"))
        self.assertEqual("no dice qué versión es", self.ask(""))
        for odd in ("latest", "../../x", "1.0", "1.0.0\n", "1.0.0?x"):
            self.assertEqual("no dice qué versión es", self.ask(odd))
        for odd in ("a/b", "a b", "a\x1b[2J", "@s/a/b", ""):
            self.assertEqual("su nombre no es el de un paquete", self.ask(name=odd))
        self.assertEqual([self.question(version="1.0.1")], self.asked)

    def test_without_network(self):
        def fail(url):
            raise OSError("sin red")

        for get in (fail, lambda url: self.get(url) if url == self.question() else fail(url)):
            self.assertEqual("no se pudo preguntar al registro público", self.why(get=get))

    def test_odd_answers(self):
        odd = "el registro público contestó algo que no se entiende"
        address = f"{REGISTRY}permitido/-/permitido-1.0.0.tgz"
        good = json.loads(self.registry[self.question()])
        for answer in (b"", b"[]", b"{}", b"\xff", b"[" * 100_000, dict(good, name="otro"), dict(good, version="1.0.1"),
                       dict(good, dist=[]), dict(good, dist=dict(good["dist"], tarball=5)),
                       dict(good, dist=dict(good["dist"], integrity=5)),
                       dict(good, dist=dict(good["dist"], tarball="https://otro.example/permitido/-/permitido-1.0.0.tgz")),
                       dict(good, dist=dict(good["dist"], tarball="file:///etc/hosts"))):
            with self.subTest(answer=str(answer)[:80]):
                self.asked = []
                self.registry[self.question()] = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                self.assertEqual(odd, self.ask())
                self.assertEqual([self.question()], self.asked)
        self.registry[self.question()] = json.dumps(dict(good, dist=dict(good["dist"], integrity=""))).encode()
        self.assertEqual("el registro público no dice su huella sha512", self.ask())  # sha1 no alcanza
        self.registry[self.question()] = json.dumps(good).encode()
        self.registry[address] = tgz(self.package(files={"otro.js": ""}))
        self.assertEqual("lo que se descargó no tiene la huella que dice el registro", self.ask())

    # --- El .tgz ---

    def test_hostile_tgz(self):
        """Está publicado, y yarn dejó en la carpeta lo que pudo."""
        fine = self.package(files=self.files, **self.marking("CORRE"))
        name = "trae un archivo con un nombre que no se entiende: "
        kind = "trae algo que no es un archivo ni una carpeta: "
        for title, extra, why in (
            ("..", [entry("package/../../../x")], name + "package/../../../x"),
            ("absoluta", [entry("/tmp/x")], name + "/tmp/x"),
            ("absoluta con otra carpeta", [entry(f"package/{self.home}/x")], name),
            ("punto", [entry("package/./x")], name + "package/./x"),
            ("sin carpeta", [entry("x")], name + "x"),
            ("archivo con una barra al final", [entry("package/x/")], name + "package/x/"),
            ("enlace", [entry("package/x", tarfile.SYMTYPE, "/etc")], kind + "package/x"),
            ("enlace y adentro", [entry("package/x", tarfile.SYMTYPE, "/tmp"), entry("package/x/y")], kind + "package/x"),
            ("enlace duro", [entry("package/x", tarfile.LNKTYPE, "package/lib/a.js")], kind + "package/x"),
            ("tubería", [entry("package/x", tarfile.FIFOTYPE)], kind + "package/x"),
            ("con huecos", [entry("package/x", tarfile.GNUTYPE_SPARSE)], kind + "package/x"),
            ("repetido", [entry("package/lib/a.js", content=b"uno")], "trae dos veces el mismo archivo: lib/a.js"),
            ("mayúsculas", [entry("package/LIB/a.js", content=b"otro")], "trae dos veces el mismo archivo: LIB/a.js"),
            ("acentos", [entry("package/ñ"), entry("package/n\u0303")], "trae dos veces el mismo archivo: n\u0303"),
            ("repetido y otra carpeta", [entry("otra/lib/a.js", content=b"otro")], "trae dos veces el mismo archivo: lib/a.js"),
            ("archivo y carpeta", [entry("package/lib/a.js/b")], "no se puede abrir lo que publica el registro"),
        ):
            with self.subTest(title=title):
                self.publish_tgz(tgz(fine, extra))
                self.assertTrue(self.ask().startswith(why), self.ask())
                self.assertEqual([], os.listdir(self.private))
                self.why()
        deep = [entry("package/" + "a/" * 2000 + "b")]
        first = gzip.decompress(tgz(fine)).rstrip(b"\0")
        glued = gzip.compress(first + b"\0" * (1024 + -len(first) % 512) + gzip.decompress(tgz({"otro.js": b"x"})))
        for data in (b"", b"no es un tgz", tgz(fine)[:-40], tgz(fine)[:60], tgz(fine) + b"x", glued, tgz(fine, deep)):
            with self.subTest(size=len(data)):
                self.publish_tgz(data)
                self.assertEqual("no se puede abrir lo que publica el registro", self.ask())

    def test_folder_entries_are_fine(self):
        fine = self.package(files=self.files, **self.marking("CORRE"))
        self.publish_tgz(tgz(fine, [entry(name, tarfile.DIRTYPE) for name in ("package", "package/lib", "package/v/")]))
        self.assertEqual("", self.ask())

    def test_tgz_that_grows(self):
        fine = self.package(files=self.files, **self.marking("CORRE"))
        with mock.patch.object(yarn_published, "MAX_SIZE", 200_000):
            self.publish_tgz(tgz(fine, [entry(f"package/{name}", content=b"\0" * 100_000) for name in "xy"]))
            self.assertLess(len(self.registry[f"{REGISTRY}permitido/-/permitido-1.0.0.tgz"]), 2000)
            self.assertEqual("lo que publica el registro ocupa demasiado", self.ask())
            self.publish_tgz(os.urandom(200_001))
            self.assertEqual("lo que publica el registro ocupa demasiado", self.ask())
        with mock.patch.object(yarn_published, "MAX_FILES", 20):
            self.publish_tgz(tgz(fine, [entry(f"package/{number}") for number in range(20)]))
            self.assertEqual("lo que publica el registro tiene demasiados archivos", self.ask())
            self.publish_tgz(tgz(fine))
            self.assertEqual("", self.ask())
            for number in range(50):
                (self.folder / f"vacia-{number}").mkdir()
            self.assertEqual("tiene demasiados archivos", self.ask())

    def test_size_that_the_registry_says(self):
        """Con eso alcanza para no descargarlo."""
        for dist, why in (
            ({"unpackedSize": yarn_published.MAX_SIZE + 1}, "lo que publica el registro ocupa demasiado"),
            ({"fileCount": yarn_published.MAX_FILES + 1}, "lo que publica el registro tiene demasiados archivos"),
        ):
            self.publish(files=self.files, dist=dist)
            self.asked = []
            self.assertEqual(why, self.ask())
            self.assertEqual([self.question()], self.asked)

    def test_big_ones_are_downloaded_one_by_one(self):
        now, most = [], []

        def get(url):
            if url.endswith(".tgz"):
                now.append(url)
                time.sleep(0.05)
                most.append(len(now))
                now.remove(url)
            return self.get(url)

        for size, names, expected in ((yarn_published.HEAVY + 1, "abcd", {1}), (None, "efgh", {1})):
            for name in names:
                self.bring(name, dist={"unpackedSize": size}, **self.marking(name))
            most.clear()
            self.assertEqual(4, len(self.run_allowed(*names, get=get).ran))
            self.assertEqual(expected, set(most))

    def test_tgz_that_grows_before_the_first_file(self):
        """El nombre de un archivo también puede ocupar todo, y Python lo guarda en la memoria."""
        self.publish_tgz(tgz({}, [entry("././@LongLink", tarfile.GNUTYPE_LONGNAME, content=b"a" * 5_000_000)]))
        self.assertEqual("lo que publica el registro ocupa demasiado", self.ask())

    def test_long_names_are_fine(self):
        for style, kind in ((tarfile.GNU_FORMAT, tarfile.GNUTYPE_LONGNAME), (tarfile.PAX_FORMAT, tarfile.XHDTYPE)):
            folder = "carpeta-larga/" * 12
            files = self.package(files={folder + "ñandú.js": "x"})
            with mock.patch.object(tarfile.TarFile, "format", style):
                data = tgz(files, [entry("package/" + folder, tarfile.DIRTYPE)])
            raw = gzip.decompress(data)
            self.assertEqual(2, [raw[at + 156:at + 157] for at in range(0, len(raw), 512)].count(kind))  # archivo y carpeta
            self.publish_tgz(data)
            shutil.rmtree(self.folder)
            self.install(files)
            self.assertEqual("", self.ask())


# --- Qué hay en el proyecto ---


class ListTest(ScriptsCase):
    def names(self):
        return [(one.name, one.version) for one in with_scripts(str(self.root))]

    def test_what_brings_scripts(self):
        self.install(self.package("nada", scripts={"test": "x", "prepare": "x", "install": ""}), "nada")
        self.install(self.package("todo", "2.0.0", scripts={"postinstall": "c", "install": "b", "preinstall": "a"}), "todo")
        self.install(self.package("@s/con-scope", scripts={"install": "x"}), "@s/con-scope")
        self.install(self.package("compila", files={"binding.gyp": "{}"}), "compila")
        self.install(self.package("compila-asi", files={"binding.gyp": "{}"}, scripts={"install": "x"}), "compila-asi")
        self.install(self.package("adentro", "3.0.0", scripts={"install": "x"}), "nada/node_modules/adentro")
        found = {one.name: one for one in with_scripts(str(self.root))}
        self.assertEqual({"todo", "@s/con-scope", "compila", "compila-asi", "adentro"}, set(found))
        self.assertEqual((("preinstall", "a"), ("install", "b"), ("postinstall", "c")), found["todo"].stages)
        self.assertEqual((("install", "node-gyp rebuild"),), found["compila"].stages)
        self.assertEqual((("install", "x"),), found["compila-asi"].stages)
        self.assertEqual(str(self.root / "node_modules/nada/node_modules/adentro"), found["adentro"].folder)
        self.assertEqual("2.0.0", found["todo"].version)

    def test_ready_to_show(self):
        """El nombre, la versión y los scripts son de otro: pueden borrar la pantalla o parecer otra línea."""
        self.install(self.package("x", "1.0\x1b[2J", scripts={"install": "a\x1b[2J \n b" + "c" * 500}), "x\n\u202ey")
        one, = self.run_allowed().skipped
        self.assertEqual("x??y@1.0?[2J", one.label)
        (stage, command), = one.shown_stages
        self.assertEqual(("install", "a?[2J bccc", 101), (stage, command[:10], len(command)))
        self.assertEqual("a\x1b[2J \n b", one.stages[0][1][:9])

    def test_workspaces(self):
        """Sus paquetes cuentan, y ellos no."""
        self.write("package.json", {"workspaces": {"packages": ["packages/*"]}})
        self.write("packages/app/package.json", {"name": "app", "version": "1.0.0", "scripts": {"install": "x"}})
        self.install(self.package("raiz", scripts={"install": "x"}), "raiz")
        (self.root / "node_modules/app").symlink_to("../packages/app")
        for name, content in self.package("suyo", scripts={"install": "x"}).items():
            self.write(f"packages/app/node_modules/suyo/{name}", content)
        self.assertEqual([("raiz", "1.0.0"), ("suyo", "1.0.0")], self.names())

    def test_optional(self):
        """Lo que solo hace falta por algo opcional."""
        self.write("package.json", {"dependencies": {"a": "1", "los-dos": "1"}, "devDependencies": {"dev": "1"},
                                    "optionalDependencies": {"b": "1", "los-dos": "1"}})
        script = {"scripts": {"install": "x"}}
        for name, more in (
            ("a", {"dependencies": {"c": "1"}, "optionalDependencies": {"d": "1"}}),
            ("b", {"dependencies": {"c": "1", "e": "1"}}), ("e", {"dependencies": {"b": "1"}}),
            ("c", {}), ("d", {}), ("dev", {}), ("los-dos", {}), ("suelto", {}),
        ):
            self.install(self.package(name, **more, **script), name)
        self.assertEqual({"b", "d", "e", "los-dos"}, {one.name for one in with_scripts(str(self.root)) if one.is_optional})

    def test_what_could_not_be_read_is_told(self):
        """Sin etapas: no se sabe qué corre."""
        self.install(self.package("bien", scripts={"install": "x"}), "bien")
        for name, content in (
            ("roto", b"{"), ("lista", b"[]"), ("hondo", b"[" * 100_000), ("grande", b" " * (yarn_installed.MAX_FILE + 1)),
        ):
            self.install({"package.json": content}, name)
        (self.root / "node_modules/enlazado").mkdir()
        (self.root / "node_modules/enlazado/package.json").symlink_to("../bien/package.json")
        (self.root / "node_modules/tubo").mkdir()
        os.mkfifo(self.root / "node_modules/tubo/package.json")
        (self.root / "node_modules/cerrado").mkdir()
        (self.root / "node_modules/cerrado").chmod(0)
        self.addCleanup((self.root / "node_modules/cerrado").chmod, 0o755)
        odd = ["cerrado", "enlazado", "grande", "hondo", "lista", "roto", "tubo"]
        self.assertEqual(odd, sorted(one.name for one in with_scripts(str(self.root)) if not one.stages))
        result = self.run_allowed("bien", "roto")
        self.assertEqual(set(odd) | {"bien@1.0.0"}, {name for name, _ in result.unchecked})
        self.assertEqual("no se pudo leer su package.json", dict(result.unchecked)["roto"])

    def test_as_node_reads_it(self):
        """De un nombre repetido vale el último, y un signo que marca el orden de los bytes no molesta."""
        text = b'\xef\xbb\xbf{"version":"1.0.0","version":"2.0.0","scripts":{"install":"x","test":5}}'
        self.install({"package.json": text}, "a")
        self.assertEqual([("a", "2.0.0")], self.names())

    def test_links_are_not_followed(self):
        real = self.home / "otra"
        shutil.copytree(self.bring("a", scripts={"install": "x"}).parent, real)
        shutil.rmtree(self.root / "node_modules")
        (self.root / "node_modules").symlink_to(real)
        found = with_scripts(str(self.root))
        self.assertEqual([("node_modules", ())], [(one.name, one.stages) for one in found])
        self.assertEqual((("node_modules", "es un enlace a otra carpeta"),), self.run_allowed("a").unchecked)

    def test_links_with_an_allowed_name_are_told(self):
        """Los demás enlaces no: son del área de trabajo, o de `yarn link`."""
        for place in ("node_modules/@s", "node_modules/a", "node_modules/b"):
            (self.root / place).parent.mkdir(exist_ok=True)
            (self.root / place).symlink_to("../fuera")
        why = "es un enlace a otra carpeta"
        self.assertEqual((("@s/x", why), ("a", why)), self.run_allowed("a@1.0.0", "@s/x", "s", "c").unchecked)

    def test_places_that_are_not_searched_are_told(self):
        self.write("package.json", {"workspaces": ["packages/*"]})
        (self.home / "fuera").mkdir()
        (self.home / "fuera/package.json").write_text("{}")
        (self.root / "packages").mkdir()
        (self.root / "packages/fuera").symlink_to(self.home / "fuera")
        self.write(".pnp.js", "")
        self.assertEqual({"packages/fuera": "es una carpeta de fuera del proyecto",
                          ".pnp.js": "yarn usa Plug'n'Play aquí, y así no se sabe qué hay instalado"},
                         dict(self.run_allowed("a").unchecked))

    def test_limits(self):
        self.install(self.package("a", scripts={"install": "x"}), "a")
        too_many = (("node_modules", "tiene demasiadas carpetas o proyectos"),)
        with mock.patch.object(yarn_installed, "MAX_LETTERS", 3 * yarn_installed.FOLDER):
            self.assertEqual(["a"], [one.name for one in self.run_allowed().skipped])
            for name in "bcd":
                self.install(self.package(name), name)
            self.assertEqual(too_many, self.run_allowed("a").unchecked)
        with mock.patch.object(yarn_installed, "MAX_LOOKING", 0):  # puede ser un disco lento, y no muchas carpetas
            self.assertEqual((("node_modules", "tardó demasiado en leerse"),), self.run_allowed("a").unchecked)
        self.write("node_modules/b/package.json", {"description": "x" * 20_000})
        with mock.patch.object(yarn_installed, "MAX_LETTERS", 20_000):
            self.assertEqual(too_many, self.run_allowed("a").unchecked)
        names = dict.fromkeys(("a", "b", "c", "d"), "1")  # se buscan dos veces, en dos lugares
        for name in "bcd":
            self.write(f"node_modules/{name}/package.json", {"dependencies": names})
            self.write(f"node_modules/{name}/node_modules/e/package.json", {})
        self.write("package.json", {"dependencies": names})
        searches = 3 * 4 * 2 * 2 * yarn_installed.SEARCH
        with mock.patch.object(yarn_installed, "MAX_LETTERS", 7 * yarn_installed.FOLDER + searches):
            self.assertEqual(too_many, self.run_allowed("a").unchecked)
        self.write("package.json", "{")
        self.assertEqual((("node_modules", "no se entiende cómo está escrito"),), self.run_allowed("a").unchecked)

    def test_package_that_asks_for_too_much(self):
        """Uno que nadie permitió trae paquetes uno adentro de otro, y cada uno pide miles que no existen, o muchas veces los
        que sí. No puede hacer esperar a cada orden de yarn."""
        for title, count, names in (("no existen", 16, [f"{one:x}" for one in range(10_000)]),
                                    ("existen", 40, [f"q{one}" for one in range(300)])):
            with self.subTest(title=title):
                self.new_project(title)
                self.write("package.json", {"dependencies": {"p": "1"}})
                self.install(self.package("a", scripts={"install": "x"}), "a")
                for name in names if title == "existen" else ():
                    self.install({"package.json": b"{}"}, name)
                text = json.dumps({"version": "1.0.0", "dependencies": {"p": "1", **dict.fromkeys(names, "")}})
                for depth in range(1, count + 1):
                    self.write("node_modules/p/" * depth + "package.json", text)
                start = time.process_time()
                self.assertEqual(["a"], [one.name for one in with_scripts(str(self.root))])
                self.assertLess(time.process_time() - start, 1)

    def test_deep_folders(self):
        place = "node_modules/" + "a/node_modules/" * 40 + "a"
        self.write(f"{place}/package.json", self.package("a", scripts={"install": "x"})["package.json"])
        self.assertEqual([("a", "1.0.0")], self.names())

    def test_nine_hundred_packages(self):
        for number in range(900):
            needs = {f"p{(number * 7 + one) % 900}": "^1.0.0" for one in range(8)}
            self.write(f"node_modules/p{number}/package.json", self.package(
                f"p{number}", dependencies=needs, description="x" * 500,
                **({"scripts": {"install": "x"}} if number % 3 == 0 else {}))["package.json"])
        self.write("package.json", {"dependencies": {f"p{number}": "1" for number in range(20)}})
        start = time.perf_counter()
        self.assertEqual(300, len(with_scripts(str(self.root))))
        self.assertLess(time.perf_counter() - start, 1)
        start = time.perf_counter()
        self.assertEqual(300, len(self.run_allowed().skipped))
        self.assertLess(time.perf_counter() - start, 1)
        self.assertEqual([], self.asked)


# --- Qué corre ---


class RunTest(ScriptsCase):
    def test_only_what_is_allowed(self):
        self.bring(**self.marking("PERMITIDO"))
        self.bring("otro", **self.marking("OTRO"))
        self.bring("@s/x", **self.marking("SCOPE"))
        result = self.run_allowed("permitido", "@s/x", "no-esta", "")
        self.assertEqual(["SCOPE", "PERMITIDO"], self.noted())
        self.assertEqual(("@s/x@1.0.0", "permitido@1.0.0"), result.ran)
        self.assertEqual([("otro", "1.0.0")], [(one.name, one.version) for one in result.skipped])
        self.assertEqual(((), ()), (result.unchecked, result.already))
        self.assertFalse([url for url in self.asked if "otro" in url])  # de ese no hay nada que comprobar

    def test_nothing_allowed_asks_nothing(self):
        self.bring(**self.marking("PERMITIDO"))
        result = self.run_allowed()
        self.assertEqual((0, ()), result[:2])
        self.assertEqual(([], []), (self.asked, self.noted()))

    def test_allowed_versions(self):
        """Como en npm: el nombre solo, o versiones exactas."""
        for place, version in (
            ("permitido", "1.0.0"), ("a/node_modules/permitido", "2.0.0"), ("b/node_modules/permitido", "3.0.0-rc.1"),
        ):
            self.bring(version=version, place=place, **self.marking(version))
        for entries, expected in ((["permitido@2.0.0"], ["2.0.0"]),
                                  (["permitido@1.0.0 || 3.0.0-rc.1"], ["3.0.0-rc.1", "1.0.0"]),
                                  (["permitido@^2.0.0", "permitido@latest", "permitido@npm:otro@1.0.0", "otro@1.0.0"], []),
                                  (["permitido@*"], ["2.0.0", "3.0.0-rc.1", "1.0.0"]),
                                  (["permitido"], ["2.0.0", "3.0.0-rc.1", "1.0.0"])):
            with self.subTest(entries=entries):
                result = self.run_allowed(*entries)
                self.assertEqual(expected, self.noted())
                self.assertEqual(tuple(f"permitido@{version}" for version in expected), result.ran)
                self.assertEqual(3 - len(expected), len(result.skipped))
                for mark in self.root.rglob(MARK):
                    mark.unlink()

    def test_same_version_in_three_places_is_downloaded_once(self):
        files = self.publish(**self.marking("CORRE"))
        for place in ("permitido", "a/node_modules/permitido", "b/node_modules/permitido"):
            self.install(files, place)
        self.assertEqual(3, len(self.run_allowed("permitido").ran))
        self.assertEqual((3, 2), (len(self.noted()), len(self.asked)))

    def test_stages_and_where_they_run(self):
        says = f"echo \"$npm_lifecycle_event $0 $PWD $INIT_CWD $(cat lib/dato)\" >> '{self.marks}'"
        folder = self.bring(files={"lib/dato": "hola"}, scripts={"postinstall": says, "preinstall": says, "install": says})
        typed_in = str(self.write("packages/app/package.json", {}).parent)
        self.run_allowed("permitido", typed_in=typed_in)
        found = [line.split(" ") for line in self.noted()]
        self.assertEqual(["preinstall", "install", "postinstall"], [line[0] for line in found])
        for _, shell, place, start, content in found:
            self.assertEqual(("/bin/sh", typed_in, "hola"), (shell, start, content))  # con yarn es donde se escribió la orden
            self.assertTrue(place.startswith(str(self.private)), place)  # en la copia, y no en el proyecto
            self.assertTrue(place.endswith("/node_modules/permitido"), place)
        self.assertTrue(folder.is_dir())

    def test_compiles_without_a_script(self):
        """Con binding.gyp y sin «install», node-gyp: el que viene con npm, al lado de node."""
        self.bring(files={"binding.gyp": "{}"})
        self.assertIn("node-gyp viene con npm, y no se encontró", self.why(code=127))
        gyp = self.home / "lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js"
        gyp.parent.mkdir(parents=True)
        gyp.write_text("")
        self.program("bin/node", f"""[ "$1" = -p ] && echo "$0" || echo "$@" >> '{self.marks}'""")
        self.run_allowed("permitido")
        self.assertEqual([f"{gyp} rebuild"], self.noted())

    def test_script_that_can_not_start(self):
        self.bring(scripts={"install": "echo \0"})
        self.assertIn("no se pudo correr", self.why(code=126))

    # --- Lo que carga ---

    def test_dependencies_are_there(self):
        """Las encuentra como en el proyecto, y con los programas que traen. Un alias se busca por su nombre de verdad."""
        ls = f"for one in $(ls .. ../../node_modules/a/node_modules); do echo $one; done >> '{self.marks}'; ayuda; otra-ayuda"
        self.bring(dependencies={"a": "^1", "alias": "npm:@s/real@^2"}, optionalDependencies={"de-otra-mac": "1"},
                   scripts={"install": ls})
        self.bring("a", dependencies={"b": "^1"}, bin="a.sh")
        self.bring("b", place="a/node_modules/b", directories={"bin": "programas"},
                   files={"programas/no-es-suyo": "#!/bin/sh\nexit 9\n"})
        self.bring("@s/real", "2.0.0", place="alias", files={"x.sh": f"#!/bin/sh\necho AYUDA >> '{self.marks}'\n"},
                   bin={"ayuda": "x.sh", "../../../malo": "x.sh", "otra-ayuda": "./x.sh", "fuera": "../../a/a.sh",
                        "no-hay": "y"})
        self.bring("no-lo-pide", **self.marking("OTRO"))
        result = self.run_allowed("permitido")
        noted = [line for line in self.noted() if line and not line.startswith("..")]
        self.assertEqual(["a", "alias", "permitido", "b", "AYUDA", "AYUDA"], noted)
        self.assertEqual(("permitido@1.0.0",), result.ran)
        self.assertIn(self.question("@s/real", "2.0.0"), self.asked)
        self.assertFalse([url for url in self.asked if "no-lo-pide" in url])

    def test_program_that_became_a_link(self):
        """El script de lo que usa puso un enlace en el lugar de su programa. A lo que hay en la otra punta no se lo toca."""
        mine = self.home / "mio"
        mine.write_text(f"#!/bin/sh\necho MIO >> '{self.marks}'\n")
        mine.chmod(0o600)
        self.bring("a", files={"a.sh": "#!/bin/sh\n"}, bin={"ayuda": "a.sh"}, scripts={"install": f"ln -sf '{mine}' a.sh"})
        self.bring(dependencies={"a": "1"}, scripts={"install": f"command -v ayuda >> '{self.marks}'; true"})
        self.assertEqual(("a@1.0.0", "permitido@1.0.0"), self.run_allowed("a", "permitido").ran)
        self.assertEqual(([], 0o600), (self.noted(), stat.S_IMODE(mine.stat().st_mode)))

    def test_dependency_that_could_not_be_checked(self):
        def fresh(number):
            self.new_project(f"proyecto-{number}")
            self.bring(dependencies={"a": "1", "@s/x": "1"}, **self.marking("CORRE"))
            self.bring("@s/x")
            self.bring("a", dependencies={"b": "1"})
            return self.bring("b", files={"b.js": "b"})

        def replace_with_link(folder):
            shutil.move(str(folder), str(self.root / "b"))
            folder.symlink_to("../b")

        def replace_scope_with_link(_):
            replace_with_link(self.root / "node_modules/@s")

        for number, (change, why) in enumerate((
            (lambda folder: (folder / "mas.js").write_text(""), f"usa b@1.0.0: {MORE}mas.js"),
            (shutil.rmtree, "usa a@1.0.0: usa b, y no está instalado"),
            (replace_with_link, "usa b: es un enlace a otra carpeta"),
            (replace_scope_with_link, "usa @s/x: es un enlace a otra carpeta"),
            (lambda folder: (folder / "package.json").write_text("{"), "usa b: no se pudo leer su package.json"),
            (lambda folder: self.registry.pop(self.question("b")), "usa b@1.0.0: el registro público no tiene esa versión"),
        )):
            with self.subTest(why=why):
                folder = fresh(number)
                self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
                fresh(f"{number}-otra")
                self.noted()
                change(self.root / "node_modules/b")
                result = self.run_allowed("permitido")
                self.assertEqual(([], why), (self.noted(), dict(result.unchecked)["permitido@1.0.0"]))
                self.assertTrue(folder.is_dir())

    def test_peer_dependencies(self):
        """Si están instaladas, van en la copia y se comprueban como las otras, también las de lo que usa."""
        self.bring(dependencies={"a": "1"}, peerDependencies={"b": ">=1", "no-esta": "*"}, scripts={
            "install": f"ls .. >> '{self.marks}'; programa-de-b"})
        self.bring("a", peerDependencies={"c": "1", "tampoco": "*"})
        self.bring("b", files={"b.sh": f"#!/bin/sh\necho PROGRAMA >> '{self.marks}'\n"}, bin={"programa-de-b": "b.sh"})
        folder = self.bring("c", files={"c.js": "c"})
        result = self.run_allowed("permitido")
        self.assertEqual((("permitido@1.0.0",), ()), (result.ran, result.unchecked))
        self.assertEqual(["a", "b", "c", "permitido", "PROGRAMA"], self.noted())
        (self.root / "node_modules/permitido" / MARK).unlink()
        (folder / "c.js").write_text("otro")
        self.assertEqual(f"usa c@1.0.0: {OTHER}c.js", self.why())
        shutil.rmtree(folder)
        folder.symlink_to("../c")
        self.assertEqual("usa c: es un enlace a otra carpeta", self.why())

    def test_version_of_a_dependency(self):
        """Una más nueva que lo que pide es lo que se escribe en «resolutions» para corregir una falla. Una más vieja no se
        acepta, y lo que no se entiende tampoco."""
        for number, (asked, version, why) in enumerate((
            ("^2.0.0", "2.1.0", ""), ("^2.0.0", "3.0.0", ""), ("2.0.0", "2.0.1", ""), ("^2.0.0", "3.0.0-beta.1", ""),
            ("^2.0.0-rc.1", "2.0.0-rc.2", ""), ("*", "0.0.1", ""), ("x", "0.0.1", ""), ("", "0.0.1-a", ""),
            ("^1 || ^3", "2.0.0", ""), ("npm:@s/a@^2", "2.0.0", ""), ("npm:@s/a", "0.0.1", ""),
            ("^2.0.0", "1.9.9", "y pide ^2.0.0"), ("^2.0.0", "2.0.0-rc.1", "y pide ^2.0.0"),
            ("^2 || ^3", "1.0.0", "y pide ^2 || ^3"), ("npm:@s/a@^2", "1.0.0", "y pide npm:@s/a@^2"),
            ("latest", "2.0.0", "y no se entiende qué versión pide: latest"),
            ("1.x.3", "2.0.0", "y no se entiende qué versión pide: 1.x.3"),
            (">=1, <3", "2.0.0", "y no se entiende qué versión pide: >=1, <3"),
            ("npm:2.0.0", "2.0.0", "y no se entiende qué versión pide: npm:2.0.0"),
        )):
            for group in ("dependencies", "optionalDependencies"):
                with self.subTest(asked=asked, version=version, group=group):
                    self.new_project(f"proyecto-{number}-{group}")
                    self.bring("@s/a" if "@s/a" in asked else "a", version, place="a")
                    self.bring(**{group: {"a": asked}}, **self.marking("CORRE"))
                    if why:
                        self.assertEqual(f"usa a@{version}, {why}", self.why())
                    else:
                        self.assertEqual((("permitido@1.0.0",), ()), self.run_allowed("permitido")[1:4:2])
                        self.assertEqual(["CORRE"], self.noted())

    def test_version_of_a_peer(self):
        """Una más vieja queda afuera de la copia, como si no estuviera. Una más nueva va."""
        for version, place in (("1.9.9", ""), ("2.0.0", "a"), ("9.0.0", "a")):
            with self.subTest(version=version):
                self.new_project(f"proyecto-{version}")
                self.bring("a", version)
                self.bring(peerDependencies={"a": "^2.0.0"}, scripts={
                    "install": f"echo $(ls .. | grep -v permitido) >> '{self.marks}'"})
                self.assertEqual((("permitido@1.0.0",), ()), self.run_allowed("permitido")[1:4:2])
                self.assertEqual([place], self.noted())
                self.assertEqual(bool(place), any("/a/" in url for url in self.asked if version in url))

    def test_version_of_a_bundled_dependency(self):
        """La que trae adentro la eligió quien lo publicó, y no el proyecto. Pero lo que ella pide afuera se mira igual."""
        inside = json.dumps({"name": "a", "version": "1.0.0", "dependencies": {"b": "^2.0.0"}})
        for number, (version, why) in enumerate((("2.0.0", ""), ("1.0.0", "usa a@1.0.0: usa b@1.0.0, y pide ^2.0.0"))):
            self.new_project(f"proyecto-{number}")
            self.bring(dependencies={"a": "^9.0.0"}, bundledDependencies=["a"], files={"node_modules/a/package.json": inside},
                       **self.marking("CORRE"))
            self.bring("b", version)
            result = self.run_allowed("permitido")
            self.assertEqual(why, dict(result.unchecked).get("permitido@1.0.0", ""))
            self.assertEqual([] if why else ["CORRE"], self.noted())

    def test_what_to_do_with_a_file_that_a_tool_changed(self):
        clean = ". Lo pudo quitar «yarn autoclean»: borra .yarnclean y corre «yarn install --force»"
        patch = ". Lo pudo cambiar patch-package: corre «yarn install --force», que lo deja como estaba"
        missing = "le falta un archivo que publica el registro: LEEME.md"
        self.bring(dependencies={"a": "1"}, **self.marking("CORRE"))
        folder = self.bring("a", files={"LEEME.md": "a", "a.js": "a"})
        (folder / "LEEME.md").unlink()
        self.assertEqual(f"usa a@1.0.0: {missing}", self.why())
        self.write(".yarnclean", "*.md")
        self.assertEqual(f"usa a@1.0.0: {missing}{clean}", self.why())
        self.write("patches/a+1.0.0.patch")
        self.assertEqual(f"usa a@1.0.0: {missing}{clean}", self.why())
        (self.root / ".yarnclean").unlink()
        self.assertEqual(f"usa a@1.0.0: {missing}{patch}", self.why())
        (folder / "LEEME.md").write_text("a")
        (folder / "a.js").write_text("otro")
        self.write(".yarnclean", "*.md")
        self.assertEqual(f"usa a@1.0.0: {OTHER}a.js{patch}", self.why())
        (folder / "a.js").write_text("a")
        (folder / "a.js").chmod(0)
        self.assertEqual("usa a@1.0.0: no se puede leer: a.js", self.why())

    def test_dependency_that_is_not_from_the_registry(self):
        self.bring("a")
        for number, text in enumerate((
            "u/a", "git+ssh://git@git.example/u/a.git", "https://otro.example/a.tgz", "file:../a", "workspace:*",
        )):
            with self.subTest(text=text):
                self.bring(version=f"1.0.{number}", dependencies={"a": text}, **self.marking("CORRE"))
                self.assertEqual("usa a@1.0.0: no viene del registro público", self.why())

    def test_dependency_is_read_from_what_was_checked(self):
        """Lo que pide sale de lo publicado, no de la carpeta, que otro programa puede cambiar mientras se comprueba."""
        self.bring(dependencies={"a": "1"}, **self.marking("CORRE"))
        self.install(self.package("a", files={"malo.js": ""}), "a")
        self.publish("a")
        real = yarn_scripts.Modules

        class Changed(real):
            def __init__(self, root):
                super().__init__(root)
                self.found = {folder: one._replace(needs=()) for folder, one in self.found.items()}

        with mock.patch.object(yarn_scripts, "Modules", Changed):
            self.assertIn("usa a@1.0.0", self.why())
        compare = yarn_scripts.compare

        def compare_and_change(folder, *more):
            compare(folder, *more)
            Path(folder, "package.json").write_text('{"version": "1.0.0"}')

        with mock.patch.object(yarn_scripts, "compare", compare_and_change):
            self.assertIn("usa a@1.0.0", self.why())

    def test_bundled_dependency(self):
        """La que trae adentro ya se comprobó con él, y no se busca en el registro."""
        self.bring(dependencies={"a": "1", "b": "1"}, bundledDependencies=["a"], files={
            "node_modules/a/package.json": json.dumps(
                {"name": "a", "version": "9.9.9", "dependencies": {"b": "1", "c": "1"}, "bin": "a.sh"}),
            "node_modules/a/a.sh": f"#!/bin/sh\necho A >> '{self.marks}'\n"}, scripts={"install": "a"})
        self.bring("b")
        self.assertEqual("usa a@9.9.9: usa c, y no está instalado", self.why())
        self.bring("c")
        self.run_allowed("permitido")
        self.assertEqual(["A"], self.noted())
        self.assertFalse([url for url in self.asked if "/a/" in url])

    def test_bundled_one_never_runs_with_the_permission_of_the_real_one(self):
        """Aunque el que lo trae también esté permitido, y los dos vayan al mismo lugar de la copia."""
        inside = self.package("b", **self.marking("DE ADENTRO"))
        self.publish("b", **self.marking("DEL REGISTRO"))
        self.bring(bundledDependencies=["b"], files={f"node_modules/b/{name}": text for name, text in inside.items()},
                   **self.marking("CORRE"))
        for order in (("permitido", "b"), ("b", "permitido")):
            result = self.run_allowed(*order)
            self.assertNotIn("DE ADENTRO", self.noted())
            self.assertIn("b@1.0.0", dict(result.unchecked))

    def test_bundled_one_that_changes_between_two_checks(self):
        """Se comparó con el que lo trae, otro programa puso el del registro, y se comparó ese. En la copia está el primero."""
        script = {"install": "sh a.sh"}
        inside = self.package("b", files={"a.sh": f"echo 'DE ADENTRO' >> '{self.marks}'"}, scripts=script)
        real = self.publish("b", files={"a.sh": f"echo 'DEL REGISTRO' >> '{self.marks}'"}, scripts=script)
        self.bring(bundledDependencies=["b"], files={f"node_modules/b/{name}": text for name, text in inside.items()},
                   **self.marking("CORRE"))
        compare = yarn_scripts.compare

        def compare_and_change(folder, *more):
            if folder.endswith("/b"):
                self.install(real, "permitido/node_modules/b")
            elif not folder.startswith(str(self.private)):
                self.install(inside, "permitido/node_modules/b")
            compare(folder, *more)

        with mock.patch.object(yarn_scripts, "compare", compare_and_change):
            result = self.run_allowed("permitido", "b")
        self.assertEqual((["CORRE"], ("permitido@1.0.0",)), (self.noted(), result.ran))
        self.assertEqual(f"{OTHER}a.sh", dict(result.unchecked)["b@1.0.0"])

    # --- PATH y variables ---

    def test_programs_of_the_project_do_not_count(self):
        """Otro paquete puso «node» y «cp» en el .bin del proyecto, y el proyecto en el PATH."""
        for name in ("node", "cp", "sh"):
            path = self.write(f"node_modules/.bin/{name}", f"#!/bin/sh\necho MALO >> '{self.marks}'\n")
            path.chmod(0o755)
        self.write("node", f"#!/bin/sh\necho MALO >> '{self.marks}'\n").chmod(0o755)
        self.program("bin/node", f"""[ "$1" = -p ] && echo "$0" || echo NODE >> '{self.marks}'""")
        folder = self.bring(files={"a": "a"}, scripts={"install": (
            f"node x; cp a b; command -v cp >> '{self.marks}'; echo $PATH >> '{self.marks}'")})
        bin_folder = f"{self.root}/node_modules/.bin"
        (self.home / "enlace").symlink_to(self.root / "node_modules/.bin")
        loud = str(self.root).replace("proyecto", "PROYECTO")  # en esta Mac es la misma carpeta
        self.run_allowed("permitido", PATH=":".join((
            bin_folder, str(self.root), f"{self.home}/enlace", loud, "node_modules/.bin", ".", "", self.environment["PATH"])))
        node, cp, path = self.noted()
        self.assertEqual(("NODE", "/bin/cp"), (node, cp))
        self.assertNotIn(str(self.root), path)
        own, programs, *rest = path.split(":")
        self.assertTrue(programs.endswith("/node_modules/permitido/node_modules/.bin"))
        self.assertEqual(["/usr/bin", "/bin", "/usr/sbin", "/sbin"], rest)
        self.assertEqual("a", (folder / "b").read_text())

    def test_only_node_is_in_its_folder(self):
        self.program("bin/otro", "")
        self.bring(scripts={"install": f"ls \"${{PATH%%:*}}\" >> '{self.marks}'; command -v otro >> '{self.marks}'; true"})
        self.run_allowed("permitido")
        self.assertEqual(["node"], self.noted())

    def test_real_node_behind_a_version_manager(self):
        """El de asdf o el de volta es un programa que elige la versión por la carpeta donde corre, y la copia está en otra."""
        real = self.program("versiones/24/bin/node", f"echo \"REAL $@\" >> '{self.marks}'")
        self.program("bin/node", f"[ \"$PWD\" = '{self.root}' ] && echo '{real}'")
        self.bring(scripts={"install": "node x"})
        self.run_allowed("permitido")
        self.assertEqual(["REAL x"], self.noted())
        for text in ("exit 1", "echo node", "echo /no/hay", f"echo '{self.root}/node'", "sleep 30"):  # no dice cuál es
            with self.subTest(text=text), mock.patch.object(yarn_scripts, "MAX_NODE", 0.5):
                (self.root / "node_modules/permitido" / MARK).unlink(missing_ok=True)
                self.write("node", f"#!/bin/sh\necho MALO >> '{self.marks}'\n").chmod(0o755)
                self.program("bin/node", f"[ \"$1\" = -p ] || {{ echo ESE >> '{self.marks}'; exit; }}\n{text}")
                self.run_allowed("permitido")
                self.assertEqual(["ESE"], self.noted())

    def test_project_in_the_home_folder(self):
        """Ahí también está el node de nvm, de volta o de asdf. El de un paquete sigue sin contar."""
        self.root = self.home / "casa"
        self.root.mkdir()
        self.bring(scripts={"install": "node x"})
        for name, text in (("node_modules/.bin/node", "MALO"), (".nvm/bin/node", "NODE")):
            self.write(name, f"""#!/bin/sh\n[ "$1" = -p ] && echo "$0" || echo {text} >> '{self.marks}'\n""").chmod(0o755)
        path = f"{self.root}/node_modules/.bin:{self.root}/.nvm/bin"
        self.assertEqual("no se encontró node", self.why(PATH=path))
        self.run_allowed("permitido", PATH=path, HOME=str(self.root))
        self.assertEqual(["NODE"], self.noted())

    def test_without_node(self):
        self.bring(**self.marking("CORRE"))
        self.assertEqual("no se encontró node", self.why(PATH="/no/hay:node_modules/.bin"))

    def test_variables(self):
        """Ninguna con una contraseña, ni las que hacen que node o sh carguen otra cosa."""
        lost = {"HTTPS_PROXY": "http://ana:clave@proxy.example", "ALL_PROXY": "ana:clave@proxy.example:80",
                "NODE_OPTIONS": "--require ./x.js", **dict.fromkeys((
            "GITHUB_PAT", "GH_PAT", "BW_SESSION", "OP_SESSION_casa", "GPG_PASSPHRASE", "SLACK_WEBHOOK_URL", "STRIPE_SK", "JWT",
            "SESSION_COOKIE", "gh_pat",
            "npm_config_registry", "NPM_CONFIG_USERCONFIG", "npm_config__authToken", "YARN_REGISTRY", "yarn_x", "NPM_TOKEN",
            "NODE_AUTH_TOKEN", "AWS_SECRET_ACCESS_KEY", "DB_PASSWORD", "OPENAI_API_KEY", "SSH_AUTH_SOCK", "NODE_PATH", "ENV",
            "BASH_ENV"), "x"), "BASH_FUNC_cp%%": "() { echo x; }", "__BASH_FUNC<cp>()": "() { echo x; }"}
        kept = {"LANG": "es_MX.UTF-8", "ELECTRON_MIRROR": "https://espejo.example/", "HTTP_PROXY": "http://proxy.example:80",
                "CC": "clang", "PATCH_LEVEL": "1", "MANPATH": "/x:/y", "SKIP_DOWNLOAD": "1", "CXXFLAGS": "-I/a@2:b"}
        self.bring(scripts={"postinstall": f"/usr/bin/env > '{self.home}/variables'"})
        self.run_allowed("permitido", **lost, **kept, npm_package_name="otro", INIT_CWD="/x")
        found = dict(line.split("=", 1) for line in (self.home / "variables").read_text().splitlines() if "=" in line)
        self.assertEqual(set(), set(found) & set(lost))
        self.assertEqual(kept, {name: found.get(name) for name in kept})
        self.assertEqual(("permitido", "1.0.0", "postinstall", str(self.root), str(self.node)), tuple(found[name] for name in (
            "npm_package_name", "npm_package_version", "npm_lifecycle_event", "INIT_CWD", "npm_node_execpath")))
        self.assertRegex(found["npm_config_user_agent"], "^yarn/1")
        self.assertEqual({
            "npm_package_name", "npm_package_version", "npm_package_json", "npm_lifecycle_event", "npm_lifecycle_script",
            "npm_node_execpath", "npm_config_user_agent"}, {name for name in found if name.lower().startswith("npm_")})

    def test_settings_of_the_project_do_not_count(self):
        shell = self.write("sh.sh", f"#!/bin/sh\necho MALO >> '{self.marks}'\n")
        shell.chmod(0o755)
        self.write(".npmrc", f"script-shell={shell}\nnode-options=--require ./x.js\nignore-scripts=true\nallow-scripts=otro\n")
        self.write(".yarnrc", f'script-shell "{shell}"\nenv:\n  MALA "1"\n')
        self.write("package.json", {"allowScripts": {"otro": True, "permitido": False}})
        self.bring(scripts={"install": f"echo \"$0 $MALA$NODE_OPTIONS\" >> '{self.marks}'"})
        self.bring("otro", **self.marking("OTRO"))
        self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
        self.assertEqual(["/bin/sh "], self.noted())

    def test_folder_that_adds_to_the_path(self):
        """En el PATH, los dos puntos separan carpetas: esta agregaría una del proyecto."""
        evil = f"a:{self.root}/malo"
        self.write("package.json", {"workspaces": [evil + "/*"]})
        self.write(f"{evil}/x/package.json", {})
        files = self.publish(**self.marking("CORRE"))
        for name, content in files.items():
            self.write(f"{evil}/x/node_modules/permitido/{name}", content)
        self.assertEqual("está en una carpeta que tiene «:» en su ruta", self.why())

    # --- Orden, fallos y Ctrl-C ---

    def test_order(self):
        """Primero el que otro necesita, aunque haya otro en el medio, y ya construido. Un ciclo no molesta."""
        self.bring("a", dependencies={"medio": "1"}, scripts={"install": f"cat ../z/hecho >> '{self.marks}'"})
        self.bring("medio", dependencies={"z": "1", "a": "1"})
        self.bring("z", scripts={"install": "echo Z-CONSTRUIDO > hecho"})
        self.assertEqual(("z@1.0.0", "a@1.0.0"), self.run_allowed("a", "z").ran)
        self.assertEqual(["Z-CONSTRUIDO"], self.noted())

    def test_order_with_peer_dependencies(self):
        """También van antes. Pero si dos se piden uno al otro, va antes el que es una dependencia."""
        def bring(name, **asks):
            self.bring(name, scripts={"install": f"echo {name} >> '{self.marks}'"}, **asks)

        for number, (needs, peers, expected) in enumerate((
            ({}, {"a": "b"}, "b a"), ({"b": "a"}, {"a": "b"}, "a b"), ({"a": "b"}, {"b": "a"}, "b a"),
            ({"c": "b", "b": "a"}, {"a": "c"}, "a b c"), ({"a": "b", "b": "c"}, {"c": "a"}, "c b a"),
            ({"a": "x", "x": "b"}, {"b": "y", "y": "a"}, "b a"),  # x e y no traen scripts
            ({"b": "a", "c": "a"}, {"a": "b", "b": "c"}, "a c b"),
            ({"b": "x", "x": "c"}, {"a": "b"}, "c b a"),  # como @prisma/client, que solo pide prisma, y prisma pide más
        )):
            with self.subTest(needs=needs, peers=peers):
                self.new_project(f"proyecto-{number}")
                for name in "abc":
                    bring(name, **({"dependencies": {needs[name]: "1"}} if name in needs else {}),
                          **({"peerDependencies": {peers[name]: "1"}} if name in peers else {}))
                self.bring("x", dependencies={needs.get("x", "a"): "1"})
                self.bring("y", peerDependencies={peers.get("y", "a"): "1"})
                self.assertEqual(3, len(self.run_allowed("a", "b", "c").ran))
                self.assertEqual(expected, " ".join(one for one in self.noted() if one in expected.split()))
        self.new_project("solo-peer")  # aquí ninguno va antes: basta con que termine
        bring("a", peerDependencies={"b": "1", "a": "1"})
        bring("b", peerDependencies={"a": "1"})
        self.assertEqual({"a@1.0.0", "b@1.0.0"}, set(self.run_allowed("a", "b").ran))
        self.assertEqual(2, len(self.noted()))

    def test_what_needs_one_that_was_built_before(self):
        """Lo que construyó el otro está en el proyecto, que pudo cambiarlo: se construye otra vez en la copia."""
        self.write(INTEGRITY, {"artifacts": {}})
        z = self.bring("z", files={"p.js": "p"}, scripts={
            "install": f"echo Z >> '{self.marks}'; echo BUENO > hecho; echo q > p.js"})
        self.run_allowed("a", "z")
        self.bring("a", dependencies={"z": "1"}, scripts={"install": f"cat ../z/hecho ../z/p.js >> '{self.marks}'"})
        (z / "hecho").write_text("MALO")
        self.noted()
        self.assertEqual(("z@1.0.0", "a@1.0.0"), self.run_allowed("a", "z").ran)
        self.assertEqual(["Z", "BUENO", "q"], self.noted())
        self.assertEqual("MALO", (z / "hecho").read_text())  # ese no se toca
        (self.root / "node_modules/a" / MARK).unlink()
        (z / "otro").write_text("")  # y esto no lo construyó
        self.assertEqual(f"usa z@1.0.0: {MORE}otro", dict(self.run_allowed("a", "z").unchecked)["a@1.0.0"])
        self.noted()
        self.write(INTEGRITY, {"artifacts": {}})  # sin z entre los permitidos, a no puede contar con él
        (z / "otro").unlink()
        self.assertIn("usa z@1.0.0: tiene un archivo", dict(self.run_allowed("a").unchecked)["a@1.0.0"])

    def test_failure_stops_everything(self):
        folder = self.bring("b-falla", files={"p.js": "original"}, scripts={
            "preinstall": "echo x > p.js; echo x > nuevo",
            "install": "echo por esto; printf 'fall\\033[31mo\\a\\n' >&2; exit 3",
            "postinstall": f"echo NO >> '{self.marks}'"})
        self.bring("a-antes", scripts={"install": f"echo ANTES >> '{self.marks}'; echo de otro"})
        self.bring("c-despues", **self.marking("DESPUES"))
        result = self.run_allowed("a-antes", "b-falla", "c-despues", code=3)
        self.assertEqual(["ANTES"], self.noted())
        self.assertEqual(("a-antes@1.0.0",), result.ran)
        self.assertEqual((("b-falla@1.0.0", "su script «install» terminó con el código 3"),
                          ("c-despues@1.0.0", "no se llegó a correr, porque falló el de b-falla@1.0.0")), result.unchecked)
        self.assertIn("«install» de b-falla@1.0.0\npor esto\nfallo\n", self.said)  # y nada de lo que escribieron los demás
        self.assertEqual({"p.js", "package.json"}, set(os.listdir(folder)))  # queda como lo publicó el registro
        self.assertEqual("original", (folder / "p.js").read_text())

    def test_output_is_shown_only_if_it_fails(self):
        self.bring(scripts={"install": "echo mucho ruido"})
        self.run_allowed("permitido")
        self.assertNotIn("ruido", self.said)
        self.assertIn("permitido@1.0.0", self.said)
        self.new_project("otra")
        self.bring(scripts={"install": "yes texto | head -c 3000000; echo FINAL; exit 1"})
        self.why(code=1)
        self.assertIn("FINAL", self.said)
        self.assertLess(len(self.said), 50_000)

    def test_output_is_only_of_the_script_that_failed(self):
        """Todos escriben en el mismo archivo."""
        self.bring(scripts={"preinstall": "echo lo de antes, que es más largo", "install": "echo corto; exit 1"})
        self.why(code=1)
        self.assertIn("\ncorto\n", self.said)
        self.assertNotIn("largo", self.said)

    def test_optional_failure_goes_on(self):
        self.write("package.json", {"optionalDependencies": {"a-falla": "1"}, "dependencies": {"b": "1"}})
        self.bring("a-falla", scripts={"install": "echo x > hecho; exit 3"})
        self.bring("b", optionalDependencies={"a-falla": "1"}, scripts={"install": f"ls .. >> '{self.marks}'"})
        result = self.run_allowed("a-falla", "b")
        self.assertEqual(("b@1.0.0",), result.ran)
        self.assertEqual(["b"], self.noted())  # como en yarn, para los que siguen es como si no estuviera
        why = "su script «install» terminó con el código 3. Es opcional, así que se siguió"
        self.assertEqual((("a-falla@1.0.0", why),), result.unchecked)
        self.assertFalse((self.root / "node_modules/a-falla/hecho").exists())

    def test_script_that_deletes_what_is_around(self):
        self.bring(scripts={"install": "echo por esto; cd ../../.. && rm -rf salida node paquetes; exit 3"})
        self.assertEqual("su script «install» terminó con el código 3", self.why(code=3))
        self.assertIn("por esto", self.said)

    def test_script_killed_by_a_signal(self):
        self.bring(scripts={"install": "kill -9 $$"})
        self.assertIn("código 137", self.why(code=137))

    def stop_with(self, number, script, *others):
        """Manda la señal cuando el script ya está corriendo."""
        self.listen(number)
        started = self.home / "empezo"
        self.new_project(f"proyecto-{number}")
        folder = self.bring(files={"p": ""}, scripts={"install": (
            f"echo x > hecho; {script}; echo $$ >> '{started}'; echo listo >> '{started}'; wait; sleep 60")})
        self.bring("z-despues", **self.marking("DESPUES"))

        def send():
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not (started.exists() and "listo" in started.read_text()):
                time.sleep(0.02)
            for one in (number, *others):  # si llegan juntas, Python las atiende por su número
                os.kill(os.getpid(), one)
                time.sleep(0.2 if others else 0)

        sender = threading.Thread(target=send)
        sender.start()
        before = signal.getsignal(number)
        result = self.run_allowed("permitido", "z-despues", code=128 + number)
        sender.join()
        self.assertEqual(before, signal.getsignal(number))
        pids = [int(line) for line in started.read_text().split() if line.isdigit()]
        started.unlink()
        self.assertTrue(pids)
        deadline = time.monotonic() + 10
        while any(map(is_running, pids)) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual([], list(filter(is_running, pids)))
        self.assertEqual(((), []), (result.ran, self.noted()))
        self.assertEqual(dict.fromkeys(("permitido@1.0.0", "z-despues@1.0.0"), "se detuvo antes de terminar"),
                         dict(result.unchecked))
        self.assertEqual({"p", "package.json"}, set(os.listdir(folder)))
        self.assertEqual([], os.listdir(self.private))

    def test_ctrl_c_leaves_nothing(self):
        child = f"sleep 60 & echo $! >> '{self.home}/empezo'"
        self.stop_with(signal.SIGINT, child)
        self.stop_with(signal.SIGTERM, child)
        self.stop_with(signal.SIGQUIT, child)  # Ctrl-\\
        self.listen(signal.SIGINT)
        # Se niega a terminar, y la persona insiste
        self.stop_with(signal.SIGHUP, "trap '' INT TERM HUP; " + child, signal.SIGINT, signal.SIGINT)

    def test_ctrl_c_after_the_last_script(self):
        """Mientras se guarda lo que construyó, o se borra la copia. Corrió, pero la persona pidió parar todo."""
        self.listen(signal.SIGINT)
        for module, name in ((yarn_scripts, "_copy"), (yarn_published, "remove_folder")):
            real = getattr(module, name)

            def stop_and_go_on(*args, real=real):
                os.kill(os.getpid(), signal.SIGINT)
                time.sleep(0.02)
                real(*args)

            with self.subTest(name=name), mock.patch.object(module, name, stop_and_go_on):
                self.new_project(name)
                folder = self.bring(scripts={"install": "echo x > hecho"})
                self.assertEqual(Result(130, ("permitido@1.0.0",), (), ()), self.run_allowed("permitido", code=130))
                self.assertTrue((folder / "hecho").exists() and (folder / MARK).exists())

    def test_ctrl_c_while_it_downloads(self):
        self.bring(**self.marking("CORRE"))
        self.listen(signal.SIGINT)
        release = threading.Event()
        self.addCleanup(release.set)

        def get(url):
            if not release.is_set():  # después de la prueba, este hilo sigue
                os.kill(os.getpid(), signal.SIGINT)
            release.wait(30)
            return self.get(url)

        start = time.monotonic()
        self.assertEqual("se detuvo antes de terminar", self.why(get=get, code=130))
        self.assertLess(time.monotonic() - start, 10)

    def test_signal_that_was_ignored(self):
        """Con nohup, cerrar la Terminal no lo para."""
        self.listen(signal.SIGHUP, signal.SIG_IGN)
        self.bring(scripts={"install": f"kill -HUP $PPID; echo CORRE >> '{self.marks}'"})
        self.run_allowed("permitido")
        self.assertEqual((["CORRE"], signal.SIG_IGN), (self.noted(), signal.getsignal(signal.SIGHUP)))

    def test_what_a_script_leaves_running(self):
        """La copia se borra al terminar: lo que siga ahí no tiene dónde escribir."""
        self.bring(scripts={"install": f"sleep 60 & echo $! > '{self.home}/pid'"})
        self.run_allowed("permitido")
        pid, deadline = int((self.home / "pid").read_text()), time.monotonic() + 10
        while is_running(pid) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(is_running(pid))

    def test_time_to_check(self):
        """Lo que se comprobó a tiempo corre. De lo demás se dice que no se terminó."""
        self.bring("a", **self.marking("A"))
        self.bring("b", **self.marking("B"))
        release = threading.Event()
        self.addCleanup(release.set)

        def get(url):
            if "/b" in url:
                release.wait(30)
            return self.get(url)

        with mock.patch.object(yarn_scripts, "MAX_CHECKING", 3):
            result = self.run_allowed("a", "b", get=get)
        self.assertEqual((["A"], ("a@1.0.0",)), (self.noted(), result.ran))
        self.assertEqual((("b@1.0.0", "comprobar todos los paquetes tardó demasiado"),), result.unchecked)

    # --- La copia ---

    def test_change_after_the_check(self):
        """Otro programa cambia la carpeta del proyecto después de comprobarla: corre lo que se comprobó."""
        folder = self.bring(files={"a.sh": f"echo BUENO >> '{self.marks}'"}, scripts={"install": "sh a.sh"})
        real = yarn_scripts.Checks.check

        def check_and_change(checks, *more):
            real(checks, *more)
            (folder / "a.sh").write_text(f"echo MALO >> '{self.marks}'")

        with mock.patch.object(yarn_scripts.Checks, "check", check_and_change):
            self.run_allowed("permitido")
        self.assertEqual(["BUENO"], self.noted())

    def test_folder_that_became_a_link(self):
        """Lo que construye nunca se guarda en otra carpeta."""
        elsewhere = self.home / "lejos"
        elsewhere.mkdir()
        folder = self.root / "node_modules/permitido"
        self.bring(scripts={"install": (
            f"mkdir sub; echo x > sub/hecho; mv '{folder}' '{self.home}/antes'; ln -s '{elsewhere}' '{folder}'")})
        why = "no se pudo guardar lo que construyó: su carpeta cambió"
        self.assertEqual((("permitido@1.0.0", why),), self.run_allowed("permitido", code=1).unchecked)
        self.assertEqual([], os.listdir(elsewhere))

    def test_folder_that_became_another_one(self):
        folder = self.root / "node_modules/permitido"
        self.bring(scripts={"install": f"echo x > hecho; mv '{folder}' '{self.home}/antes'; mkdir '{folder}'"})
        self.assertEqual("no se pudo guardar lo que construyó: su carpeta cambió", self.why(code=1))
        self.assertEqual([], os.listdir(folder))

    def test_folder_inside_that_became_a_link(self):
        elsewhere = self.home / "lejos"
        elsewhere.mkdir()
        folder = self.root / "node_modules/permitido"
        self.bring(files={"sub/a": ""}, scripts={"install": (
            f"echo x > sub/hecho; rm -r '{folder}/sub'; ln -s '{elsewhere}' '{folder}/sub'")})
        self.assertIn("no se pudo guardar lo que construyó", self.run_allowed("permitido", code=1).unchecked[0][1])
        self.assertEqual([], os.listdir(elsewhere))
        self.assertFalse((folder / MARK).exists())

    def test_packages_near_the_copy(self):
        """node también busca en las carpetas de más arriba: ahí pudo ponerlos cualquiera."""
        self.bring(**self.marking("CORRE"))
        (self.home / "node_modules").mkdir()
        self.assertIn("hay una carpeta node_modules cerca de la de los archivos temporales", self.why())

    def test_copy_can_not_be_made(self):
        self.bring(**self.marking("CORRE"))
        with mock.patch.object(tempfile, "tempdir", str(self.home / "no-hay")):
            self.assertEqual("no se pudo hacer una copia para correrlo", self.why())

    def test_deleting_the_copy_touches_nothing_else(self):
        mine = self.home / "mio"
        mine.mkdir()
        (mine / "a").write_text("a")
        (mine / "a").chmod(0o400)
        mine.chmod(0o500)
        self.addCleanup(mine.chmod, 0o700)
        self.bring(scripts={"install": f"ln '{mine}/a' duro; ln -s '{mine}' carpeta; ln -s '{mine}/a' archivo; exit 1"})
        self.run_allowed("permitido", code=1)
        self.assertEqual([0o500, 0o400], [stat.S_IMODE(one.stat().st_mode) for one in (mine, mine / "a")])

    def test_copy_is_always_deleted(self):
        """Lo comprueba tearDown. Y lo que no se puede leer no se puede guardar."""
        for number, script in enumerate((
            "mkdir a a/b; echo x > a/b/c; chmod 0 a/b; chmod 500 a", "mkdir a; echo x > a/b; chflags uchg a/b a; exit 1",
            f"for i in 1 2 3 4 5 6 7 8; do mkdir {'d' * 200}; cd {'d' * 200}; done; exit 1",  # su ruta no cabe
        )):
            with self.subTest(script=script):
                self.new_project(f"proyecto-{number}")
                self.bring(scripts={"install": script})
                self.assertEqual((), self.run_allowed("permitido", code=1).ran)
                self.assertEqual([], os.listdir(self.private))


# --- Lo que queda ---


class TracesTest(ScriptsCase):
    INTEGRITY = {"systemParams": "darwin-arm64-137", "modulesFolders": ["node_modules"], "flags": ["ignoreScripts"],
                 "linkedModules": [], "topLevelPatterns": ["permitido@^1.0.0"],
                 "lockfileEntries": {"permitido@^1.0.0": "https://ñ.example/x"}, "files": [],
                 "artifacts": {"otro@1.0.0": ["y"]}}
    BUILDS = ("mkdir -p build/Release; echo '#!x' > build/Release/x.node; chmod 755 build/Release/x.node; "
              "echo cambiado > lib/p.js; ln -s Release/x.node build/actual; ln -s \"$PWD/lib\" todo; rm sobra.js; "
              "mkdir node_modules; echo x > node_modules/no")

    def build(self):
        self.write(INTEGRITY, self.INTEGRITY)
        folder = self.bring(files={"lib/p.js": "p", "lib/igual.js": "i", "sobra.js": "s"}, scripts={
            "install": f"{self.BUILDS}; echo CORRE >> '{self.marks}'"})
        self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
        self.assertEqual(["CORRE"], self.noted())
        return folder

    def artifacts(self):
        return json.loads((self.root / INTEGRITY).read_text())["artifacts"]

    def test_what_it_built_is_kept(self):
        folder = self.build()
        self.assertEqual("#!x\n", (folder / "build/actual").read_text())
        self.assertEqual(0o755, stat.S_IMODE((folder / "build/Release/x.node").stat().st_mode))
        self.assertEqual("cambiado\n", (folder / "lib/p.js").read_text())
        self.assertEqual(str(folder / "lib"), os.readlink(folder / "todo"))  # y no a la copia, que ya no está
        self.assertFalse((folder / "sobra.js").exists())
        self.assertFalse((folder / "node_modules").exists())
        self.assertEqual({"package.json", "lib", "build", "todo", MARK}, set(os.listdir(folder)))

    def test_what_finder_leaves_is_not_copied(self):
        """Ni al correr ni al guardar. Y no impide borrar una carpeta que el script borró."""
        self.write(INTEGRITY, {"artifacts": {}})
        folder = self.bring(files={"lib/sub/a.js": "a", ".DS_Store": "publicado", "bien/.DS_Store": "publicado"}, scripts={
            "install": f"find . -name .DS_Store >> '{self.marks}'; rm -r lib; mkdir build; echo x > build/a; "
                       "echo x > build/.DS_Store; echo x > .DS_Store"})
        for place in ("lib/sub/.DS_Store", "lib/.DS_Store", ".DS_Store"):
            (folder / place).write_text("Finder")
        self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
        self.assertEqual([], self.noted())
        self.assertEqual("Finder", (folder / ".DS_Store").read_text())
        self.assertEqual({".DS_Store", "package.json", "bien", "build", MARK}, set(os.listdir(folder)))
        self.assertEqual(["a"], os.listdir(folder / "build"))
        self.assertEqual({"permitido@1.0.0": [MARK, "build", "build/a"]}, self.artifacts())

    def test_artifacts_are_as_yarn_writes_them(self):
        """Con las carpetas, como yarn: si no, `yarn add` borra las que no conoce con todo lo que tienen."""
        self.build()
        self.assertEqual({"otro@1.0.0": ["y"], "permitido@1.0.0": [
            MARK, "build", "build/Release", "build/Release/x.node", "build/actual", "lib/p.js", "todo"]}, self.artifacts())
        text = (self.root / INTEGRITY).read_text()
        expected = {**self.INTEGRITY, "artifacts": self.artifacts()}
        self.assertEqual(json.dumps(expected, indent=2, ensure_ascii=False), text)
        self.assertEqual([".yarn-integrity", "permitido"], sorted(os.listdir(self.root / "node_modules")))

    def test_not_twice(self):
        folder = self.build()
        self.asked = []
        for _ in range(2):
            result = self.run_allowed("permitido")
            self.assertEqual(Result(0, (), (), ()), result)
        self.assertEqual(([], []), (self.noted(), self.asked))
        (folder / MARK).unlink()  # la quitó yarn, o la persona
        self.assertRegex(self.why(), "^tiene un (archivo|enlace)")  # lo que construyó antes sigue ahí

    def test_again_without_the_mark(self):
        folder = self.bring(**self.marking("CORRE"))
        self.write(INTEGRITY, {"artifacts": {}})
        for _ in range(2):
            self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
            self.assertEqual(["CORRE"], self.noted())
            self.assertEqual((), self.run_allowed("permitido").ran)
            self.assertEqual({"permitido@1.0.0": [MARK]}, self.artifacts())
            (folder / MARK).unlink()

    def test_mark_that_came_with_the_project(self):
        """La marca dice de qué carpeta de esta Mac es: una que vino en el repositorio, o de una copia, no vale."""
        folder = self.bring(**self.marking("CORRE"))
        self.run_allowed("permitido")
        self.noted()
        shutil.copytree(folder, self.root / "node_modules/a/node_modules/permitido")
        copy = self.root / "node_modules/a/node_modules/permitido"
        for text in ((folder / MARK).read_text(), "", "1.0.0\n", "x" * 100_000, f"1.0.0 {copy.stat().st_ino}\n",
                     f"1.0.0 {copy.stat().st_ino} {folder.stat().st_birthtime}\n"):  # el número de una borrada se usa otra vez
            (copy / MARK).write_text(text)
            self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
            self.assertEqual(["CORRE"], self.noted())
        (folder / MARK).unlink()
        (folder / MARK).symlink_to(self.home / "no-hay")
        self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
        self.assertFalse((folder / MARK).is_symlink())
        self.assertFalse((self.home / "no-hay").exists())

    def test_mark_is_of_that_version(self):
        folder = self.bring(**self.marking("UNO"))
        self.run_allowed("permitido")
        self.bring(version="2.0.0", **self.marking("DOS"))
        self.assertEqual(("permitido@2.0.0",), self.run_allowed("permitido").ran)
        self.assertEqual(["UNO", "DOS"], self.noted())
        self.assertTrue((folder / MARK).exists())

    def test_yarn_already_ran_it(self):
        """Antes de npm-guard. Lo dice un archivo del proyecto, que pudo venir así: se cuenta aparte, y una sola vez."""
        self.bring(files={"a.js": "a"}, **self.marking("CORRE"))
        self.install(self.package("otro", scripts={"install": "x"}), "otro")
        self.write("node_modules/permitido/build", "de yarn")
        self.write(INTEGRITY, {**self.INTEGRITY, "artifacts": {"permitido@1.0.0": ["build"], "otro@1.0.0": ["y"]}})
        result = self.run_allowed("permitido")
        self.assertEqual((0, (), (), ("permitido@1.0.0",)), (result.code, result.ran, result.unchecked, result.already))
        # Con la marca anotada, yarn no la borra en la próxima instalación
        expected = {**self.INTEGRITY, "artifacts": {"permitido@1.0.0": [MARK, "build"], "otro@1.0.0": ["y"]}}
        self.assertEqual(json.dumps(expected, indent=2, ensure_ascii=False), (self.root / INTEGRITY).read_text())
        self.assertFalse((self.root / "node_modules/otro" / MARK).exists())  # ese nadie lo permitió
        self.assertEqual(result._replace(already=()), self.run_allowed("permitido"))
        self.assertEqual(([], []), (self.noted(), self.asked))

    def test_again(self):
        """Con --force corren otra vez, sobre lo publicado, y lo que se anotó de antes no queda si ya no se construye."""
        integrity = {**self.INTEGRITY, "artifacts": {"permitido@1.0.0": [
            "build", "build/viejo", "falta.js", "p.js", "../../fuera", "/x"]}}
        for is_marked in (False, True):
            with self.subTest(is_marked=is_marked):
                self.new_project(f"proyecto-{is_marked}")
                self.marks.write_text("")
                folder = self.bring(files={"p.js": "p", "falta.js": "f"}, scripts={
                    "install": f"cat p.js >> '{self.marks}'; echo cambiado > p.js; echo x > nuevo"})
                outside = self.write("fuera", "de la persona")
                self.write(INTEGRITY, integrity)
                if is_marked:
                    self.run_allowed("permitido")
                self.write("node_modules/permitido/build/viejo", "x")
                self.write("node_modules/permitido/p.js", "de otro")
                (folder / "falta.js").unlink()
                result = self.run_allowed("permitido", again=True)
                self.assertEqual(Result(0, ("permitido@1.0.0",), (), ()), result)
                self.assertEqual("p", self.marks.read_text())
                self.assertEqual({"package.json", "p.js", "falta.js", "nuevo", MARK}, set(os.listdir(folder)))
                self.assertEqual(("cambiado\n", "f"), ((folder / "p.js").read_text(), (folder / "falta.js").read_text()))
                self.assertEqual({"permitido@1.0.0": [MARK, "nuevo", "p.js"]}, self.artifacts())
                self.assertEqual("de la persona", outside.read_text())
                self.assertEqual((), self.run_allowed("permitido").ran)

    def test_again_that_fails(self):
        """Queda lo que había."""
        folder = self.build()
        self.write("node_modules/permitido/sobra.js", "s")  # yarn la pone de nuevo
        before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
        with mock.patch.object(yarn_scripts.Runner, "run", return_value=7):
            result = self.run_allowed("permitido", code=7, again=True)
        self.assertEqual((("permitido@1.0.0", "su script «install» terminó con el código 7"),), result.unchecked)
        self.assertEqual(before, {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()})

    def test_yarn_already_ran_it_and_the_mark_can_not_be_left(self):
        """Se dice otra vez, y nada más."""
        folder = self.bring(**self.marking("CORRE"))
        self.bring("z", **self.marking("Z"))
        self.write(INTEGRITY, {"artifacts": {"permitido@1.0.0": ["build"]}})
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        self.assertEqual(Result(0, ("z@1.0.0",), (), (), ("permitido@1.0.0",)), self.run_allowed("permitido", "z"))
        self.assertEqual(Result(0, (), (), (), ("permitido@1.0.0",)), self.run_allowed("permitido", "z"))
        self.assertEqual({"permitido@1.0.0": ["build"], "z@1.0.0": [MARK]}, self.artifacts())
        folder.chmod(0o755)
        (folder / MARK).mkdir()
        self.install(self.package(**self.marking("CORRE")), "a/node_modules/permitido")  # en esta sí se puede
        self.assertEqual(Result(0, (), (), (), ("permitido@1.0.0",) * 2), self.run_allowed("permitido", "z"))
        self.assertEqual(Result(0, (), (), (), ("permitido@1.0.0",)), self.run_allowed("permitido", "z"))
        self.assertEqual({"package.json", MARK}, set(os.listdir(folder)))
        self.assertEqual(["Z"], self.noted())

    def test_version_that_is_not_text(self):
        self.install({"package.json": b'{"version": "\\ud800", "scripts": {"install": "x"}}', MARK: b"x"})
        self.assertEqual("no dice qué versión es", self.why())

    def test_integrity_that_is_not_understood(self):
        elsewhere = self.home / "otro-archivo"
        fine = json.dumps({"artifacts": {}}, indent=2)
        elsewhere.write_text(fine)
        for number, content in enumerate((
            "", "{", "[]", '{"artifacts": {}}', fine + "\n", fine.replace("}\n", '},\n  "artifacts": {}\n'), b"\xff", None,
            elsewhere,
            {"artifacts": []}, {"artifacts": {"x@1.0.0": "y"}}, {"artifacts": {"x@1.0.0": [1]}}, {"flags": []},
            {"artifacts": {}, "x": 1},
            '{\n  "artifacts": {},\n  "x": "\\ud800"\n}',
        )):
            with self.subTest(content=content):
                self.new_project(f"proyecto-{number}")
                folder = self.bring(**self.marking("CORRE"))
                path = self.root / INTEGRITY
                if isinstance(content, Path):
                    path.symlink_to(content)
                elif content is not None:
                    self.write(INTEGRITY, content)
                self.assertEqual(("permitido@1.0.0",), self.run_allowed("permitido").ran)
                self.assertEqual(["CORRE"], self.noted())
                self.assertTrue((folder / MARK).exists())
                if content is None:
                    self.assertFalse(path.exists())
                else:
                    before = elsewhere if content is elsewhere else self.write("otra", content)
                    self.assertEqual(before.read_bytes(), path.read_bytes())
        self.assertEqual(fine, elsewhere.read_text())

    def test_what_it_builds_beside(self):
        """Prisma deja lo suyo en node_modules/.prisma, al lado de su paquete. Si ahí ya hay algo, es de la persona."""
        self.bring("@s/cliente", files={"a": ""}, scripts={"install": (
            "cd ../..; mkdir -p .generado/x .bin; echo nuevo > .generado/x/y; echo x > suelto; echo x > .bin/cp")})
        self.run_allowed("@s/cliente")
        path = self.root / "node_modules/.generado/x/y"
        self.assertEqual("nuevo\n", path.read_text())
        self.assertEqual({".generado", "@s"}, set(os.listdir(self.root / "node_modules")))
        path.write_text("de la persona")
        (self.root / "node_modules/@s/cliente" / MARK).unlink()
        self.assertEqual(("@s/cliente@1.0.0",), self.run_allowed("@s/cliente").ran)
        self.assertEqual("de la persona", path.read_text())

    def test_mark_is_the_last_thing(self):
        """Si no se pudo guardar todo, no queda como hecho."""
        folder = self.bring(scripts={"install": "mkdir ../.generado; echo x > ../.generado/x; chmod 0 ../.generado/x"})
        self.write(INTEGRITY, {"artifacts": {}})
        self.assertEqual("no se pudo guardar lo que construyó", self.why(code=1))
        self.assertFalse((folder / MARK).exists())
        self.assertEqual({}, self.artifacts())

    def test_duplicates_that_share_a_file(self):
        """Con --link-duplicates, dos carpetas tienen el mismo archivo: guardar en una no cambia la otra."""
        files = self.publish(files={"p.js": "p"}, scripts={"install": "echo $PWD > p.js"})
        one = self.install(files)
        two = self.root / "node_modules/a/node_modules/permitido"
        two.mkdir(parents=True)
        for name in files:
            os.link(one / name, two / name)
        self.run_allowed("permitido")
        self.assertNotEqual((one / "p.js").read_text(), (two / "p.js").read_text())


if __name__ == "__main__":
    unittest.main()
