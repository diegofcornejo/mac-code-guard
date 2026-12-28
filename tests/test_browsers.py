import contextlib
import errno
import io
import itertools
import json
import os
import plistlib
import signal
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

LIB = Path(__file__).resolve().parent.parent / "src" / "lib"
sys.path.insert(0, str(LIB))

import browser_files  # noqa: E402
import browsers  # noqa: E402
import events  # noqa: E402
import profiles  # noqa: E402
import store  # noqa: E402

FOLDERS = {
    "Chrome": "Google/Chrome", "Chrome Beta": "Google/Chrome Beta", "Chrome Canary": "Google/Chrome Canary",
    "Chromium": "Chromium", "Brave": "BraveSoftware/Brave-Browser", "Edge": "Microsoft Edge", "Arc": "Arc/User Data",
    "Vivaldi": "Vivaldi", "Opera": "com.operasoftware.Opera", "Dia": "Dia/User Data",
}
APPS = {
    "Chrome": "Google Chrome", "Chrome Beta": "Google Chrome Beta", "Chrome Canary": "Google Chrome Canary",
    "Chromium": "Chromium", "Brave": "Brave Browser", "Edge": "Microsoft Edge", "Arc": "Arc", "Vivaldi": "Vivaldi",
    "Opera": "Opera", "Dia": "Dia",
}
OTHER_STORES = ("Arc", "Vivaldi", "Opera", "Dia")
CHROME_STORE = "https://clients2.google.com/service/update2/crx"
EDGE_STORE = "https://edge.microsoft.com/extensionwebstorebase/v1/crx"
MALWARE_NAME = "Google Drive Offline"
ID = "a" * 32
PORT = "--remote-debugging-port=9222"
INDICATORS = dict(
    line.split("=", 1)
    for line in subprocess.run(
        ["/bin/zsh", "-fc", 'source "$1"; env', "-", str(LIB / "indicators.zsh")],
        env={}, capture_output=True, text=True, check=True, timeout=20,
    ).stdout.splitlines()
    if "=" in line
)
INDICATORS["OWN_LIST"] = "/no/existe/own-list"  # la pone common.zsh


class Finding(NamedTuple):
    level: str
    section: str
    code: str
    subject: str
    title: str
    detail: str
    action: str


def store_extension(**fields):
    return {"location": 1, "from_webstore": True, "manifest": {"name": "Notas", "update_url": CHROME_STORE}, **fields}


def cookies(path, *rows):
    """Una base como la de Chromium, con una fila (host_key, name, creation_utc) por cookie."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE cookies(creation_utc INTEGER, host_key TEXT, name TEXT, encrypted_value BLOB)")
        database.executemany("INSERT INTO cookies(host_key, name, creation_utc) VALUES (?, ?, ?)", rows)
    database.close()


def endless_cookies(path):
    """Cada página apunta 200 veces a la siguiente: leerla entera tardaría más que la edad del universo."""
    cookies(path, ("otro.example", "x", 1))
    with sqlite3.connect(path) as database:
        size = database.execute("PRAGMA page_size").fetchone()[0]
        root = database.execute("SELECT rootpage FROM sqlite_master").fetchone()[0]
    database.close()
    data = bytearray(path.read_bytes())
    leaf = bytes(data[(root - 1) * size:root * size])
    last = len(data) // size
    chain = [root, *range(last + 1, last + 11)]
    for page, child in zip(chain, chain[1:]):
        cells = struct.pack(">BHHHBI", 5, 0, 200, size - 5, 0, child) + struct.pack(">H", size - 5) * 200
        content = cells + bytes(size - 5 - len(cells)) + struct.pack(">IB", child, 1)
        data[(page - 1) * size:page * size] = content
    data += leaf
    data[28:32] = struct.pack(">I", len(data) // size)
    path.write_bytes(data)


def plist_item(kind, size, content):
    return bytes([kind << 4 | 15, 0x12]) + struct.pack(">I", size) + content


def plist_list(refs):
    refs = [*refs]
    return plist_item(10, len(refs), struct.pack(f">{len(refs)}H", *refs))


def plist_dict(keys, value):
    """Un objeto con esas claves, que son números de objeto, y todas con el mismo valor."""
    keys = [*keys]
    return plist_item(13, len(keys), struct.pack(f">{2 * len(keys)}H", *keys, *[value] * len(keys)))


def binary_plist(*objects, shared=()):
    """Un plist {"ExtensionInstallForcelist": el último objeto}, con las referencias que uno quiera.

    El primero de `objects` es el 2: antes van la raíz y su clave. Después de ellos hay un objeto más
    por cada número de `shared`, que está en el mismo lugar del archivo que el objeto con ese número.
    """
    key = b"ExtensionInstallForcelist"
    root = b"\xd1" + struct.pack(">2H", 1, len(objects) + 1)
    parts = [root, plist_item(5, len(key), key), *objects]
    offsets = [*itertools.accumulate(map(len, parts), initial=8)]
    table = offsets.pop()
    offsets += [offsets[number] for number in shared]
    trailer = struct.pack(">6xBBQQQ", 4, 2, len(offsets), 0, table)
    return b"".join([b"bplist00", *parts, struct.pack(f">{len(offsets)}I", *offsets), trailer])


class BrowsersTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "l'été dev"
        self.support = self.home / "Library/Application Support"
        self.support.mkdir(parents=True)
        self.sys = self.tmp / "root"
        self.sys.mkdir()
        signal.alarm(20)  # nada de aquí puede quedarse esperando
        self.addCleanup(signal.alarm, 0)

    # --- Lo que hay en la Mac simulada ---

    def write_json(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return path

    def profile(self, browser, name="Default"):
        return self.support / FOLDERS[browser] / name

    def extensions(self, browser, settings, name="Default", file="Secure Preferences"):
        self.write_json(self.profile(browser, name) / "Preferences", {})
        return self.write_json(self.profile(browser, name) / file, {"extensions": {"settings": settings}})

    def contacts(self, *servers, browser="Chrome", file="Network Persistent State"):
        servers = [{"server": server} if isinstance(server, str) else server for server in servers]
        data = {"net": {"http_server_properties": {"servers": servers}}}
        return self.write_json(self.profile(browser) / file, data)

    def close(self, path, mode=0):
        before = path.stat().st_mode
        path.chmod(mode)
        self.addCleanup(path.chmod, before)

    # --- Correr el programa ---

    def run_browsers(self, *args, stdin=b"", env=None):
        """El código de salida y lo que imprime. En este mismo proceso, que es 30 veces más rápido."""
        output = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.dict(os.environ, INDICATORS if env is None else env, clear=True), \
                mock.patch.object(sys, "argv", ["browsers.py", *map(str, args)]), \
                mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin))), \
                contextlib.redirect_stdout(output):
            code = browsers.main()
        output.flush()
        return code, output.buffer.getvalue()

    def findings(self, *args, stdin=b""):
        code, output = self.run_browsers(*args, stdin=stdin)
        self.assertEqual(code, 0)
        fields = output.decode("utf-8", "surrogateescape").split("\0")
        self.assertEqual((fields.pop(), len(fields) % 7), ("", 0))
        found = [Finding(*fields[i:i + 7]) for i in range(0, len(fields), 7)]
        # Se imprimen como aparecen. Para mostrarlos los ordena quien los recibe.
        return sorted(found, key=lambda item: (browsers.LEVELS.index(item.level), item.code == "blocked"))

    def check(self, baseline=None):
        args = ["check", "--home", self.home, "--sys", self.sys]
        if baseline is not None:
            file = self.tmp / "baseline.txt"
            file.write_text("".join(line + "\n" for line in baseline))
            args += ["--baseline", file]
        return self.findings(*args)

    def assert_codes(self, findings, *expected):
        self.assertEqual([(item.level, item.section, item.code) for item in findings], list(expected), findings)

    def only(self, findings, level, section, code, *texts):
        self.assert_codes(findings, (level, section, code))
        for text in texts:
            self.assertIn(text, "\n".join(findings[0]))
        return findings[0]


class TextsTest(unittest.TestCase):
    """Lo que dice «Qué hacer» de cada cosa, entero."""

    def test_every_finding_says_what_to_do(self):
        steps = ("desconecta la Mac de internet, no escribas contraseñas en ella y no borres nada. Desde otro equipo, "
                 "cambia tus contraseñas y cierra tus sesiones.")
        find_out = "averigua de dónde salió. Si no lo logras, trátalo como una alerta."
        now = f"Haz esto ahora: {steps}"
        unless_yours = ("Si lo pusiste tú o es de tu trabajo, y no te lo pidieron en una entrevista, una oferta de trabajo o "
                        f"una página web, márcalo como revisado. Si no, {steps}")
        known = f"Si lo reconoces, márcalo como revisado. Si no, no lo borres: {find_out}"
        testing = f"Es normal si tú o tu agente están probando una página web. Si no, {find_out}"
        self.assertEqual({code: kind.action for code, kind in browsers.KINDS.items()}, {
            "real_profile_debug":
                f"Si lo abriste tú o tu agente, ciérralo y usa una carpeta de perfil nueva. Si no, {steps}",
            "empty_profile_debug": testing,
            "unknown_profile_debug": testing,
            "malware_extension": now,
            "unpacked_extension": unless_yours,
            "powerful_extension": known,
            "c2_contact": now,
            "own_domain_contact":
                "Es normal si lo visitaste antes de agregarlo, o si es un subdominio, que no se bloquea. "
                f"Si no, {find_out}",
            "sbs_contact": known,
            "forced_extension": unless_yours,
            "foreign_extension": unless_yours,
            "unrecognized_extension": known,
            "new_extension": known,
            "new_profile": known,
            "developer_mode":
                "Si no lo usas, apágalo en la página de extensiones del navegador. Si lo usas, márcalo como revisado.",
            "external_extension": unless_yours,
            "unrecognized_external_extension": known,
            "new_external_extension": known,
            "forced_policy": unless_yours,
            "install_sources_policy": unless_yours,
            "damaged_browser_file":
                "Si ya no usas ese navegador, puedes borrar su carpeta. Si lo usas, ábrelo y mira si todavía funciona. Si no "
                "sabes por qué ese archivo está así, averigua qué programa lo hizo. Si no lo logras, trátalo como una alerta.",
            "uncovered_browser":
                "No tienes que hacer nada. Si puedes, usa un navegador basado en Chromium, como Chrome o Brave.",
        })

    def test_alerts_fit_in_their_window(self):
        for code, kind in browsers.KINDS.items():
            if kind.level == "alerta":
                self.assertLess(len(kind.action), 330, code)  # caben unas 400 letras: seis líneas


class FlagsTest(BrowsersTest):
    """Sección 2: navegadores que otro programa puede controlar."""

    def setUp(self):
        super().setUp()
        self.folder = self.tmp / "perfil"
        (self.folder / "Default").mkdir(parents=True)

    def ps(self, executable, arguments, pid=300, path=None):
        """Una línea como la de ps: el nombre real del ejecutable, cortado a 16 letras, y la orden."""
        path = path or f"/Applications/{executable}.app/Contents/MacOS/{executable}"
        return b"%5d %5d %-4s %-16s %s\n" % (pid, 1, b"S", executable.encode()[:16], f"{path} {arguments}".encode())

    def flags(self, *lines):
        return self.findings("flags", "--home", self.home, stdin=b"".join(lines))

    def chrome(self, arguments):
        return self.flags(self.ps("Google Chrome", arguments))

    def with_folder(self, executable="Google Chrome", folder=None):
        return self.flags(self.ps(executable, f"--user-data-dir={folder or self.folder} {PORT}"))

    def test_debug_port_without_user_data_dir_is_alert(self):
        for browser, app in APPS.items():
            with self.subTest(browser):
                self.only(self.flags(self.ps(app, PORT)), "alerta", "2", "real_profile_debug", f"{browser} (pid 300)")
                helper = self.ps(f"{app} Helper (Renderer)", f"--type=renderer {PORT}", pid=301)
                findings = self.flags(self.ps(app, PORT), helper)
                self.assertEqual(findings[0].level, "alerta")
                self.assertEqual({item.code for item in findings}, {"real_profile_debug"})
        for line in (f"--user-data-dir= {PORT}", f"{PORT} --user-data-dir="):
            self.only(self.chrome(line), "alerta", "2", "real_profile_debug")
        both = self.chrome(f"--load-extension {PORT}")
        self.only(both, "alerta", "2", "real_profile_debug", "--load-extension, --remote-debugging-port")

    def test_each_option_counts(self):
        for option in (
            PORT, "--remote-debugging-pipe", "--load-extension=/x", "--disable-extensions-except=/x",
            "-remote-debugging-port=0",
        ):
            with self.subTest(option):
                name = "--" + option.lstrip("-").split("=")[0]
                self.only(self.chrome(f"--foo {option}"), "alerta", "2", "real_profile_debug", name)
        for option in ("--remote-debugging-portal", "--no-load-extension", "--foo=--load-extension", ""):
            with self.subTest(option):
                self.assertEqual(self.chrome(option), [])

    def test_debug_port_with_empty_profile_is_warning(self):
        self.write_json(self.folder / "Local State", {"profile": {"info_cache": {"Default": {"user_name": ""}}}})
        cookies(self.folder / "Default/Cookies")
        for browser, app in APPS.items():
            if browser != "Chromium":
                with self.subTest(browser):
                    self.only(self.with_folder(app), "aviso", "2", "empty_profile_debug", browser)

    def test_debug_port_with_copied_cookies_is_alert(self):
        cookies(self.profile("Brave", "Profile 2") / "Cookies", ("a.example", "sid", 1), ("b.example", "sid", 22))
        for file in ("Default/Cookies", "Default/Network/Cookies", "Profile 9/Cookies", "Cookies"):
            with self.subTest(file):
                copy = self.folder / file
                cookies(copy, ("otro.example", "x", 9), ("b.example", "sid", 22))
                self.only(self.with_folder(), "alerta", "2", "real_profile_debug")
                copy.unlink()
                # El mismo sitio visitado en los dos perfiles no es una copia.
                cookies(copy, ("a.example", "sid", 2), ("b.example", "otra", 22), ("c.example", "sid", 22))
                self.only(self.with_folder(), "aviso", "2", "empty_profile_debug")
                copy.unlink()

    def test_real_cookies_in_the_network_folder(self):
        cookies(self.profile("Chrome") / "Network/Cookies", ("a.example", "sid", 1))
        cookies(self.folder / "Default/Cookies", ("a.example", "sid", 1))
        self.only(self.with_folder(), "alerta", "2", "real_profile_debug")

    def test_debug_port_with_signed_in_account_is_alert(self):
        accounts = {"Default": {"user_name": ""}, "Profile 1": {"user_name": "ana@example.com"}}
        self.write_json(self.folder / "Local State", {"profile": {"info_cache": accounts}})
        finding = self.only(self.with_folder(), "alerta", "2", "real_profile_debug")
        self.assertNotIn("ana", "".join(finding))

    def test_folder_inside_a_real_browser_is_alert(self):
        real = self.profile("Chrome").parent
        (real / "Default").mkdir(parents=True)
        link = self.tmp / "enlace"
        link.symlink_to(real)
        for folder in (real, real / "nuevo", str(real).replace("Google/Chrome", "GOOGLE/chrome"), link):
            with self.subTest(folder):
                Path(folder).mkdir(exist_ok=True)
                self.only(self.with_folder(folder=folder), "alerta", "2", "real_profile_debug")
        (self.folder / "Profile 1").symlink_to(real / "Default")
        self.only(self.with_folder(), "alerta", "2", "real_profile_debug")
        # Al lado de los perfiles reales no es adentro.
        beside = self.support / "Google/Chrome de pruebas"
        beside.mkdir()
        self.only(self.with_folder(folder=beside), "aviso", "2", "empty_profile_debug")

    def test_user_data_dir_with_spaces(self):
        cookies(self.profile("Chrome") / "Cookies", ("a.example", "sid", 1))
        for name in ("mi perfil", "mi perfil - copia", "mi --perfil", "año voilà", "l’été 日本", "a^b"):
            with self.subTest(name):
                folder = self.tmp / name
                folder.mkdir()
                for written in {str(folder), self.as_ps_writes(str(folder))}:
                    for end in ("--foo", "about:blank --foo", "about:blank"):
                        line = f"{PORT} --user-data-dir={written} {end}"
                        self.only(self.chrome(line), "aviso", "2", "empty_profile_debug")
                cookies(folder / "Default/Cookies", ("a.example", "sid", 1))
                self.only(self.chrome(line), "alerta", "2", "real_profile_debug")

    @staticmethod
    def as_ps_writes(text):
        """Con LC_ALL=C, ps escribe «é» como «M-CM-)»."""

        def letter(byte):
            low = byte & 127
            if byte < 128:
                return chr(byte)
            return "\\240" if low == 32 else f"M^{chr(low ^ 64)}" if low < 32 else f"M-{chr(low)}"

        return "".join(map(letter, text.encode()))

    def test_every_user_data_dir_counts(self):
        real = self.profile("Chrome").parent
        real.mkdir(parents=True)
        for folders in ((self.folder, real), (real, self.folder)):
            for second in ("--user-data-dir", "-user-data-dir"):  # Chromium acepta las dos formas
                line = f"--user-data-dir={folders[0]} {second}={folders[1]} {PORT}"
                self.only(self.chrome(line), "alerta", "2", "real_profile_debug")

    def test_playwright_chromium_is_ignored(self):
        cookies(self.profile("Chrome") / "Cookies", ("a.example", "sid", 1))
        cookies(self.folder / "Default/Cookies", ("localhost", "session", 5))
        programs = (
            "Google Chrome for Testing", "Google Chrome for Testing Helper (Renderer)", "Chromium",
            "chrome-headless-shell", "headless_shell",
        )
        for program in programs:
            with self.subTest(program):
                self.assertEqual(self.with_folder(program), [])
        # Las herramientas de pruebas siempre indican una carpeta: sin ella puede ser Chrome con otro nombre.
        # Chrome for Testing tiene una propia, pero aquí nadie la usó.
        for program in ("chrome-headless-shell", "headless_shell", "Google Chrome for Testing"):
            with self.subTest(program):
                self.only(self.flags(self.ps(program, PORT)), "aviso", "2", "unknown_profile_debug", program)
        # Con el perfil real, o una copia, da igual qué programa sea.
        self.profile("Chrome").parent.joinpath("x").mkdir()
        cookies(self.folder / "Profile 1/Cookies", ("a.example", "sid", 1))
        for program in (*programs, "Otro"):
            with self.subTest(program):
                real = self.with_folder(program, self.profile("Chrome").parent)
                self.only(real, "alerta", "2", "real_profile_debug")
                self.only(self.with_folder(program), "alerta", "2", "real_profile_debug")

    def test_own_folder_of_chrome_for_testing(self):
        own = self.support / "Google/Chrome for Testing/Default/Cookies"
        cookies(self.profile("Chrome") / "Cookies", ("a.example", "sid", 1))
        cookies(own, ("localhost", "session", 5))
        line = self.ps("Google Chrome for Testing", PORT)
        self.assertEqual(self.flags(line), [])
        own.unlink()
        cookies(own, ("a.example", "sid", 1))
        self.only(self.flags(line), "alerta", "2", "real_profile_debug", "Google Chrome for Testing")
        self.close(self.support / "Google")
        self.only(self.flags(line), "alerta", "2", "real_profile_debug")

    def test_profile_that_cannot_be_checked_is_alert(self):
        cookies(self.profile("Chrome") / "Cookies", ("a.example", "sid", 1))
        copy = self.folder / "Default/Cookies"
        state = self.folder / "Local State"

        def closed(path):
            path.write_text("{}")
            path.chmod(0)

        def view(path):
            with sqlite3.connect(path) as database:
                database.execute("CREATE VIEW cookies AS SELECT 'x' AS host_key, 'x' AS name, 1 AS creation_utc")
            database.close()

        def generated(path):
            with sqlite3.connect(path) as database:
                database.execute(
                    "CREATE TABLE cookies(name, creation_utc, host_key AS (hex(zeroblob(creation_utc))) VIRTUAL)")
                database.execute("INSERT INTO cookies VALUES ('x', 1)")
            database.close()

        def renamed(path):  # para SQLite, y para el navegador, es la misma tabla
            cookies(path, ("a.example", "sid", 1))
            with sqlite3.connect(path) as database:
                database.execute("ALTER TABLE cookies RENAME TO tmp")
                database.execute("ALTER TABLE tmp RENAME TO COOKIES")
            database.close()

        cases = (
            (copy, renamed), (copy, closed), (copy, os.mkfifo), (copy, Path.mkdir), (copy, view), (copy, generated),
            (copy, lambda path: path.write_text("no es una base" * 100)), (copy, endless_cookies),
            (state, closed), (state, os.mkfifo), (state, lambda path: path.write_text('{"profile": ')),
            (state, lambda path: path.write_text('{"profile": []}')),
            (state, lambda path: path.write_text("[" * 99999)),
        )
        for path, create in cases:
            with self.subTest(f"{path.name} {create}"):
                create(path)
                start = time.process_time()
                self.only(self.with_folder("Google Chrome for Testing"), "alerta", "2", "real_profile_debug")
                self.assertLess(time.process_time() - start, 8)
                path.rmdir() if path.is_dir() else path.unlink()
        self.assertEqual(self.with_folder("Google Chrome for Testing"), [])
        self.only(self.chrome(f"{PORT} --user-data-dir=perfil"), "alerta", "2", "real_profile_debug")
        self.close(self.folder)
        for folder in (self.folder, self.folder / "Default"):
            self.only(self.with_folder(folder=folder), "alerta", "2", "real_profile_debug")

    def test_database_that_was_being_written_is_read_again(self):
        cookies(self.folder / "Default/Cookies")
        with mock.patch.object(profiles.Profiles, "query_once", side_effect=[sqlite3.DatabaseError, False]):
            self.only(self.with_folder(), "aviso", "2", "empty_profile_debug")

    def test_without_time_left_is_alert(self):
        with mock.patch.object(profiles, "MAX_SECONDS", -1):
            for folder in (self.folder, self.tmp / "borrada"):
                self.only(self.with_folder("Otro", folder), "alerta", "2", "real_profile_debug")

    def test_real_cookies_that_cannot_be_read_are_not_a_match_for_an_unused_profile(self):
        real = self.profile("Chrome") / "Cookies"
        cookies(real, ("a.example", "sid", 1))
        self.close(real)
        cookies(self.folder / "Default/Cookies")
        self.only(self.with_folder(), "aviso", "2", "empty_profile_debug")
        cookies(self.folder / "Profile 1/Cookies", ("b.example", "sid", 1))
        self.only(self.with_folder(), "alerta", "2", "real_profile_debug")

    def test_database_and_folder_limits(self):
        copy = self.folder / "Default/Cookies"
        cookies(copy, ("a.example", "sid", 1))

        def kind(folder):
            return profiles.Profiles(str(self.home)).profile_kind(folder)

        self.assertEqual((kind(str(self.folder)), kind(None)), ("empty", "real"))
        limits = ((profiles, "MAX_DATABASE", copy.stat().st_size - 1), (browser_files, "MAX_SUBFOLDERS", 0))
        for module, limit, value in limits:
            with self.subTest(limit), mock.patch.object(module, limit, value):
                self.assertEqual(kind(str(self.folder)), "real")

    def test_program_that_mentions_the_options_is_warning(self):
        for executable, command in (
            ("rg", f"rg -- {PORT} src"),
            ("zsh", f"/bin/zsh -c open -a Chrome --args {PORT} --user-data-dir=$HOME/x"),
            ("zsh", f"/bin/zsh -c chrome {PORT} --user-data-dir='/tmp/x y' > log"),
            ("Electron", f"/x/Electron.app/Contents/MacOS/Electron . {PORT}"),
            ("Archive Utility", f"/x/Archive Utility {PORT}"),
        ):
            with self.subTest(command):
                program, arguments = command.split(" ", 1)
                findings = self.flags(self.ps(executable, arguments, path=program))
                self.only(findings, "aviso", "2", "unknown_profile_debug", f"{executable} (pid 300)")

    def test_helper_of_arc_and_dia_says_whose_it_is(self):
        """Se llama igual en los dos. Si la orden no dice de cuál es, puede ser de cualquiera."""
        place = "/Applications/{0}.app/Contents/Frameworks/x/Helpers/{1}.app/Contents/MacOS/{1}"
        for helper in ("Browser Helper", "Browser Helper (Renderer)"):
            for apps, who in ((["Arc"], "Arc"), (["Dia"], "Dia"), (["Dia", "Arc"], "Arc o Dia"), (["Otra"], "Arc o Dia")):
                with self.subTest(helper, apps=apps):
                    item = self.only(self.flags(*(
                        self.ps(helper, f"--type=renderer {PORT}", pid=7 + number, path=place.format(app, helper))
                        for number, app in enumerate(apps)
                    )), "aviso", "2", "unknown_profile_debug")
                    said = " (pid 7) tiene opciones para controlar un navegador, y no se sabe qué perfil usa."
                    self.assertEqual((item.subject, item.detail), ("Browser", who + said))
                    # Lo que alguien revisó con la 1.1.0 no vuelve por eso.
                    now = events.Finding(*item)
                    self.assertEqual(events.content_digest(now), events.content_digest(now._replace(detail="Browser" + said)))
                    self.assertNotEqual(events.content_digest(now), events.content_digest(now._replace(detail="Browser: x")))
        named = self.flags(self.ps("Browser", PORT, path="/x/Arc.app/Browser"))
        self.only(named, "aviso", "2", "unknown_profile_debug", "\nBrowser (pid 300) tiene opciones")

    def test_folder_that_no_longer_exists_is_warning(self):
        for program in ("Google Chrome", "Google Chrome for Testing"):
            findings = self.with_folder(program, self.tmp / "borrada")
            self.only(findings, "aviso", "2", "unknown_profile_debug")

    def test_subject_is_the_browser_and_the_kind_of_profile(self):
        other = self.tmp / "otro"
        other.mkdir()
        first = self.with_folder()
        second = self.flags(
            self.ps("Google Chrome", f"{PORT} --user-data-dir={other}", pid=7),
            self.ps("Google Chrome Helper", f"--type=gpu {PORT} --user-data-dir={other}", pid=8),
            self.ps("Google Chrome", f"{PORT} --user-data-dir={self.folder}", pid=9),
        )
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0].detail.replace("pid 300", "pid 7"), second[0].detail)
        self.assertEqual(first[0].subject, second[0].subject)
        both = self.flags(
            self.ps("Google Chrome", f"{PORT} --user-data-dir={other}"), self.ps("Google Chrome", PORT))
        self.assertEqual([item.code for item in both], ["real_profile_debug", "empty_profile_debug"])

    def test_line_that_is_not_understood_is_not_skipped(self):
        self.only(self.flags(f"x {PORT}\n".encode()), "aviso", "2", "unknown_profile_debug")
        strange = self.ps("Google Chrome", PORT)[:-1] + b" \xff\xfe\x01\n"
        self.only(self.flags(strange), "alerta", "2", "real_profile_debug")

    def test_huge_command_does_not_stall(self):
        many = " ".join(f"--user-data-dir=/x{'/ ' * 400}{i}" for i in range(1200))
        lines = [self.ps("Google Chrome", f"{PORT} {many}", pid=pid) for pid in range(5)]
        start = time.process_time()
        self.only(self.flags(*lines), "alerta", "2", "real_profile_debug")
        self.assertLess(time.process_time() - start, 8)


class ExtensionsTest(BrowsersTest):
    """Secciones 6 y 12."""

    def test_unpacked_extension_is_alert(self):
        for browser in FOLDERS:
            with self.subTest(browser):
                file = self.extensions(browser, {ID: {"location": 4, "path": "/x/mi ext"}}, "Profile 1")
                finding = self.only(self.check(), "alerta", "6", "unpacked_extension", ID, "/x/mi ext", "Profile 1")
                self.assertTrue(finding.detail.startswith(browser + " "), finding.detail)
                file.unlink()
        self.extensions("Chrome", {ID: {"location": 8}})
        self.only(self.check(), "alerta", "6", "unpacked_extension")

    def test_malware_extension_is_alert(self):
        for entry in (
            store_extension(manifest={"name": MALWARE_NAME}), store_extension(manifest={"name": "GOOGLE drive offline 2"}),
            {"location": 5, "manifest": {"name": MALWARE_NAME}},
        ):
            with self.subTest(entry=entry):
                self.extensions("Edge", {ID: entry})
                self.only(self.check(), "alerta", "6", "malware_extension")

    def test_extension_that_controls_everything_is_warning(self):
        both = store_extension(active_permissions={"api": ["debugger"]})
        both["manifest"]["permissions"] = ["nativeMessaging", {"usbDevices": []}]
        self.extensions("Chrome", {ID: both, "b" * 32: store_extension(active_permissions={"api": ["debugger"]})})
        self.only(self.check(), "aviso", "6", "powerful_extension", ID)

    def test_one_finding_per_extension(self):
        manifest = {"name": MALWARE_NAME, "permissions": ["debugger", "nativeMessaging"]}
        self.extensions("Chrome", {ID: {"location": 4, "manifest": manifest}})
        finding = self.only(self.check(["MARK browsers", "PROF Chrome\tDefault"]), "alerta", "6", "malware_extension")
        for reason in ("nombre", "sin empaquetar", "debugger"):
            self.assertIn(reason, finding.detail)

    def test_extension_from_outside_the_store(self):
        outside = (
            {"location": 1, "manifest": {"name": "x", "update_url": CHROME_STORE}},  # eso lo escribe quien la hizo
            {"location": 2, "manifest": {"name": "x"}}, {"location": 3}, {"manifest": {"name": "x"}},
            {"location": 3, "from_webstore": True, "manifest": {"name": "x"}},
            {"location": 6, "manifest": {"name": "x", "update_url": "https://clients2.google.com.x.example/"}},
            {"location": [1], "manifest": {"name": 1, "update_url": 1}},
        )
        for browser in ("Chrome", "Brave", *OTHER_STORES):
            for entry in outside:
                with self.subTest(browser=browser, entry=entry):
                    self.extensions(browser, {ID: entry})
                    if browser in OTHER_STORES:
                        self.only(self.check(), "aviso", "12", "unrecognized_extension", ID)
                    else:
                        self.only(self.check(), "alerta", "12", "foreign_extension", ID)
            self.extensions(browser, {})

    def test_component_without_a_store_is_warning(self):
        for browser in ("Chrome", "Edge", "Vivaldi"):
            with self.subTest(browser):
                file = self.extensions(browser, {ID: {"location": 10, "manifest": {"name": "x"}}})
                self.only(self.check(), "aviso", "12", "unrecognized_extension", ID)
                file.unlink()

    def test_edge_store(self):
        manifest = {"name": "x", "update_url": EDGE_STORE}
        self.extensions("Edge", {ID: {"location": 1, "manifest": manifest}, "b" * 32: store_extension()})
        self.assertEqual(self.check(), [])
        self.extensions("Edge", {ID: {"location": 1, "manifest": {"name": "x"}}})
        self.only(self.check(), "aviso", "12", "unrecognized_extension")
        self.extensions("Edge", {ID: {"location": 2, "manifest": {"name": "x"}}})
        self.only(self.check(), "alerta", "12", "foreign_extension")

    def test_store_extension_new_since_baseline_is_warning(self):
        self.extensions("Chrome", {ID: store_extension(), "b" * 32: store_extension()})
        known = ["MARK browsers", "PROF Chrome\tDefault", f"EXT Chrome\tDefault\t{ID}"]
        self.only(self.check(known), "aviso", "12", "new_extension", "b" * 32, "Notas")
        self.assertEqual(self.check([*known, f"EXT Chrome\tDefault\t{'b' * 32}"]), [])

    def test_store_extension_without_baseline_is_silent(self):
        settings = {
            ID: store_extension(), "b" * 32: store_extension(location=6), "d" * 32: store_extension(location=10),
            "c" * 32: {"location": 5, "manifest": {"name": "x"}}, "e" * 32: {}, "f" * 32: {"last_ping": 1},
            "no es un id": {"location": 4}, "g" * 32: {"location": "4", "manifest": "x"},
            "h" * 32: 4,  # los últimos tampoco los entiende el navegador
        }
        for browser in ("Chrome", "Vivaldi"):
            for name in ("Default", "Profile 1", "System Profile"):
                self.extensions(browser, settings, name)
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(["LA ~/x"]), [])  # una línea base que no llegó a ver los navegadores

    def test_extension_split_between_both_files(self):
        self.extensions("Edge", {ID: {"location": 4}}, file="Preferences")
        secure = {"extensions": {"settings": {ID: {"path": "/x/y"}}}}
        self.write_json(self.profile("Edge") / "Secure Preferences", secure)
        self.only(self.check(), "alerta", "6", "unpacked_extension", "/x/y")

    def test_forced_policy_is_alert(self):
        for location in (7, 9):
            self.extensions("Chrome", {ID: store_extension(location=location)})
            self.only(self.check(), "alerta", "12", "forced_extension", ID)
        self.extensions("Chrome", {})
        forced = {ID: {"installation_mode": "force_installed"}, "*": {"installation_mode": "blocked"}}
        policies = (
            ({"ExtensionInstallForcelist": [ID + ";https://x.example"]}, "forced_policy", ID),
            ({"ExtensionInstallForcelist": ID}, "forced_policy", ID),
            ({"ExtensionSettings": forced}, "forced_policy", ID),
            ({"ExtensionSettings": json.dumps(forced)}, "forced_policy", ID),
            ({"ExtensionSettings": {ID: {"installation_mode": "normal_installed"}}}, "forced_policy", ID),
            ({"ExtensionInstallSources": ["https://x.example/*"]}, "install_sources_policy", "x.example"),
        )
        places = (
            self.sys / "Library/Managed Preferences/com.google.Chrome.plist",
            self.sys / "Library/Managed Preferences" / self.home.name / "company.thebrowser.dia.plist",
            self.home / "Library/Preferences/com.operasoftware.Opera.plist",
        )
        for place in places:
            place.parent.mkdir(parents=True, exist_ok=True)
            for policy, code, text in policies:
                for format in (plistlib.FMT_XML, plistlib.FMT_BINARY):
                    with self.subTest(place=place, policy=policy):
                        place.write_bytes(plistlib.dumps(policy, fmt=format))
                        self.only(self.check(), "alerta", "12", code, text)
            settings = {"*": {"installation_mode": "blocked"}}
            place.write_bytes(plistlib.dumps({"ExtensionSettings": settings, "ExtensionInstallForcelist": [], "x": 1}))
            self.assertEqual(self.check(), [])

    def test_policy_is_seen_in_a_big_file_or_next_to_a_damaged_one(self):
        place = self.home / "Library/Preferences/com.google.Chrome.plist"
        place.parent.mkdir()
        policy = {"ExtensionInstallForcelist": [ID]}
        for format in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            place.write_bytes(plistlib.dumps({**policy, "x": ["relleno"] * 9 + ["y" * 900_000]}, fmt=format))
            self.only(self.check(), "alerta", "12", "forced_policy", ID)
        # El navegador ignora la política dañada y aplica la otra.
        place.write_bytes(plistlib.dumps({**policy, "ExtensionSettings": "{"}))
        self.assert_codes(self.check(), ("alerta", "12", "forced_policy"), ("aviso", "12", "damaged_browser_file"))

    def test_external_extension_file(self):
        folders = (
            self.support / "Google/Chrome/External Extensions",
            self.sys / "Library/Application Support/Microsoft/Edge/External Extensions",
        )
        for folder, name in zip(folders, (f"{ID}.json", f"{ID}.JSON")):
            file = folder / name
            for data in ({"external_crx": "/x.crx"}, {"external_update_url": "https://x.example/"}):
                self.write_json(file, data)
                self.only(self.check(), "alerta", "12", "external_extension", ID)
            self.write_json(file, {"external_update_url": CHROME_STORE})
            self.assertEqual(self.check(), [])
            self.only(self.check(["MARK browsers"]), "aviso", "12", "new_external_extension", ID)
            file.unlink()
        file = self.support / "Vivaldi/External Extensions/x.json"
        self.write_json(file, {"external_update_url": "https://x.example/"})
        self.only(self.check(), "aviso", "12", "unrecognized_external_extension")
        self.write_json(file, {"external_crx": "/x.crx"})
        self.only(self.check(), "alerta", "12", "external_extension")

    def test_what_makes_an_alert_come_back_is_seen(self):
        """Si la alerta vuelve porque cambió eso, la persona tiene que ver qué cambió, y no solo otra huella."""
        long = "/x\n\x1b[31m" + "y" * 5000
        cases = (("/tmp/otra", "/tmp/otra"), (long, "/x??[31m" + "y" * 192 + "…"), (7, "?"))
        for value, shown in cases:
            with self.subTest(shown):
                self.extensions("Chrome", {ID: {"location": 8, "path": value}})
                self.only(self.check(), "alerta", "6", "unpacked_extension", f"Carpeta: {shown}\nHuella: ")
                address = {"name": "x", "update_url": value}
                self.extensions("Chrome", {ID: {"location": 7, "manifest": address}})
                self.only(self.check(), "alerta", "12", "forced_extension", f"Dirección: {shown}\nHuella: ")
                self.extensions("Chrome", {})
                file = self.support / "Google/Chrome/External Extensions/x.json"
                self.write_json(file, {"external_crx": value})
                self.only(self.check(), "alerta", "12", "external_extension", f"Archivo: {shown}\nHuella: ")
                self.write_json(file, {"external_update_url": value})
                self.only(self.check(), "alerta", "12", "external_extension", f"Dirección: {shown}\nHuella: ")
                file.unlink()

    def test_developer_mode_is_warning(self):
        for file in ("Preferences", "Secure Preferences"):
            for value in (True, False):
                self.write_json(self.profile("Brave") / file, {"extensions": {"ui": {"developer_mode": value}}})
                findings = self.check()
                if value:
                    self.only(findings, "aviso", "12", "developer_mode", "Brave", "Default")
        self.assertEqual(findings, [])
        for one, other in (("Preferences", "Secure Preferences"), ("Secure Preferences", "Preferences")):
            self.write_json(self.profile("Brave") / one, {"extensions": {"ui": {"developer_mode": True}}})
            self.write_json(self.profile("Brave") / other, {})
            self.only(self.check(), "aviso", "12", "developer_mode")

    def test_new_profile_is_warning(self):
        for name in ("Default", "Trabajo ñ", "System Profile", "Guest Profile"):
            self.write_json(self.profile("Chrome", name) / "Preferences", {})
        known = ["MARK browsers", "PROF Chrome\tDefault"]
        self.only(self.check(known), "aviso", "12", "new_profile", "Trabajo ñ")
        self.assertEqual(self.check([*known, "PROF Chrome\tTrabajo ñ"]), [])
        self.assertEqual(self.check(), [])

    def test_firefox_or_safari_notice(self):
        (self.home / "Library/Safari").mkdir()  # sin historial, nadie lo usó
        self.assertEqual(self.check(), [])
        (self.home / "Library/Safari/History.db").touch()
        safari = self.only(self.check(), "info", "12", "uncovered_browser", "Safari")
        (self.support / "Firefox/Profiles").mkdir(parents=True)
        firefox, again = self.check()
        self.assertEqual((firefox.level, firefox.code, again), ("info", "uncovered_browser", safari))
        self.assertIn("Firefox", firefox.detail)

    def test_opera_root_profile(self):
        self.write_json(
            self.support / FOLDERS["Opera"] / "Preferences", {"extensions": {"settings": {ID: {"location": 4}}}})
        self.only(self.check(), "alerta", "6", "unpacked_extension", "Opera")
        self.assertIn(b"PROF Opera\t\n", self.baseline()[1])

    def test_no_browsers_installed(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(["MARK browsers"]), [])
        self.support.rmdir()
        self.assertEqual(self.check(), [])

    def test_leftovers_of_a_browser_are_silent(self):
        for browser in FOLDERS:
            (self.support / FOLDERS[browser] / "NativeMessagingHosts").mkdir(parents=True)
            (self.support / FOLDERS[browser] / "Crashpad").mkdir()
            (self.support / FOLDERS[browser] / ".DS_Store").touch()
        (self.support / "Arc/User Data/Default").mkdir()
        self.assertEqual(self.check(["MARK browsers"]), [])

    # --- Línea base ---

    def baseline(self):
        return self.run_browsers("baseline", "--home", self.home, "--sys", self.sys)

    def test_baseline_accepts_what_is_there(self):
        for name in ("Default", "Trabajo\nñ"):
            self.extensions("Arc", {ID: store_extension(), "b" * 32: {"location": 4}, "c" * 32: {"location": 5}}, name)
        self.write_json(self.support / "Vivaldi/External Extensions/x.json", {"external_update_url": CHROME_STORE})
        code, output = self.baseline()
        self.assertEqual(code, 0)
        lines = output.decode().splitlines()
        self.assertEqual(sorted(lines), sorted([
            "MARK browsers", "PROF Arc\tDefault", "PROF Arc\tTrabajo\\nñ",
            f"EXT Arc\tDefault\t{ID}", f"EXT Arc\tDefault\t{'b' * 32}",
            f"EXT Arc\tTrabajo\\nñ\t{ID}", f"EXT Arc\tTrabajo\\nñ\t{'b' * 32}",
            "EXTF ~/Library/Application Support/Vivaldi/External Extensions/x.json",
        ]))
        self.assertEqual({item.code for item in self.check(lines)}, {"unpacked_extension"})

    def test_baseline_skips_damaged_files(self):
        self.extensions("Chrome", {ID: store_extension()})
        before = self.baseline()
        state = self.profile("Vivaldi") / "Network Persistent State"
        external = self.support / "Vivaldi/External Extensions/x.json"
        policy = self.home / "Library/Preferences/com.vivaldi.Vivaldi.plist"
        for path in (self.profile("Vivaldi") / "Preferences", state, external, policy):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(bytes(3000))
        self.assertEqual(self.baseline(), before)
        # Si después alguien pone ahí algo que se entiende, es nuevo.
        self.write_json(external, {"external_update_url": CHROME_STORE})
        self.assertIn("new_external_extension", {item.code for item in self.check(before[1].decode().splitlines())})

    def test_incomplete_baseline_fails(self):
        self.extensions("Chrome", {})
        self.assertEqual(self.baseline()[0], 0)
        self.close(self.profile("Chrome").parent)
        self.assertEqual(self.baseline()[0], 1)


class ContactsTest(BrowsersTest):
    """Sección 7."""

    def test_attacker_domain_is_alert_and_other_sbs_is_warning(self):
        for file in ("Network Persistent State", "Network/Network Persistent State"):
            for server, shown in (
                ("https://rg-telemetry.sbs", "rg-telemetry.sbs"),
                ("https://a.b.th-updates.sbs:443", "a.b.th-updates.sbs"),
                ("https://TH-updates.SBS.", "th-updates.sbs"), ("th-updates.sbs:443", "th-updates.sbs"),
            ):
                with self.subTest(server):
                    path = self.contacts(server, server, browser="Dia", file=file)
                    self.only(self.check(), "alerta", "7", "c2_contact", "Dia", f"con {shown}.")
            for server in ("https://otro.sbs", "https://xrg-telemetry.sbs:8443"):
                with self.subTest(server):
                    self.contacts(server, file=file, browser="Dia")
                    self.only(self.check(), "aviso", "7", "sbs_contact", server.split("/")[2].split(":")[0])
            path.unlink()

    def test_attacker_domain_that_is_not_sbs_is_alert(self):
        servers = ("evil.example", "a.evil.example", "notevil.example", "evil.example.org", "otro.example")
        self.contacts(*(f"https://{server}" for server in servers))
        with mock.patch.dict(INDICATORS, C2_DOMAINS=INDICATORS["C2_DOMAINS"] + " Evil.example"):
            findings = self.check()
        self.assert_codes(findings, *[("alerta", "7", "c2_contact")] * 2)
        self.assertIn("con evil.example.", findings[0].detail)
        self.assertIn("con a.evil.example.", findings[1].detail)

    def own(self, *lines):
        """Desde aquí, la lista propia dice eso."""
        path = self.tmp / "own-list"
        path.write_text("".join(line + "\n" for line in lines))
        patch = mock.patch.dict(INDICATORS, OWN_LIST=str(path))
        patch.start()
        self.addCleanup(patch.stop)

    def test_own_domain_is_a_warning(self):
        self.own("domain sitio-raro.com", "domain otro.sbs", "domain a.th-updates.sbs", "file .config/x")
        for server, shown in (
            ("https://sitio-raro.com", "sitio-raro.com"), ("https://A.b.Sitio-Raro.com.:443", "a.b.sitio-raro.com"),
            ("https://otro.sbs", "otro.sbs"),
        ):
            with self.subTest(server):
                # Sin la hora: un subdominio, que no se bloquea, sería un aviso nuevo en cada visita.
                self.contacts({"server": server, "alternative_service": [{"expiration": "13404000000000000"}]})
                found = self.check()
                self.only(found, "aviso", "7", "own_domain_contact", "Chrome", f"con {shown}.", "tu lista")
                self.assertNotRegex(found[0].detail, r"\d{2}:\d{2}")
        self.contacts("https://a.th-updates.sbs", "https://mas.sbs", "https://xsitio-raro.com", "https://sitio-raro.com.mx")
        self.assert_codes(self.check(), ("alerta", "7", "c2_contact"), ("aviso", "7", "sbs_contact"))

    def test_damaged_own_list_blocks_only_the_contacts(self):
        self.contacts("https://th-updates.sbs", "https://sitio-raro.com")
        self.own("domain sitio-raro.com", "no se entiende")
        found = self.check()
        self.assert_codes(found, ("alerta", "7", "c2_contact"), ("aviso", "7", "blocked"))
        self.assertIn("la línea 2 no se entiende", found[1].detail)
        code, _ = self.run_browsers("baseline", "--home", self.home, "--sys", self.sys)
        self.assertEqual(code, 0)  # lo que se guarda no depende de esa lista

    def test_similar_domains_are_nothing(self):
        self.contacts(
            "https://rg-telemetry-sbs.com", "https://rg-telemetry.sbs.example.com", "https://x.example/th-updates.sbs",
            "https://sbs", "https://xsbs", "", {"server": None}, {"server": ["https://otro.sbs"]}, {},
        )
        self.assertEqual(self.check(), [])

    def test_alert_says_when(self):
        # El navegador guarda el vencimiento: 24 h después del contacto, en microsegundos desde 1601.
        contact = 1_760_000_000
        expiration = str((contact + 86400 + 11644473600) * 1_000_000)
        services = [{"expiration": value} for value in ("1" * 17, expiration, "9" * 5000, [1], None)] + [1]
        self.contacts({"server": "https://th-updates.sbs", "alternative_service": services})
        self.only(self.check(), "alerta", "7", "c2_contact", time.strftime("%Y-%m-%d %H:%M", time.localtime(contact)))
        for services in ([], None, "x", [{"expiration": "x"}]):
            self.contacts({"server": "https://th-updates.sbs", "alternative_service": services})
            self.only(self.check(), "alerta", "7", "c2_contact")


class HostileInputTest(BrowsersTest):
    """Los perfiles los puede escribir cualquier programa."""

    def assert_all_blocked(self):
        found = {(item.section, item.code) for item in self.check()}
        self.assertEqual(found, {("6", "blocked"), ("7", "blocked"), ("12", "blocked")})

    def test_closed_folder_blocks_the_three_sections(self):
        self.extensions("Brave", {ID: {"location": 4}})
        root = self.profile("Brave").parent
        for folder in (root, root.parent, self.support):
            with self.subTest(folder):
                mode = folder.stat().st_mode
                folder.chmod(0)
                findings = self.check()
                folder.chmod(mode)
                shown = "~/Library/Application Support/BraveSoftware/Brave-Browser"
                blocked = [(item.section, item.subject) for item in findings if item.subject == shown]
                self.assertEqual({item.code for item in findings}, {"blocked"})
                self.assertEqual(blocked, [("6", shown), ("7", shown), ("12", shown)])

    def test_closed_profile_is_blocked(self):
        self.extensions("Brave", {ID: {"location": 4}})
        self.close(self.profile("Brave"))
        self.assert_all_blocked()

    def test_closed_folder_of_external_extensions_is_blocked(self):
        folder = self.sys / "Library/Google/Chrome/External Extensions"
        self.write_json(folder / "x.json", {"external_crx": "/x.crx"})
        self.close(folder)
        self.only(self.check(), "aviso", "12", "blocked", "External Extensions")

    def test_long_list_of_closed_places_is_cut(self):
        for number in range(80):
            self.close(self.write_json(self.profile("Chrome", f"P{number}") / "Preferences", {}))
        findings = self.check()
        self.assertEqual({(item.section, item.code) for item in findings}, {("6", "blocked"), ("12", "blocked")})
        self.assertEqual(len(findings), 100)

    def test_file_that_is_not_understood_is_a_warning_of_its_own(self):
        def write(text):
            return lambda path: path.write_text(text)

        self.assertEqual((browser_files.MAX_JSON, browser_files.MAX_PLIST), (8 * 1024 * 1024, 1024 * 1024))

        def too_big(path):
            path.write_bytes(b" " * 200_001)

        damaged = (
            write(""), write('{"extensions": '), write("[]"), write("[" * 20_000), write('{"a":' * 20_000),
            lambda path: path.write_bytes(b"\xff\xfe\x00\xd8"), too_big,
            lambda path: path.write_bytes(bytes(3000)), lambda path: path.symlink_to("/dev/zero"),
            os.mkfifo, Path.mkdir,
        )
        closed = (lambda path: (path.write_text("{}"), path.chmod(0)), lambda path: path.symlink_to(path))
        cases = [(self.profile("Chrome") / "Preferences", ("6", "12"), write('{"extensions": {"settings": []}}'))]
        for name, sections in (("Preferences", ("6", "12")), ("Secure Preferences", ("6", "12")),
                               ("Network Persistent State", ("7",))):
            cases += [(self.profile("Chrome") / name, sections, create) for create in (*damaged, *closed)]
        cases.append((self.profile("Chrome") / "Network Persistent State", ("7",),
                      write('{"net": {"http_server_properties": {"servers": {}}}}')))
        external = self.support / "Google/Chrome/External Extensions/x.json"
        policy = self.home / "Library/Preferences/com.google.Chrome.plist"
        for path in (external, policy):
            path.parent.mkdir(parents=True)
            cases += [(path, ("12",), create) for create in (*damaged, *closed)]
        cases.append((policy, ("12",), write("<plist><integer>" + "9" * 150_000 + "</integer></plist>")))
        # Lo que sí se entiende se sigue informando.
        self.extensions("Edge", {ID: {"location": 4}})
        self.profile("Chrome").mkdir(parents=True)
        for path, sections, create in cases:
            with self.subTest(path=path.name, create=create):
                create(path)
                start = time.process_time()
                with mock.patch.multiple(browser_files, MAX_JSON=200_000, MAX_PLIST=200_000):
                    findings = self.check()
                self.assertLess(time.process_time() - start, 8)
                self.assertEqual(findings[0].code, "unpacked_extension")
                code = "blocked" if create in closed else "damaged_browser_file"
                self.assert_codes(findings[1:], *(("aviso", section, code) for section in sections))
                self.assertIn(path.name, findings[1].subject)
                if code != "blocked":
                    self.assertIn(f"/{path.name} ", findings[1].detail)
                    self.assertIn("puedes borrar su carpeta", findings[1].action)
                    self.assertEqual("demasiado grande" in findings[1].detail, create is too_big)
                path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()

    def test_damaged_and_too_big_are_not_the_same_finding(self):
        # Aceptar un archivo dañado no aprueba el que alguien ponga después en su lugar.
        path = self.write_json(self.profile("Chrome") / "Network Persistent State", [])
        damaged = self.only(self.check(), "aviso", "7", "damaged_browser_file")
        path.write_bytes(b" " * 9_000_000)
        big = self.only(self.check(), "aviso", "7", "damaged_browser_file")
        self.assertEqual(damaged.subject, big.subject)
        self.assertNotEqual(damaged.detail, big.detail)

    def test_part_that_the_browser_ignores_does_not_hide_the_rest(self):
        settings = {ID: {"location": 4, "active_permissions": 3}}
        self.write_json(self.profile("Chrome") / "Preferences", {"extensions": {"ui": 1, "settings": settings}})
        self.only(self.check(), "alerta", "6", "unpacked_extension")

    def test_read_that_fails_halfway_does_not_hide_the_others(self):
        for browser in ("Chrome", "Brave", "Edge"):
            self.extensions(browser, {ID: {"location": 4}})
        real = browser_files.open_regular

        def broken(path, limit):
            file = real(path, limit)
            if file and "Brave" in path:
                file.close()
                file = mock.MagicMock()
                file.__exit__.return_value = False
                file.read.side_effect = OSError(errno.EIO, "x")
            return file

        with mock.patch.object(browser_files, "open_regular", broken):
            findings = self.check()
        self.assertEqual([item.code for item in findings], ["unpacked_extension"] * 2 + ["blocked"] * 4)
        self.assertEqual({item.subject.split("/")[3] for item in findings[2:]}, {"BraveSoftware"})

    def policy_peak(self, *objects, shared=()):
        """Lo que se informa con este plist de Chrome, y cuánta memoria llegó a usar revisarlo."""
        path = self.home / "Library/Preferences/com.google.Chrome.plist"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(binary_plist(*objects, shared=shared))
        self.assertLess(path.stat().st_size, 50_000)
        tracemalloc.start()
        try:
            return self.check(), tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    def test_plist_that_would_fill_the_memory_is_damaged(self):
        """Con pocos KB, unas piden varios MB y otras no terminan. Con 1 MB pedirían toda la memoria."""
        text = plist_item(5, 10_000, b"x" * 10_000)
        shapes = {
            "un texto que la lista repite": ((text, plist_list([2] * 2000)), ()),
            "un texto con letras de 2 bytes": ((plist_item(6, 10_000, "ñ".encode("utf-16be") * 10_000),
                                                plist_list([2] * 400)), ()),
            "muchos objetos en el mismo texto": ((text, plist_list(range(4, 1504))), [2] * 1500),
            "muchos objetos en la misma lista": ((plist_list([0] * 2000), plist_list(range(4, 1504))), [2] * 1500),
            "muchos objetos en el mismo entero": ((b"\x1f" + b"\1" * 32768, plist_list(range(4, 444))), [2] * 440),
            "listas dentro de listas": ((b"\x08", *(plist_list([n] * 2) for n in range(2, 42))), ()),
            "una lista que se contiene": ((b"\x08", plist_list([3] * 2000)), ()),
        }
        for name, (objects, shared) in shapes.items():
            with self.subTest(name):
                start = time.process_time()
                findings, peak = self.policy_peak(*objects, shared=shared)
                self.only(findings, "aviso", "12", "damaged_browser_file")
                self.assertLess(peak, 9_000_000)
                self.assertLess(time.process_time() - start, 8)

    def test_plist_with_a_key_that_is_not_text_is_damaged(self):
        """Miles de claves que no son iguales ni a sí mismas (NaN) tardarían minutos en guardarse."""
        nan = b"\x23" + struct.pack(">d", float("nan"))
        for name, objects, shared in (
            ("NaN", (nan, plist_dict(range(4, 4004), 2)), [2] * 4000),
            ("NaN, más adentro", (nan, plist_dict(range(5, 4005), 2), plist_list([3])), [2] * 4000),
            ("un entero", (b"\x10\x01", plist_dict([2], 2)), ()),
            ("una fecha", (b"\x33" + bytes(8), plist_dict([2], 2)), ()),
        ):
            with self.subTest(name):
                self.only(self.policy_peak(*objects, shared=shared)[0], "aviso", "12", "damaged_browser_file")
        for key in (plist_item(5, 1, b"a"), plist_item(6, 1, "ñ".encode("utf-16be"))):
            findings, _ = self.policy_peak(key, plist_dict([2], 2))
            self.only(findings, "alerta", "12", "forced_policy")

    def test_plist_with_repeated_values_is_normal(self):
        # macOS guarda una sola vez lo que se repite.
        findings, _ = self.policy_peak(plist_item(5, 32, ID.encode()), plist_list([2] * 2000))
        self.only(findings, "alerta", "12", "forced_policy", ID)

    def test_long_policy_is_not_copied_whole(self):
        long = "x" * 200 + "…"
        for size, count, shown in ((10_000, 1, long), (10_000, 300, long), (190, 15_000, "x" * 190 + ", xxxxxxxx…")):
            with self.subTest(size=size, count=count):
                findings, peak = self.policy_peak(plist_item(5, size, b"x" * size), plist_list([2] * count))
                self.assertIn(shown, self.only(findings, "alerta", "12", "forced_policy").detail)
                self.assertLess(peak, 2_000_000)

    def test_without_memory_for_one_file_the_others_are_reported(self):
        for browser in ("Chrome", "Brave", "Edge"):
            self.extensions(browser, {ID: {"location": 4}})
        policy = self.home / "Library/Preferences/com.google.Chrome.plist"
        policy.parent.mkdir()
        policy.write_bytes(plistlib.dumps({"ExtensionInstallForcelist": [ID]}))
        read_json, quote = browsers.read_json, browsers.Report.quote
        alerts, damaged = [("alerta", "6", "unpacked_extension")], [("aviso", "12", "damaged_browser_file")]
        for error in (MemoryError, RecursionError):

            def read(path):
                if "Brave" in path and os.path.exists(path):
                    raise error
                return read_json(path)

            def show(report, text, *files, **options):
                if files == (str(policy),):
                    raise error
                return quote(report, text, *files, **options)

            with self.subTest(error), mock.patch.object(browsers, "read_json", read):
                findings = self.check()
                self.assertEqual([item.code for item in findings if item.level == "alerta"],
                                 ["unpacked_extension"] * 2 + ["forced_policy"])
                self.assertEqual({item.code for item in findings[3:]}, {"damaged_browser_file"})
                self.assertTrue(all("Brave" in item.subject for item in findings[3:]))
            with self.subTest(error), mock.patch.object(browsers.Report, "quote", show):
                self.assert_codes(self.check(), *alerts * 3, *damaged)
            with self.subTest(error), mock.patch.object(browsers.Inventory, "check_uncovered", side_effect=error):
                findings = self.check()
                self.assertEqual([item.level for item in findings[:4]], ["alerta"] * 4)
                self.assertEqual([(item.section, item.code, item.detail) for item in findings[4:]],
                                 [(section, "blocked", "la revisión falló") for section in ("6", "7", "12")])

    def test_slow_policies_do_not_hide_the_extensions(self):
        self.extensions("Dia", {ID: {"location": 4}})
        now = [0]

        def slow(path):
            now[0] += 100
            return {}

        with mock.patch.object(browsers.time, "monotonic", lambda: now[0]), \
                mock.patch.object(browsers, "read_plist", slow):
            findings = self.check()
        self.assertEqual(findings[0].code, "unpacked_extension")
        self.assertEqual(now, [100])
        self.assertEqual({(item.section, item.code) for item in findings[1:]}, {("12", "blocked")})

    def test_huge_numbers_do_not_stall(self):
        self.profile("Chrome").mkdir(parents=True)
        path = self.profile("Chrome") / "Preferences"
        path.write_text('{"x": %s, "extensions": {"settings": {"%s": {"location": 4}}}}' % ("9" * 2_000_000, ID))
        start = time.process_time()
        self.only(self.check(), "alerta", "6", "unpacked_extension")
        self.assertLess(time.process_time() - start, 2)  # Python 3.9 gastaría 13 s en ese número

    def test_hostile_names_are_short_and_safe(self):
        name = "a\0alerta\x1b[31m\n\u202e\ud800\udcff" + "x" * 5000
        entry = {"location": 4, "path": "/x\0y" + "z" * 5000, "manifest": {"name": name}}
        self.extensions("Chrome", {ID: entry}, "P\n" + "p" * 200)
        findings = self.check(["MARK browsers", "PROF Chrome\tP\\n" + "p" * 200])
        finding = self.only(findings, "alerta", "6", "unpacked_extension")
        text, fingerprint = finding.detail.split("\n")
        self.assertTrue(text.isprintable(), repr(text))
        self.assertRegex(fingerprint, r"\AHuella: [0-9a-f]{12}\.\Z")
        self.assertLess(len(finding.detail), 700)

    def test_hostile_site_does_not_hide_the_others(self):
        names = ("a\0b", "\ud800x", "a\n\x1b[31m", "th-updates")
        self.contacts(*(f"https://{name}.sbs" for name in names))
        findings = self.check()
        self.assertEqual([item.code for item in findings], ["c2_contact"] + ["sbs_contact"] * 3)
        for finding in findings:
            self.assertTrue(finding.detail.isprintable(), repr(finding.detail))

    def test_pipe_that_someone_keeps_open_is_not_read(self):
        path = self.profile("Chrome") / "Preferences"
        path.parent.mkdir(parents=True)
        os.mkfifo(path)
        writer = os.open(path, os.O_RDWR)
        self.addCleanup(os.close, writer)
        self.assert_codes(self.check(), *(("aviso", section, "damaged_browser_file") for section in ("6", "12")))

    def test_content_behind_a_link_is_not_shown(self):
        secret = self.tmp / "protegido"
        self.write_json(secret, {
            "extensions": {"settings": {ID: {"location": 4, "path": "/secreto", "manifest": {"name": "secreto"}}}},
            "net": {"http_server_properties": {"servers": [{"server": "https://secreto.sbs"}]}},
            "external_crx": "secreto",
        })
        self.profile("Chrome").mkdir(parents=True)
        (self.profile("Chrome") / "Preferences").symlink_to(secret)
        (self.profile("Chrome") / "Network Persistent State").symlink_to(secret)
        policy = self.tmp / "protegido.plist"
        policy.write_bytes(plistlib.dumps({"ExtensionInstallForcelist": ["secreto"]}))
        (self.home / "Library/Preferences").mkdir()
        (self.home / "Library/Preferences/com.google.Chrome.plist").symlink_to(policy)
        findings = self.check()
        self.assertEqual({item.code for item in findings}, {"unpacked_extension", "sbs_contact", "forced_policy"})
        self.assertNotIn("secreto", "".join(item.title + item.detail for item in findings))

    def test_too_many_findings_keep_the_alerts_first(self):
        ids = ("a" * 28 + "".join(letters) for letters in itertools.product("abcdefghijklmnop", repeat=4))
        many = {key: {"location": 2, "manifest": {"name": "x"}} for key in itertools.islice(ids, 5000)}
        self.extensions("Vivaldi", many)
        self.extensions("Dia", {ID: {"location": 4, "manifest": {"name": MALWARE_NAME}}})
        findings = self.check()
        self.assertLess(len(findings), 300)
        self.assertEqual(findings[0].code, "malware_extension")
        cut = [item for item in findings if item.code == "blocked"]
        self.assertEqual([(item.section, item.detail) for item in cut], [("12", "hay más de 200 hallazgos")])

    def test_too_many_folders_are_blocked(self):
        for number in range(1100):
            (self.support / "Chromium" / str(number)).mkdir(parents=True)
        self.assert_all_blocked()

    def test_missing_indicator_is_an_error(self):
        self.extensions("Chrome", {ID: {"location": 4}})
        for name in ("C2_DOMAINS", "EXT_NAMES", "BROWSER_FLAGS", "OWN_LIST"):
            for env in ({k: v for k, v in INDICATORS.items() if k != name}, {**INDICATORS, name: ""}):
                for command in ("check", "baseline", "flags"):
                    with self.subTest(name=name, command=command), self.assertRaises(SystemExit) as error:
                        self.run_browsers(command, "--home", self.home, env=env)
                    self.assertIn(name, error.exception.code)

    def test_folders_made_to_never_finish_are_blocked(self):
        self.extensions("Chrome", {ID: {"location": 4}})
        with mock.patch.object(browsers, "MAX_SECONDS", -1):
            self.assert_all_blocked()
            self.assertEqual({item.detail for item in self.check()}, {"la revisión tardó demasiado"})


class StateTest(BrowsersTest):
    """browsers.json: cómo está cada navegador, para la ventana."""

    def setUp(self):
        super().setUp()
        self.data = self.support / "MacCodeGuard"

    def state(self, *args):
        """Lo que queda guardado. Guardarlo no cambia lo que encuentra la revisión."""
        words = ["check", "--home", self.home, "--sys", self.sys, *args]
        without = self.run_browsers(*words)
        self.assertEqual(self.run_browsers(*words, "--data", self.data), without)
        return json.loads((self.data / "browsers.json").read_text())

    def browser(self, name, *args):
        return next(browser for browser in self.state(*args)["browsers"] if browser["name"] == name)

    def complete(self, *args):
        return {browser["name"]: browser["complete"] for browser in self.state(*args)["browsers"]}

    def test_two_profiles_one_with_developer_mode(self):
        self.extensions("Chrome", {ID: store_extension(), "b" * 32: store_extension()})
        self.extensions("Chrome", {ID: store_extension()}, "Profile 1")
        self.write_json(self.profile("Chrome", "Profile 1") / "Preferences", {"extensions": {"ui": {"developer_mode": True}}})
        before = int(time.time())
        state = self.state()
        self.assertEqual(state, {"at": state["at"], "uncovered": [], "browsers": [{
            "name": "Chrome", "profiles": 2, "extensions": 3, "complete": True, "findings": [
                {"key": events.key_of(12, "developer_mode", "Chrome\tProfile 1"), "code": "developer_mode",
                 "profile": "Profile 1"}],
        }]})
        self.assertIs(type(state["at"]), int)
        self.assertTrue(before <= state["at"] <= time.time())

    def test_extension_from_a_folder_without_its_name(self):
        self.extensions("Brave", {
            ID: {"location": 4, "path": "/x/secreta", "manifest": {"name": "Cartera", "update_url": "https://z.example"}},
            "b" * 32: store_extension(manifest={"name": "Notas", "update_url": CHROME_STORE}),
        })
        browser = self.browser("Brave")
        self.assertEqual((browser["extensions"], browser["findings"]), (2, [
            {"key": events.key_of(6, "unpacked_extension", f"Brave\tDefault\t{ID}"), "code": "unpacked_extension",
             "profile": "Default"}]))
        text = (self.data / "browsers.json").read_text()
        for private in ("Notas", "Cartera", "secreta", "z.example", ID, "b" * 32):
            self.assertNotIn(private, text)

    def test_only_what_the_person_has_is_counted(self):
        self.extensions("Chrome", {
            ID: store_extension(), "b" * 32: {"location": 5, "manifest": {"name": "PDF"}},
            "c" * 32: {"location": 10, "manifest": {"name": "Tienda", "update_url": CHROME_STORE}},
            "d" * 32: {"active_permissions": {"api": ["tabs"]}},  # restos de una que se quitó
        })
        for name in ("System Profile", "Guest Profile"):  # los crea el navegador, y lo que tengan no se cuenta
            self.extensions("Chrome", {"e" * 32: store_extension()}, name)
        (self.profile("Chrome", "Crashpad")).mkdir()
        (self.support / FOLDERS["Edge"] / "NativeMessagingHosts").mkdir(parents=True)  # sin ningún perfil
        policy = self.sys / "Library/Managed Preferences/com.microsoft.Edge.plist"
        policy.parent.mkdir(parents=True)
        policy.write_bytes(plistlib.dumps({"ExtensionInstallForcelist": [ID]}))
        self.assertEqual([(b["name"], b["profiles"], b["extensions"], b["complete"]) for b in self.state()["browsers"]],
                         [("Chrome", 1, 1, True)])

    def test_no_browsers(self):
        state = self.state()
        self.assertEqual((state["browsers"], state["uncovered"]), ([], []))

    def test_uncovered_ones(self):
        (self.home / "Library/Safari").mkdir()
        self.assertEqual(self.state()["uncovered"], [])
        (self.home / "Library/Safari/History.db").touch()
        self.assertEqual(self.state()["uncovered"], ["Safari"])
        (self.support / "Firefox/Profiles").mkdir(parents=True)
        self.assertEqual(self.state()["uncovered"], ["Firefox", "Safari"])
        self.extensions("Dia", {})  # el último que se revisa: esos dos no son cosa suya
        self.assertEqual(self.browser("Dia")["findings"], [])
        self.close(self.home / "Library/Safari")  # así está sin el Acceso total al disco
        self.assertEqual(self.state()["uncovered"], ["Firefox", "Safari"])

    def test_what_was_not_read_is_never_complete(self):
        for browser in ("Chrome", "Brave"):
            self.extensions(browser, {})
        self.assertEqual(self.complete(), {"Chrome": True, "Brave": True})
        chrome = self.profile("Chrome")
        for path, content in (
            (chrome / "Preferences", b"{"), (chrome / "Secure Preferences", b"[]"),
            (chrome / "Network Persistent State", b"{"), (chrome / "Network/Network Persistent State", b"\xff"),
            (chrome.parent / "Profile 1/Preferences", b"{"),
            (chrome.parent / "External Extensions/x.json", b"{"),
            (self.sys / "Library/Google/Chrome/External Extensions/x.json", b"{"),
            (self.home / "Library/Preferences/com.google.Chrome.plist", b"nada"),
            (self.sys / "Library/Managed Preferences/com.google.Chrome.plist", b"nada"),
        ):
            before = path.read_bytes() if path.exists() else None
            path.parent.mkdir(parents=True, exist_ok=True)
            for how in ("dañado", "cerrado"):
                with self.subTest(path=str(path)[len(str(self.tmp)):], how=how):
                    path.write_bytes(content if how == "dañado" else before or b"{}")
                    path.chmod(0o600 if how == "dañado" else 0)
                    self.assertEqual(self.complete(), {"Chrome": False, "Brave": True})
                    path.chmod(0o600)
            path.unlink() if before is None else path.write_bytes(before)
        self.assertEqual(self.complete(), {"Chrome": True, "Brave": True})

    def test_what_was_not_read_has_its_key(self):
        path = self.extensions("Chrome", {})
        shown = "~/Library/Application Support/Google/Chrome/Default/Secure Preferences"
        for code, content, mode in (("damaged_browser_file", "{", 0o600), ("blocked", "{}", 0)):
            path.write_text(content)
            self.close(path, mode)
            self.assertEqual(self.browser("Chrome")["findings"], [
                {"key": events.key_of(section, code, shown), "code": code, "profile": "Default"} for section in (6, 12)])

    def test_what_is_of_no_profile(self):
        self.extensions("Chrome", {})
        self.write_json(self.support / FOLDERS["Chrome"] / "External Extensions/x.json", {"external_crx": "/x.crx"})
        shown = "~/Library/Application Support/Google/Chrome/External Extensions/x.json"
        self.assertEqual(self.browser("Chrome")["findings"], [
            {"key": events.key_of(12, "external_extension", shown), "code": "external_extension", "profile": ""}])

    def test_numbers_that_the_window_would_not_read_are_cut(self):
        self.extensions("Chrome", {"".join(key): store_extension() for key in itertools.product("ab", *["a"] * 31)})
        self.extensions("Chrome", {}, "Profile 1")
        with mock.patch.object(browsers, "MAX_COUNT", 1):
            self.assertEqual([(b["profiles"], b["extensions"]) for b in self.state()["browsers"]], [(1, 1)])
        self.assertEqual(browsers.MAX_COUNT, 100_000)  # el de Browsers.swift
        self.assertEqual(self.browser("Chrome")["extensions"], 2)

    def test_closed_places_are_there(self):
        for browser in ("Chrome", "Brave", "Arc"):
            self.extensions(browser, {})
        self.close(self.support / FOLDERS["Chrome"])  # no se sabe cuántos perfiles hay
        self.close(self.profile("Brave"))
        self.assertEqual([(b["name"], b["profiles"], b["complete"]) for b in self.state()["browsers"]],
                         [("Chrome", 0, False), ("Brave", 1, False), ("Arc", 1, True)])

    def test_what_is_of_every_browser(self):
        for browser in ("Chrome", "Brave"):
            self.extensions(browser, {})
        with mock.patch.dict(INDICATORS, OWN_LIST=str(self.tmp / "own-list")):
            (self.tmp / "own-list").write_text("no se entiende\n")
            self.assertEqual(self.complete(), {"Chrome": False, "Brave": False})
        for step in ("check_uncovered", "check_policies"):  # el segundo, con Chrome a medio revisar
            with self.subTest(step), mock.patch.object(browsers.Inventory, step, side_effect=MemoryError):
                self.assertEqual(self.complete(), {"Chrome": False, "Brave": False})

    def test_findings_that_are_not_said_are_a_doubt(self):
        ids = ("a" * 28 + "".join(letters) for letters in itertools.product("abcdefghijklmnop", repeat=4))
        self.extensions("Chrome", {key: {"location": 4} for key in itertools.islice(ids, 201)})
        self.extensions("Brave", {})
        self.extensions("Dia", {ID: {"location": 4}})
        self.assertEqual(self.complete(), {"Chrome": False, "Brave": True, "Dia": False})

    def test_review_without_time_is_never_complete(self):
        for browser in ("Chrome", "Brave"):
            self.extensions(browser, {ID: store_extension()})
        with mock.patch.object(browsers, "MAX_SECONDS", -1):
            self.assertEqual(self.complete(), {"Chrome": False, "Brave": False})
        now = [0]

        def slow(path):
            now[0] += 15
            return {}

        with mock.patch.object(browsers.time, "monotonic", lambda: now[0]), \
                mock.patch.object(browsers, "read_plist", slow):  # las primeras políticas de Chrome gastan todo el tiempo
            self.run_browsers("check", "--home", self.home, "--sys", self.sys, "--data", self.data)
        state = json.loads((self.data / "browsers.json").read_text())
        self.assertEqual([(b["name"], b["complete"]) for b in state["browsers"]], [("Chrome", False), ("Brave", False)])

    def test_state_that_cannot_be_saved_changes_nothing(self):
        self.extensions("Chrome", {ID: {"location": 4}})
        words = ["check", "--home", self.home, "--sys", self.sys]
        expected = self.run_browsers(*words)
        self.assertEqual(expected[0], 0)
        file, victim = self.data / "browsers.json", self.tmp / "ajeno"
        victim.write_text("intacto")
        self.data.mkdir()
        file.symlink_to(victim)
        self.assertEqual(self.run_browsers(*words, "--data", self.data), expected)
        self.assertEqual(victim.read_text(), "intacto")
        file.unlink()
        file.mkdir()
        self.assertEqual(self.run_browsers(*words, "--data", self.data), expected)
        file.rmdir()
        self.assertEqual(self.run_browsers(*words, "--data", self.tmp / "no/existe"), expected)
        with mock.patch.object(browsers.Store, "write", side_effect=OSError(errno.ENOSPC, "lleno")):
            self.assertEqual(self.run_browsers(*words, "--data", self.data), expected)
        self.assertEqual(list(self.data.iterdir()), [])

    def test_without_data_nothing_is_saved(self):
        self.extensions("Chrome", {})
        self.check()
        self.run_browsers("baseline", "--home", self.home, "--sys", self.sys, "--data", self.data)
        self.assertFalse(self.data.exists())

    def test_hostile_profile_is_short_and_safe(self):
        name = "P\x1b[31m\n\u202e" + "ñ" * 100
        self.extensions("Chrome", {ID: {"location": 4}}, name)
        finding, = self.browser("Chrome")["findings"]
        self.assertTrue(finding["profile"].isprintable(), repr(finding["profile"]))
        self.assertLessEqual(len(finding["profile"]), 61)

    def test_longest_state_can_be_read(self):
        """Todo lo que cabe en una revisión, con los nombres más largos. Si pasara del límite, no se guardaría."""
        report = browsers.Report(str(self.home), str(self.sys), is_silent=True)
        for number in range(browsers.MAX_FINDINGS + 5):
            report.current = report.browsers["Chrome Canary"]
            report.current.profiles, report.current.profile = 1000, browsers.clip("\U0001f600" * 61)
            for code in ("unpacked_extension", "unrecognized_external_extension"):
                report.add(code, str(number), "")
            for section in (6, 7, 12):
                report.blocked(f"/x/{number}", section)
        browsers.save_state(str(self.data), report)
        size = (self.data / "browsers.json").stat().st_size
        self.assertGreater(size, 100_000)
        self.assertLess(size, store.LIMITS["browsers.json"])


class CommandTest(BrowsersTest):
    def launch(self, *args, env=INDICATORS, stdin=b""):
        """Como lo hace checks.zsh."""
        return subprocess.run(
            [sys.executable, "-I", "-B", str(LIB / "browsers.py"), *map(str, args), "--home", str(self.home)],
            input=stdin, env=env, capture_output=True, timeout=20,
        )

    def test_command_line(self):
        self.extensions("Chrome", {ID: {"location": 4}})
        for args, stdin, text in (
            (("check",), b"", b"alerta\0006\0unpacked_extension\0"), (("baseline",), b"", b"MARK browsers\n"),
            (("flags",), f"x {PORT}".encode(), b"aviso\0002\0unknown_profile_debug\0"),
        ):
            with self.subTest(args):
                result = self.launch(*args, stdin=stdin)
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                self.assertIn(text, result.stdout)
                result = self.launch(*args, stdin=stdin, env={})
                self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertEqual(self.launch("otra").returncode, 2)

    def test_check_that_does_not_end_is_stopped_after_what_it_found(self):
        """Python no atiende señales dentro de un patrón: tiene que cortarlo el sistema."""
        self.assertEqual(browsers.STOP_SECONDS, 30)
        self.extensions("Chrome", {ID: {"location": 4}})
        for command, slow, found in (("check", "Inventory.check_uncovered", [b"unpacked_extension"]),
                                     ("flags", "kind_of", [])):
            with self.subTest(command):
                code = "import re, sys; sys.path.insert(0, sys.argv.pop(1)); import browsers; " \
                       f"browsers.{slow} = lambda *_: re.match('(a+)+b', 'a' * 64); " \
                       "browsers.STOP_SECONDS = 1; browsers.main()"
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", code, str(LIB), command, "--home", str(self.home)],
                    input=f"x {PORT}".encode(), env=INDICATORS, stdout=subprocess.PIPE, timeout=10)
                self.assertEqual(result.returncode, -signal.SIGALRM)
                self.assertEqual(result.stdout.split(b"\0")[2::7], found)

    def test_roots_cover_every_browser(self):
        code, output = self.run_browsers("roots", "--home", self.home, "--sys", self.sys)
        self.assertEqual(code, 0)
        lines = output.decode().splitlines()
        self.assertEqual(len(lines), len(set(lines)))
        for folder in FOLDERS.values():
            self.assertIn(f"{self.support}/{folder}", lines)
        for folder in ("Library/Google/Chrome", "Library/Microsoft/Edge", "Library/Application Support/Chromium"):
            self.assertIn(f"{self.sys}/{folder}", lines)


if __name__ == "__main__":
    unittest.main()
