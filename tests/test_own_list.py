"""La lista propia y el bloque de /etc/hosts.

Todo pasa en una carpeta temporal, y nada de aquí recibe la ruta del /etc/hosts de verdad. own_list.py solo corre
sin poder abrir otros programas: si algo intentara vaciar la caché de nombres de la Mac, la prueba falla antes.
"""
import fcntl
import os
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parent.parent / "src" / "lib"
sys.path.insert(0, str(LIB))

import own_list  # noqa: E402
from own_list import ListError, OwnList, SaveError  # noqa: E402

INDICATORS = {"C2_DOMAINS": "rg-telemetry.sbs th-updates.sbs", "STARTUP_FILES": ".zshenv .zshrc"}
HOSTS = "##\n# Host Database\n##\n127.0.0.1\tlocalhost\n::1             localhost\n"
START, END = "# mac-code-guard inicio", "# mac-code-guard fin"


# own_list.py en su propio proceso.
PROGRAM = "import sys; sys.path.insert(0, sys.argv.pop(1)); import own_list, subprocess; subprocess.run = None; " \
          "sys.exit(own_list.main())"


def block(*domains):
    lines = [START, *(f"{address} {domain}" for domain in domains for address in ("0.0.0.0", "::")), END]
    return "\n".join(lines) + "\n"


BLOCK = block("rg-telemetry.sbs", "th-updates.sbs")


class OwnListTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.etc = Path(tmp.name) / "instalado/etc"  # la lista
        self.etc.mkdir(parents=True)
        self.list = self.etc / "own-list"
        self.system = Path(tmp.name) / "etc"  # /etc/hosts
        self.system.mkdir()
        self.hosts = self.system / "hosts"
        self.hosts.write_text(HOSTS)
        self.start(mock.patch.dict(os.environ, INDICATORS, clear=True))
        self.orders = self.start(mock.patch.object(subprocess, "run", side_effect=AssertionError("orden real")))
        signal.alarm(20)  # nada de aquí puede quedarse esperando
        self.addCleanup(signal.alarm, 0)

    def start(self, patch):
        self.addCleanup(patch.stop)
        return patch.start()

    def change(self, action, kind, value):
        own_list.change(str(self.list), str(self.hosts), action, kind, value)

    def rejects(self, function, *args, says="", error=ListError):
        """Lo rechaza con un motivo de una línea, y no cambia nada."""
        before = self.photo()
        with self.assertRaises(error) as caught:
            function(*args)
        self.assertIs(type(caught.exception) is SaveError, error is SaveError)
        self.assertIn(says, str(caught.exception))
        self.assertEqual(len(str(caught.exception).splitlines()), 1)
        self.assertEqual(self.photo(), before)

    @staticmethod
    def identity(path):
        """Cambia si alguien toca el archivo o pone otro en su lugar."""
        info = os.lstat(path)
        return info.st_ino, info.st_mode, info.st_mtime_ns, info.st_ctime_ns

    def photo(self):
        """Lo que hay en las dos carpetas, menos el archivo que da el turno."""
        paths = [path for path in (*self.etc.iterdir(), *self.system.iterdir()) if path.name != "own-list.lock"]
        return {
            path.name: path.read_bytes() if path.is_file() and os.access(path, os.R_OK) else self.identity(path)
            for path in paths}

    def launch(self, *args, env=INDICATORS, program=PROGRAM):
        return subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", program, str(LIB), str(self.list), str(self.hosts), *args],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def command(self, *args, env=INDICATORS, code=0):
        """Devuelve lo que imprime."""
        process = self.launch(*args, env=env)
        output, errors = process.communicate(timeout=15)
        self.assertEqual((process.returncode, errors.decode()), (code, ""), output.decode())
        return output.decode()


class DomainTest(OwnListTest):
    def test_normalize_domain(self):
        for text, domain in {
            "sitio-raro.com": "sitio-raro.com",
            "https://Sitio-Raro.com:443/x": "sitio-raro.com",
            "  SITIO-RARO.COM.\n": "sitio-raro.com",
            "sitio-raro.com:8080": "sitio-raro.com",
            "sitio-raro.com/entrar?u=https://otro.com/#x@y": "sitio-raro.com",
            "sitio-raro.com?u=//otro.com": "sitio-raro.com",
            "https://apple.com@sitio-raro.com/": "sitio-raro.com",
            "https://sitio-raro.com\\@apple.com/": "sitio-raro.com",  # así lo lee el navegador
            "ñandú.cl": "xn--and-6ma2c.cl",
            "ÑANDU\u0301.cl": "xn--and-6ma2c.cl",
            "xn--and-6ma2c.cl": "xn--and-6ma2c.cl",
            "a.b.co.uk": "a.b.co.uk",
            "1.2.3.com": "1.2.3.com",
            f"{'a' * 63}.com": f"{'a' * 63}.com",
            ".".join(["a" * 61] * 4) + ".abcde": ".".join(["a" * 61] * 4) + ".abcde",
        }.items():
            with self.subTest(text):
                self.assertEqual(own_list.normalize_domain(text), domain)

    def test_rejects_what_is_not_a_domain(self):
        for text in (
            "", " ", ".", "..", "localhost", "https://localhost/x", "1.2.3.4", "http://1.2.3.4/x", "1.2.3.0x4", "[::1]",
            "::1", "2606:4700::1", "a..b", ".a.com", "a.com..", "-a.com", "a-.com", "a.com-", "a b.com", "a_b.com",
            "x.com\n0.0.0.0 y.com", "x.com\r0.0.0.0", "x.com\0", "x.com\ty", "*.com", "$(id).com",
            "%61.com", f"{'a' * 64}.com", ".".join(["a" * 61] * 4) + ".abcdef", "ñ" * 60 + ".com", "ñ b.com",
            "persona@gmail.com",  # un correo no es un sitio: bloquearía gmail.com
            "ñ\n0.0.0.0 y.com", "sitio\u200b.com", "a。com", "ｓitio.com", "sitio.com／x", "\udcff.com",
            "faß.de",  # Python la convierte en fass.de, que es otro sitio
        ):
            with self.subTest(text):
                self.rejects(own_list.normalize_domain, text)
        self.rejects(own_list.normalize_domain, "1.2.3.4", says="IP")

    def test_a_huge_text_is_rejected_soon(self):
        for text in ("a." * 500_000, "ñ." * 500_000, "https://" + "@" * 1_000_000, "x:" * 500_000):
            with self.subTest(text[:9]):
                self.rejects(own_list.normalize_domain, text)
                with self.assertRaises(ListError) as caught:
                    own_list.normalize_domain(text)
                self.assertLess(len(str(caught.exception)), 300)


class FileTest(OwnListTest):
    def test_normalize_file(self):
        for text, path in {
            "~/a b.zsh": "a b.zsh",
            "/Users/ana/.config/zsh/alias.zsh": ".config/zsh/alias.zsh",
            "~/.config//zsh/./alias.zsh": ".config/zsh/alias.zsh",
            "~/ñandú $(id) 'x' *.zsh": "ñandú $(id) 'x' *.zsh",
            "~/..x/x..": "..x/x..",
            f"~/{'ñ' * 255}": "ñ" * 255,
            "~/" + "a/" * 512: "a/" * 511 + "a",
        }.items():
            for home in ("/Users/ana", "/Users/ana/"):
                with self.subTest(text, home=home):
                    self.assertEqual(own_list.normalize_file(text, home), path)

    def test_rejects_what_is_not_a_file_of_the_person(self):
        for text in (
            "", "~", "~/", "~/.", "/", "/Users/ana", "/Users/ana/", "~/../x", "~/a/../../x", "~/a/..", "~/a/../b",
            "/Users/ana/../eva/.zshrc", "/Users/anabel/.zshrc", "/etc/zshrc", "~eva/.zshrc", "alias.zsh", " ~/x",
            "~/a\n/b", "~/a\nfile b", "~/a\0b", "~/a\x1b[31m", "~/a\x7f", "~/a\x85b", "~/a\u2028b", "~/a\u202eb", "~/a\u200bb",
            "~/\udcff", "~/" + "a" * 256, "~/" + "😀" * 128, "~/" + "a/" * 513, "~/~/x",
        ):
            with self.subTest(text):
                self.rejects(own_list.normalize_file, text, "/Users/ana")

    def test_without_a_home_only_the_short_form_is_valid(self):
        """Así lo usa root, que no sabe cuál es la carpeta personal."""
        self.assertEqual(own_list.normalize_file("~/x", ""), "x")
        self.rejects(own_list.normalize_file, "/x", "")
        self.change("add", "file", "~/.config/zsh/alias.zsh")
        self.change("add", "file", "otro.zsh")  # como está escrito en la lista
        self.assertEqual(self.list.read_text(), "file .config/zsh/alias.zsh\nfile otro.zsh\n")
        for value in ("/etc/zshrc", "../x", "~/../x", "~eva/x", "", "~", "a\nb"):
            with self.subTest(value):
                self.rejects(self.change, "add", "file", value)


class ChangeTest(OwnListTest):
    def test_add_and_remove_domain(self):
        self.change("add", "domain", "https://Sitio-Raro.com/x")
        self.assertEqual(self.list.read_text(), "domain sitio-raro.com\n")
        self.assertEqual(
            self.hosts.read_text(), block("rg-telemetry.sbs", "th-updates.sbs", "sitio-raro.com") + HOSTS)
        self.assertEqual(own_list.load(str(self.list)), OwnList(("sitio-raro.com",), ()))
        self.change("remove", "domain", "sitio-raro.com")
        self.assertEqual(own_list.load(str(self.list)), OwnList((), ()))
        self.assertEqual(self.hosts.read_text(), BLOCK + HOSTS)
        own_list.clear(str(self.list), str(self.hosts))
        self.assertEqual(self.photo(), {"hosts": HOSTS.encode()})

    def test_add_and_remove_file(self):
        """/etc/hosts no tiene nada que ver con un archivo: ni se mira."""
        self.hosts.write_text(f"{START}\n")
        self.change("add", "file", "~/a b.zsh")
        self.change("add", "file", "~/.config/zsh/alias.zsh")
        self.assertEqual(own_list.load(str(self.list)), OwnList((), ("a b.zsh", ".config/zsh/alias.zsh")))
        self.change("remove", "file", "~/a b.zsh")
        self.assertEqual(self.list.read_text(), "file .config/zsh/alias.zsh\n")
        self.assertEqual(self.hosts.read_text(), f"{START}\n")

    def test_what_is_written_can_be_read(self):
        """Con todo lo que cabe y en su forma más larga, la lista no pasa de su propio límite."""
        domains = tuple(f"{number:02}" + ".".join(["a" * 59, *["a" * 61] * 3]) + ".abcde" for number in range(50))
        files = tuple(f"{number:02}" + "/".join(["a" * 253, *["a" * 255] * 3]) for number in range(50))
        for value in domains:
            self.change("add", "domain", value)
        for value in files:
            self.change("add", "file", f"~/{value}")
        self.assertEqual((len(domains[0]), len(files[0])), (253, 1023))
        self.assertEqual(own_list.load(str(self.list)), OwnList(domains, files))

    def test_repository_entries_stay(self):
        for action in ("add", "remove"):
            for kind, value in (
                ("domain", "rg-telemetry.sbs"), ("domain", "https://TH-updates.sbs/x"), ("file", "~/.zshrc"),
                ("file", ".zshrc"), ("file", "~/.config/fish/conf.d/nvm.fish"),
            ):
                with self.subTest(action, value=value):
                    self.rejects(self.change, action, kind, value, says="del repositorio")
        self.change("add", "domain", "a.th-updates.sbs")  # /etc/hosts no cubre los subdominios
        self.change("add", "file", "~/.config/fish/conf.d/notas.txt")  # fish no lo lee

    def test_own_entry_that_now_comes_from_the_repository_can_be_removed(self):
        self.change("add", "domain", "a.com")
        self.change("add", "file", "~/.zlogin")
        now = {"C2_DOMAINS": "rg-telemetry.sbs a.com", "STARTUP_FILES": ".zshrc .zlogin"}
        with mock.patch.dict(os.environ, now):
            own_list.apply(str(self.list), str(self.hosts))
            self.assertEqual(self.hosts.read_text(), block("rg-telemetry.sbs", "a.com") + HOSTS)
            self.change("remove", "domain", "a.com")
            self.change("remove", "file", "~/.zlogin")
            self.assertEqual(self.hosts.read_text(), block("rg-telemetry.sbs", "a.com") + HOSTS)
        self.assertEqual(self.list.read_text(), "")

    def test_repeated_and_missing(self):
        self.change("add", "domain", "a.com")
        self.change("add", "file", "~/x")
        self.rejects(self.change, "add", "domain", "http://A.com.", says="ya está")
        self.rejects(self.change, "add", "file", "~/./x", says="ya está")
        self.rejects(self.change, "remove", "domain", "b.a.com", says="no está")
        self.rejects(self.change, "remove", "file", "~/a.com", says="no está")

    def test_limit_of_entries(self):
        self.assertEqual((own_list.MAX_ENTRIES, own_list.MAX_BYTES), (50, 64 * 1024))
        entries = [f"domain a{number}.com\nfile a{number}.zsh\n" for number in range(50)]
        self.list.write_text("".join(entries[:49]))
        self.change("add", "domain", "a49.com")
        self.change("add", "file", "~/a49.zsh")
        self.assertEqual([len(part) for part in own_list.load(str(self.list))], [50, 50])
        self.rejects(self.change, "add", "domain", "a50.com", says="50")
        self.rejects(self.change, "add", "file", "~/a50.zsh", says="50")
        self.change("remove", "domain", "a0.com")
        self.change("add", "domain", "a50.com")

    def test_two_changes_at_once_are_both_kept(self):
        changes = [self.launch("add", "domain", f"a{number}.com") for number in range(6)]
        self.assertEqual([change.communicate(timeout=15) for change in changes], [(b"", b"")] * 6)
        domains = own_list.load(str(self.list)).domains
        self.assertEqual(sorted(domains), [f"a{number}.com" for number in range(6)])
        self.assertEqual(self.hosts.read_text(), block("rg-telemetry.sbs", "th-updates.sbs", *domains) + HOSTS)

    def test_change_waits_for_the_other_one_but_not_forever(self):
        self.change("add", "domain", "a.com")
        lock = self.etc / "own-list.lock"
        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)  # con permiso de lectura, cualquiera podría tomar el turno
        self.start(mock.patch.object(own_list, "LOCK_SECONDS", 0.1))
        with open(lock) as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            for change in (
                lambda: self.change("add", "domain", "b.com"), lambda: own_list.apply(str(self.list), str(self.hosts)),
                lambda: own_list.clear(str(self.list), str(self.hosts)),
            ):
                self.rejects(change, says="otro cambio", error=SaveError)
        self.change("add", "domain", "b.com")

    def test_list_can_only_be_changed_by_its_owner(self):
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.change("add", "file", "~/x")
        self.assertEqual(self.list.stat().st_mode & 0o777, 0o644)  # la leen todos: la revisión no corre como root


class HostsTest(OwnListTest):
    def test_rest_of_hosts_is_untouched(self):
        for text in (
            HOSTS, "", "\n", "127.0.0.1 localhost", "127.0.0.1 localhost\r\n\r\n::1 localhost\r\n",
            HOSTS + "10.0.0.5 mi-servidor.local # mío\n0.0.0.0 rg-telemetry.sbs\n\n\n", "\t \x0c\x1c\u2028x\n",
            f"x {START}\n#{END}\n{START} de otro\n",
        ):
            with self.subTest(text):
                self.hosts.write_bytes(text.encode())
                own_list.apply(str(self.list), str(self.hosts))
                self.assertEqual(self.hosts.read_bytes(), BLOCK.encode() + text.encode())
                self.change("add", "domain", "a.com")
                self.change("remove", "domain", "a.com")
                self.assertEqual(self.hosts.read_bytes(), BLOCK.encode() + text.encode())
                own_list.clear(str(self.list), str(self.hosts))
                self.assertEqual(self.hosts.read_bytes(), text.encode())

    def test_bytes_that_are_not_text_are_kept(self):
        self.hosts.write_bytes(b"10.0.0.5 \xff\xc3\n")
        own_list.apply(str(self.list), str(self.hosts))
        self.assertEqual(self.hosts.read_bytes(), BLOCK.encode() + b"10.0.0.5 \xff\xc3\n")

    def test_lines_of_the_person_inside_the_block_are_kept(self):
        """Del bloque solo son del programa las parejas «0.0.0.0 X» y «:: X». Lo demás sale de ahí, letra por letra."""
        mine = (
            b"10.0.0.5 intranet.example # m\xc3\xado\n", b"# nota\n", b"0.0.0.0 anuncios.example\n", b":: solo6.example\n",
            b"\n", b" \t\xff\r\n", b"0.0.0.0 a.com # por si acaso\n", b"0.0.0.0  dos.example\n::  dos.example\n",
            b"0.0.0.0 x.com y.com\n:: x.com y.com\n", b"0.0.0.0 localhost\n:: localhost\n",
        )
        ours = block("rg-telemetry.sbs", "th-updates.sbs", "a.com").encode().splitlines(keepends=True)
        before, after = b"127.0.0.1 localhost\n", b"::1 localhost"  # sin salto de línea al final
        path, hosts = str(self.list), str(self.hosts)
        orders = {
            "add": (lambda: self.change("add", "domain", "b.com"),
                    block("rg-telemetry.sbs", "th-updates.sbs", "a.com", "b.com")),
            "remove": (lambda: self.change("remove", "domain", "a.com"), BLOCK),
            "apply": (lambda: own_list.apply(path, hosts), b"".join(ours).decode()),
            "clear": (lambda: own_list.clear(path, hosts), ""),
        }
        everywhere = [(place, line) for line in mine for place in (1, 2, 3, len(ours) - 1)]  # el 2 parte una pareja
        for name, (order, expected) in orders.items():
            for place, line in [*everywhere, (1, b"".join(mine)), (4, b"".join(mine))]:
                with self.subTest(name, place=place, line=line):
                    self.list.write_text("domain a.com\n")
                    self.hosts.write_bytes(before + b"".join([*ours[:place], line, *ours[place:]]) + after)
                    order()
                    self.assertEqual(self.hosts.read_bytes(), before + expected.encode() + line + after)
                    info = self.identity(self.hosts)
                    (own_list.clear if name == "clear" else own_list.apply)(path, hosts)
                    self.assertEqual(self.identity(self.hosts), info)

    def test_lines_of_the_person_keep_their_order(self):
        lines = BLOCK.splitlines(keepends=True)
        text = "".join([lines[0], "# 1\n", *lines[1:4], "10.0.0.5 x # 2\n", *lines[4:], "# 3\n"])
        self.assertEqual(own_list.hosts_text(text, ["y.com"]), block("y.com") + "# 1\n10.0.0.5 x # 2\n# 3\n")

    def test_block_is_replaced_where_it_is(self):
        """Alguien pudo moverlo, quitarle parejas o guardar el archivo con saltos de línea de Windows."""
        for old in (block("viejo.com"), f"{START}\n{END}\n", block("x.com").replace("\n", "\r\n"), f"  {START} \n{END}\t\n"):
            for before, after in (("a\n", "b\n"), ("", "b"), ("a\r\n\n", "")):
                with self.subTest(old, before=before):
                    text = before + old + after
                    self.assertEqual(own_list.hosts_text(text, ["y.com"]), before + block("y.com") + after)
                    self.assertEqual(own_list.hosts_text(text, []), before + after)
        self.assertEqual(own_list.hosts_text(f"a\n{START}\n{END}", ["y.com"]), "a\n" + block("y.com"))
        self.assertEqual(own_list.hosts_text(HOSTS, []), HOSTS)

    def test_half_block_changes_nothing(self):
        for text in (
            f"{START}\n{HOSTS}", f"{HOSTS}{END}\n", f"{END}\n{START}\n", f"{START}\n{START}\n{END}\n", BLOCK + BLOCK,
        ):
            with self.subTest(text):
                self.hosts.write_text(text)
                self.list.write_text("domain a.com\n")
                self.rejects(own_list.hosts_text, text, ["y.com"], error=SaveError)
                self.rejects(self.change, "add", "domain", "b.com", error=SaveError, says="marcas")
                self.rejects(self.change, "remove", "domain", "a.com", error=SaveError)
                self.rejects(own_list.apply, str(self.list), str(self.hosts), error=SaveError)
                self.rejects(own_list.clear, str(self.list), str(self.hosts), error=SaveError)

    def test_owner_and_mode_are_kept(self):
        folder_group = self.system.stat().st_gid
        group = next(group for group in os.getgroups() if group != folder_group)  # el que no saldría solo
        os.chown(self.hosts, -1, group)
        self.hosts.chmod(0o640)
        self.change("add", "domain", "a.com")
        info = self.hosts.stat()
        self.assertEqual((info.st_gid, info.st_mode & 0o7777), (group, 0o640))
        self.assertEqual([path.name for path in self.system.iterdir()], ["hosts"])

    def test_same_content_is_not_written_again(self):
        own_list.apply(str(self.list), str(self.hosts))
        before = self.identity(self.hosts)
        own_list.apply(str(self.list), str(self.hosts))
        self.assertEqual(self.identity(self.hosts), before)

    def test_failed_hosts_restores_the_list(self):
        for content in (None, "domain a.com\nfile x\n"):
            with self.subTest(content):
                if content:
                    self.list.write_text(content)
                self.system.chmod(0o500)
                self.rejects(self.change, "add", "domain", "b.com", error=SaveError, says="No se pudo guardar")
                self.system.chmod(0o700)

    def test_going_back_needs_no_new_writing(self):
        """Con un límite de tamaño heredado, la lista de antes ya no se podría volver a escribir."""
        files = "".join(f"file {'x' * 190}{number}\n" for number in range(8))
        program = PROGRAM.replace("subprocess.run", f"""
import resource
resource.setrlimit(resource.RLIMIT_FSIZE, ({len(files)}, {len(files)}))
subprocess.run""")
        self.addCleanup(lambda: os.path.exists(self.hosts) and os.chflags(self.hosts, 0))
        for how, content in ("big", HOSTS * 30), ("locked", HOSTS):
            with self.subTest(how):
                self.list.write_text(f"{files}domain a.com\n")
                self.hosts.write_text(content)
                own_list.apply(str(self.list), str(self.hosts))
                if how == "locked":  # se lee, y falla justo al ponerle el nombre
                    os.chflags(self.hosts, stat.UF_IMMUTABLE)
                before = self.photo()
                process = self.launch("remove", "domain", "a.com", program=program)
                output, errors = process.communicate(timeout=15)
                self.assertEqual((process.returncode, errors), (3, b""), output.decode())
                self.assertIn("Todo quedó como estaba", output.decode())
                self.assertEqual(self.photo(), before)  # tampoco queda nada temporal
                os.chflags(self.hosts, 0)

    def test_failure_at_the_last_step_changes_nothing(self):
        self.list.write_text("domain a.com\n")
        own_list.apply(str(self.list), str(self.hosts))
        for locked, change in (
            (self.hosts, lambda: self.change("add", "domain", "b.com")),
            (self.hosts, lambda: self.change("remove", "domain", "a.com")),
            (self.list, lambda: own_list.clear(str(self.list), str(self.hosts))),
            (self.hosts, lambda: own_list.clear(str(self.list), str(self.hosts))),
        ):
            with self.subTest(locked.name):
                os.chflags(locked, stat.UF_IMMUTABLE)
                try:
                    self.rejects(change, error=SaveError, says="Todo quedó como estaba")
                finally:
                    os.chflags(locked, 0)
        self.list.unlink()  # sin lista antes, tampoco la hay después
        os.chflags(self.hosts, stat.UF_IMMUTABLE)
        try:
            self.rejects(self.change, "add", "domain", "b.com", error=SaveError)
        finally:
            os.chflags(self.hosts, 0)

    def test_failed_list_changes_nothing(self):
        self.list.write_text("domain a.com\n")
        own_list.apply(str(self.list), str(self.hosts))
        (self.etc / "own-list.lock").touch()
        self.etc.chmod(0o500)
        self.addCleanup(self.etc.chmod, 0o700)
        self.rejects(self.change, "add", "domain", "b.com", error=SaveError)
        self.rejects(own_list.clear, str(self.list), str(self.hosts), error=SaveError)

    def test_odd_hosts_are_not_replaced(self):
        """Si es un enlace, root escribiría donde diga otro."""
        victim = self.system / "victim"
        victim.write_text("intacto")
        for how in ("link", "folder", "fifo", "closed", "big"):
            with self.subTest(how):
                self.hosts.rmdir() if self.hosts.is_dir() else self.hosts.unlink()
                if how == "link":
                    self.hosts.symlink_to(victim)
                elif how == "folder":
                    self.hosts.mkdir()
                elif how == "fifo":
                    os.mkfifo(self.hosts)
                else:
                    self.hosts.write_text(HOSTS)
                    self.hosts.chmod(0o000 if how == "closed" else 0o644)
                    self.start(mock.patch.object(own_list, "MAX_HOSTS", 10))
                info = self.identity(self.hosts)
                for function in (lambda: self.change("add", "domain", "a.com"),
                                 lambda: own_list.apply(str(self.list), str(self.hosts)),
                                 lambda: own_list.clear(str(self.list), str(self.hosts))):
                    with self.assertRaises(SaveError):
                        function()
                    self.assertEqual(self.identity(self.hosts), info)
                    self.assertFalse(self.list.exists())
        self.assertEqual(victim.read_text(), "intacto")

    def test_missing_hosts_is_created(self):
        self.hosts.unlink()
        own_list.clear(str(self.list), str(self.hosts))
        self.assertEqual(self.photo(), {})
        self.change("add", "domain", "a.com")
        self.assertEqual(self.hosts.read_text(), block("rg-telemetry.sbs", "th-updates.sbs", "a.com"))
        self.assertEqual(self.hosts.stat().st_mode & 0o777, 0o644)

    def test_name_cache_is_emptied_only_for_the_real_file(self):
        """Aquí «el de verdad» es otro archivo temporal, y las órdenes solo se anotan."""
        self.change("add", "domain", "a.com")
        self.orders.assert_not_called()
        self.assertEqual(own_list.SYSTEM_HOSTS, "/etc/hosts")
        self.start(mock.patch.object(own_list, "SYSTEM_HOSTS", str(self.hosts)))
        self.orders.side_effect = None
        self.change("add", "file", "~/x")
        own_list.apply(str(self.list), str(self.hosts))
        self.orders.assert_not_called()  # no cambió nada
        self.orders.side_effect = OSError  # el bloqueo quedó escrito: que falle esto no importa
        self.change("add", "domain", "b.com")
        self.assertEqual([call.args[0] for call in self.orders.call_args_list], [
            ("/usr/bin/dscacheutil", "-flushcache"), ("/usr/bin/killall", "-HUP", "mDNSResponder")])

    def test_what_cannot_be_loaded_is_known_before_writing(self):
        """Si no, el bloqueo ya estaría escrito, y se diría que todo quedó como estaba."""
        self.start(mock.patch.object(own_list, "SYSTEM_HOSTS", str(self.hosts)))
        before = self.photo()
        with mock.patch.dict(sys.modules, {"subprocess": None}), self.assertRaises(ImportError):
            self.change("add", "domain", "a.com")
        self.assertEqual(self.photo(), before)

    def test_loading_it_does_not_load_what_only_the_name_cache_uses(self):
        """npm-guard carga este archivo con cada `yarn dev` de un proyecto que trae su yarn, y subprocess tarda más que él."""
        program = "import sys; sys.path.insert(0, sys.argv[1]); import own_list; sys.exit('subprocess' in sys.modules)"
        process = self.launch(program=program)
        self.assertEqual((process.communicate(timeout=15), process.returncode), ((b"", b""), 0))


class LoadTest(OwnListTest):
    def load(self):
        return own_list.load(str(self.list))

    def test_missing_list_is_empty(self):
        self.assertEqual(self.load(), OwnList((), ()))
        self.list.write_text("")
        self.assertEqual(self.load(), OwnList((), ()))

    def damage(self, how):
        """Pone una lista dañada. Devuelve lo que tiene que decir el motivo."""
        if self.list.is_dir() and not self.list.is_symlink():
            self.list.rmdir()
        elif os.path.lexists(self.list):
            self.list.unlink()
        if how == "link":
            (self.etc / "victim").write_text("domain a.com\n")
            self.list.symlink_to(self.etc / "victim")
            return "es un enlace"
        if how == "folder":
            self.list.mkdir()
            return "es una carpeta"
        if how == "fifo":
            os.mkfifo(self.list)
            return "no es un archivo normal"
        if how == "closed":
            self.list.write_text("domain a.com\n")
            self.list.chmod(0o000)
            return "no se puede abrir"
        if how == "big":
            self.list.write_text("domain a.com\n" * 5042)  # 65 546 bytes
            return "64 KB"
        self.list.write_bytes(how)
        return ""

    def test_damaged_list_is_an_error(self):
        good = b"domain a.com\n"
        for how in (
            "link", "folder", "fifo", "closed", "big", good + b"x\n", b"dominio a.com\n", b"domain\n", b"domain \n",
            b"domain A.com\n", b"domain localhost\n", b"domain a.com \n", b"domain a.com b.com\n", b" domain a.com\n",
            b"domain a.com\r\n", good + b"\n" + good, b"# nota\n", b"file /etc/zshrc\n", b"file ~/x\n", b"file ../x\n",
            b"file a//b\n", b"file \n", b"file a\x1bb\n", b"file \xff\n", b"\0" * 20, b"\xef\xbb\xbf" + good,
            b"".join(b"domain a%d.com\n" % number for number in range(51)),
            b"".join(b"file a%d\n" % number for number in range(51)),
        ):
            with self.subTest(how):
                says = self.damage(how)
                with self.assertRaises(own_list.DamagedList) as caught:
                    self.load()
                self.assertIn(says, caught.exception.reason)
                self.assertIn(caught.exception.reason, str(caught.exception))
                self.rejects(self.change, "add", "domain", "b.com")
                self.rejects(self.change, "remove", "domain", "a.com")

    def test_apply_with_a_damaged_list_blocks_the_repository(self):
        for how in ("link", "folder", "fifo", "closed", "big", b"x\n"):
            with self.subTest(how):
                self.damage(how)
                info = self.identity(self.list)
                mine = "0.0.0.0 anuncios.example\n"
                self.hosts.write_text(block("viejo.com", "th-updates.sbs").replace(END, mine + END) + HOSTS)
                for _ in range(2):  # la segunda vez no cambia nada más
                    with self.assertRaises(own_list.DamagedList) as caught:
                        own_list.apply(str(self.list), str(self.hosts))
                    self.assertEqual(
                        self.hosts.read_text(), block("rg-telemetry.sbs", "th-updates.sbs", "viejo.com") + mine + HOSTS)
                self.assertEqual(self.identity(self.list), info)
                text = str(caught.exception)
                for part in (
                    caught.exception.reason, f"Está en «{self.list}»", "empezar de cero", f'«sudo -k rm "{self.list}"»', "instalar",
                ):
                    self.assertIn(part, text)
                self.assertEqual(len(text.splitlines()), 1)
        self.list.unlink()  # empezar de cero
        own_list.apply(str(self.list), str(self.hosts))
        self.assertEqual(self.hosts.read_text(), BLOCK + mine + HOSTS)

    def test_clear_with_a_damaged_list(self):
        for how in ("link", "fifo", "closed", "big", b"x\n"):
            with self.subTest(how):
                self.damage(how)
                self.hosts.write_text(BLOCK + HOSTS)
                own_list.clear(str(self.list), str(self.hosts))
                self.assertFalse(os.path.lexists(self.list))
                self.assertEqual(self.hosts.read_text(), HOSTS)
        self.assertEqual((self.etc / "victim").read_text(), "domain a.com\n")
        self.damage("folder")
        self.hosts.write_text(BLOCK + HOSTS)
        self.rejects(own_list.clear, str(self.list), str(self.hosts), error=SaveError)


class CommandTest(OwnListTest):
    def test_exit_codes_and_reasons(self):
        self.assertEqual(self.command("add", "domain", "a.com"), "")
        self.assertEqual(self.command("add", "file", "~/x y"), "")
        self.assertEqual(self.command("domains"), "a.com\n")
        for args, code, says in (
            (("add", "domain", "a.com"), 1, "ya está"), (("add", "domain", "no\nes"), 1, "no es"),
            (("remove", "file", "~/.zshrc"), 1, "del repositorio"),
        ):
            with self.subTest(args):
                output = self.command(*args, code=code)
                self.assertIn(says, output)
                self.assertEqual(output.count("\n"), 1)
        self.assertEqual(self.command("remove", "domain", "a.com"), "")
        self.assertEqual(self.command("apply"), "")
        self.assertEqual(self.hosts.read_text(), BLOCK + HOSTS)
        self.list.write_text("x\n")
        self.assertIn("línea 1", self.command("apply", code=1))
        self.assertIn("línea 1", self.command("domains", code=1))
        self.hosts.write_text(END)
        output = self.command("apply", code=3)
        self.assertEqual(output.count("\n"), 1)
        self.hosts.write_text(BLOCK + HOSTS)
        self.assertEqual(self.command("clear"), "")
        self.assertEqual(self.photo(), {"hosts": HOSTS.encode()})

    def test_check_changes_nothing(self):
        """La usa mac-code-guard antes de pedir la contraseña. Imprime el valor como lo recibe root."""
        self.hosts.unlink()
        for args, output in (
            (("add", "domain", "HTTPS://A.com/"), "a.com\n"), (("add", "file", "/Users/ana//x y"), "~/x y\n"),
            (("add", "file", "~/x"), "~/x\n"),
        ):
            self.assertEqual(self.command("check", *args, "/Users/ana"), output)
        for args in (("add", "domain", "a"), ("add", "file", "x"), ("remove", "domain", "a.com"), ("add", "file", "/etc/x")):
            with self.subTest(args):
                self.assertEqual(self.command("check", *args, "/Users/ana", code=1).count("\n"), 1)
        self.assertEqual(self.photo(), {})
        self.assertEqual([*self.etc.iterdir()], [])

    def test_check_rejects_what_cannot_be_watched(self):
        """Desde ahí, la sección 4 estaría incompleta en cada vuelta."""
        home = self.system.parent / "home"
        home.mkdir()
        (home / "carpeta").mkdir()
        os.mkfifo(home / "fifo")
        with open(home / "grande", "wb") as file:
            file.truncate(512 * 1024 + 1)
        os.symlink("carpeta", home / "enlace a carpeta")
        os.symlink("círculo", home / "círculo")
        for name, says in {
            "carpeta": "es una carpeta", "enlace a carpeta": "es una carpeta", "fifo": "no es un archivo normal",
            "grande": "pasa de 512 KB", "círculo": "no se puede abrir",
        }.items():
            with self.subTest(name):
                output = self.command("check", "add", "file", f"~/{name}", str(home), code=1)
                self.assertIn(says, output)
                self.assertIn(f"~/{name}", output)
                self.assertEqual(output.count("\n"), 1)
                self.list.write_text(f"file {name}\n")  # lo que ya está en la lista se puede quitar
                self.assertEqual(self.command("check", "remove", "file", f"~/{name}", str(home)), f"~/{name}\n")
                self.list.unlink()

    def test_check_accepts_what_could_be_watched(self):
        home = self.system.parent / "home"
        (home / "cerrada").mkdir(parents=True)
        with open(home / "justo", "wb") as file:
            file.truncate(512 * 1024)
        os.symlink("justo", home / "enlace")
        os.symlink("no existe", home / "enlace a nada")
        (home / "cerrada/x").touch()
        (home / "cerrada").chmod(0o000)  # la Terminal puede no tener el permiso que sí tiene la vigilancia
        self.addCleanup((home / "cerrada").chmod, 0o700)
        for name in ("justo", "enlace", "enlace a nada", "nuevo", "nueva/x", "justo/x", "cerrada/x"):
            with self.subTest(name):
                self.assertEqual(self.command("check", "add", "file", f"~/{name}", str(home)), f"~/{name}\n")

    def test_root_does_not_look_at_the_files_of_the_person(self):
        with mock.patch.object(own_list.os, "stat", side_effect=AssertionError("miró")):
            self.change("add", "file", "~/carpeta")
        self.assertEqual(self.list.read_text(), "file carpeta\n")

    def test_missing_indicators_change_nothing(self):
        """Sin ellos, el bloque quedaría sin los dominios del atacante."""
        self.hosts.write_text(BLOCK + HOSTS)
        for env in ({}, {"C2_DOMAINS": " ", "STARTUP_FILES": ""}):
            for args in (("add", "domain", "a.com"), ("apply",), ("add", "file", "~/x")):
                with self.subTest(args, env=env):
                    self.assertEqual(self.command(*args, env=env, code=3).count("\n"), 1)
                    self.assertEqual(self.photo(), {"hosts": (BLOCK + HOSTS).encode()})

    def test_wrong_usage(self):
        for args in (
            (), ("nada",), ("add",), ("add", "domain"), ("add", "otro", "x"), ("add", "domain", "a.com", "b.com"),
            ("apply", "x"), ("clear", "x"), ("check", "add", "domain", "a.com"), ("domains", "x"),
        ):
            with self.subTest(args):
                process = self.launch(*args)
                output, errors = process.communicate(timeout=15)
                self.assertEqual((process.returncode, output), (2, b""))
                self.assertIn(b"Uso:", errors)
        self.assertEqual(self.photo(), {"hosts": HOSTS.encode()})

    def test_change_is_not_interrupted(self):
        """Cerrar la Terminal a mitad de un cambio, o una alarma heredada, dejaría la lista y /etc/hosts distintos."""
        for name in ("HUP", "INT", "QUIT", "TERM", "ALRM", "XCPU"):
            with self.subTest(name):
                domain = f"{name.lower()}.com"
                program = PROGRAM.replace("sys.exit", f"""
import os, signal
real = os.replace
def replace(*args):
    real(*args)
    os.kill(os.getpid(), signal.SIG{name})
os.replace = replace
signal.signal(signal.SIG{name}, signal.SIG_DFL)  # en segundo plano, QUIT ya llega ignorada
sys.exit""")
                change = self.launch("add", "domain", domain, program=program)
                self.assertEqual((change.communicate(timeout=15), change.returncode), ((b"", b""), 0))
                self.assertIn(f"domain {domain}\n", self.list.read_text())
                self.assertIn(f"0.0.0.0 {domain}\n:: {domain}\n", self.hosts.read_text())
                self.assertEqual(set(self.photo()), {"own-list", "hosts"})


if __name__ == "__main__":
    unittest.main()
