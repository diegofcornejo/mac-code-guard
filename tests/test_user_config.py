import contextlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "install"))

import user_config  # noqa: E402

# Los ocho que mac-code-guard permitía de fábrica hasta la 1.4.0. La lista base quedó vacía.
LEGACY = "esbuild,sharp,prisma,@prisma/client,@prisma/engines,bcrypt,@swc/core,fsevents".split(",")
TOKEN = "npm_" + "S3creto" * 5 + "12"  # inventado, y en partes: entero, quien busca credenciales lo toma por una
LINE = (
    '[[ -r "/Library/Application Support/MacCodeGuard/shell.zsh" ]] && '
    'source "/Library/Application Support/MacCodeGuard/shell.zsh"  # mac-code-guard'
)
FILES = {
    "npm": ".npmrc",
    "pnpm": "Library/Preferences/pnpm/config.yaml",
    "bun": ".bunfig.toml",
    "yarn": ".yarnrc.yml",
    "zshrc": ".zshrc",
}
PROTECTED = {  # lo que queda en un archivo que no existía
    "npm": "min-release-age=7\nstrict-allow-scripts=true\nallow-git=root\nallow-remote=root\n",
    "pnpm": "minimumReleaseAge: 10080\n",
    "bun": "[install]\nminimumReleaseAge = 604800\n",
    "yarn": "npmMinimalAgeGate: 10080\nenableScripts: false\n",
    "zshrc": LINE + "\n",
}


def npm_reads(text):
    """Lo que npm entiende de un .npmrc sencillo, como lo hace su paquete ini. Las de una [sección] van con su nombre."""
    found, section = {}, ""
    for line in re.split(r"[\r\n]+", text.lstrip("\ufeff")):
        if not line.strip() or line.strip()[0] in ";#":
            continue
        header = re.fullmatch(r"\[([^\]]*)\]\s*", line)
        if header:
            section = header[1] + "."
            continue
        key, equal, value = line.partition("=")
        key, value = section + key.strip(), re.split("[;#]", value)[0].strip().strip("'") if equal else "true"
        if key.endswith("[]"):
            found.setdefault(key[:-2], []).append(value)
        else:
            found[key] = value
    return found


def npm_rewrites(path, **changes):
    """Lo que hacen «npm login» y «npm config set»: escribir todo otra vez, sin comentarios ni repetidos.

    Un cambio vacío borra la clave, como hace npm.
    """
    found = npm_reads(path.read_text())
    found.update({key.replace("_", "-"): value for key, value in changes.items()})
    found = {key: value for key, value in found.items() if value or key.replace("-", "_") not in changes}
    lines = []
    for key, value in found.items():
        lines += [f"{key}[]={item}" for item in value] if isinstance(value, list) else [f"{key}={value}"]
    path.write_text("\n".join(lines) + "\n")


class ConfigCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.new_home("l'été dev")

    def new_home(self, name):
        self.home = self.tmp / name
        (self.home / "Library" / "Application Support").mkdir(parents=True)
        (self.home / "Library" / "Preferences").mkdir()
        self.data = self.home / "Library" / "Application Support" / "MacCodeGuard"
        self.npmrc = self.home / ".npmrc"

    def path(self, part):
        return self.home / FILES[part]

    def write(self, part, content):
        path = self.path(part)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def old_record(self, part, **changes):
        """Lo que anotó una versión anterior en protections.json: el registro entero, con esos campos."""
        record = {"before": {}, "added": [], "line": False, "newline": False, "created": False, "wrote": 7, **changes}
        self.data.mkdir(parents=True, exist_ok=True)
        path = self.data / "protections.json"
        records = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps({**records, part: record}))

    def run_config(self, *args, code=0):
        output, errors = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True) for _ in range(2))
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            result = user_config.main(list(args))
        said, failed = (stream.buffer.getvalue().decode() for stream in (output, errors))
        self.assertEqual(result, code, said + failed)
        self.assertNotIn("Traceback", failed)
        return said + failed

    def apply(self, part, *options, code=0):
        return self.run_config("apply", "--home", str(self.home), "--part", part, *options, code=code)

    def remove(self, part, code=0):
        return self.run_config("remove", "--home", str(self.home), "--part", part, code=code)

    def backups(self):
        return sorted(path for path in (self.data / "respaldos").rglob("*") if path.is_file())

    def everything(self):
        """Cada cosa del HOME, con lo que cambiaría si alguien la escribiera otra vez."""
        found = {}
        for path in sorted(self.home.rglob("*")):
            info = path.lstat()
            content = path.read_bytes() if stat.S_ISREG(info.st_mode) and info.st_mode & 0o400 else None
            found[str(path)] = (content, info.st_ino, info.st_mode, info.st_mtime_ns)
        return found

    @contextlib.contextmanager
    def nothing_changes(self):
        before = self.everything()
        yield
        self.assertEqual(before, self.everything())


class EveryPartTest(ConfigCase):
    def test_missing_files_are_created(self):
        for part, expected in PROTECTED.items():
            with self.subTest(part=part):
                self.apply(part)
                self.assertEqual(self.path(part).read_text(), expected)
                # «npm login» y «yarn npm login» escriben ahí la contraseña
                self.assertEqual(stat.S_IMODE(self.path(part).stat().st_mode), 0o600 if part in ("npm", "yarn") else 0o644)
        self.assertEqual(self.backups(), [])  # no había nada que respaldar

    def test_apply_twice_changes_nothing(self):
        for part in FILES:
            with self.subTest(part=part):
                self.write(part, "# mío\n")
                self.apply(part)
                with self.nothing_changes():
                    self.apply(part)

    def test_remove_undoes_only_our_lines(self):
        contents = {
            "npm": ("registry=https://x.com/\n//x.com/:_authToken=t\n\n; fin\n[una]\nallow-git=all\n",
                    "min-release-age=0 ; ya\nallow-git = all\nallow-scripts=foo, sharp@1.2.3\nstrict-allow-scripts=false\n",
                    "allow-scripts=\n", "allow-scripts[]=foo\nallow-scripts[]=sharp\n", "allow-scripts=foo,\n",
                    "allow-scripts=foo , ,\n", "allow-scripts=,\n", "allow-scripts='foo,'\n", "allow-scripts='foo, '\n"),
            "pnpm": ("# mío\nstoreDir: /x\nlista:\n- a\n- b\notra:\n  minimumReleaseAge: 5\n", "minimumReleaseAge: 60 # 1 h\n"),
            "bun": ('telemetry = false\n[install.scopes]\n"@x" = "y"\n', "[install] # mío\n# nota\nexact = true\n[run]\n",
                    "[install]\nminimumReleaseAge = 3600 # 1 h\n", "[install]\n"),
            "yarn": ("# mío\nnodeLinker: pnp\nlista:\n- a\n- b\notra:\n  npmMinimalAgeGate: 5\n  enableScripts: true\n",
                     "npmMinimalAgeGate: 60 # 1 h\nenableScripts: true\n", "enableScripts:  true #x\nplugins:\n  - path: x\n",
                     "enableScripts: false\n", "npmMinimalAgeGate: 20160\n", "---\n", "---\n# x\na: 1\n"),
            "zshrc": ("alias npm='npm --silent'\n", "\n\n"),
        }
        for part, texts in contents.items():
            for text in (*texts, "# é", "", "\n"):
                for content in (
                    text.encode(), text.rstrip("\n").encode(), text.replace("\n", "\r\n").encode(),
                    b"\xef\xbb\xbf" + text.encode(), b"# \xe9\xff\n" + text.encode(),
                ):
                    with self.subTest(part=part, content=content):
                        path = self.write(part, content)
                        self.apply(part)
                        self.assertNotEqual(path.read_bytes(), content)
                        self.remove(part)
                        self.assertEqual(path.read_bytes(), content)
                        self.assertFalse((self.data / "protections.json").exists())

    def test_what_the_person_changed_later_stays_and_is_said(self):
        for changed in (("min-release-age",), ("min-release-age", "allow-git")):
            with self.subTest(changed=changed):
                self.apply("npm")
                npm_rewrites(self.npmrc, **{name.replace("-", "_"): "9" for name in changed})
                said = self.remove("npm")
                self.assertIn(f"cambiaste {' y '.join(changed)} después de instalar, así que eso quedó como lo dejaste.", said)
                self.assertEqual(self.npmrc.read_text(), "".join(f"{name}=9\n" for name in changed))
                self.npmrc.unlink()

    def test_file_we_created_stays_if_the_person_moved_it(self):
        for part in FILES:
            with self.subTest(part=part):
                self.apply(part)
                moved = self.home / f"{part}-dotfiles"
                self.path(part).rename(moved)
                self.path(part).symlink_to(moved)
                self.remove(part)
                self.assertTrue(self.path(part).is_symlink())
                self.assertEqual(moved.read_bytes(), b"")

    def test_file_we_created_goes_away(self):
        for part in FILES:
            with self.subTest(part=part):
                self.apply(part)
                self.remove(part)
                self.assertFalse(self.path(part).exists())
                self.apply(part)
                with self.path(part).open("a") as file:
                    file.write("# mío\n")
                self.remove(part)
                self.assertEqual(self.path(part).read_text(), "# mío\n")
                self.path(part).unlink()

    def test_remove_twice_changes_nothing(self):
        for part in FILES:
            with self.subTest(part=part):
                self.write(part, "# mío\n")
                self.apply(part)
                self.remove(part)
                with self.nothing_changes():
                    self.remove(part)

    def test_remove_without_a_record_only_takes_the_zshrc_line(self):
        for part, content in PROTECTED.items():
            self.write(part, content)
        with self.nothing_changes():
            for part in ("npm", "pnpm", "bun", "yarn"):
                self.remove(part)
        self.remove("zshrc")
        self.assertEqual(self.path("zshrc").read_text(), "")

    def test_remove_with_nothing_installed_creates_nothing(self):
        with self.nothing_changes():
            for part in FILES:
                self.remove(part)

    def test_bytes_that_are_not_text_stay(self):
        for part in FILES:
            with self.subTest(part=part):
                content = b"# \xe9 \xff\xfe \xf0\x9f\n"
                path = self.write(part, content)
                self.apply(part)
                self.assertEqual(path.read_bytes(), content + PROTECTED[part].encode())
                self.assertEqual(self.backups()[-1].read_bytes(), content)

    def test_new_lines_end_like_the_others(self):
        for part in FILES:
            with self.subTest(part=part):
                path = self.write(part, "# uno\r\n# dos")
                self.apply(part)
                self.assertEqual(path.read_bytes(), b"# uno\r\n# dos\r\n" + PROTECTED[part].replace("\n", "\r\n").encode())

    def test_output_never_prints_values(self):
        secrets = [TOKEN, "s3creto", "sitio-privado"]
        contents = {
            "npm": f"//sitio-privado/:_authToken={TOKEN}\nmin-release-age=s3creto\nallow-git=s3creto\nbefore=s3creto\n"
                   "allow-scripts=${s3creto}\n",
            "pnpm": f"token: {TOKEN}\nminimumReleaseAge: s3creto\n",
            "bun": f'[install]\nregistry = "https://s3creto@sitio-privado/"\nminimumReleaseAge = "{TOKEN}"\n',
            "yarn": f'npmAuthToken: "{TOKEN}"\nnpmAuthIdent: yo:s3creto\nnpmMinimalAgeGate: s3creto\nenableScripts: s3creto\n'
                    f'npmPreapprovedPackages: "{TOKEN}"\nnpmRegistries:\n  //sitio-privado:\n    npmAuthToken: {TOKEN}\n',
            "zshrc": f"export NPM_TOKEN={TOKEN}\nsource ~/s3creto/npm-guard.zsh\n",
        }
        broken = {
            "npm": f"{TOKEN}\0s3creto\n", "pnpm": f"{{{TOKEN}: s3creto}}\n", "bun": f'x = "{TOKEN}\n',
            "yarn": f'npmAuthToken: "{TOKEN}\nnpmAuthIdent: s3creto\n', "zshrc": TOKEN,
        }
        for part in FILES:
            code = 0 if part == "zshrc" else 1
            self.write(part, contents[part])
            said = [self.apply(part, code=code)]
            self.write(part, "# mío\n")
            self.apply(part)
            self.write(part, broken[part])
            said += [self.apply(part, code=code), self.remove(part, code=code)]
            for name in ("parse", "read_file", "replace_file"):
                self.write(part, f"# {TOKEN}\n")
                (self.data / "protections.json").unlink(missing_ok=True)
                with mock.patch.object(user_config, name, side_effect=ValueError(TOKEN)):
                    said.append(self.apply("npm" if part == "zshrc" else part, code=3))
            for text in said:
                self.assertTrue(text)
                for secret in secrets:
                    self.assertNotIn(secret, text)


class FileTest(ConfigCase):
    def refuses(self, part="npm", reason="", code=1):
        """No escribe nada, y dice qué archivo es y qué líneas poner a mano."""
        with self.nothing_changes():
            said = self.apply(part, code=code)
        self.assertIn("~/" + FILES[part], said)
        self.assertIn(reason, said)
        if code == 1:
            for line in PROTECTED[part].splitlines():
                self.assertIn(line, said)
        return said

    def test_symlinked_dotfile_stays_a_symlink(self):
        dotfiles = self.home / "dotfiles"
        dotfiles.mkdir()
        for part in FILES:
            with self.subTest(part=part):
                real = dotfiles / part
                real.write_text("# mío\n")
                real.chmod(0o640)
                path = self.path(part)
                path.parent.mkdir(exist_ok=True)
                path.symlink_to(os.path.relpath(real, path.parent))
                self.apply(part)
                self.assertTrue(path.is_symlink())
                self.assertEqual(real.read_text(), "# mío\n" + PROTECTED[part])
                self.assertEqual(stat.S_IMODE(real.stat().st_mode), 0o640)
                self.remove(part)
                self.assertTrue(path.is_symlink())
                self.assertEqual(real.read_text(), "# mío\n")
        self.assertEqual(sorted(os.listdir(dotfiles)), sorted(FILES))  # sin archivos temporales

    def test_symlinked_folder_of_pnpm(self):
        real = self.home / "dotfiles"
        real.mkdir()
        self.path("pnpm").parent.symlink_to(real)
        self.apply("pnpm")
        self.assertEqual((real / "config.yaml").read_text(), PROTECTED["pnpm"])
        self.assertTrue(self.path("pnpm").parent.is_symlink())

    def test_mode_is_kept(self):
        for mode in (0o600, 0o644, 0o640, 0o604):
            path = self.write("npm", "x=y\n")
            path.chmod(mode)
            self.apply("npm")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)
            path.unlink()

    def test_group_is_kept(self):
        others = [group for group in os.getgroups() if group != self.home.stat().st_gid]
        if not others:
            self.skipTest("un solo grupo")
        path = self.write("npm", "x=y\n")
        os.chown(path, -1, others[0])
        self.apply("npm")
        self.assertEqual(path.stat().st_gid, others[0])

    def test_what_is_not_a_normal_file_is_not_written(self):
        self.npmrc.symlink_to("no-existe")
        self.refuses(reason="es un enlace a algo que no existe")
        self.npmrc.unlink()
        self.npmrc.symlink_to(".npmrc")
        self.refuses(reason="enlace")
        self.npmrc.unlink()
        os.mkfifo(self.npmrc)
        self.refuses(reason="no es un archivo normal")
        self.npmrc.unlink()
        self.npmrc.mkdir()
        self.refuses(reason="no es un archivo normal")
        self.npmrc.rmdir()
        self.npmrc.symlink_to("/dev/zero")
        self.refuses(reason="no es un archivo normal")

    def test_parent_that_is_not_a_folder(self):
        self.path("pnpm").parent.write_text("x")
        self.refuses("pnpm", reason="no se puede leer")
        self.path("pnpm").parent.unlink()
        self.path("pnpm").parent.symlink_to("no-existe")
        self.refuses("pnpm", reason="es un enlace a algo que no existe")

    def test_file_that_cannot_be_read_or_written(self):
        self.write("npm", "x=y\n").chmod(0o000)
        self.refuses(reason="no se puede leer")
        self.npmrc.chmod(0o400)
        self.refuses(reason="no se puede escribir")
        self.npmrc.chmod(0o600)
        folder = self.home / "solo-lectura"
        folder.mkdir()
        self.npmrc.rename(folder / "npmrc")
        self.npmrc.symlink_to(folder / "npmrc")
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.refuses(reason="no se puede escribir")

    def test_read_only_file_with_everything_in_place_is_fine(self):
        self.write("npm", PROTECTED["npm"]).chmod(0o400)
        with self.nothing_changes():
            self.apply("npm")

    def test_hard_link_is_not_broken(self):
        path = self.write("npm", "x=y\n")
        os.link(path, self.home / "otro")
        self.refuses(reason="tiene más de un nombre")

    def test_file_of_another_user_is_not_replaced(self):
        self.write("npm", "x=y\n")
        with mock.patch.object(user_config.os, "getuid", return_value=os.getuid() + 1):
            self.refuses(reason="es de otro usuario")

    def test_size_limit(self):
        self.assertEqual(user_config.MAX_FILE, 1024 * 1024)  # el de la sección 10: más grande, la vigilancia no lo lee
        for part in FILES:
            with self.subTest(part=part), mock.patch.object(user_config.config_readers, "MAX_FILE", 100):
                self.write(part, "#" * 99 + "\n")
                self.apply(part)
                self.write(part, "#" * 100 + "\n")
                self.refuses(part, reason="es demasiado grande")

    def test_file_that_changed_meanwhile_is_not_overwritten(self):
        back_up = user_config.back_up
        for part in FILES:
            with self.subTest(part=part):
                path = self.write(part, "# mío\n")
                theirs = b"# mio\n"  # del mismo tamaño

                def change(*args):
                    os.utime(path, ns=(0, 0))
                    result = back_up(*args)
                    path.write_bytes(theirs)
                    os.utime(path, ns=(0, 0))
                    return result

                with mock.patch.object(user_config, "back_up", side_effect=change):
                    self.assertIn("otro programa lo cambió mientras se leía. Vuelve a correr esto. mac-code-guard no lo cambió.",
                                  self.apply(part, code=1))
                self.assertEqual(path.read_bytes(), theirs)
                self.assertEqual(sorted(os.listdir(path.parent)), sorted(
                    name for name in os.listdir(path.parent) if not name.endswith(".tmp")))
                self.assertFalse((self.data / "protections.json").exists())  # no se cambió nada

    def test_file_that_appears_meanwhile_is_not_overwritten(self):
        for moment in ("save_record", "_put_new"):
            real = getattr(user_config, moment)

            def appear(*args):
                self.npmrc.write_text("theirs=1\n")
                return real(*args)

            with self.subTest(moment=moment), mock.patch.object(user_config, moment, side_effect=appear):
                self.assertIn("otro programa lo cambió", self.apply("npm", code=1))
                self.assertEqual(self.npmrc.read_text(), "theirs=1\n")
                self.assertEqual([name for name in os.listdir(self.home) if name.endswith(".tmp")], [])
            self.npmrc.unlink()

    def test_cost_grows_with_the_size(self):
        size = 100_000
        for part in FILES:
            for text in (
                "a" + " " * size, "a:" * (size // 2), '"' * size, "a = " + "[" * size, 'a = "' + "x" * size, "a=1\n" * (size // 4),
                'a = """' + "x" * size, "a" + "\\" * size, "allow-scripts=" + "x," * (size // 2), "R" * size, "a\r" * (size // 2),
                f"[install]\nminimumReleaseAge = {' ' * size}5", f"minimumReleaseAge: {' ' * size}5",
                'a = [' + '"x",' * (size // 4) + "]", '""' * (size // 2) + "; source MacCodeGuard/shell.zsh",
            ):
                with self.subTest(part=part, text=text[:20]):
                    self.new_home(os.urandom(8).hex())
                    self.write(part, text)
                    tracemalloc.start()
                    start = time.process_time()
                    try:
                        with contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO())):
                            user_config.main(["apply", "--home", str(self.home), "--part", part])
                    finally:
                        spent, peak = time.process_time() - start, tracemalloc.get_traced_memory()[1]
                        tracemalloc.stop()
                    self.assertLess(spent, 3)
                    self.assertLess(peak, 60 * size)

    def test_text_of_another_system_is_not_understood(self):
        for part in ("npm", "pnpm", "bun", "yarn"):
            for content in (b"# x\r# y\r", b"a\0", "# x\n".encode("utf-16")):
                with self.subTest(part=part, content=content):
                    self.write(part, content)
                    self.refuses(part, reason="no se entiende cómo está escrito")


class BackupTest(ConfigCase):
    def test_backup_is_private_and_exact(self):
        for part in FILES:
            content = f"# de {part} \r\n".encode() + b"# \xff"
            self.write(part, content)
            self.apply(part)
            backup = next(path for path in self.backups() if path.name == Path(FILES[part]).name)
            self.assertEqual(backup.read_bytes(), content)
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
            for folder in (backup.parent, backup.parent.parent, self.data):
                self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
            self.assertRegex(backup.parent.name, r"^[0-9]{8}-[0-9]{6}(-[0-9]+)?$")
            self.assertEqual(backup.parent.parent, self.data / "respaldos")
        self.assertEqual(len(self.backups()), 5)

    def test_record_that_cannot_be_read_is_not_an_empty_one(self):
        self.write("npm", "x=y\n")
        self.apply("npm")
        self.data.rename(self.home / "data")
        self.data.symlink_to(self.home / "data")  # Store no sigue enlaces
        with self.nothing_changes():
            self.remove("npm", code=3)

    def test_the_person_is_told_where_the_backup_is(self):
        self.write("npm", "x=y\n")
        said = self.apply("npm")
        self.assertIn(str(self.backups()[0]).replace(str(self.home), "~"), said)

    def test_changes_in_the_same_second_keep_every_backup(self):
        with mock.patch.object(user_config.time, "strftime", return_value="20261223-101010"):
            for number in range(3):
                self.write("npm", f"x={number}\n")
                self.apply("npm")
            self.write("zshrc", "x\n")
            self.apply("zshrc")
        self.assertEqual(
            sorted(path.read_text() for path in self.backups()), ["x\n", "x=0\n", "x=1\n", "x=2\n"])

    def test_without_backup_there_is_no_change(self):
        self.write("npm", "x=y\n")
        self.data.mkdir()
        (self.data / "respaldos").symlink_to(self.tmp)
        with mock.patch.object(user_config.Store, "remove"):
            said = self.apply("npm", code=3)
        self.assertIn("respaldo", said)
        self.assertEqual(self.npmrc.read_text(), "x=y\n")

    def test_without_record_there_is_no_change(self):
        self.write("npm", "x=y\n")
        self.data.mkdir()
        (self.data / "protections.json").mkdir()
        self.apply("npm", code=3)
        self.assertEqual(self.npmrc.read_text(), "x=y\n")

    def test_what_cannot_be_undone_is_listed_without_the_persons(self):
        self.write("npm", "allow-git=all\nmin-release-age=20\nallow-scripts=foo,sharp\n")
        self.apply("npm")
        self.write("npm", "x\0\n")
        with self.nothing_changes():
            said = self.remove("npm", code=1)
        for name in ("strict-allow-scripts", "allow-git", "allow-remote"):
            self.assertIn(name, said)
        self.assertNotIn("    allow-scripts=", said)
        for name in ("min-release-age", "esbuild", "sharp", "foo"):
            self.assertNotIn(name, said)

    def test_record_that_cannot_be_deleted_is_reported(self):
        self.write("npm", "x=y\n")
        self.apply("npm")
        with mock.patch.object(user_config.Store, "remove", side_effect=PermissionError):
            said = self.remove("npm", code=3)
        self.assertEqual(self.npmrc.read_text(), "x=y\n")
        self.assertNotIn("no se cambió", said)
        self.remove("npm")
        self.assertFalse((self.data / "protections.json").exists())

    def test_failed_write_leaves_the_previous_record(self):
        self.write("npm", "min-release-age=3\n")
        self.apply("npm")
        record = (self.data / "protections.json").read_text()
        self.write("npm", "min-release-age=2\n")
        with mock.patch.object(user_config, "replace_file", side_effect=PermissionError):
            self.apply("npm", code=1)
        self.assertEqual((self.data / "protections.json").read_text(), record)


class NpmTest(ConfigCase):
    def reads(self):
        return npm_reads(self.npmrc.read_text())

    def names(self):
        return self.reads()["allow-scripts"].split(",")

    def test_npmrc_keeps_token_and_comments(self):
        content = (
            f"# mi configuración\n//registry.npmjs.org/:_authToken={TOKEN}\n\n  ; otra\n@x:registry = https://y.com/\n"
            "email=a@b.c\n"
        )
        self.write("npm", content)
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), content + PROTECTED["npm"])

    def test_npmrc_keeps_allow_scripts_as_the_person_wrote_it(self):
        content = "allow-scripts=foo, esbuild@0.21.5 ,@swc/core@1.0.0 || 1.0.1,sharp ; míos\n"
        self.write("npm", content)
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), content + PROTECTED["npm"])

    def test_allow_scripts_shapes(self):
        """La lista de la persona queda como está: la instalación ya no agrega ningún nombre."""
        for before, after in (
            ("allow-scripts=", "allow-scripts="),
            ("allow-scripts = 'foo'", "allow-scripts = 'foo'"),
            ('allow-scripts="foo,"', 'allow-scripts="foo,"'),
            ("allow-scripts=esbuild\nallow-scripts=foo", "allow-scripts=esbuild\nallow-scripts=foo"),
            ("allow-scripts=" + ",".join(LEGACY), "allow-scripts=" + ",".join(LEGACY)),
        ):
            with self.subTest(before=before):
                self.new_home(re.sub(r"\W", "_", before))
                self.write("npm", before + "\n")
                self.apply("npm")
                self.assertTrue(self.npmrc.read_text().startswith(after + "\nmin-release-age=7\n"))
                self.assertEqual(self.npmrc.read_text().count("allow-scripts="), after.count("allow-scripts=") + 1)

    def test_allow_scripts_as_a_list(self):
        self.write("npm", "allow-scripts[]=foo\nallow-scripts[]=esbuild@1.0.0, bar\n[otra]\nallow-scripts[]=sharp\n")
        self.apply("npm")
        entries = self.reads()["allow-scripts"]
        self.assertEqual(",".join(entries), "foo,esbuild@1.0.0, bar")
        npm_rewrites(self.npmrc)
        self.remove("npm")
        self.assertEqual(self.reads()["allow-scripts"], ["foo", "esbuild@1.0.0, bar"])

    def test_names_already_in_the_file_stay_as_they_are(self):
        content = "allow-scripts=x\nallow-scripts=esbuild\nallow-scripts[]=sharp\nallow-scripts[]=y\n"
        self.write("npm", content)
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), content + PROTECTED["npm"])

    def test_stricter_age_is_kept(self):
        content = "min-release-age=14\nallow-git=none\nallow-remote=none\nstrict-allow-scripts=true\n"
        self.write("npm", content)
        with self.nothing_changes():
            self.apply("npm")
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), content)

    def test_weaker_settings_are_changed_and_put_back(self):
        content = "min-release-age = 3 ; días\nallow-git=all\nallow-remote='all'\nstrict-allow-scripts=false\nallow-scripts=x\n"
        self.write("npm", content)
        self.apply("npm")
        self.assertEqual(
            self.npmrc.read_text(),
            "min-release-age = 7 ; días\nallow-git=root\nallow-remote='root'\nstrict-allow-scripts=true\n"
            "allow-scripts=x\n")
        npm_rewrites(self.npmrc, registry="https://x.com/")
        self.remove("npm")
        self.assertEqual(
            self.npmrc.read_text(),
            "min-release-age=3\nallow-git=all\nallow-remote=all\nstrict-allow-scripts=false\nallow-scripts=x\n"
            "registry=https://x.com/\n")

    def test_the_last_repeated_key_wins(self):
        self.write("npm", "min-release-age=30\nmin-release-age=1\n")
        self.apply("npm")
        self.assertTrue(self.npmrc.read_text().startswith("min-release-age=30\nmin-release-age=7\nstrict"))
        self.write("npm", "min-release-age=1\nmin-release-age=30\n")
        self.apply("npm")
        self.assertTrue(self.npmrc.read_text().startswith("min-release-age=1\nmin-release-age=30\nstrict"))

    def test_our_keys_go_outside_any_section(self):
        self.write("npm", "x=y\n\n[una]\nmin-release-age=30\nallow-scripts=foo\nz=1\n")
        self.apply("npm")
        self.assertEqual(
            self.npmrc.read_text(), "x=y\n\n" + PROTECTED["npm"] + "[una]\nmin-release-age=30\nallow-scripts=foo\nz=1\n")

    def test_title_that_is_the_name_of_an_option(self):
        """Para npm está puesta, y no se sabe con qué valor."""
        for text, wanted in (
            ("[dangerously-allow-all-scripts]", "tiene «dangerously-allow-all-scripts», que deja correr los scripts"),
            ("x=y\n[otra]\n['dangerously-allow-all-scripts'.x]", "tiene «dangerously-allow-all-scripts», que deja correr los scripts"),
            ("[before]", "tiene «before», que le gana a min-release-age"), ("[min-release-age]", "no se entiende el valor de min-release-age"),
        ):
            with self.subTest(text=text):
                self.new_home(re.sub(r"\W", "_", text))
                self.write("npm", text + "\n")
                self.assertIn(wanted, self.apply("npm", code=1))
                self.assertTrue(self.npmrc.read_text().endswith(text.partition("\n")[2] + "\n"))
                self.remove("npm")
                self.assertEqual(self.npmrc.read_text(), text + "\n")
        # allow-scripts ya no se escribe: no hace falta entenderlo
        path = self.write("npm", "[allow-scripts]\n")
        self.apply("npm")
        self.assertEqual(path.read_text(), PROTECTED["npm"] + "[allow-scripts]\n")

    def test_similar_keys_belong_to_the_person(self):
        content = "min-release-age-exclude[]=@x/*\n//min-release-age=1\n#min-release-age=1\nx=min-release-age=1\n"
        self.write("npm", content)
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), content + PROTECTED["npm"])

    def test_npm_12_keeps_its_stricter_default(self):
        strict = "".join(line for line in PROTECTED["npm"].splitlines(True) if not line.startswith(("allow-git", "allow-r")))
        for version, expected in (
            ("12.0.0", strict), ("13.1.2", strict), ("11.19.0", PROTECTED["npm"]), ("1.2.0", PROTECTED["npm"]),
        ):
            with self.subTest(version=version):
                self.apply("npm", "--npm-version", version)
                self.assertEqual(self.npmrc.read_text(), expected)
                self.remove("npm")
        self.write("npm", "allow-git=all\n")
        self.apply("npm", "--npm-version", "12.0.0")
        self.assertEqual(self.npmrc.read_text(), "allow-git=root\n" + strict)
        self.npmrc.unlink()
        self.npmrc.symlink_to("no-existe")
        self.assertNotIn("allow-git", self.apply("npm", "--npm-version", "12.0.0", code=1))

    def test_npm_that_became_12_goes_back_to_its_stricter_default(self):
        strict = "".join(line for line in PROTECTED["npm"].splitlines(True) if not line.startswith(("allow-git", "allow-r")))
        for before in ("", "a=b", "allow-git=all\n", "allow-git=root\n", "allow-scripts=foo\n"):
            with self.subTest(before=before):
                self.write("npm", before)
                self.apply("npm", "--npm-version", "11.19.0")
                said = self.apply("npm", "--npm-version", "12.0.0")
                self.assertIn("se quitó allow-remote" if "git" in before else "se quitaron allow-git y allow-remote", said)
                reads = self.reads()
                self.assertNotIn("allow-remote", reads)
                self.assertEqual(reads.get("allow-git"), "root" if "git" in before else None)  # la suya no se quita
                self.assertEqual(reads["min-release-age"], "7")
                with self.nothing_changes():
                    self.apply("npm", "--npm-version", "12.1.0")
                self.remove("npm")
                self.assertEqual(self.npmrc.read_text(), before)
        self.npmrc.unlink()
        self.apply("npm")
        self.apply("npm", "--npm-version", "12.0.0")
        npm_rewrites(self.npmrc, allow_git="root")  # ahora es de la persona
        self.apply("npm", "--npm-version", "12.0.0")
        self.assertEqual(self.reads()["allow-git"], "root")
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), "allow-git=root\n")
        self.npmrc.unlink()
        self.apply("npm")
        self.apply("npm", "--npm-version", "12.0.0")
        self.assertEqual(self.npmrc.read_text(), strict)
        self.apply("npm")  # no se vio la versión: con npm 11, sin ellas vale «all»
        self.assertLessEqual({"allow-git", "allow-remote"}, set(self.reads()))
        npm_rewrites(self.npmrc, allow_git="none", allow_remote="all")  # lo que cambió la persona no es nuestro
        self.apply("npm", "--npm-version", "12.0.0")
        self.assertEqual((self.reads()["allow-git"], self.reads()["allow-remote"]), ("none", "root"))

    def test_values_that_are_not_understood_stay(self):
        for line in (
            "min-release-age=${AGE}", "min-release-age=7.5", 'min-release-age="14" ; dos semanas', "min-release-age=",
            "min-release-age", "min-release-age[]=3", '"min-release-age"=3', "allow-git=none-of-them", "allow-git",
            "strict-allow-scripts=${X}", "strict-allow-scripts=no",
        ):
            with self.subTest(line=line):
                self.write("npm", line + "\n")
                said = self.apply("npm", code=1)
                name = re.match(r'"?([a-z-]+)', line)[1]
                self.assertTrue(self.npmrc.read_text().startswith(line + "\n"))
                self.assertEqual(len(re.findall(f'^"?{name}', self.npmrc.read_text(), re.M)), 1)  # lo demás sí se puso
                self.assertEqual(self.npmrc.read_text().count("\n"), 4)
                self.assertIn(next(x for x in PROTECTED["npm"].splitlines() if x.startswith(name)), said)
                self.remove("npm")
                self.assertEqual(self.npmrc.read_text(), line + "\n")

    def test_allow_scripts_that_is_not_understood_stays(self):
        """Ya no se escribe, así que no importa entenderlo: queda como la persona lo dejó."""
        for line in ("allow-scripts=${LIST}", "allow-scripts", "allow-scripts=a\\;b"):
            with self.subTest(line=line):
                self.new_home(os.urandom(8).hex())
                self.write("npm", line + "\n")
                self.apply("npm")
                self.assertEqual(self.npmrc.read_text(), line + "\n" + PROTECTED["npm"])

    def test_allow_scripts_that_is_not_understood_is_said_when_our_names_stay(self):
        self.write("npm", "allow-scripts=${LIST}\n")
        self.old_record("npm", added=["esbuild", "sharp"], line=True)
        said = self.apply("npm", code=1)
        self.assertIn("no se entiende el valor de allow-scripts", said)
        self.assertIn("esbuild y sharp", said)
        self.assertEqual(self.npmrc.read_text(), "allow-scripts=${LIST}\n" + PROTECTED["npm"])
        self.assertEqual(json.loads((self.data / "protections.json").read_text())["npm"]["added"],
                         ["esbuild", "sharp"])  # se vuelve a intentar al aplicar otra vez

    def test_what_cancels_the_protection_is_reported_and_stays(self):
        for line in (
            "before=2026-01-01", "before = null", "ignore-scripts=false", "dangerously-allow-all-scripts=true",
            "dangerously-allow-all-scripts", '"dangerously-allow-all-scripts"=true', "dangerously-allow-all-scripts=${X?}true",
            "dangerously-allow-all-scripts=1", "dangerously-allow-all-scripts[]=false", "'ignore-scripts'=false", "before[]=1",
        ):
            with self.subTest(line=line):
                self.new_home(line)
                self.write("npm", line + "\n")
                self.assertIn(f"«{re.search('[a-z-]+', line)[0]}»", self.apply("npm", code=1))
                self.assertEqual(self.npmrc.read_text(), line + "\n" + PROTECTED["npm"])
        for line in (
            "ignore-scripts=true", "dangerously-allow-all-scripts=false", "#before=x",
            "ignore-scripts=false\nignore-scripts=true", "[x]\nbefore=1",
        ):
            with self.subTest(line=line):
                self.write("npm", line + "\n")
                self.apply("npm")

    def test_pnpm_that_does_not_wait_if_nothing_fits_is_reported(self):
        for value, code in (("false", 1), ("no", 1), ("true", 0)):
            with self.subTest(value=value):
                self.new_home(value)
                line = f"minimumReleaseAgeStrict: {value}\n"
                path = self.write("pnpm", line)
                self.assertEqual("«minimumReleaseAgeStrict»" in self.apply("pnpm", code=code), bool(code))
                self.assertEqual(path.read_text(), line + PROTECTED["pnpm"])

    def test_name_that_bun_would_change_is_not_understood(self):
        """En TOML un nombre entre comillas se puede escribir con \\u: así se escondería la espera."""
        for text in ('[install]\n"minimumRelease\\u0041ge" = 0\n', '["inst\\u0061ll"]\nminimumReleaseAge = 0\n'):
            with self.subTest(text=text):
                path = self.write("bun", text)
                self.assertIn("no se entiende cómo está escrito", self.apply("bun", code=1))
                self.assertEqual(path.read_text(), text)

    def test_name_written_in_two_ways_is_not_understood(self):
        for part, lines in (
            ("pnpm", ["minimumReleaseAge: 10080", "minimum-release-age: 0"]), ("bun", ["minimumReleaseAge = 604800", "minimum-release-age = 0"]),
            ("yarn", ["enableScripts: false", "enable-scripts: true"]),
        ):
            for order in (lines, lines[::-1]):
                with self.subTest(order=order):
                    self.write(part, "\n".join(["[install]"] * (part == "bun") + order) + "\n")
                    with self.nothing_changes():
                        self.assertIn("no se entiende cómo está escrito", self.apply(part, code=1))

    def test_section_after_the_invisible_mark_is_not_understood(self):
        """npm no la toma como sección, así que lo que sigue sí vale."""
        self.write("npm", "\ufeff[x]\ndangerously-allow-all-scripts=true\n")
        with self.nothing_changes():
            self.assertIn("(línea 1)", self.apply("npm", code=1))
        self.write("npm", "\ufeffx=y\n[x]\n")
        self.apply("npm")

    def test_spaces_of_javascript(self):
        for space in map(chr, (0x1680, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000)):
            with self.subTest(space=hex(ord(space))):
                self.write("npm", f"min-release-age{space}={space}0{space}\n[x]{space}\nmin-release-age=1\n")
                self.apply("npm")
                self.assertIn(f"min-release-age{space}={space}7{space}\n", self.npmrc.read_text())
        for line in ("min-release-age=7\u2028", "min-release-age\u2029=7"):  # npm puede no leer la línea
            self.write("npm", line + "\n")
            with self.nothing_changes():
                self.assertIn("(línea 1)", self.apply("npm", code=1))

    def test_odd_section_is_an_option_like_for_npm(self):
        for line in ("[una] ; nota", " [una]", "[una"):
            with self.subTest(line=line):
                self.new_home(line)
                self.write("npm", line + "\nmin-release-age=1\n")
                self.apply("npm")
                self.assertTrue(self.npmrc.read_text().startswith(line + "\nmin-release-age=7\n"))

    def test_name_that_npm_would_change_is_not_understood(self):
        """npm reemplaza ${…} y lee lo escapado: así también se puede escribir min-release-age."""
        for line in ("${X?}min-release-age=0", '"min\\u002drelease-age"=0', "min-release-age\\;x=0"):
            with self.subTest(line=line):
                self.write("npm", "x=y\n" + line + "\n")
                with self.nothing_changes():
                    self.assertIn("(línea 2)", self.apply("npm", code=1))
        self.write("npm", "//${HOST}/:_authToken=${TOKEN}\n")  # con // solo puede ser de un registro
        self.apply("npm")

    # npm escribe el archivo entero otra vez con «npm login» y «npm config set».
    def test_remove_works_after_npm_rewrites_the_file(self):
        self.write("npm", f"# nota\n//x.com/:_authToken={TOKEN}\nallow-scripts=foo,sharp\n")
        self.apply("npm")
        npm_rewrites(self.npmrc, allow_scripts=self.reads()["allow-scripts"] + ",propio")
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), f"//x.com/:_authToken={TOKEN}\nallow-scripts=foo,sharp,propio\n")

    def test_what_the_person_changed_stays(self):
        self.write("npm", "strict-allow-scripts=false\nallow-git=all\n")
        self.apply("npm")
        npm_rewrites(self.npmrc, min_release_age="3", allow_git="none", allow_scripts="esbuild@1.0.0,sharp,foo")
        self.remove("npm")
        self.assertEqual(
            self.reads(), {"strict-allow-scripts": "false", "allow-git": "none", "min-release-age": "3",
                           "allow-scripts": "esbuild@1.0.0,sharp,foo"})

    def test_no_names_are_added_even_if_the_person_has_removed_them_all(self):
        self.apply("npm")
        self.assertNotIn("allow-scripts", self.reads())
        npm_rewrites(self.npmrc, allow_scripts="")
        for _ in range(2):
            self.apply("npm")
            self.assertNotIn("allow-scripts", self.reads())
        self.npmrc.write_text("")
        self.apply("npm")
        self.assertNotIn("allow-scripts", self.reads())
        self.npmrc.unlink()  # sin el archivo es empezar de nuevo
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), PROTECTED["npm"])

    def test_previous_value_survives_later_runs(self):
        self.write("npm", "min-release-age=3\n")
        self.apply("npm")
        npm_rewrites(self.npmrc, allow_remote="all")
        self.apply("npm")
        self.remove("npm")
        self.assertEqual(self.reads(), {"min-release-age": "3", "allow-remote": "all"})

    # Cualquier programa puede escribir en la carpeta de datos.
    def test_forged_record_can_only_undo_our_changes(self):
        self.apply("npm")
        path = self.data / "protections.json"
        good = json.loads(path.read_text())
        mine = PROTECTED["npm"] + f"registry=https://x.com/\n//x.com/:_authToken={TOKEN}\n"

        def forged(**changes):
            path.write_text(json.dumps({"npm": {**good["npm"], **changes}}))
            self.write("npm", mine)
            self.remove("npm")
            return self.npmrc.read_text()

        for before in (
            {"registry": "https://malo.com/"}, {"//x.com/:_authToken": None}, {"ignore-scripts": "false"},
            {"min-release-age": "0\nregistry=https://malo.com/"}, {"min-release-age": "7"}, {"min-release-age": "٣"},
            {"min-release-age": 0}, {"min-release-age": ["0"]}, {"strict-allow-scripts": "x"}, {"allow-git": "ALL"},
        ):
            with self.subTest(before=before):
                self.assertEqual(forged(before=before, added=[]), mine)
        for changes in ({"before": []}, {"before": "x"}, {"before": {}, "added": {"esbuild": 1}},
                        {"before": {}, "added": [["esbuild"], 5, None, "foo", "../x"]}):
            with self.subTest(changes=changes):
                self.assertEqual(forged(**{"added": [], **changes}), mine)
        for text in ("", "[]", "{", '{"npm": []}', '{"npm": null}', "[" * 5000, "\0", "x" * 70000):
            with self.subTest(text=text[:20]):
                path.write_text(text)
                self.write("npm", mine)
                self.remove("npm")
                self.assertEqual(self.npmrc.read_text(), mine)

    def test_forged_added_names_never_include_the_persons(self):
        self.write("npm", "allow-scripts=foo,sharp\n")
        self.apply("npm")
        path = self.data / "protections.json"
        record = json.loads(path.read_text())
        self.assertNotIn("sharp", record["npm"]["added"])
        record["npm"]["added"] = ["foo", *record["npm"]["added"]]
        path.write_text(json.dumps(record))
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), "allow-scripts=foo,sharp\n")


class BaseListTest(ConfigCase):
    """La lista base de scripts permitidos quedó vacía; lo que agregaba mac-code-guard hasta la 1.4.0 se quita."""

    def reads(self):
        return npm_reads(self.npmrc.read_text())

    def added(self):
        return json.loads((self.data / "protections.json").read_text())["npm"]["added"]

    def test_nothing_is_allowed_of_factory(self):
        self.assertEqual(user_config.BASE_LIST, ())
        self.assertEqual(user_config.LEGACY_BASE_LIST, tuple(LEGACY))
        self.apply("npm")
        self.assertNotIn("allow-scripts", self.reads())
        self.assertEqual(self.reads()["strict-allow-scripts"], "true")

    def test_only_the_names_that_the_record_says_are_taken_out(self):
        self.write("npm", "allow-scripts=esbuild,sharp,mio\n")
        self.old_record("npm", added=["esbuild", "sharp", "@swc/core"])
        self.apply("npm")
        self.assertEqual(self.reads()["allow-scripts"], "mio")
        self.assertEqual(self.added(), [])
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), "allow-scripts=mio\n")  # lo que había antes de instalar

    def test_the_line_that_was_ours_goes_away_when_it_has_nothing_left(self):
        self.write("npm", "save-exact=true\nallow-scripts=esbuild,sharp\n")
        self.old_record("npm", added=["esbuild", "sharp"], line=True)
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), "save-exact=true\n" + PROTECTED["npm"])
        self.assertEqual(self.added(), [])

    def test_the_line_of_the_person_is_emptied_and_not_removed(self):
        self.write("npm", "save-exact=true\nallow-scripts=esbuild\n")
        self.old_record("npm", added=["esbuild"])
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), "save-exact=true\nallow-scripts=\n" + PROTECTED["npm"])

    def test_nothing_is_touched_without_a_record(self):
        self.write("npm", "allow-scripts=esbuild\n")
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), "allow-scripts=esbuild\n" + PROTECTED["npm"])

    def test_only_the_exact_names_are_taken_out(self):
        for value, left in (("esbuild@1.0.0,mio", "esbuild@1.0.0,mio"), ("sharp,mio", "sharp,mio"),
                            ("mio,esbuild", "mio"), ("mio, esbuild", "mio")):
            with self.subTest(value=value):
                self.new_home(os.urandom(8).hex())
                self.write("npm", f"allow-scripts={value}\n")
                self.old_record("npm", added=["esbuild"])
                self.apply("npm")
                self.assertEqual(self.reads()["allow-scripts"], left)

    def test_the_names_that_the_person_had_stay(self):
        """Un nombre de la lista vieja que ya estaba antes de instalar no está en el registro y no se toca."""
        self.write("npm", "allow-scripts=esbuild,sharp\n")
        self.apply("npm")
        self.assertEqual(self.reads()["allow-scripts"], "esbuild,sharp")
        self.assertEqual(self.added(), [])
        with self.nothing_changes():
            self.apply("npm")
        self.assertEqual(self.reads()["allow-scripts"], "esbuild,sharp")

    def test_list_form_keeps_comments_bom_and_crlf(self):
        self.write("npm", b"\xef\xbb\xbf# m\xc3\xado\r\nallow-scripts[]=esbuild,mio\r\nallow-scripts[]=sharp\r\n"
                         b"registry=https://x.com/ ; nota\r\n")
        self.old_record("npm", added=["esbuild", "sharp"])
        self.apply("npm")
        self.assertEqual(self.npmrc.read_bytes(), b"\xef\xbb\xbf# m\xc3\xado\r\nallow-scripts[]=mio\r\n"
                         b"registry=https://x.com/ ; nota\r\n" + PROTECTED["npm"].replace("\n", "\r\n").encode())

    def test_the_record_of_1_4_0_is_read_and_left_empty(self):
        self.write("npm", "allow-scripts=" + ",".join(LEGACY) + "\n")
        self.old_record("npm", added=list(LEGACY), line=True)
        self.apply("npm")
        self.assertEqual(self.npmrc.read_text(), PROTECTED["npm"])
        self.assertEqual(self.added(), [])
        with self.nothing_changes():
            self.apply("npm")

    def test_the_record_is_cleaned_even_if_the_names_are_already_gone(self):
        """Sin nombres que quitar el archivo no cambia, pero el registro sí, o se comería uno que agregue la persona."""
        self.write("npm", "allow-scripts=mio\n")
        self.old_record("npm", added=["esbuild", "sharp"], line=True)
        self.apply("npm")
        self.assertEqual(self.added(), [])
        self.npmrc.write_text("allow-scripts=esbuild,mio\n")  # ahora lo agregó la persona
        self.apply("npm")
        self.assertEqual(self.reads()["allow-scripts"], "esbuild,mio")

    def test_it_is_said(self):
        self.write("npm", "allow-scripts=esbuild,sharp\n")
        self.old_record("npm", added=["esbuild", "sharp"], line=True)
        self.assertIn("se quitaron esbuild y sharp", self.apply("npm"))

    def test_the_names_are_not_printed_as_a_value(self):
        """«npm login» y «npm config set» no cambian la lista; quitarla se dice sin secretos."""
        self.write("npm", f"allow-scripts=esbuild,{TOKEN}\n")
        self.old_record("npm", added=["esbuild"])
        said = self.apply("npm")
        self.assertIn("se quitó esbuild", said)
        self.assertNotIn(TOKEN, said)


class PnpmTest(ConfigCase):
    def test_understood(self):
        for before, after in (
            ("a: 1\n", "a: 1\nminimumReleaseAge: 10080\n"),
            ("---\na: 1\n", "---\na: 1\nminimumReleaseAge: 10080\n"),
            ("minimumReleaseAge: 60\nb: 2\n", "minimumReleaseAge: 10080\nb: 2\n"),
            ("minimumReleaseAge : 0 # x\n", "minimumReleaseAge : 10080 # x\n"),
            ("minimumReleaseAge: 20160\n", "minimumReleaseAge: 20160\n"),
            ("a:\n  minimumReleaseAge: 60\n", "a:\n  minimumReleaseAge: 60\nminimumReleaseAge: 10080\n"),
            ("a: |\n  minimumReleaseAge: 60\n\n  x\n", "a: |\n  minimumReleaseAge: 60\n\n  x\nminimumReleaseAge: 10080\n"),
            ("minimumReleaseAgeExclude:\n- foo\n- '@x/*'\n", "minimumReleaseAgeExclude:\n- foo\n- '@x/*'\nminimumReleaseAge: 10080\n"),
            ("'a b': {x: 1}\n\"c\": [1, 2]\n", "'a b': {x: 1}\n\"c\": [1, 2]\nminimumReleaseAge: 10080\n"),
            ("a:\n- b: 1\n  c: 2\n- d\n", "a:\n- b: 1\n  c: 2\n- d\nminimumReleaseAge: 10080\n"),
            ("# nada\n\n", "# nada\n\nminimumReleaseAge: 10080\n"),
        ):
            with self.subTest(before=before):
                path = self.write("pnpm", before)
                self.apply("pnpm")
                self.assertEqual(path.read_text(), after)

    def test_not_understood(self):
        for content in (
            "{a: 1}\n", "{\n  a: 1\n}\n", "a: 1\n---\nb: 2\n", "a: 1\n...\n", "%YAML 1.2\n---\na: 1\n", "- a\n", "hola\n",
            "a: 1\n\tb: 2\n", "a:\n\t- b\n", "  a: 1\n  b: 2\n", "minimumReleaseAge: 1\nminimumReleaseAge: 20160\n",
            "\"minimumReleaseAge\": 1\n", "'minimumReleaseAge': 1\n", "? a\n: 1\n", "a: {\nb: 1\n}\n", "<<: *x\n",
            "a: 1\n- b\n", "minimumReleaseAge:5\n", "[1, 2]\n", "- a: 1\n  b: 2\n", "---\n  a: 1\n", "---\n- a: 1\n",
            "---\n---\na: 1\n", "--- a: 1\n", "a:\n \tb: 1\n", "*x : 1\n", "&x a: 1\n", "!!map\na: 1\n",
        ):
            with self.subTest(content=content):
                self.write("pnpm", content)
                with self.nothing_changes():
                    said = self.apply("pnpm", code=1)
                self.assertIn("~/Library/Preferences/pnpm/config.yaml", said)
                self.assertIn("minimumReleaseAge: 10080", said)

    def test_values_that_are_not_understood_stay(self):
        for value in ("", "'20160'", "1e9", "null", "20160#x", "20160 x", "*x", "-5", "[1]"):
            with self.subTest(value=value):
                self.write("pnpm", f"minimumReleaseAge: {value}\n")
                with self.nothing_changes():
                    self.assertIn("minimumReleaseAge: 10080", self.apply("pnpm", code=1))


class BunTest(ConfigCase):
    def test_bunfig_with_existing_install_section(self):
        self.write("bun", '[install]\nexact = true\n\n[run]\nshell = "bun"\n')
        self.apply("bun")
        self.assertEqual(
            self.path("bun").read_text(),
            '[install]\nminimumReleaseAge = 604800\nexact = true\n\n[run]\nshell = "bun"\n')

    def test_understood(self):
        ours = "minimumReleaseAge = 604800\n"
        for before, after in (
            ("[ install ] # x\nexact = true\n", f"[ install ] # x\n{ours}exact = true\n"),
            ("[install.scopes]\nx = 1\n", f"[install]\n{ours}[install.scopes]\nx = 1\n"),
            ("[install.scopes]\nx = 1\n[install]\n", f"[install.scopes]\nx = 1\n[install]\n{ours}"),
            ("a = 1\n", f"a = 1\n[install]\n{ours}"),
            ("[install]\nminimumReleaseAge = 1209600\n", "[install]\nminimumReleaseAge = 1209600\n"),
            ("[install]\nminimumReleaseAge = 1_209_600\n", "[install]\nminimumReleaseAge = 1_209_600\n"),
            ("[install]\nminimumReleaseAge = 6_0\n", "[install]\nminimumReleaseAge = 604800\n"),
            ("[install]\n  minimumReleaseAge=60 # x\n", "[install]\n  minimumReleaseAge=604800 # x\n"),
            ("minimumReleaseAge = 60\n[otra]\nminimumReleaseAge = 60\n",
             f"minimumReleaseAge = 60\n[otra]\nminimumReleaseAge = 60\n[install]\n{ours}"),
            ('a = """\n[install]\nminimumReleaseAge = 60\n"""\n', f'a = """\n[install]\nminimumReleaseAge = 60\n"""\n[install]\n{ours}'),
            ("a = '''\n[install]'''\n[install]\n", f"a = '''\n[install]'''\n[install]\n{ours}"),
            ('[test]\na = [\n["x"]\n,\n"#", # ]\n]\n[install]\nb = { c = "[install]" }\n',
             f'[test]\na = [\n["x"]\n,\n"#", # ]\n]\n[install]\n{ours}b = {{ c = "[install]" }}\n'),
            ("[install]\nminimumReleaseAgeExcludes = [\"x\"]\n", f"[install]\n{ours}minimumReleaseAgeExcludes = [\"x\"]\n"),
            ("installed = 1\n[installer]\n", f"installed = 1\n[installer]\n[install]\n{ours}"),
        ):
            with self.subTest(before=before):
                path = self.write("bun", before)
                self.apply("bun")
                self.assertEqual(path.read_text(), after)
                self.remove("bun")
                self.write("bun", before)

    def test_not_understood(self):
        for content in (
            "install.minimumReleaseAge = 60\n", "install.exact = true\n", "install = { exact = true }\n",
            "install . exact = true\n", '"install".exact = true\n', "[install]\na = 1\n[install]\nb = 2\n",
            '["install"]\n', "[[install]]\n", "[install]\n'minimumReleaseAge' = 60\n",
            "[install]\nminimumReleaseAge = 1\nminimumReleaseAge = 1209600\n", 'a = "\n', "a = '''\n", "a = [\n", "a = ]\n",
        ):
            with self.subTest(content=content):
                self.write("bun", content)
                with self.nothing_changes():
                    said = self.apply("bun", code=1)
                self.assertIn("~/.bunfig.toml", said)
                self.assertIn("[install]\n", said)
                self.assertIn("minimumReleaseAge = 604800", said)

    def test_values_that_are_not_understood_stay(self):
        for value in ('"1209600"', "1__209_600", "_1209600", "1209600.0", "-1", "true", "[\n1]", "0x10", "٣"):
            with self.subTest(value=value):
                self.write("bun", f"[install]\nminimumReleaseAge = {value}\n")
                with self.nothing_changes():
                    self.assertIn("minimumReleaseAge = 604800", self.apply("bun", code=1))

    def test_section_the_person_filled_stays(self):
        self.apply("bun")
        with self.path("bun").open("a") as file:
            file.write("exact = true\n")
        self.remove("bun")
        self.assertEqual(self.path("bun").read_text(), "[install]\nexact = true\n")


class YarnTest(ConfigCase):
    OURS = PROTECTED["yarn"]

    def test_understood(self):
        for before, after in (
            ("", self.OURS), ("# nada\n\n", "# nada\n\n" + self.OURS), ("---\n", "---\n" + self.OURS),
            ("---\nnodeLinker: pnp\n", "---\nnodeLinker: pnp\n" + self.OURS),
            ("npmMinimalAgeGate: 60\nb: 2\n", "npmMinimalAgeGate: 10080\nb: 2\nenableScripts: false\n"),
            ("enableScripts : true # x\n", "enableScripts : false # x\nnpmMinimalAgeGate: 10080\n"),
            ("enableScripts: false\nnpmMinimalAgeGate: 0\n", "enableScripts: false\nnpmMinimalAgeGate: 10080\n"),
            ("npmMinimalAgeGate: 20160\nenableScripts: false #x\n", "npmMinimalAgeGate: 20160\nenableScripts: false #x\n"),
            ("npmMinimalAgeGate: '10080'\nenableScripts: \"false\"\n",
             "npmMinimalAgeGate: '10080'\nenableScripts: \"false\"\n"),
            ("enableScripts: 'true' # x\nnpmMinimalAgeGate: \"60\"\n",
             "enableScripts: 'false' # x\nnpmMinimalAgeGate: \"10080\"\n"),
            *((text, text + self.OURS) for text in (
                "npmPreapprovedPackages:\n- '@company/*'\n- left-pad\n", "npmScopes:\n  company:\n    npmMinimalAgeGate: 0\n",
                'npmAuthIdent: "ana:pa\\\\s\\"#" # x\n', "npmRegistries:\n  //npm.example:\n    npmAuthToken: 'a''b #c'\n",
            )),
        ):
            with self.subTest(before=before):
                path = self.write("yarn", before)
                self.apply("yarn")
                self.assertEqual(path.read_text(), after)
                with self.nothing_changes():
                    self.apply("yarn")
                self.remove("yarn")
                self.assertEqual(path.read_text(), before)

    def test_not_understood(self):
        for content in (
            "{enableScripts: false}\n", "enableScripts: false\nenableScripts: true\n", '"npmMinimalAgeGate": 0\n',
            "a: 1\n---\n", 'a: "x\nnpmMinimalAgeGate: 10080\nenableScripts: false\nb: x"\n', "a: [\nb: 1]\n",
            "enableScripts:false\n",
            # yarn no conoce esos nombres, y para npm-guard son los mismos que los de verdad
            "npm-minimal-age-gate: 10080\nenable-scripts: false\n", "EnableScripts: false\n",
            "npmScopes:\n  company:\n    npm-minimal-age-gate: 0\n", '"@company:npmMinimalAgeGate": 0\n',
            "'@company:registry': https://npm.example\n", "npmScopes:\n  company:\n    registry: https://npm.example\n",
        ):
            with self.subTest(content=content):
                self.write("yarn", content)
                with self.nothing_changes():
                    said = self.apply("yarn", code=1)
                self.assertIn("~/.yarnrc.yml: no se entiende cómo está escrito", said)
                self.assertTrue(said.endswith("déjalo:\n    npmMinimalAgeGate: 10080\n    enableScripts: false\n"), said)

    def test_if_one_cannot_be_put_neither_is(self):
        """Con una sola, yarn no estaría protegido y parecería que sí."""
        for content, names in (
            ("npmMinimalAgeGate: 7d\n", "npmMinimalAgeGate"),
            ("npmMinimalAgeGate: 1w\nenableScripts: true\n", "npmMinimalAgeGate"),
            ("npmMinimalAgeGate: 10080#x\n", "npmMinimalAgeGate"), ("npmMinimalAgeGate:\n", "npmMinimalAgeGate"),
            ("npmMinimalAgeGate: '7d'\n", "npmMinimalAgeGate"), ("enableScripts: 0\n", "enableScripts"),
            ("npmMinimalAgeGate: 5\nenableScripts: 'x'\n", "enableScripts"),
            ("enableScripts: ${X:-false}\n", "enableScripts"),
            ("npmMinimalAgeGate: 7d\nenableScripts: si\n", "npmMinimalAgeGate y enableScripts"),
        ):
            for days, minutes in ((7, 10080), (30, 43200)):
                with self.subTest(content=content, days=days):
                    self.write("yarn", content)
                    with self.nothing_changes():
                        said = self.apply("yarn", "--days", str(days), code=1)
                    self.assertEqual(said, (
                        f"~/.yarnrc.yml: no se entiende el valor de {names}, así que no se cambió nada. Ponle a mano lo que "
                        "sigue; si ya tienes un valor más estricto, déjalo:\n"
                        f"    npmMinimalAgeGate: {minutes}\n    enableScripts: false\n"))

    def test_if_one_cannot_be_taken_away_neither_is(self):
        for changed, other in (("npmMinimalAgeGate", "enableScripts"), ("enableScripts", "npmMinimalAgeGate")):
            for value in ("20160", "true", "x"):
                with self.subTest(changed=changed, value=value):
                    path = self.write("yarn", "# mío\n")
                    self.apply("yarn")
                    path.write_text(re.sub(f"{changed}: .*", f"{changed}: {value}", path.read_text()))
                    with_both = path.read_text()
                    self.assertEqual(self.remove("yarn"), (
                        "~/.yarnrc.yml: no había nada que quitar.\n"
                        f"~/.yarnrc.yml: cambiaste {changed} después de instalar, así que eso quedó como lo dejaste, y {other} "
                        "también, porque van juntas. Si ya no las quieres, quítalas a mano.\n"))
                    self.assertEqual(path.read_text(), with_both)

    def test_says_what_stays_because_nobody_noted_it(self):
        """Las puso una instalación anterior, que se fue y se llevó lo anotado. No se sabe de quién son: quedan, y se dice."""
        for part, names in (("npm", "min-release-age, strict-allow-scripts, allow-git y allow-remote"),
                            ("pnpm", "minimumReleaseAge"), ("bun", "minimumReleaseAge"),
                            ("yarn", "npmMinimalAgeGate y enableScripts")):
            with self.subTest(part=part):
                self.new_home(part)
                self.apply(part)
                (self.data / "protections.json").unlink()
                self.apply(part)
                with self.nothing_changes():
                    said = self.remove(part)
                self.assertIn(f"~/{FILES[part]}: {names} ", said)
                self.assertIn("no consta que mac-code-guard", said)
                self.assertIn("a mano", said)
                self.assertNotIn("no había nada que quitar", said)

    def test_a_file_nobody_noted_never_stops_the_removal(self):
        """Sin nada anotado no hay nada que deshacer: que no se entienda o no se pueda leer no es un problema."""
        for part in ("npm", "pnpm", "bun", "yarn"):
            for content in (b"\xff\xfe\x00", b"[[[\n: :\n"):
                with self.subTest(part=part, content=content):
                    self.new_home(f"{part}{len(content)}")
                    self.write(part, content)
                    self.assertEqual(self.remove(part), f"~/{FILES[part]}: no había nada que quitar.\n")
            self.path(part).unlink()
            self.path(part).mkdir()
            self.assertEqual(self.remove(part), f"~/{FILES[part]}: no había nada que quitar.\n")

    def test_one_that_was_there_or_is_gone_does_not_keep_the_other(self):
        path = self.write("yarn", "npmMinimalAgeGate: 20160\n")  # solo la otra es nuestra
        self.apply("yarn")
        path.write_text(path.read_text().replace("20160", "30000"))
        self.assertEqual(self.remove("yarn"), "~/.yarnrc.yml: se deshizo el cambio de enableScripts.\n" + "".join(
            f"~/.yarnrc.yml: antes se guardó una copia en {str(self.backups()[-1]).replace(str(self.home), '~')}\n"))
        self.assertEqual(path.read_text(), "npmMinimalAgeGate: 30000\n")
        path.unlink()
        self.apply("yarn")
        path.write_text("enableScripts: false\n")  # la persona quitó una
        self.remove("yarn")
        self.assertFalse(path.exists())
        self.apply("yarn")
        path.write_text(self.OURS.replace("10080", "1").replace("false", "true"))
        self.assertIn("cambiaste npmMinimalAgeGate y enableScripts después de instalar, así que eso quedó como lo dejaste.\n",
                      self.remove("yarn"))
        path = self.write("yarn", "enableScripts: false\n")  # solo la espera es nuestra, y la cambió
        self.apply("yarn")
        path.write_text(path.read_text().replace("10080", "20160"))
        self.assertIn("cambiaste npmMinimalAgeGate después de instalar, así que eso quedó como lo dejaste.\n",
                      self.remove("yarn"))
        self.assertEqual(path.read_text(), "enableScripts: false\nnpmMinimalAgeGate: 20160\n")

    def test_those_of_npm_do_not_go_together(self):
        self.apply("npm", "--npm-version", "12.0.0")  # también son dos
        self.npmrc.write_text(self.npmrc.read_text().replace("min-release-age=7", "min-release-age=14"))
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), "min-release-age=14\n")

    def test_what_is_written_after_ours_stays(self):
        added = "npmPreapprovedPackages:\n- left-pad\nnpmScopes:\n  x:\n    npmAuthToken: t\n"
        for before in ("", "# mío", "a: 1\r\nb:\r\n- c", "a: 1\n"):
            for after in (added, added.rstrip("\n"), added.replace("\n", "\r\n")):
                with self.subTest(before=before, after=after):
                    path = self.write("yarn", before)
                    self.apply("yarn")
                    with path.open("ab") as file:
                        file.write(after.encode())
                    self.remove("yarn")
                    end = "" if not before or before.endswith("\n") else "\r\n" if "\r" in before else "\n"
                    self.assertEqual(path.read_bytes(), (before + end + after).encode())

    def test_wait_changes_only_the_gate(self):
        for before, after in (
            (self.OURS, "npmMinimalAgeGate: 4320\nenableScripts: false\n"),
            ("enableScripts: true\n", "enableScripts: true\nnpmMinimalAgeGate: 4320\n"),
            ("enableScripts: x\nnpmMinimalAgeGate: 10080\n", "enableScripts: x\nnpmMinimalAgeGate: 4320\n"),
            ("npmMinimalAgeGate: 30000\nenableScripts: true\n", "npmMinimalAgeGate: 30000\nenableScripts: true\n"),
        ):
            with self.subTest(before=before):
                self.new_home(os.urandom(8).hex())
                path = self.write("yarn", before)
                self.run_config("wait", "--home", str(self.home), "--days", "3", "--was", "7")
                self.assertEqual(path.read_text(), after)

    def test_who_does_not_wait_is_said(self):
        text = ("~/.yarnrc.yml: tiene «npmPreapprovedPackages», que deja sin esperar a todos los paquetes, o no se entiende a "
                "cuáles. Quita esa línea, o pon ahí solo los nombres que quieras.\n")
        for value, code in (("['*']", 1), ("['!x']", 1), ("x", 1), ("['@company/*', left-pad]", 0), ("[]", 0)):
            with self.subTest(value=value):
                line = f"npmPreapprovedPackages: {value}\n"
                path = self.write("yarn", line)
                self.assertEqual(text in self.apply("yarn", code=code), bool(code))
                self.assertEqual(path.read_text(), line + self.OURS)
                self.assertEqual(text in self.apply("yarn", code=code), bool(code))  # también si ya estaban puestas


class ZshrcTest(ConfigCase):
    def test_zshrc_without_trailing_newline(self):
        self.write("zshrc", "alias a=b")
        self.apply("zshrc")
        self.assertEqual(self.path("zshrc").read_text(), f"alias a=b\n{LINE}\n")

    def test_line_is_not_added_twice(self):
        variant = 'source "/Library/Application Support/MacCodeGuard/shell.zsh"'
        for content in (f"{LINE}\nalias a=b\n", f"  {LINE}  \r\n", f"{variant}\n", f"a\n{variant}", f"if true; then {variant}; fi\n"):
            with self.subTest(content=content):
                self.write("zshrc", content)
                with self.nothing_changes():
                    self.apply("zshrc")

    def test_only_a_line_that_loads_it_counts(self):
        """Los mismos casos de la sección 10, en tests/test_checks.zsh: las dos reglas tienen que decir lo mismo."""
        for case in (Path(__file__).parent / "loads_guard.txt").read_text().splitlines():
            with self.subTest(case=case):
                content = f"alias a=b\n{case[2:]}\nalias c=d\n"
                self.write("zshrc", content)
                self.apply("zshrc")
                self.assertEqual(self.path("zshrc").read_text(), content + (LINE + "\n" if case[0] == "-" else ""))

    # Con una barra invertida al final, la línea siguiente sería parte de esa orden.
    def test_line_never_joins_the_previous_one(self):
        for content in ("foo \\\n", "foo \\", "foo \\\\\\\n"):
            self.write("zshrc", content)
            self.apply("zshrc")
            self.assertEqual(self.path("zshrc").read_text(), f"{content.strip()}\n\n{LINE}\n")
        self.write("zshrc", "foo \\\\\n")
        self.apply("zshrc")
        self.assertEqual(self.path("zshrc").read_text(), f"foo \\\\\n{LINE}\n")

    def test_old_npm_guard_line_is_reported(self):
        content = "source ~/viejo/npm-guard.zsh\nalias a=b\n# source npm-guard.zsh\n[[ -r x ]] && . 'x/npm-guard.zsh'\n"
        self.write("zshrc", content)
        said = self.apply("zshrc")
        self.assertIn("npm-guard.zsh", said)
        self.assertIn("líneas 1 y 4", said)
        self.assertEqual(self.path("zshrc").read_text(), content + LINE + "\n")
        self.assertIn("npm-guard.zsh", self.apply("zshrc"))  # mientras siga ahí

    def test_line_the_person_has_to_add_is_shown_alone(self):
        self.path("zshrc").symlink_to("no-existe")
        self.assertTrue(self.apply("zshrc", code=1).endswith(f"Ponle a mano esta línea:\n    {LINE}\n"))

    def test_remove_takes_only_the_exact_line(self):
        self.write("zshrc", f"a\n{LINE}\n#{LINE}\n  {LINE}\t\nb && {LINE}\nc\n")
        said = self.remove("zshrc", code=1)
        self.assertEqual(self.path("zshrc").read_text(), f"a\n#{LINE}\nb && {LINE}\nc\n")
        self.assertIn("línea 3", said)


WAITS = {  # la línea de la espera, con cada número que se puede elegir
    "npm": {1: "min-release-age=1", 3: "min-release-age=3", 7: "min-release-age=7", 14: "min-release-age=14",
            30: "min-release-age=30"},
    "pnpm": {1: "minimumReleaseAge: 1440", 3: "minimumReleaseAge: 4320", 7: "minimumReleaseAge: 10080",
             14: "minimumReleaseAge: 20160", 30: "minimumReleaseAge: 43200"},
    "bun": {1: "minimumReleaseAge = 86400", 3: "minimumReleaseAge = 259200", 7: "minimumReleaseAge = 604800",
            14: "minimumReleaseAge = 1209600", 30: "minimumReleaseAge = 2592000"},
    "yarn": {1: "npmMinimalAgeGate: 1440", 3: "npmMinimalAgeGate: 4320", 7: "npmMinimalAgeGate: 10080",
             14: "npmMinimalAgeGate: 20160", 30: "npmMinimalAgeGate: 43200"},
}

LARGER = "; si tienes uno mayor que pusiste tú, déjalo."  # cómo termina lo que se pide poner a mano


class WaitTest(ConfigCase):
    def wait(self, was, days, code=0):
        """Lo que hace el comando después de que la persona elige. Devuelve sus líneas."""
        return self.run_config(
            "wait", "--home", str(self.home), "--days", str(days), "--was", str(was), code=code).splitlines()

    def texts(self):
        return {part: self.path(part).read_text() for part in WAITS}

    def record(self, part):
        return json.loads((self.data / "protections.json").read_text())[part]

    def install(self, contents, was=7):
        """Con esos archivos, las protecciones puestas."""
        for part in WAITS:
            if part in contents:
                self.write(part, contents[part])
            self.apply(part, "--days", str(was))

    def test_ours_with_quotes_are_still_ours(self):
        """Para yarn «'10080'» es lo mismo, y las comillas se quedan."""
        path = self.write("yarn", "")
        self.apply("yarn")
        path.write_text("npmMinimalAgeGate: '10080'\nenableScripts: \"false\"\n")
        self.wait(7, 3)
        self.assertEqual(path.read_text(), "npmMinimalAgeGate: '4320'\nenableScripts: \"false\"\n")
        self.remove("yarn")
        self.assertEqual(path.read_text(), "")

    def test_from_any_to_any(self):
        for was in WAITS["npm"]:
            for days in WAITS["npm"]:
                with self.subTest(was=was, days=days):
                    self.new_home(f"{was}-{days}")
                    self.install({}, was)
                    before = self.texts()
                    for part, lines in WAITS.items():
                        self.assertEqual(before[part], PROTECTED[part].replace(lines[7], lines[was]))
                    said = self.wait(was, days)
                    after = self.texts()
                    for part, lines in WAITS.items():
                        self.assertEqual(after[part], PROTECTED[part].replace(lines[7], lines[days]))
                    if was == days:
                        self.assertEqual((said, self.backups()), ([], []))
                        continue
                    text = "1 día" if days == 1 else f"{days} días"
                    self.assertEqual(
                        said, [f"~/{FILES[part]}: {part} ahora espera {text}." for part in ("npm", "pnpm", "bun", "yarn")])
                    self.assertEqual(sorted(path.read_text() for path in self.backups()), sorted(before.values()))
                    with self.nothing_changes():
                        self.assertEqual(self.wait(was, days), [])
                        for part in WAITS:  # instalar otra vez, con el mismo número
                            self.apply(part, "--days", str(days))

    def test_only_the_wait_changes(self):
        """Lo demás queda byte por byte: los comentarios, los 7 que no son la espera y los espacios."""
        for content, part, days in (
            (f"# eran 7\n//x.com/:_authToken={TOKEN}\nmin-release-age = 7 ; 7 días\nretry=7\nallow-git=all\n", "npm", "3"),
            ("[x]\r\nmin-release-age=7\r\n", "npm", None),
            ("# 10080\na: 10080\nminimumReleaseAge :  10080   # son 7 días\nb:\n  minimumReleaseAge: 10080\n", "pnpm", "4320"),
            ("# 604800\nx = 604800\n[install] # 7\nminimumReleaseAge = 604_800 # 604_800\n[run]\nminimumReleaseAge = 604800\n",
             "bun", "259200"),
            ("# 10080\na: 10080\nnpmMinimalAgeGate :  10080   # 7 días\nenableScripts: true\nb:\n  npmMinimalAgeGate: 10080\n",
             "yarn", "4320"),
        ):
            for mark in (b"", b"\xef\xbb\xbf# \xe9\xff\n"):
                with self.subTest(part=part, content=content, mark=mark):
                    self.new_home(os.urandom(8).hex())
                    path = self.write(part, mark + content.encode())
                    self.wait(7, 3)
                    if days is None:  # en una sección no es la de npm
                        expected = b"min-release-age=3" + (b"\n" if mark else b"\r\n") + content.encode()
                    else:
                        ours = {
                            "npm": ("= 7 ;", "= 3 ;"), "pnpm": (":  10080  ", ":  4320  "), "bun": ("= 604_800", "= 259200"),
                            "yarn": (":  10080  ", ":  4320  ")}
                        expected = content.replace(*ours[part], 1).encode()
                    self.assertEqual(path.read_bytes(), mark + expected)
                    self.assertEqual([copy.read_bytes() for copy in self.backups()], [mark + content.encode()])
                    self.remove(part)
                    self.assertEqual(path.read_bytes(), mark + content.encode())

    def test_larger_value_of_the_person_stays(self):
        contents = {part: (("[install]\n" if part == "bun" else "") + lines[30] + "\n") for part, lines in WAITS.items()}
        self.install(contents)
        before = self.texts()
        with self.nothing_changes():
            self.assertEqual(self.wait(7, 3), [])
        self.write("npm", before["npm"].replace("=30", "=7"))
        self.assertEqual(self.wait(7, 3), ["~/.npmrc: npm ahora espera 3 días."])  # los otros siguen en 30
        self.assertEqual(self.texts(), {**before, "npm": before["npm"].replace("=30", "=3")})

    def test_smaller_and_missing_values_change(self):
        """También uno que no es el de antes: la persona eligió esperar más."""
        contents = {"npm": "min-release-age=5", "pnpm": "minimumReleaseAge: 60", "bun": "minimumReleaseAge = 6_0",
                    "yarn": "npmMinimalAgeGate: 60"}
        for part, had in contents.items():
            header = "[install]\n" if part == "bun" else ""
            for text, expected in (
                (f"{header}{had}\n", f"{header}{WAITS[part][14]}\n"), ("# mío\n", f"# mío\n{header}{WAITS[part][14]}\n"),
                ("", f"{header}{WAITS[part][14]}\n"),
            ):
                with self.subTest(part=part, text=text):
                    self.new_home(os.urandom(8).hex())
                    path = self.write(part, text)
                    self.wait(7, 14)
                    self.assertEqual(path.read_text(), expected)  # sin las opciones de los scripts, que no se pidieron
                    self.remove(part)
                    self.assertEqual(path.read_text(), text)

    def test_missing_files_are_created_and_go_away(self):
        self.assertEqual(len(self.wait(7, 3)), 4)
        self.assertEqual(self.texts(), {
            part: ("[install]\n" if part == "bun" else "") + lines[3] + "\n" for part, lines in WAITS.items()})
        for part in ("npm", "yarn"):
            self.assertEqual(stat.S_IMODE(self.path(part).stat().st_mode), 0o600)
        for part in WAITS:
            self.remove(part)
            self.assertFalse(self.path(part).exists())

    def test_symlinked_dotfiles_stay_symlinks(self):
        dotfiles = self.home / "dotfiles"
        dotfiles.mkdir()
        self.install({})
        before = self.texts()
        for part in WAITS:
            self.path(part).rename(dotfiles / part)
            self.path(part).symlink_to(dotfiles / part)
        self.wait(7, 30)
        for part, lines in WAITS.items():
            self.assertTrue(self.path(part).is_symlink())
            self.assertEqual((dotfiles / part).read_text(), before[part].replace(lines[7], lines[30]))
        self.assertEqual(sorted(os.listdir(dotfiles)), sorted(WAITS))

    def test_file_that_is_not_understood_stays_and_the_line_is_said(self):
        broken = {"npm": "min-release-age=7\0\n", "pnpm": "{minimumReleaseAge: 10080}\n",
                  "bun": 'minimumReleaseAge = "604800\n', "yarn": 'npmMinimalAgeGate: 10080\nx: "\n'}
        values = {"npm": "min-release-age=${AGE}\n", "pnpm": "minimumReleaseAge: 7d\n",
                  "bun": '[install]\nminimumReleaseAge = "604800"\n', "yarn": "npmMinimalAgeGate: 7d\nenableScripts: true\n"}
        for part, lines in WAITS.items():
            for contents in (broken, values):
                for days, was in ((1, 7), (30, 7)):
                    with self.subTest(part=part, content=contents[part], days=days):
                        self.new_home(os.urandom(8).hex())
                        self.install({})
                        path = self.write(part, contents[part])
                        said = self.wait(was, days, code=1)
                        self.assertEqual(path.read_text(), contents[part])
                        self.assertEqual(len(said), 4)  # los demás sí cambiaron
                        line = next(line for line in said if line.startswith(f"~/{FILES[part]}: "))
                        self.assertIn("no se entiende", line)
                        where = ", en [install]" if part == "bun" else ""
                        self.assertTrue(line.endswith(f". Ponle a mano «{lines[days]}»{where}{LARGER}"), line)

    def test_file_that_cannot_be_changed_does_not_stop_the_others(self):
        self.install({})
        self.npmrc.chmod(0o400)
        os.link(self.path("bun"), self.home / "otro")
        said = self.wait(7, 30, code=1)
        self.assertEqual(said, [
            f"~/.npmrc: no se puede escribir. mac-code-guard no lo cambió. Ponle a mano «min-release-age=30»{LARGER}",
            "~/Library/Preferences/pnpm/config.yaml: pnpm ahora espera 30 días.",
            "~/.bunfig.toml: tiene más de un nombre (enlaces duros). mac-code-guard no lo cambió. Ponle a mano "
            f"«minimumReleaseAge = 2592000», en [install]{LARGER}",
            "~/.yarnrc.yml: yarn ahora espera 30 días.",
        ])
        self.assertEqual([self.record(part)["wrote"] for part in WAITS], [7, 30, 7, 30])

    def test_file_left_behind_is_put_right_the_next_time(self):
        """El número que pusimos sigue siendo nuestro, aunque ya no sea el de antes."""
        for had in ("", "min-release-age=2\n"):
            for days in (3, 1):
                with self.subTest(had=had, days=days):
                    self.new_home(os.urandom(8).hex())
                    self.install({"npm": had} if had else {})
                    self.npmrc.chmod(0o400)
                    self.wait(7, 3, code=1)
                    self.npmrc.chmod(0o600)
                    text = "3 días" if days == 3 else "1 día"
                    self.assertIn(f"~/.npmrc: npm ahora espera {text}.", self.wait(3, days))
                    self.assertIn(WAITS["npm"][days] + "\n", self.npmrc.read_text())
                    with self.nothing_changes():
                        self.assertEqual(self.wait(days, days), [])
                    self.remove("npm")
                    self.assertEqual(self.npmrc.exists(), bool(had))
                    if had:
                        self.assertEqual(self.npmrc.read_text(), had)

    def test_ours_is_known_without_the_number_of_before(self):
        """Con el número dañado, el de antes se toma como 7."""
        self.install({}, 30)
        self.assertEqual(len(self.wait(7, 3)), 4)
        for part, lines in WAITS.items():
            self.assertIn(lines[3] + "\n", self.path(part).read_text())

    def test_same_number_put_by_the_person_stays(self):
        """Lo anotado dice 7, pero esos 7 ya estaban: la opción no está entre lo que cambiamos."""
        self.install({part: ("[install]\n" if part == "bun" else "") + lines[7] + "\n" for part, lines in WAITS.items()})
        self.assertEqual(self.record("npm")["wrote"], 7)
        with self.nothing_changes():
            for days in (3, 1):
                self.assertEqual(self.wait(3, days), [])

    def test_file_that_changed_meanwhile_says_what_to_put(self):
        """Lo lee en una ventana: ahí no hay nada que volver a correr."""
        self.install({})
        theirs = {part: text + "# otro\n" for part, text in self.texts().items()}
        back_up = user_config.back_up

        def change(data, name, content):
            for part, text in theirs.items():
                self.write(part, text)
            return back_up(data, name, content)

        with mock.patch.object(user_config, "back_up", side_effect=change):
            said = self.wait(7, 3, code=1)
        self.assertEqual(said[0], "~/.npmrc: otro programa lo cambió mientras se leía. mac-code-guard no lo cambió. "
                                  f"Ponle a mano «min-release-age=3»{LARGER}")
        self.assertEqual(self.npmrc.read_text(), theirs["npm"])

    def test_without_backup_there_is_no_change(self):
        for part in WAITS:
            self.write(part, ("[install]\n" if part == "bun" else "") + WAITS[part][7] + "\n")
        before = self.texts()
        self.data.mkdir()
        (self.data / "respaldos").symlink_to(self.tmp)
        said = self.wait(7, 3, code=3)
        self.assertEqual(len(said), 4)
        for line in said:
            self.assertIn("no se cambió, porque antes no se pudo guardar un respaldo", line)
        self.assertEqual(self.texts(), before)

    def test_what_cancels_the_wait_is_said(self):
        """El número cambia, pero ese gestor no espera: decir que sí sería falso."""
        for days, text in ((1, "1 día"), (30, "30 días")):
            with self.subTest(days=days):
                self.new_home(str(days))
                self.write("npm", "before=2026-01-01\n")
                self.write("pnpm", "minimumReleaseAgeStrict: false\n")
                self.write("yarn", "npmPreapprovedPackages: ['*']\n")
                said = self.wait(7, days, code=1)
                self.assertEqual(said, [
                    f"~/.npmrc: tiene «before», que le gana a min-release-age: npm no espera {text}. Quita esa línea.",
                    "~/Library/Preferences/pnpm/config.yaml: tiene «minimumReleaseAgeStrict», que no está en «true»: si todas "
                    f"las versiones de un paquete son nuevas, pnpm instala una sin esperar {text}. Quita esa línea.",
                    f"~/.bunfig.toml: bun ahora espera {text}.",
                    "~/.yarnrc.yml: tiene «npmPreapprovedPackages», que deja sin esperar a todos los paquetes, o no se "
                    "entiende a cuáles. Quita esa línea, o pon ahí solo los nombres que quieras.",
                ])
                self.assertIn(WAITS["npm"][days], self.npmrc.read_text())
                for part, name in (("npm", "npm no espera "), ("pnpm", "sin esperar ")):  # lo mismo dice la instalación
                    self.assertIn(name + text + ".", self.apply(part, "--days", str(days), code=1))

    def test_remove_after_choosing(self):
        """Lo que se escribió se reconoce como nuestro con cualquier número, y vuelve lo que había al principio."""
        for path in ((7, 3), (7, 30), (7, 14, 1), (7, 1, 30, 3), (3, 7), (30, 1)):
            for had in (None, 0, 1, 2, 3, 5, 7, 10, 14, 25, 30):  # también las que se pueden elegir, puestas por ella
                with self.subTest(path=path, had=had):
                    self.new_home(os.urandom(8).hex())
                    per_day = {"npm": 1, "pnpm": 1440, "bun": 86400, "yarn": 1440}
                    contents = {} if had is None else {
                        part: ("[install]\n" if part == "bun" else "") + re.sub("[0-9]+$", str(had * per_day[part]), lines[7])
                        + " # x\n" for part, lines in WAITS.items()}
                    self.install(contents, path[0])
                    for was, days in zip(path, path[1:]):
                        self.wait(was, days)
                    for part in WAITS:
                        self.remove(part)
                        if had is None:
                            self.assertFalse(self.path(part).exists())
                        else:
                            self.assertEqual(self.path(part).read_text(), contents[part])
                    self.assertFalse((self.data / "protections.json").exists())

    def test_what_the_person_changed_later_stays(self):
        self.install({})
        self.wait(7, 3)
        npm_rewrites(self.npmrc, min_release_age="7")  # la puso a mano: ya no es la nuestra
        self.assertIn("cambiaste min-release-age después de instalar", self.remove("npm"))
        self.assertEqual(self.npmrc.read_text(), "min-release-age=7\n")

    def test_installing_again_with_a_longer_wait(self):
        """Lo nuestro se cambia, y no queda anotado como algo que puso la persona."""
        self.install({})
        for part, lines in WAITS.items():
            self.apply(part, "--days", "30")
            self.assertEqual(self.path(part).read_text(), PROTECTED[part].replace(lines[7], lines[30]))
            self.remove(part)
            self.assertFalse(self.path(part).exists())

    def test_installing_again_with_a_shorter_wait(self):
        """Uno más largo es suficiente, y al quitar todo se sigue reconociendo."""
        self.install({}, 30)
        with self.nothing_changes():
            for part in WAITS:
                self.apply(part, "--days", "3")
        npm_rewrites(self.npmrc, allow_git="all")
        self.apply("npm", "--days", "3")
        self.assertEqual(self.record("npm")["wrote"], 30)
        npm_rewrites(self.npmrc, allow_git="root")
        self.remove("npm")
        self.assertEqual(self.npmrc.read_text(), "allow-git=all\n")

    def test_record_of_the_previous_version(self):
        """La 1.1.0 no anotaba cuánto escribió: siempre eran 7 días."""
        for how in ("remove", "wait"):
            with self.subTest(how=how):
                self.new_home(how)
                self.install({"npm": "min-release-age=2\n"})
                path = self.data / "protections.json"
                records = json.loads(path.read_text())
                for record in records.values():
                    del record["wrote"]
                path.write_text(json.dumps(records))
                with self.nothing_changes():
                    for part in WAITS:
                        self.apply(part)
                if how == "wait":
                    self.wait(7, 1)
                for part in WAITS:
                    self.remove(part)
                self.assertEqual(self.npmrc.read_text(), "min-release-age=2\n")
                self.assertFalse(self.path("bun").exists())

    def test_forged_record_counts_as_seven(self):
        self.install({})
        path = self.data / "protections.json"
        good = json.loads(path.read_text())
        for wrote in (True, "3", 2, 0, -1, 3.0, None, [3], {"3": 3}, 10 ** 30):
            with self.subTest(wrote=wrote):
                path.write_text(json.dumps({**good, "npm": {**good["npm"], "wrote": wrote}}))
                self.write("npm", PROTECTED["npm"])
                self.remove("npm")
                self.assertFalse(self.npmrc.exists())
        for before in ("31", "9" * 30, "-1", "x", "7\nregistry=https://malo.com/"):
            with self.subTest(before=before):
                path.write_text(json.dumps({"npm": {**good["npm"], "before": {"min-release-age": before}, "added": []}}))
                self.write("npm", PROTECTED["npm"])
                self.remove("npm")
                self.assertEqual(self.npmrc.read_text(), PROTECTED["npm"])

    def test_it_never_prints_values(self):
        for part, content in {
            "npm": f"//x.com/:_authToken={TOKEN}\nmin-release-age={TOKEN}\n", "pnpm": f"minimumReleaseAge: {TOKEN}\n",
            "bun": f'[install]\nregistry = "{TOKEN}"\nminimumReleaseAge = "{TOKEN}"\n',
            "yarn": f"npmAuthToken: {TOKEN}\nnpmMinimalAgeGate: {TOKEN}\nnpmPreapprovedPackages: ['!{TOKEN}']\n",
        }.items():
            self.write(part, content)
        self.assertNotIn(TOKEN, "\n".join(self.wait(7, 3, code=1)))

    def test_wrong_usage(self):
        home = ["--home", str(self.home)]
        for args in (
            ["wait", *home], ["wait", *home, "--days", "3"], ["wait", *home, "--was", "7"],
            ["wait", "--days", "3", "--was", "7"], ["wait", *home, "--days", "3", "--was", "7", "--part", "npm"],
            ["remove", *home, "--part", "npm", "--days", "3"],
            *(["wait", *home, "--days", days, "--was", "7"] for days in ("0", "2", "7d", "-1", "", "٣", "03", "9" * 400)),
            *(["wait", *home, "--days", "7", "--was", was] for was in ("0", "2", "7d", "-1", "", "9" * 400)),
            *(["apply", *home, "--part", "npm", "--days", days] for days in ("0", "2", "7d", "-1", "", "9" * 400)),
        ):
            with self.subTest(args=args[-4:]), self.nothing_changes():
                self.run_config(*args, code=2)


class AppConfigTest(ConfigCase):
    def configure(self, *options, code=0):
        return self.run_config("config", "--home", str(self.home), *options, code=code)

    def saved(self):
        return json.loads((self.data / "config.json").read_text())

    def test_other_keys_stay(self):
        self.data.mkdir()
        (self.data / "config.json").write_text('{"clone": "/viejo", "otra": {"a": [1, null]}}')
        self.configure("--clone", "/x/l'été")
        self.assertEqual(self.saved(), {"clone": "/x/l'été", "otra": {"a": [1, None]}})
        with self.nothing_changes():
            self.configure()

    def test_nothing_to_save_creates_nothing(self):
        with self.nothing_changes():
            self.configure()

    def test_there_is_no_contact(self):
        with self.nothing_changes():
            self.configure("--contact", "Ana", code=2)

    def test_damaged_config_starts_again(self):
        self.data.mkdir()
        for text in ("", "[]", "{", "\0"):
            (self.data / "config.json").write_text(text)
            self.configure("--clone", "/x")
            self.assertEqual(self.saved(), {"clone": "/x"})

    def test_unsafe_config_is_not_followed(self):
        self.data.mkdir()
        victim = self.tmp / "victim"
        victim.write_text("{}")
        (self.data / "config.json").symlink_to(victim)
        self.configure("--clone", "/x", code=3)
        self.assertEqual(victim.read_text(), "{}")


class CommandLineTest(ConfigCase):
    def test_wrong_usage_exits_2(self):
        home = str(self.home)
        for args in (
            [], ["apply"], ["x", "--home", home, "--part", "npm"], ["apply", "--home", home], ["apply", "--part", "npm"],
            ["apply", "--home", home, "--part", "deno"], ["apply", "--home", "relativa", "--part", "npm"],
            ["apply", "--home", home + "/no", "--part", "npm"], ["apply", "--home", home, "--part", "npm", "x"],
            ["config", "--home", home, "--clone", "relativa"], ["config", "--home", home, "--part", "npm"],
            ["remove", "--home", home, "--part", "npm", "--clone", "/x"], ["apply", "--home", home, "--part", "npm", "--x"],
            ["apply", "--home", home, "--part", "npm", "--npm-version", "x"],
        ):
            with self.subTest(args=args), self.nothing_changes():
                self.run_config(*args, code=2)


if __name__ == "__main__":
    unittest.main()
