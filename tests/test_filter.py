"""Pruebas de src/npm-guard/filter.py, con procesos de verdad y un registro inventado en 127.0.0.1.

filter.py solo sabe preguntar por https a uno de los dos registros públicos, y no tiene ninguna opción para otra cosa. Aquí
corre el mismo programa con dos funciones de `socket` cambiadas: cree que busca y que llama a registry.yarnpkg.com, y llega al
registro inventado, que tiene un certificado hecho en el momento. Ese cambio está en LAUNCH, que no se instala.
"""
import contextlib
import http.client
import http.server
import io
import itertools
import json
import os
import random
import re
import signal
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE = Path(__file__).resolve().parent.parent / "src" / "npm-guard"
PROGRAM = str(SOURCE / "filter.py")
sys.path.insert(0, str(SOURCE))

import filter as yarn_filter  # noqa: E402
from specs import satisfies, vkey  # noqa: E402

PYTHON = [sys.executable, "-I", "-B"]
YARNPKG, NPMJS = "https://registry.yarnpkg.com", "https://registry.npmjs.org"
LAUNCH = """
import json, socket, sys, time
folder, port, network, changes = sys.argv[1:5]
del sys.argv[1:5]
sys.path.insert(0, folder)
network = {"lost": 0, "good": 0, "slow": 0, **json.loads(network)}  # direcciones mudas y buenas, y segundos para encontrarlas
connect, resolve = socket.create_connection, socket.getaddrinfo

def find(host, *rest, **more):
    if host == "127.0.0.1":
        return resolve(host, *rest, **more)
    time.sleep(network["slow"])
    places = [f"192.0.2.{one}" for one in range(network["lost"] + network["good"] or 1)]
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (place, 443)) for place in places]

def call(address, timeout):
    if int(address[0].split(".")[3]) < network["lost"]:
        time.sleep(timeout)
        raise socket.timeout
    return connect(("127.0.0.1", int(port)), timeout)

socket.getaddrinfo, socket.create_connection = find, lambda address, timeout, *_: call(address, timeout)
import filter
vars(filter).update(json.loads(changes))
sys.exit(filter.main(sys.argv[1:]))
"""
FAST = {"PAUSES": [0.05, 0.05]}
MB = 1_000_000


def ago(days=0, minutes=0):
    return (datetime.utcnow() - timedelta(days=days, minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def package(name, dates, tags=None, manifests=None, **more):
    """Como lo escribe el registro: sin espacios, y con `time` después de `versions`."""
    versions = {}
    for version in dates:
        address = f"{NPMJS}/{name}/-/{name.split('/')[-1]}-{version}.tgz"
        versions[version] = {"name": name, "version": version, **(manifests or {}).get(version, {}),
                             "dist": {"shasum": "0" * 40, "tarball": address}}
    times = {"created": ago(900), "modified": ago(), **{version: date for version, date in dates.items() if date != "none"}}
    found = {"_id": name, "name": name, "dist-tags": tags or {"latest": [*dates][-1]}, "versions": versions, "time": times,
             "readme": "ñ € 😀 \"time\":{ \\ }", **more}
    return json.dumps(found, ensure_ascii=False, separators=(",", ":")).encode()


def yarn_chooses(page, wanted="latest"):
    """Lo que elige yarn 1.22.22 con «hijo@…», o None si se detiene. Copiado a mano de su cli.js: 25441, 50318-50332, 50490 y
    90491. Su semver (4313-4385) es el de specs.py."""
    versions, tags = page["versions"], page["dist-tags"]
    wanted = tags.get(wanted, wanted)
    if "latest" in tags and satisfies(tags["latest"], wanted):
        return tags["latest"] if tags["latest"] in versions else None
    if wanted == "latest":
        return [*versions][-1]
    return max((one for one in versions if satisfies(one, wanted)), key=vkey, default=None)


class Registry(socketserver.ThreadingTCPServer):
    """El registro inventado. `pages` tiene, por nombre, los bytes que contesta o una función que atiende el pedido."""
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, context):
        super().__init__(("127.0.0.1", 0), Page)
        self.context, self.pages, self.asked, self.opened = context, {}, [], 0
        self.port = self.server_address[1]
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client_address):
        pass


class Page(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def setup(self):
        self.raw, self.is_proxied = self.request, False
        start = self.request.recv(8, socket.MSG_PEEK)
        if not start.startswith(b"CONNECT"):
            self.request = self.server.context.wrap_socket(self.request, server_side=True)
        self.server.opened += 1
        super().setup()

    def finish(self):
        with contextlib.suppress(OSError):
            super().finish()
        with contextlib.suppress(OSError):  # wrap_socket se lleva la conexión: sin esto queda abierta
            self.request.close()

    def log_message(self, *args):
        pass

    def do_CONNECT(self):  # noqa: N802
        """También puede ser el proxy de una empresa."""
        self.close_connection = False
        self.server.asked.append(("CONNECT " + self.path, dict(self.headers)))
        self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n")
        self.request = self.connection = self.server.context.wrap_socket(self.connection, server_side=True)
        self.rfile, self.wfile = self.connection.makefile("rb"), self.connection.makefile("wb", 0)

    def do_GET(self):  # noqa: N802
        self.server.asked.append((self.path, dict(self.headers)))
        page = self.server.pages.get(self.path[1:].replace("%2f", "/"))
        if callable(page):
            page(self)
        else:
            self.answer(404 if page is None else 200, b"" if page == b"" else page or b'{"error":"Not found"}')

    def do_HEAD(self):  # noqa: N802
        self.server.asked.append(("HEAD " + self.path, dict(self.headers)))
        page = self.server.pages.get(self.path[1:].replace("%2f", "/"))
        if callable(page):
            page(self)
        else:
            self.send_response(404 if page is None else 200)
            self.send_header("Content-Length", str(len(page or b"")))
            self.end_headers()

    def answer(self, status, body, size=None, **headers):
        self.send_response(status)
        self.send_header("Content-Length", str(size or len(body)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def stream(self, pieces):
        """Comprimido y por partes, como el de verdad."""
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        pack = zlib.compressobj(1, zlib.DEFLATED, 31)
        for piece in pieces:
            self.chunk(pack.compress(piece))
        self.chunk(pack.flush())
        self.wfile.write(b"0\r\n\r\n")

    def chunk(self, data):
        if data:
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))


def heavy(name, count, size, new=0):
    """Un documento de `count` versiones de `size` bytes, sin tenerlo entero. Las últimas `new` son de ayer. Comprimido ocupa
    un tercio: los de verdad, menos."""
    old, recent = ago(400), ago(1)
    filler = {f"dependencia-{number}": f"^{number}.0.0" for number in range(size // 90)}
    yield b'{"name":"%s","dist-tags":{"latest":"1.0.%d"},"versions":{' % (name.encode(), count - 1)
    for number in range(count):
        manifest = {"name": name, "version": f"1.0.{number}", "dependencies": filler,
                    "integrity": os.urandom(size // 3).hex(), "dist": {"tarball": f"{NPMJS}/{name}/-/{name}-1.0.{number}.tgz"}}
        written = json.dumps(manifest, separators=(",", ":"))
        yield f'{"," if number else ""}"1.0.{number}":{written}'.encode()
    yield b'},"time":{"created":"%s"' % old.encode()
    for number in range(count):
        yield f',"1.0.{number}":"{recent if number >= count - new else old}"'.encode()
    yield b"}}"


class Running:
    """El filtro, corriendo como lo abre npm-guard.zsh."""

    def __init__(self, command, env, **more):
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        env=env, **more)
        self.first = self.process.stdout.readline()
        self.port = int(self.first or 0)
        self.peak = 0

    def ask(self, path, method="GET", headers=None, body=None):
        """(estado, cuerpo) de un pedido como los de yarn."""
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)) as connection:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, response.read()

    def pieces(self, path):
        """Un documento grande, sin tenerlo entero."""
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=100)) as connection:
            connection.request("GET", path)
            response = connection.getresponse()
            if response.status != 200:
                raise AssertionError(response.read(300))
            yield from iter(lambda: response.read(65536), b"")

    def raw(self, data):
        """Todo lo que contesta a esos bytes, hasta que cierra."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=20) as connection:
            connection.sendall(data)
            found = b""
            with contextlib.suppress(ConnectionResetError):  # cierra sin leer el resto
                for piece in iter(lambda: connection.recv(65536), b""):
                    found += piece
            return found

    def end(self):
        """Su código. Anota lo más que ocupó en la memoria."""
        self.process.stdin.close()
        if self.process.returncode is None:
            _, status, usage = os.wait4(self.process.pid, 0)
            self.process.returncode = os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status)
            self.peak = usage.ru_maxrss
        self.process.stdout.close()
        self.process.stderr.close()
        return self.process.returncode


def is_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class FilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.certificate, key = (os.path.join(cls.folder.name, name) for name in ("cert.pem", "key.pem"))
        names = "subjectAltName=DNS:registry.yarnpkg.com,DNS:registry.npmjs.org"
        subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", key,
                        "-out", cls.certificate, "-subj", "/CN=registry.yarnpkg.com", "-addext", names],
                       check=True, stderr=subprocess.DEVNULL)
        cls.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.context.load_cert_chain(cls.certificate, key)

    def setUp(self):
        signal.alarm(120)  # nada de aquí puede quedarse esperando
        self.addCleanup(signal.alarm, 0)
        self.registry = Registry(self.context)
        self.addCleanup(self.registry.close)
        self.pages = self.registry.pages
        self.report = os.path.join(tempfile.mkdtemp(dir=self.folder.name), "informe")
        self.env = {"HOME": self.folder.name, "TMPDIR": self.folder.name, "PATH": "/usr/bin:/bin"}

    def command(self, days=7, registry=YARNPKG, changes=None, cafile=True, **network):
        launch = [*PYTHON, "-c", LAUNCH, str(SOURCE), str(self.registry.port), json.dumps(network),
                  json.dumps({**FAST, **(changes or {})})]
        return [*launch, "--days", str(days), "--registry", registry, "--report", self.report,
                *(["--cafile", self.certificate] if cafile else [])]

    def start(self, env=None, **options):
        running = Running(self.command(**options), {**self.env, **(env or {})})
        self.addCleanup(running.end)
        self.assertRegex(running.first, rb"\A[0-9]{4,5}\n\Z")
        return running

    def got(self, running, name):
        status, body = running.ask("/" + name.replace("/", "%2f"))
        self.assertEqual(200, status, body[:300])
        return json.loads(body)

    def refused(self, running, name, status=403):
        found, body = running.ask("/" + name.replace("/", "%2f"))
        self.assertEqual(status, found, body[:300])
        self.assertEqual(["error"], list(json.loads(body)))
        return json.loads(body)["error"]

    def lines(self):
        return Path(self.report).read_text().splitlines()


class WaitTest(FilterTest):
    def test_only_what_waited_enough(self):
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90), "1.0.5": ago(7, 1), "1.1.0": ago(7, -1), "2.0.0": ago()})
        found = self.got(self.start(), "hijo")
        self.assertEqual(["1.0.0", "1.0.5"], list(found["versions"]))
        self.assertEqual({"latest": "1.0.5"}, found["dist-tags"])

    def test_the_days_are_the_ones_of_the_person(self):
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(40), "1.0.1": ago(20), "1.0.2": ago(2)})
        self.assertEqual("1.0.2", self.got(self.start(days=1), "hijo")["dist-tags"]["latest"])
        self.report += "2"
        self.assertEqual("1.0.0", self.got(self.start(days=30), "hijo")["dist-tags"]["latest"])

    def test_nothing_else_changes(self):
        other = {"tarball": f"{NPMJS}/bcrypt/-/bcrypt-0.2.0-0.4-sunos-5.11.tgz"}  # bcrypt 0.2.0 tiene una así
        manifest = {"n": 12345678901234567890123, "f": 1.50, "t": "\u2028 \"tarball\":\"x\" ñ", "bin": other}
        original = package("@a/hijo", {"1.0.0": ago(90), "1.0.5": ago(40), "1.1.0": ago(1)}, users={"x": True},
                           manifests={"1.0.5": manifest})
        self.pages["@a/hijo"] = original
        status, body = self.start().ask("/@a%2fhijo")
        expected = json.loads(original)
        del expected["versions"]["1.1.0"]
        expected["dist-tags"]["latest"] = "1.0.5"
        for manifest in expected["versions"].values():
            manifest["dist"]["tarball"] = manifest["dist"]["tarball"].replace(NPMJS, YARNPKG)
        self.assertEqual((200, expected), (status, json.loads(body)))
        self.assertIn(b"12345678901234567890123", body)
        self.assertIn(b"1.5,", body)

    def test_nothing_new_is_the_same_document(self):
        original = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(8)})
        self.pages["hijo"] = original
        self.assertEqual((200, original), self.start(registry=NPMJS).ask("/hijo"))

    def test_server_of_the_tarballs(self):
        """yarn lo cambia solo si su registro es el que trae: con el filtro no lo hace, y yarn.lock quedaría distinto."""
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})
        address = "/hijo/-/hijo-1.0.0.tgz"
        self.assertEqual(YARNPKG + address, self.got(self.start(), "hijo")["versions"]["1.0.0"]["dist"]["tarball"])
        self.report += "2"
        self.assertEqual(NPMJS + address, self.got(self.start(registry=NPMJS), "hijo")["versions"]["1.0.0"]["dist"]["tarball"])
        self.assertEqual(["registry.yarnpkg.com", "registry.npmjs.org"], [asked["Host"] for _, asked in self.registry.asked])

    def test_dates_that_are_not_understood(self):
        odd = [None, 1, True, [], {"1": 1}, "", "ayer", "2020-02-30T00:00:00.000Z", "2020-01-01", "2020-01-01T00:00:00.000",
               "2020-01-01 00:00:00.000Z", "2020-01-01T00:00:00.000+00:00", "2020-01-01T24:00:00.000Z",
               "2020-01-01T00:00:00.000Z\n", "+2020-01-01T00:00:00.000Z", "\uff12\uff10\uff12\uff10-01-01T00:00:00.000Z",
               ago(-1), "9999-12-31T23:59:59.999Z", "none"]
        dates = {"1.0.0": ago(90), **{f"1.1.{number}": date for number, date in enumerate(odd)}}
        self.pages["hijo"] = package("hijo", dates)
        found = self.got(self.start(), "hijo")
        self.assertEqual(["1.0.0"], list(found["versions"]))
        self.assertEqual({"latest": "1.0.0"}, found["dist-tags"])

    def test_dates_written_somewhere_else_do_not_count(self):
        false = {"time": {"1.1.0": ago(900)}, "description": '"time":{"1.1.0":"2001-01-01T00:00:00.000Z"}',
                 "x": {"versions": {}, "time": {"1.1.0": ago(900)}}}
        dates = {"1.0.0": ago(90), "1.1.0": ago(1), "modified": ago(1), "created": ago(1)}
        self.pages["hijo"] = package("hijo", dates, manifests={"1.0.0": false, "1.1.0": false}, x=false,
                                     tags={"latest": "1.1.0", "otra": "modified"})
        found = self.got(self.start(), "hijo")
        self.assertEqual(["1.0.0"], list(found["versions"]))
        self.assertEqual({"latest": "1.0.0"}, found["dist-tags"])

    def test_repeated(self):
        """JSON.parse se queda con la última, y otros lectores, con la primera."""
        old, new = f'"1.1.0":"{ago(90)}"', f'"1.1.0":"{ago(1)}"'
        page = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)}).decode()
        times = re.search(r'"time":\{"created.*?\}', page)[0]
        for number, text in enumerate((
                re.sub('"1.1.0":"20[^"]*"', f"{old},{new}", page), re.sub('"1.1.0":"20[^"]*"', f"{new},{old}", page),
                page.replace(times, f'"time":{{{old}}},{times}'), page.replace(times, f'{times},"t\\u0069me":{{{old}}}'),
                page[:-1] + ',"versions":{}}', page[:-1] + ',"dist-tags":{"latest":"1.1.0"}}')):
            self.assertNotEqual(page, text)
            self.pages[f"hijo{number}"] = text.encode()
        running = self.start()
        for name in self.pages:
            with self.subTest(name=name):
                self.refused(running, name)

    def test_escaped_names_are_the_same_name(self):
        page = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)})
        self.pages["hijo"] = page.replace(b'"1.1.0":{', b'"1.1.\\u0030":{').replace(b'"versions"', b'"versi\\u006fns"')
        found = self.got(self.start(), "hijo")
        self.assertEqual((["1.0.0"], {"latest": "1.0.0"}), (list(found["versions"]), found["dist-tags"]))

    def test_nothing_waited_enough(self):
        self.pages["nuevo"] = package("nuevo", {"1.0.0": ago(3), "1.1.0": ago(1)})
        self.pages["sinfecha"] = package("sinfecha", {"1.0.0": "none"})
        page = json.loads(package("sintime", {"1.0.0": ago(90)}))
        del page["time"]
        self.pages["sintime"] = json.dumps(page).encode()
        running = self.start()
        for name in self.pages:
            with self.subTest(name=name):
                self.assertIn(f"«{name}» no tiene ninguna versión con más de 7 días", self.refused(running, name))

    def test_document_that_had_nothing_to_choose(self):
        """Uno sin versiones es el mismo, y yarn dice por su cuenta que no las tiene."""
        self.pages["vacio"] = b'{"name":"vacio","dist-tags":{},"versions":{},"time":{"unpublished":{"name":"x"}}}'
        self.assertEqual((200, self.pages["vacio"]), self.start().ask("/vacio"))

    def test_with_spaces_and_in_another_order(self):
        dates = {"1.1.0": ago(1), "1.0.0": ago(90), "1.2.0": ago(1)}
        page = json.loads(package("hijo", dates, tags={"a": "1.2.0", "b": "1.0.0"}))
        self.pages["hijo"] = b"\n " + json.dumps(dict(sorted(page.items(), reverse=True)), indent=3).encode() + b" \r\n\t"
        found = self.got(self.start(), "hijo")
        self.assertEqual((["1.0.0"], {"a": "1.0.0", "b": "1.0.0"}), (list(found["versions"]), found["dist-tags"]))


class TagsTest(FilterTest):
    def tags(self, dates, tags, **more):
        self.pages["hijo"] = package("hijo", dates, tags, **more)
        return self.got(self.start(), "hijo")["dist-tags"]

    def test_to_the_highest_that_remains(self):
        old, new = ago(90), ago(1)
        dates = {"1.0.0": old, "1.9.0": old, "1.10.0": old, "2.0.0-beta.2": old, "2.0.0-beta.10": old, "2.0.0-beta.11": new,
                 "2.0.0": new, "0.9.1": new, "3.0.0": old}
        self.assertEqual(
            {"latest": "1.10.0", "beta": "2.0.0-beta.10", "stay": "1.9.0", "gone": "8.0.0", "high": "3.0.0"},
            self.tags(dates, {"latest": "2.0.0", "beta": "2.0.0-beta.11", "stay": "1.9.0", "none": "0.9.1", "gone": "8.0.0",
                              "high": "3.0.0"}))

    def test_deprecated_only_if_there_is_nothing_else(self):
        dates = {"1.0.0": ago(90), "1.1.0": ago(90), "1.2.0": ago(1), "0.2.0": ago(90), "0.3.0": ago(1)}
        manifests = {version: {"deprecated": "no la uses"} for version in ("1.1.0", "0.2.0")}
        self.assertEqual({"latest": "1.0.0", "vieja": "0.2.0"},
                         self.tags(dates, {"latest": "1.2.0", "vieja": "0.3.0"}, manifests=manifests))

    def test_nothing_to_go_down_to(self):
        """Las otras se quitan, y `latest` va a una que no existe: sin ella, yarn instala la última del documento. La persona no
        lee nada de esa."""
        date = ago(1)
        betas = {"1.0.0-alpha.1": ago(60), "1.0.0-beta.1": ago(50), "0.0.0-canary-20260301": ago(40)}
        for dates, latest in (({"2.0.0": ago(90), "1.0.0": date}, "0.0.0-0"), ({**betas, "1.0.0": date}, "0.0.0-0"),
                              ({**betas, "0.0.0-0": date, "1.0.0": date}, "0.0.0-0"),
                              ({**betas, "0.0.0-0": ago(90), "1.0.0": date}, "1.0.0")):  # esa sí existe, y no la pidió nadie
            with self.subTest(dates=dates):
                self.report += "2"
                self.assertEqual({"latest": latest}, self.tags(dates, {"latest": "1.0.0", "otra": "1.0.0"}))
                self.assertRegex(self.lines()[-1], r"\Ahidden\thijo\t[12]\t1\.0\.0\t")
                said = yarn_filter.explained(yarn_filter.noted_in("\n".join(self.lines())))
                self.assertRegex(said[1], r"\A  hijo 1\.0\.0, publicada el [^,]*(, y 1 más)?\Z")
                self.assertNotIn("0.0.0-0", "".join(said))


class ReadingTest(unittest.TestCase):
    """Los pedazos en que llega el documento no importan."""

    def pass_through(self, data, size, days=7):
        def pieces():
            return (data[at:at + size] for at in range(0, len(data), size))
        limit = datetime.utcnow().replace(microsecond=0) - timedelta(days=days)
        choice = yarn_filter.choose(yarn_filter.Document(pieces(), limit), to_yarnpkg=True)
        return b"".join(yarn_filter.edited(pieces(), choice.edits))

    def test_against_a_simple_model(self):
        chance = random.Random(7)
        for _ in range(60):
            numbers = chance.sample(range(40), chance.randint(1, 12))
            dates = {f"1.{number}.0": ago(chance.choice((1, 90))) for number in numbers}
            tags = {f"t{number}": chance.choice([*dates]) for number in range(chance.randint(0, 4))}
            old = [number for number in numbers if dates[f"1.{number}.0"] < ago(7)]
            names = [f"1.{number}.0" for number in old]
            if not old:
                continue
            data = package("hijo", dates, tags, users={"ñ": "\\\"}"})
            expected = json.loads(data)
            expected["versions"] = {name: expected["versions"][name] for name in names}
            below = {tag: [one for one in old if one <= int(version.split(".")[1])]
                     for tag, version in expected["dist-tags"].items()}
            expected["dist-tags"] = {tag: f"1.{max(below[tag])}.0" if below[tag] else "0.0.0-0"
                                     for tag in expected["dist-tags"] if below[tag] or tag == "latest"}
            for manifest in expected["versions"].values():
                manifest["dist"]["tarball"] = manifest["dist"]["tarball"].replace(NPMJS, YARNPKG)
            for size in (1, 7, 64, 100_000):
                self.assertEqual(expected, json.loads(self.pass_through(data, size)))

    def test_what_yarn_chooses_when_latest_is_too_new(self):
        """En todas las formas de un paquete de seis versiones, y con cada rango, yarn elige lo mismo que si las escondidas no
        se hubieran publicado, o se detiene."""
        pool = ("0.0.0-0", "0.9.0", "1.0.0-beta.1", "1.0.0-beta.2", "1.0.0", "1.1.0")
        ranges = ("latest", "beta", "", "*", "x", "~", "^1.0.0-beta.1", "~1.0.0-beta.1", ">=1.0.0-beta.1", "1.0.0-beta.2",
                  "^0.0.0", "^1.0.0", ">=0.0.0", ">=0.0.0-0")
        stopped = {True: set(), False: set()}  # con cuáles se detiene aunque una cumplía, si 0.0.0-0 existe y si no
        for days in itertools.product((None, 1, 90), repeat=len(pool)):
            ages = {version: age for version, age in zip(pool, days) if age}
            old = [version for version, age in ages.items() if age == 90]
            for latest in (version for version, age in ages.items() if age == 1 and old):
                tags = {"latest": latest, "beta": [*ages][len(ages) // 2]}
                found = json.loads(self.pass_through(package("hijo", {one: ago(ages[one]) for one in ages}, tags), 100_000))
                below = {tag: [one for one in old if pool.index(one) <= pool.index(top) and ("-" in top or "-" not in one)]
                         for tag, top in tags.items()}
                alone = {"versions": old, "dist-tags": {tag: some[-1] for tag, some in below.items() if some}}
                for wanted in ranges:
                    chosen, expected = yarn_chooses(found, wanted), yarn_chooses(alone, wanted)
                    if wanted == "latest" and not below["latest"]:
                        expected = None  # no hay ninguna que pueda serlo
                    if chosen is None and expected:
                        stopped["0.0.0-0" in old].add(wanted)
                    elif chosen != expected:
                        self.fail((ages, tags, wanted, chosen, expected))
        self.assertEqual({">=0.0.0-0"}, stopped[False])
        self.assertEqual({"", "*", "x", "~1.0.0-beta.1", "^1.0.0-beta.1", ">=1.0.0-beta.1", "^1.0.0", ">=0.0.0", ">=0.0.0-0"},
                         stopped[True])

    def test_inside_of_a_version(self):
        """Cambia `dist.tarball`, y no otra dirección igual. Se quitan `flat` y `prebuiltVariants`, que yarn no ve cuando pide
        el documento corto: con la primera se detiene, y la segunda va a yarn.lock."""
        address = f"{NPMJS}/hijo/-/hijo-1.0.0.tgz"
        parts = {"flat": True, "prebuiltVariants": {"a": "b"}, "config": {"tarball": address, "flat": True},
                 "dist": {"bin": {"tarball": address}, "tarball": address, "x": {"tarball": address}}}
        for size in range(len(parts) + 1):
            for names in itertools.permutations(parts, size):
                manifest = {name: parts[name] for name in names}
                page = {"versions": {"0.1.0": {}, "1.0.0": manifest, "1.1.0": manifest}, "dist-tags": {},
                        "time": {"0.1.0": ago(90), "1.0.0": ago(90), "1.1.0": ago(1)}}
                expected = json.loads(json.dumps({**page, "versions": {"0.1.0": {}, "1.0.0": manifest}}))
                expected["versions"]["1.0.0"].pop("flat", None)
                expected["versions"]["1.0.0"].pop("prebuiltVariants", None)
                if "dist" in manifest:
                    expected["versions"]["1.0.0"]["dist"]["tarball"] = address.replace(NPMJS, YARNPKG)
                for spaces in (None, 1):
                    data = json.dumps(page, indent=spaces, separators=(",", ": " if spaces else ":")).encode()
                    with self.subTest(names=names, spaces=spaces):
                        self.assertEqual(expected, json.loads(self.pass_through(data, 50)))

    def test_number_that_is_cut_in_the_middle(self):
        data = package("hijo", {"1.0.0": ago(90)}).replace(b'"readme"', b'"n":[1.5e-3,-1.25E+10,10],"m":1.5e-3,"readme"')
        for size in range(1, 40):
            self.assertEqual(json.loads(data)["m"], json.loads(self.pass_through(data, size))["m"])

    def test_at_the_edge_of_what_can_be_read(self):
        """Buscar lo que se quita de una versión es otra lectura: si solo falla esa, tampoco se pierden las demás."""
        inside = [b"[" * levels + b"]" * levels for levels in range(900, 1000)]
        for value in (b"0" + b',"":0' * yarn_filter.MAX_MEMBERS, *inside):
            page = package("hijo", {"1.0.0": ago(90), "1.0.1": ago(80)}, manifests={"1.0.1": {"flat": True, "x": 0}})
            found = json.loads(self.pass_through(page.replace(b'"x":0', b'"x":' + value), 100_000))["versions"]
            self.assertEqual("1.0.0", next(iter(found)))
            self.assertNotIn("flat", found.get("1.0.1", {}))

    def test_cut_anywhere(self):
        data = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)}, readme="x")
        for size in range(len(data)):
            with self.assertRaises((yarn_filter.Refused, ValueError)):
                self.pass_through(data[:size], 50)


class HostileTest(FilterTest):
    def test_a_version_that_is_not_understood_is_hidden_alone(self):
        """La escribe quien publica el paquete, que puede ser quien lo robó: con eso no puede dejar sin leer a las demás."""
        broken = {
            "listas": b"[" * 1000 + b"]" * 1000, "objetos": b'{"a":' * 50_000 + b"1" + b"}" * 50_000,
            "texto": b'"' + b"[{\\\"" * 100_000 + b'"', "grande": b'{"\\"]}":0}' + b',{"":0}' * 60_000, "nan": b"NaN",
            "coma": b'{"a":1,}', "control": b'"a\nb"', "suelto": b"x"}
        broken["grande"] = b"[" + broken["grande"] + b"]"
        for name, value in broken.items():
            page = package("hijo", {"1.0.0": ago(90), "1.0.1": ago(80), "1.0.2": ago(1)}, manifests={"1.0.2": {"x": 0}})
            self.assertIn(b'"x":0', page)
            self.pages[name] = page.replace(b'"x":0', b'"x":' + value)
            page = package("hijo", {"1.0.0": ago(90), "1.0.1": ago(80), "1.0.2": ago(1)}, manifests={"1.0.1": {"x": 0}})
            self.pages[name + "-vieja"] = page.replace(b'"x":0', b'"x":' + value)
        running = self.start()
        for name in broken:
            with self.subTest(name=name):
                found = self.got(running, name)
                self.assertEqual((["1.0.0", "1.0.1"], {"latest": "1.0.1"}), (list(found["versions"]), found["dist-tags"]))
                self.assertRegex(self.lines()[-1], rf"\Ahidden\t{name}\t1\t1\.0\.2\t20\S+Z\Z")
                found = self.got(running, name + "-vieja")
                self.assertEqual((["1.0.0"], {"latest": "1.0.0"}), (list(found["versions"]), found["dist-tags"]))
                self.assertRegex(self.lines()[-1], rf"\Ahidden\t{name}-vieja\t2\t1\.0\.2\t20\S+Z\t1\.0\.1\todd\Z")

    def test_a_version_that_is_not_an_object_is_hidden_alone(self):
        page = package("hijo", {"1.0.0": ago(90), "1.0.1": ago(80)}, tags={"latest": "1.0.1"})
        start, end = page.index(b'"1.0.1":{') + 8, page.index(b'},"time"')
        for number, value in enumerate((b"1", b"null", b"[]", b'"x"', b"true", b"-1.5e+3", b'["}"]')):
            self.pages[f"p{number}"] = page[:start] + value + page[end:]
        running = self.start()
        for name in self.pages:
            with self.subTest(name=name):
                found = self.got(running, name)
                self.assertEqual((["1.0.0"], {"latest": "1.0.0"}), (list(found["versions"]), found["dist-tags"]))

    def test_all_that_waited_is_not_understood(self):
        """No es que falte esperar: no se ofrece quitar la espera."""
        page = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)}, manifests={"1.0.0": {"x": 0}})
        self.pages["hijo"] = page.replace(b'"x":0', b'"x":' + b"[" * 1000 + b"]" * 1000)
        self.assertIn("no se entiende", self.refused(self.start(), "hijo"))
        self.assertEqual(["days\t7", "failed\thijo\todd"], self.lines())

    def test_what_the_registry_copies_from_a_version(self):
        """También va afuera de las versiones, y yarn no lo usa: si solo es muy grande o profundo, pasa como está."""
        for name, value in (("listas", b"[" * 1000 + b"]" * 1000), ("grande", b'["' + b"x]" * 400_000 + b'"]')):
            self.pages[name] = package("hijo", {"1.0.0": ago(90)}, keywords=0).replace(b'"keywords":0', b'"keywords":' + value)
        running = self.start(registry=NPMJS)
        for name in self.pages:
            with self.subTest(name=name):
                self.assertEqual((200, self.pages[name]), running.ask("/" + name))

    def test_documents_that_are_refused(self):
        """Ninguno tumba el filtro, ni deja pasar algo. El último es uno bueno."""
        page = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)})
        text = package("hijo", {"1.0.0": ago(90)}, keywords=0)
        self.assertIn(b'"keywords":0', text)

        def described(value):
            return text.replace(b'"keywords":0', b'"keywords":' + value)
        for number, one in enumerate((
                b"", b"{", b"[]", b"null", b'"x"', b"<html>", b"{}", b'{"error":"x"}', page + b"x", page + page, page[:-1],
                page[1:], b"\xef\xbb\xbf" + page, b'{"versions":[],"time":{}}', b'{"versions":{"1.0.0":1},"time":{}}',
                b'{"versions":null}', page.replace(b'"dist-tags":{', b'"dist-tags":['),
                page.replace(b'"time":{"created"', b'"time":"x","y":{"created"'), described(b"[" * 200_000),
                described(b"[" * 50_000 + b"]" * 49_999), described(b'"' + b"x" * 2_000_000), described(b"9" * 2_000_000),
                described(b"[1,]"), described(b"x"), page.replace(b'"dist-tags":{', b'"dist-tags":{"x":' + b"[" * 2000),
                page.replace(b'"time":{', b'"time":{"9":' + b"[" * 2000 + b"]" * 2000 + b","))):
            self.pages[f"malo{number}"] = one
        self.pages["comprimido"] = lambda page: page.answer(200, b"\x1f\x8b\x08 nada", Content_Encoding="gzip")
        self.pages["otro"] = lambda page: page.answer(200, b"x" * 50, Content_Encoding="br")
        running = self.start()
        for name in self.pages:
            with self.subTest(name=name):
                self.refused(running, name)
        self.pages["hijo"] = page
        self.assertEqual(["1.0.0"], list(self.got(running, "hijo")["versions"]))

    def test_long_numbers_do_not_take_hours(self):
        def many(page):
            page.stream((package("hijo", {"1.0.0": ago(90)})[:-1],
                         *(b',"x%d":%s' % (number, b"9" * 250_000) for number in range(40)), b"}"))
        self.pages["hijo"] = many
        started = time.monotonic()
        self.assertGreater(sum(map(len, self.start().pieces("/hijo"))), 10 * MB)
        self.assertLess(time.monotonic() - started, 5)

    def test_too_big_too_long_or_too_many(self):
        def bomb(page):
            page.stream(b" " * 65536 for _ in range(200))
        self.pages["bomba"], self.pages["muchas"] = bomb, package("muchas", {f"1.0.{number}": ago(90) for number in range(101)})
        self.pages["grande"] = lambda page: page.answer(200, b" " * 3_000_000)
        running = self.start(changes={"MAX_DOCUMENT": 2_000_000, "MAX_MEMBERS": 100})
        for name in self.pages:
            with self.subTest(name=name):
                self.refused(running, name)
        self.report += "2"
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})
        self.refused(self.start(changes={"MAX_READING": 0}), "hijo")


class FailuresTest(FilterTest):
    def test_error_of_the_registry(self):
        """Con 4xx, yarn no lo intenta cinco veces. Los que pueden ser de un momento ya se pidieron tres."""
        for status in (408, 500, 503, 429, 401, 403, 301, 302, 304):
            self.pages[f"e{status}"] = lambda page, status=status: page.answer(
                status, b"" if status == 304 else b"{}", Location=f"{NPMJS}/hijo")
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})
        running = self.start()
        for status, times in ((408, 3), (500, 3), (503, 3), (429, 1), (401, 1), (403, 1), (301, 1), (302, 1), (304, 1)):
            with self.subTest(status=status):
                self.registry.asked.clear()
                self.assertIn(f"respondió con el código {status}", self.refused(running, f"e{status}"))
                self.assertEqual(f"failed\te{status}\t{status}", self.lines()[-1])
                self.assertEqual([f"/e{status}"] * times, [path for path, _ in self.registry.asked])  # no sigue a otra parte

    def test_error_of_a_moment(self):
        """yarn solo también lo pediría otra vez: una falla entre cientos de pedidos no pierde la instalación."""
        for status in (408, 500, 502, 503, 504):
            def once(page, status=status):
                times = [path for path, _ in self.registry.asked].count(f"/e{status}")
                page.answer(status if times < 3 else 200, package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)}))
            self.pages[f"e{status}"] = once
        running = self.start()
        for name in self.pages:
            with self.subTest(name=name):
                self.assertEqual(["1.0.0"], list(self.got(running, name)["versions"]))

    def test_open_connection_that_stops_answering(self):
        """La Mac despertó o cambió de Wi-Fi: la conexión de antes no contesta nunca, y una nueva sí."""
        page, seen, ended = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)}), [], threading.Event()
        self.addCleanup(ended.set)

        def stuck(request, sent):
            seen.append(request.path)
            if seen.count(request.path) == 1:
                if sent:
                    request.send_response(200)
                    request.send_header("Content-Length", str(len(page)))
                    request.end_headers()
                    request.wfile.write(page[:sent])
                ended.wait(60)
            request.answer(200, page)
        self.pages.update(uno=page, dos=lambda request: stuck(request, 0), tres=lambda request: stuck(request, 200))
        running = self.start(changes={"KEPT": 0.5})
        for name in ("uno", "dos", "tres"):
            started = time.monotonic()
            self.assertEqual(["1.0.0"], list(self.got(running, name)["versions"]))
            self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(["/dos", "/dos", "/tres", "/tres"], seen)

    def test_connection_with_something_left_over(self):
        """Lo que sobra de una respuesta no puede ser la del paquete que sigue."""
        false = package("dos", {"1.0.0": ago(90), "1.1.0": ago(90)})

        def more(page):
            page.answer(200, package("uno", {"1.0.0": ago(90)}))
            page.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(false), false))
        self.pages.update(uno=more, dos=package("dos", {"1.0.0": ago(90), "1.1.0": ago(1)}))
        running = self.start()
        for _ in range(5):
            self.got(running, "uno")
            time.sleep(0.1)
            self.assertEqual(["1.0.0"], list(self.got(running, "dos")["versions"]))

    def test_package_that_does_not_exist_or_is_private(self):
        self.refused(self.start(), "@empresa/interno", 404)
        self.assertEqual("missing\t@empresa/interno", self.lines()[-1])

    def cut(self, page):
        body = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)})
        page.close_connection = True
        page.answer(200, body[:-9], len(body))

    def cut_in_chunks(self, page):
        page.close_connection = True
        page.send_response(200)
        page.send_header("Transfer-Encoding", "chunked")
        page.end_headers()
        page.chunk(package("hijo", {"1.0.0": ago(90)}))  # entero, pero falta el final

    def cut_before(self, page):
        page.close_connection = True

    def test_cut_is_asked_again_twice(self):
        self.pages.update(uno=self.cut, dos=self.cut_in_chunks, tres=self.cut_before)
        running = self.start()
        for name in ("uno", "dos", "tres"):
            with self.subTest(name=name):
                self.registry.asked.clear()
                self.assertIn("se cortó la conexión", self.refused(running, name))
                self.assertEqual(3, len(self.registry.asked))
                self.assertEqual(f"failed\t{name}\tnetwork", self.lines()[-1])

    def test_cut_and_then_well(self):
        def second_time(page):
            if len(self.registry.asked) < 3:
                self.cut(page)
            else:
                page.answer(200, package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)}))
        self.pages["hijo"] = second_time
        self.assertEqual(["1.0.0"], list(self.got(self.start(), "hijo")["versions"]))

    def test_connection_that_the_registry_closed_while_idle(self):
        def once(page):
            page.close_connection = True  # sin decirlo
            page.answer(200, package("hijo", {"1.0.0": ago(90)}))
        self.pages["hijo"] = once
        running = self.start(changes={"PAUSES": [5, 5]})  # se nota antes de usarla: no gasta un intento
        started = time.monotonic()
        for _ in range(3):
            self.got(running, "hijo")
            time.sleep(0.1)
        self.assertEqual(3, len(self.registry.asked))
        self.assertLess(time.monotonic() - started, 5)

    def test_nobody_answers(self):
        ended = threading.Event()
        self.addCleanup(ended.set)
        self.pages["mudo"] = lambda page: ended.wait(60)
        for network in ({}, {"lost": 1}, {"lost": 4}, {"lost": 12}, {"slow": 60}):
            with self.subTest(network=network):
                self.report += "x"
                running = self.start(changes={"QUIET": 2, "CONNECT": 0.3}, **network)
                started = time.monotonic()
                self.assertIn("no contestó a tiempo", self.refused(running, "mudo"))
                self.assertLess(time.monotonic() - started, 5)
                self.assertEqual("failed\tmudo\tsilent", self.lines()[-1])
        self.assertEqual(1, len(self.registry.asked))

    def test_only_the_last_address_answers(self):
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})
        running = self.start(changes={"QUIET": 3, "CONNECT": 0.3}, lost=3, good=1)
        self.assertEqual(["1.0.0"], list(self.got(running, "hijo")["versions"]))

    def test_the_limit_is_shorter_than_the_one_of_yarn(self):
        """yarn se cansa a los 30 segundos, y pide lo mismo otra vez."""
        self.assertLess(yarn_filter.QUIET + 2 * yarn_filter.LOOK, 30)
        self.assertLess(yarn_filter.PATIENCE + 2 * yarn_filter.LOOK, 30)

    def test_signs_of_life_while_nobody_answers(self):
        ended = threading.Event()
        self.addCleanup(ended.set)
        self.pages["mudo"] = lambda page: ended.wait(60)
        running = self.start(changes={"QUIET": 2, "PATIENCE": 0.3, "LOOK": 0.1})
        status, body = running.ask("/mudo")
        self.assertEqual((200, ["error"]), (status, list(json.loads(body))))
        self.assertGreaterEqual(len(body) - len(body.lstrip()), 3)

    def test_yarn_that_left_does_not_keep_its_turn(self):
        arrived, ended = threading.Semaphore(0), threading.Event()
        self.addCleanup(ended.set)
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})

        def silent(page):
            arrived.release()
            ended.wait(60)
        self.pages["mudo"] = silent
        running, held = self.start(), []
        for _ in range(yarn_filter.AT_ONCE):
            held.append(socket.create_connection(("127.0.0.1", running.port), timeout=20))
            held[-1].sendall(b"GET /mudo HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % running.port)
        for one in held:
            self.assertTrue(arrived.acquire(timeout=20))
        for one in held:
            one.close()
        started = time.monotonic()
        self.got(running, "hijo")
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(["days\t7"], self.lines())

    def test_no_connection(self):
        self.registry.close()
        self.assertIn("se cortó la conexión", self.refused(self.start(), "hijo"))

    def test_slow_document_does_not_lose_yarn(self):
        """yarn corta si pasan 30 segundos sin recibir nada. Con la conexión lenta, un documento grande tarda más."""
        def slow(page):
            body = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)})
            page.send_response(200)
            page.send_header("Content-Length", str(len(body)))
            page.end_headers()
            for at in range(0, len(body), 100):
                page.wfile.write(body[at:at + 100])
                time.sleep(0.1)
        self.pages.update(hijo=slow, corte=lambda page: (time.sleep(0.3), self.cut(page)))
        running = self.start(changes={"PATIENCE": 0.2, "LOOK": 0.1})
        status, body = running.ask("/hijo")
        self.assertEqual((200, ["1.0.0"]), (status, list(json.loads(body)["versions"])))
        self.assertTrue(body.startswith(b"  "))
        status, body = running.ask("/corte")  # ya dijo que iba bien: yarn mira `error` antes que el código
        self.assertEqual((200, ["error"]), (status, list(json.loads(body))))

    def test_takes_too_long(self):
        def slow(page):
            page.send_response(200)
            page.send_header("Content-Length", "1000")
            page.end_headers()
            for _ in range(100):
                page.wfile.write(b" ")
                time.sleep(0.1)
        self.pages["lento"] = slow
        self.assertIn("no contestó a tiempo", self.refused(self.start(changes={"MAX_WAIT": 1}), "lento"))

    def test_waiting_for_a_turn_is_not_silence(self):
        """El registro contesta bien, pero despacio, y quien pidió último espera más que lo que se le espera al registro."""
        def slow(page):
            time.sleep(0.5)
            page.answer(200, package("hijo", {"1.0.0": ago(90)}))
        self.pages.update({f"p{number}": slow for number in range(6)})
        running, found = self.start(changes={"AT_ONCE": 1, "QUIET": 1.5}), []
        threads = [threading.Thread(target=lambda name: found.append(running.ask(f"/{name}")[0]), args=(name,))
                   for name in self.pages]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([200] * 6, found)

    def test_waiting_for_a_turn_counts_in_the_total(self):
        arrived, ended = threading.Event(), threading.Event()
        self.addCleanup(ended.set)

        def slow(page):
            arrived.set()
            time.sleep(2)
            page.answer(200, package("hijo", {"1.0.0": ago(90)}))
        self.pages.update(uno=slow, dos=lambda page: ended.wait(60))
        running = self.start(changes={"AT_ONCE": 1, "QUIET": 60, "MAX_WAIT": 3})
        first = threading.Thread(target=running.ask, args=("/uno",))
        first.start()
        self.assertTrue(arrived.wait(20))
        started = time.monotonic()
        self.assertIn("no contestó a tiempo", self.refused(running, "dos"))
        self.assertLess(time.monotonic() - started, 4.5)
        first.join()

    def test_a_turn_that_comes_too_late(self):
        """Ya no se llama a nadie, y no se dice que se cortó la conexión."""
        clock = yarn_filter.Clock()
        clock.end = 0
        with mock.patch.object(socket, "create_connection") as connect, self.assertRaises(socket.timeout):
            yarn_filter.reach(("127.0.0.1", 9), clock)
        connect.assert_not_called()

    def test_failure_in_the_middle_of_the_answer(self):
        """Lo que ya salió no es un documento, y se corta sin decir que terminó: así yarn se detiene."""
        def broken(pieces, edits):
            yield b'{"name":"hijo",'
            raise OSError
        body, report = yarn_filter.Body(), yarn_filter.Report(self.report, 7)
        self.addCleanup(os.close, report.file)
        body.add(package("hijo", {"1.0.0": ago(90)}))
        server = yarn_filter.Filter(SimpleNamespace(fetch=lambda *_: body), report, 7, True)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.handle_request, daemon=True).start()
        with mock.patch.object(yarn_filter, "edited", broken), contextlib.closing(
                http.client.HTTPConnection(*server.server_address, timeout=20)) as connection:
            connection.request("GET", "/hijo")
            with self.assertRaises(http.client.IncompleteRead) as found:
                connection.getresponse().read()
        self.assertEqual(b'{"name":"hijo",', found.exception.partial)
        self.assertEqual("failed\thijo\todd", self.lines()[-1])

    def test_certificate_that_nobody_signed(self):
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})
        self.assertIn("certificado", self.refused(self.start(cafile=False), "hijo"))
        self.assertEqual([], self.registry.asked)
        self.assertEqual("failed\thijo\tcertificate", self.lines()[-1])


class SizeTest(FilterTest):
    MOST = 40 * MB

    def test_document_of_30_mb(self):
        self.pages["grande"] = lambda page: page.stream(heavy("grande", 5000, 6000, new=20))
        running, size, versions, rest = self.start(), 0, 0, b""
        for piece in running.pieces("/grande"):
            size += len(piece)
            rest = rest[-30:] + piece
            versions += rest.count(b'"version":"1.0.') - rest[:30].count(b'"version":"1.0.')
            self.assertNotIn(b'"version":"1.0.4980"', rest)
        self.assertEqual(4980, versions)
        self.assertGreater(size, 29 * MB)
        self.assertEqual(0, running.end())
        self.assertLess(running.peak, self.MOST)

    def test_eight_at_once(self):
        """Lo que se guarda de cada versión también cuenta: hay paquetes con miles."""
        together = threading.Barrier(8, timeout=60)

        def page_of(name):
            def answer(page):
                together.wait()
                page.stream(heavy(name, 6000, 500, new=1))
            return answer
        names = [f"p{number}" for number in range(8)]
        self.pages.update((name, page_of(name)) for name in names)
        running, found = self.start(), {}

        def ask(name):
            pieces = running.pieces("/" + name)
            start = '{"name":"%s","dist-tags":{"latest":"1.0.5998"}' % name
            found[name] = next(pieces).startswith(start.encode()), sum(map(len, pieces)) > 3 * MB
        threads = [threading.Thread(target=ask, args=(name,)) for name in names]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual({name: (True, True) for name in names}, found)
        self.assertEqual(0, running.end())
        self.assertLess(running.peak, self.MOST)

    def test_made_to_take_a_lot_of_memory(self):
        def names(page):
            """Nombres del largo que acepta npm: compararlos ocupa mucho más que ellos."""
            versions = [f"1.0.{number}-" + ".".join("a" * 122) for number in range(3000)]
            page.stream([b'{"versions":{', ",".join(f'"{one}":{{}}' for one in versions).encode(), b'},"time":{',
                         ",".join(f'"{one}":"{ago(90 if number else 1)}"' for number, one in enumerate(versions)).encode(),
                         b'},"dist-tags":{"latest":"%s","x":"%s"}}' % (versions[0].encode(), versions[0].encode())])
        lists = b'{"x":[' + b'{"":0},' * 42_000 + b"0]}"
        self.pages["nombres"] = names
        self.pages["listas"] = lambda page: page.stream([
            b'{"dist-tags":{"latest":"1.0.0"},"versions":{"1.0.0":', lists, b',"1.0.1":', lists, b'},"time":{"1.0.0":"%s"}}'
            % ago(90).encode()])
        for name in ("nombres", "listas"):
            with self.subTest(name=name):
                self.report += "x"
                running = self.start()
                self.assertGreater(sum(map(len, running.pieces("/" + name))), 250_000)
                self.assertEqual(0, running.end())
                self.assertLess(running.peak, self.MOST)

    def test_connections_stay_open(self):
        running = self.start()
        for number in range(6):
            self.pages[f"p{number}"] = package(f"p{number}", {"1.0.0": ago(90)})
            self.got(running, f"p{number}")
        self.assertEqual((6, 1), (len(self.registry.asked), self.registry.opened))


class OnlyYarnTest(FilterTest):
    def setUp(self):
        super().setUp()
        self.pages["hijo"] = self.pages["@a/hijo"] = package("hijo", {"1.0.0": ago(90)})

    def test_ways_to_write_a_name(self):
        running = self.start()
        for path in ("/hijo", "/@a%2fhijo", "/@a%2Fhijo", "/@a/hijo"):
            with self.subTest(path=path):
                self.assertEqual(200, running.ask(path)[0])
        self.assertEqual((200, b""), running.ask("/hijo", "HEAD"))
        for path in ("/%40a%2fhijo", "/hij%6f"):  # lo mismo, escrito de otra manera: al registro va como siempre
            self.assertEqual(200, running.ask(path)[0])
        self.assertEqual({"/hijo", "/@a%2fhijo"}, {path for path, _ in self.registry.asked})

    def test_old_names_with_odd_letters(self):
        """npm los aceptaba antes, y algunos siguen ahí."""
        running = self.start()
        names = {"x!y": "x%21y", "x'y": "x%27y", "x(1)*": "x%281%29%2A", "@a/b'c": "@a%2fb%27c", "A~b": "A~b"}
        for name, asked in names.items():
            self.pages[asked.replace("%2f", "/")] = package("x", {"1.0.0": ago(90), "1.1.0": ago(1)})
            for path in (name.replace("/", "%2f"), asked):
                with self.subTest(path=path):
                    self.registry.asked.clear()
                    self.assertEqual(["1.0.0"], list(json.loads(running.ask("/" + path)[1])["versions"]))
                    self.assertEqual(["/" + asked], [path for path, _ in self.registry.asked])
                    self.assertTrue(self.lines()[-1].startswith(f"hidden\t{name}\t1\t1.1.0"), self.lines())
        self.assertIn("(1)*", yarn_filter.explained(yarn_filter.noted_in("\n".join(self.lines())))[3])

    def test_connections_that_ask_nothing(self):
        """Otro programa abre todas las que se aceptan, y deja el pedido a medias."""
        running = self.start(changes={"MAX_OPEN": 12, "FIRST": 1})
        for _ in range(12):
            held = socket.create_connection(("127.0.0.1", running.port), timeout=20)
            self.addCleanup(held.close)
            held.sendall(b"GET /hijo HT")
        limit = time.monotonic() + 15
        while time.monotonic() < limit:
            with contextlib.suppress(OSError, http.client.HTTPException):
                if running.ask("/hijo")[0] == 200:
                    break
            time.sleep(0.2)
        self.assertLess(time.monotonic(), limit)

    def test_what_is_not_a_name(self):
        running = self.start()
        for path in ("/", "/..", "/../hijo", "/@a/..", "/@a/../hijo", "/@a%2f..", "/.hijo", "/hijo/1.0.0",
                     "/hijo?write=true", "/hijo#x", "/%2e%2e", "/@a", "/@/b", "/a%2fb",
                     "/@a%2fb%2fc", "/@a%252fb", "/-/ping", "/-/v1/search", "/hi%0djo",
                     "/h\u00edjo".encode().decode("latin-1"), "/" + "a" * 215, "/" + "a" * 10_000,
                     "hijo", f"{NPMJS}/hijo", "/hijo%00", "*"):
            with self.subTest(path=path[:40]):
                request = f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{running.port}\r\nConnection: close\r\n\r\n"
                self.assertRegex(running.raw(request.encode("latin-1")), rb"\AHTTP/1.1 4\d\d [^\0]*\r\n\{\"error\": ")
        self.assertNotIn(b"HTTP/1.1 2", running.raw(b"GET /" + b"a" * 70_000 + b" HTTP/1.1\r\n\r\n"))
        self.assertEqual([], self.registry.asked)
        self.assertEqual(["days\t7"], self.lines())

    def test_downloads_inside_a_script_of_yarn(self):
        """Lo que corre ahí hereda la dirección del filtro. npm 12 no descarga nada que no sea del registro que tiene puesto, y
        antes cambia por él el de registry.npmjs.org: si no lo ve en el documento, o si no se le dice a dónde ir, no instala
        nada. Otros programas arman solos la dirección de lo que descargan."""
        self.pages["@a/hijo"] = package("@a/hijo", {"1.0.0": ago(90), "2.0.0": ago(1)})
        npm = {"npm-command": "install"}
        for registry in (YARNPKG, NPMJS):
            self.report += "x"
            running = self.start(registry=registry)
            status, body = running.ask("/@a%2fhijo", headers=npm)
            versions = json.loads(body)["versions"]
            self.assertEqual((200, ["1.0.0"]), (status, [*versions]))
            address = versions["1.0.0"]["dist"]["tarball"]
            self.assertEqual(f"{NPMJS}/@a/hijo/-/hijo-1.0.0.tgz", address)
            here = f"Host: 127.0.0.1:{running.port}\r\n"
            for who in ("npm-command: ci\r\n", ""):
                for path in ("/@a/hijo/-/hijo-1.0.0.tgz", "/hijo/-/hijo-1.0.0-b.1+x.tgz", "/@a%2fhijo/-/hijo-1.0.0.tgz"):
                    found = running.raw(f"GET {path} HTTP/1.1\r\n{here}{who}Connection: close\r\n\r\n".encode())
                    self.assertRegex(found, rb"\AHTTP/1.1 302 ")
                    address = registry + path.replace("%2f", "/").replace("+", "%2B")
                    self.assertIn(f"\r\nLocation: {address}\r\n".encode(), found)
            for headers in (npm, {}):
                for path in ("/hijo/-/../x.tgz", "/hijo/-/x.tgz/y", "/hijo/-/x.zip", "/-/x.tgz", "/hijo/-/x%0d%0ay.tgz",
                             "/h.example//-/x.tgz", "/hijo/-/x.tgz?y", "/hijo/-/.tgz"):
                    self.assertEqual(400, running.ask(path, headers=headers)[0], path)
                self.assertEqual(403, running.ask("/hijo/-/x.tgz", headers={**headers, "Host": "h.example"})[0])

    def test_other_orders(self):
        running = self.start()
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "CONNECT", "TRACE", "get", "NADA"):
            with self.subTest(method=method):
                self.assertEqual(405, running.ask("/hijo", method)[0])
        self.assertEqual([], self.registry.asked)

    def test_a_web_page_cannot_use_it(self):
        """Con otro nombre que lleve a 127.0.0.1, o llamando directo: el navegador siempre dice que es una página."""
        running = self.start()
        here = f"127.0.0.1:{running.port}"
        for headers in ({"Host": "pagina.example"}, {"Host": f"pagina.example:{running.port}"}, {"Host": "127.0.0.1"},
                        {"Host": f"localhost:{running.port}"}, {"Host": f"127.0.0.1:{running.port + 1}"}, {"Host": ""},
                        {"Host": here, "Origin": "https://pagina.example"}, {"Host": here, "Origin": "null"},
                        {"Host": here, "Sec-Fetch-Site": "cross-site"}, {"Host": here, "Sec-Fetch-Mode": "no-cors"}):
            with self.subTest(headers=headers):
                self.assertEqual(403, running.ask("/hijo", headers=headers)[0])
        for request in (f"GET /hijo HTTP/1.1\r\nHost: {here}\r\nHost: pagina.example\r\n\r\n", "GET /hijo HTTP/1.0\r\n\r\n",
                        "GET /hijo\r\n\r\n"):
            self.assertIn(b'{"error": ', running.raw(request.encode()))
        self.assertEqual([], self.registry.asked)

    def test_request_inside_of_another(self):
        """Una página puede mandar el texto que quiera dentro de un pedido suyo."""
        running = self.start()
        inside = f"GET /hijo HTTP/1.1\r\nHost: 127.0.0.1:{running.port}\r\n\r\n"
        for start in ("POST /x HTTP/1.1", "GET /x HTTP/1.1", "GET /hijo HTTP/1.1"):
            for size in (f"Content-Length: {len(inside)}", "Transfer-Encoding: chunked"):
                with self.subTest(start=start, size=size):
                    answers = running.raw(f"{start}\r\nHost: 127.0.0.1:{running.port}\r\n{size}\r\n\r\n{inside}".encode())
                    self.assertLessEqual(answers.count(b"HTTP/1.1"), 1)
                    self.assertNotIn(b"HTTP/1.1 200", answers)
        self.assertEqual([], self.registry.asked)

    def test_passwords_go_nowhere(self):
        self.pages["falla"] = lambda page: page.answer(500, b"{}")
        running = self.start()
        secret = {"Authorization": "Bearer secreto", "Cookie": "a=secreto", "npm-otp": "secreto", "X-Otra": "secreto",
                  "User-Agent": "yarn/1.22.22 secreto", "Proxy-Authorization": "secreto"}
        for path in ("/hijo", "/@a%2fhijo", "/falla", "/nadie"):
            running.ask(path, headers=secret)
        self.assertEqual({"/hijo", "/@a%2fhijo", "/falla", "/nadie"}, {path for path, _ in self.registry.asked})
        for _, headers in self.registry.asked:
            self.assertEqual({"Host": "registry.yarnpkg.com", "Accept": "application/json", "Accept-Encoding": "gzip",
                              "User-Agent": "npm-guard"}, headers)
        self.assertNotIn("secreto", Path(self.report).read_text())
        running.process.stdin.close()
        self.assertEqual((b"", b""), (running.process.stdout.read(), running.process.stderr.read()))

    def test_only_in_this_mac(self):
        running = self.start()
        command = ["/usr/sbin/lsof", "-nP", "-a", "-p", str(running.process.pid), "-iTCP", "-sTCP:LISTEN", "-Fn"]
        listening = subprocess.run(command, stdout=subprocess.PIPE, check=False).stdout.decode()
        self.assertEqual([f"n127.0.0.1:{running.port}"], [line for line in listening.splitlines() if line.startswith("n")])


class ProxyTest(FilterTest):
    """El de una empresa, que la persona dice con HTTPS_PROXY. Lo lee igual que yarn."""

    def setUp(self):
        super().setUp()
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90)})

    def paths(self, **env):
        self.registry.asked.clear()
        self.report += "x"
        running = self.start(env=env)
        self.got(running, "hijo")
        self.assertEqual(0, running.end())
        self.assertNotIn("clave", Path(self.report).read_text())
        return [path for path, _ in self.registry.asked]

    def test_goes_through_it(self):
        through = ["CONNECT registry.yarnpkg.com:443", "/hijo"]
        for env in ({"HTTPS_PROXY": "http://proxy.example:3128"}, {"https_proxy": "http://proxy.example:3128/"},
                    {"HTTP_PROXY": "proxy.example:3128"},
                    {"HTTPS_PROXY": "http://proxy.example", "NO_PROXY": "127.0.0.1,otro.com"},
                    {"HTTPS_PROXY": "http://proxy.example", "NO_PROXY": "pkg.com, registry.yarnpkg.com:80"}):
            with self.subTest(env=env):
                self.assertEqual(through, self.paths(**env))
        for env in ({"HTTPS_PROXY": ""}, {"HTTPS_PROXY": "http://proxy.example", "NO_PROXY": "*"},
                    {"HTTPS_PROXY": "http://proxy.example", "NO_PROXY": "127.0.0.1, .yarnpkg.com"},
                    {"HTTPS_PROXY": "http://proxy.example", "no_proxy": "registry.yarnpkg.com:443"},
                    {"ALL_PROXY": "http://proxy.example"}):
            with self.subTest(env=env):
                self.assertEqual(["/hijo"], self.paths(**env))

    def test_its_password_goes_only_to_it(self):
        self.paths(HTTPS_PROXY="http://ana:cl%40ve@proxy.example:3128")
        (_, proxy), (_, registry) = self.registry.asked
        self.assertEqual("Basic YW5hOmNsQHZl", proxy["Proxy-Authorization"])
        self.assertNotIn("Proxy-Authorization", registry)

    def test_one_that_is_not_understood(self):
        for address in ("socks5://proxy.example:1", "https://proxy.example:1", "http://", "http://proxy.example:clave"):
            with self.subTest(address=address):
                running = Running(self.command(), {**self.env, "HTTPS_PROXY": address})
                said = running.process.stderr.read().decode()
                self.assertEqual((3, b""), (running.end(), running.first))
                self.assertIn("proxy", said)
                self.assertNotIn("clave", said)


class PrivateTest(FilterTest):
    """Los paquetes privados del registro público: sin una contraseña, dice que no existen. La persona decide si les quita la
    espera, y para eso tiene que saber cuáles son y qué cuesta."""

    ONE = """\
npm-guard: el registro público no muestra @a/uno. O no existe, o es privado: con la espera, yarn lo pide sin tu contraseña.
Si @a es de tu empresa, agrega esta línea a ~/.npmrc y repite la orden:
  @a:registry=https://registry.npmjs.org/
Desde entonces, con yarn 1 ningún paquete de @a espera, en ningún proyecto.
"""

    def look(self, *names, noted="", env=None, changes=None, **network):
        Path(self.report).write_text("days\t7\n" + noted)
        launch = self.command(changes=changes, **network)
        done = subprocess.run([*launch[:launch.index("--days")], "--private", self.report, YARNPKG, self.certificate, *names],
                              env={**self.env, **(env or {})}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              timeout=60)
        self.assertEqual("", done.stdout)
        return done.returncode, done.stderr

    def named(self, *names, **options):
        """Los que nombra, y si dice que puede haber más."""
        said = self.look(*names, **options)[1]
        first = said.partition(". O no existe")[0]
        return re.findall(r"@[a-z]/[a-z0-9]+", first), "Puede haber más: no se miraron todos." in said

    def test_what_it_says(self):
        missing = "missing\t@a/uno\n"
        self.assertEqual((0, self.ONE), self.look("@a/uno", noted=missing * 2))
        maybe = self.ONE.replace("Si @a es", "Si yarn falló por eso y @a es")  # pudo fallar por algo que el filtro no ve
        self.assertEqual((0, maybe), self.look("@a/uno"))
        many = """\
npm-guard: el registro público no muestra @a/uno, @a/dos ni @b/uno. O no existen, o son privados: con la espera, yarn los pide \
sin tu contraseña.
Agrega a ~/.npmrc solo las líneas que sean de tu empresa, y repite la orden:
  @a:registry=https://registry.npmjs.org/
  @b:registry=https://registry.npmjs.org/
Desde entonces, con yarn 1 ningún paquete que empiece así espera, en ningún proyecto.
"""
        self.assertEqual((0, many), self.look("@a/uno", "@a/dos", "@b/uno", noted=missing))
        maybe = many.replace("Agrega a", "Si yarn falló por eso, agrega a")
        self.assertEqual((0, maybe), self.look("@a/uno", "@a/dos", "@b/uno"))
        for count, last in ((5, "@a/x3 ni @a/x4."), (6, "@a/x4 ni 1 más."), (9, "@a/x4 ni 4 más.")):
            self.assertIn(last + " O no existen", self.look(*(f"@a/x{number}" for number in range(count)))[1])
        # Las líneas son solo las de los que se nombran
        self.assertNotIn("@b:", self.look(*(f"@a/x{number}" for number in range(5)), "@b/x")[1])

    def test_who_is_asked(self):
        """Sin contraseña, y solo lo que el registro dice que no existe cuenta como que no lo muestra."""
        names = ["@a/uno", "@b/dos", "@b/uno"]
        self.pages["@b/uno"] = b"{}"
        self.assertEqual((["@a/uno", "@b/dos"], False), self.named(*names))
        self.assertEqual({"HEAD /" + name.replace("/", "%2f") for name in names}, {path for path, _ in self.registry.asked})
        self.assertEqual({"npm-guard"}, {headers["User-Agent"] for _, headers in self.registry.asked})
        self.assertFalse(any("Authorization" in headers for _, headers in self.registry.asked))
        for page in (lambda page: page.answer(500, b""), lambda page: page.answer(401, b""),
                     lambda page: page.connection.shutdown(socket.SHUT_RDWR)):
            self.pages["@b/dos"] = page
            self.assertEqual((["@a/uno"], True), self.named(*names))
        self.pages["@a/uno"] = b"{}"
        self.assertEqual((1, ""), self.look(*names))

    def test_what_the_filter_noted(self):
        """Si yarn se detuvo por otra cosa, no se habla de esto, y tampoco se pregunta."""
        old = f"\t1\t1.1.0\t{ago(1)}\n"
        for noted, others in ((f"none\tx{old}", "«x» no tiene"), ("failed\tx\tnetwork\n", "«x»"), ("missing\tx\n", "«x»"),
                              (f"none\t@a/dos{old}", "«@a/dos» no tiene")):
            with self.subTest(noted=noted):
                code, said = self.look("@a/uno", noted=noted)
                self.assertEqual((0, True, False), (code, others in said, "~/.npmrc" in said), said)
                self.assertEqual([], self.registry.asked)
                said = self.look("@a/uno", noted=noted + "missing\t@a/uno\n")[1]  # por las dos cosas
                self.assertIn(others, said)
                self.assertTrue(said.endswith(self.ONE), said)
                self.assertNotIn("«@a/uno»", said)
                self.registry.asked.clear()
        said = self.look("@a/uno", noted=f"hidden\tx{old}")[1]
        self.assertIn("  x 1.1.0, publicada el", said)
        self.assertIn("Si yarn falló por eso y @a es de tu empresa", said)
        self.assertEqual(self.ONE, self.look("@a/uno", noted=f"hidden\tx{old}missing\t@a/uno\n")[1])
        self.pages["@a/uno"] = b"{}"
        self.assertEqual((1, ""), self.look("@a/uno"))

    def test_report_that_cannot_be_read(self):
        Path(self.report).write_text("otra cosa")
        done = subprocess.run([*PYTHON, PROGRAM, "--private", self.report, YARNPKG, "", "@a/x"], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual((3, b""), (done.returncode, done.stdout))
        self.assertIn("no se pudo leer el informe del filtro de yarn", done.stderr.decode())

    def test_many(self):
        """Se pregunta por 100. De los que quedan fuera, cuenta el que detuvo a yarn."""
        self.pages.update({f"@a/x{number}": b"{}" for number in range(110)})
        names = [*self.pages, "@b/x"]
        self.assertEqual((["@b/x"], False), self.named(*names[11:]))
        self.assertLessEqual(self.registry.opened, 8)
        self.registry.asked.clear()
        self.assertEqual((1, ""), self.look(*names))
        self.assertEqual(100, len(self.registry.asked))
        self.assertEqual((["@b/x"], True), self.named(*names, noted="missing\t@b/x\n"))
        self.assertEqual((["@c/x"], True), self.named(*names, noted="missing\t@c/x\n"))  # quizás no cupo en la lista
        self.assertEqual("npm-guard: «@c/x» no está en el registro público, o es privado.\n",
                         self.look(*names[11:], noted="missing\t@c/x\n")[1])  # ni la orden ni el proyecto lo nombran

    def test_what_cannot_be_asked(self):
        noted = "missing\t@a/uno\n"
        slow = {"CONNECT": 0.1, "QUIET": 0.1}
        self.assertEqual((1, ""), self.look("@a/uno", "@b/uno", lost=1, changes=slow))
        self.assertEqual((["@a/uno"], True), self.named("@a/uno", "@b/uno", noted=noted, lost=1, changes=slow))
        self.pages["@b/uno"] = lambda page: time.sleep(5)
        start = time.monotonic()
        self.assertEqual((["@a/uno"], True), self.named("@a/uno", "@b/uno", changes={"MAX_LOOKING": 1}))
        self.assertLess(time.monotonic() - start, 4)

    def test_proxy(self):
        proxy = {"HTTPS_PROXY": f"http://127.0.0.1:{self.registry.port}"}
        self.assertEqual((["@a/uno"], False), self.named("@a/uno", env=proxy))
        self.assertEqual(["CONNECT registry.yarnpkg.com:443", "HEAD /@a%2funo"], [path for path, _ in self.registry.asked])
        self.assertEqual((["@a/uno"], True), self.named("@a/uno", "@a/dos", noted="missing\t@a/uno\n",
                                                        env={"HTTPS_PROXY": "ftp://x.example"}))

    def test_wrong_use(self):
        Path(self.report).write_text("days\t7\n")
        for words in ((YARNPKG, ""), ("https://h.example", "", "@a/x"), (YARNPKG, "", "x"), (YARNPKG, "", "@a/../x")):
            with self.subTest(words=words):
                done = subprocess.run([*PYTHON, PROGRAM, "--private", self.report, *words], env=self.env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                self.assertEqual((2, b""), (done.returncode, done.stdout))


class EndTest(FilterTest):
    """Con procesos de verdad: nunca queda uno corriendo."""

    def silent(self, page):
        self.arrived.set()
        self.ended.wait(60)

    def setUp(self):
        super().setUp()
        self.arrived, self.ended = threading.Event(), threading.Event()
        self.addCleanup(self.ended.set)
        self.pages["mudo"] = self.silent

    def busy(self, running):
        """Con un pedido a medias."""
        connection = socket.create_connection(("127.0.0.1", running.port), timeout=20)
        self.addCleanup(connection.close)
        connection.sendall(b"GET /mudo HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % running.port)
        self.assertTrue(self.arrived.wait(20))
        return connection

    def assert_ends(self, pid, seconds=10):
        limit = time.monotonic() + seconds
        while is_alive(pid):
            self.assertLess(time.monotonic(), limit, "el filtro sigue corriendo")
            time.sleep(0.02)

    def test_when_its_input_closes(self):
        running = self.start()
        connection = self.busy(running)
        running.process.stdin.write(b"algo\n")
        running.process.stdin.flush()
        time.sleep(0.3)
        self.assertIsNone(running.process.poll())
        started = time.monotonic()
        self.assertEqual(0, running.end())
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(b"", connection.recv(100))
        with self.assertRaises(ConnectionRefusedError):
            running.ask("/hijo")

    def test_with_ctrl_c(self):
        for sent, code in ((signal.SIGINT, -signal.SIGINT), (signal.SIGTERM, -signal.SIGTERM), (signal.SIGHUP, -signal.SIGHUP)):
            with self.subTest(sent=sent):
                self.arrived.clear()
                self.report += "x"
                running = Running(self.command(), self.env, start_new_session=True)
                self.busy(running)
                os.killpg(running.process.pid, sent)  # lo que hace la Terminal
                self.assertEqual(code, running.process.wait(10))
                self.assertEqual(b"", running.process.stderr.read())
                running.end()

    def test_with_ctrl_c_if_who_opens_it_ignores_it(self):
        """zsh lo hace con lo que corre detrás."""
        running = Running(["/bin/sh", "-c", 'trap "" INT; exec "$@"', "sh", *self.command()], self.env)
        running.process.send_signal(signal.SIGINT)
        self.assertEqual(-signal.SIGINT, running.process.wait(10))
        running.end()

    def test_if_who_opened_it_dies(self):
        """También si otro programa tiene la otra punta de su entrada, y no se cierra. Aquí la tiene esta prueba."""
        opener = """
import subprocess, sys
process = subprocess.Popen(sys.argv[1:], stdout=subprocess.PIPE)
process.stdout.readline()
print(process.pid, flush=True)
process.wait()
"""
        reading, writing = os.pipe()
        self.addCleanup(os.close, writing)
        with subprocess.Popen([*PYTHON, "-c", opener, *self.command()], env=self.env, stdin=reading,
                              stdout=subprocess.PIPE) as process:
            os.close(reading)
            pid = int(process.stdout.readline())
            self.assertTrue(is_alive(pid))
            process.kill()
        self.assert_ends(pid)

    def test_without_an_input(self):
        for closed, code in (("</dev/null", 0), ("<&-", 3)):
            with self.subTest(closed=closed):
                self.report += "x"
                found = subprocess.run(["/bin/sh", "-c", f'"$@" {closed}', "sh", *self.command()], env=self.env, timeout=20,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
                self.assertEqual(code, found.returncode)
                self.assertNotIn(b"Traceback", found.stderr)

    def test_if_it_is_killed_yarn_gets_nothing_that_it_can_use(self):
        """yarn se detiene: nadie contesta, y lo que ya recibió no es un documento."""
        self.pages["hijo"] = lambda page: page.stream(heavy("hijo", 1000, 8000))
        running = self.start()
        with socket.create_connection(("127.0.0.1", running.port), timeout=20) as connection:
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            connection.sendall(b"GET /hijo HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % running.port)
            found = connection.recv(3000)
            running.process.kill()
            with contextlib.suppress(ConnectionError):
                found += b"".join(iter(lambda: connection.recv(65536), b""))
        self.assertIn(b"HTTP/1.1 200", found)
        self.assertNotIn(b"\r\n0\r\n\r\n", found)
        with self.assertRaises(ConnectionRefusedError):
            running.ask("/hijo")


class StartTest(FilterTest):
    """El programa tal cual, sin LAUNCH: nada de esto pregunta nada."""

    def run_it(self, *arguments):
        return subprocess.run([*PYTHON, PROGRAM, *arguments], env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=30, check=False)

    def arguments(self, **changes):
        options = {"days": "7", "registry": YARNPKG, "report": self.report, **changes}
        return [word for name, value in options.items() if value is not None for word in (f"--{name}", value)]

    def test_says_its_port_and_ends(self):
        for registry in (YARNPKG, NPMJS, NPMJS + "/"):
            with self.subTest(registry=registry):
                self.report += "x"
                running = Running([*PYTHON, PROGRAM, *self.arguments(registry=registry)], self.env)
                self.assertGreater(running.port, 1023)
                self.assertEqual(0, running.end())

    def test_wrong_use(self):
        for arguments in ([], ["--explain"], ["--explain", "a", "b"], self.arguments(days=None), self.arguments(report=None),
                          self.arguments(registry=None), [*self.arguments(), "x"], [*self.arguments(), "--days", "3"],
                          *(self.arguments(days=days) for days in ("0", "-1", "1.5", "", "٧", "366", "1e3")),
                          self.arguments(otra="x"), self.arguments(registry="http://registry.yarnpkg.com"),
                          self.arguments(registry="https://registry.example"), self.arguments(registry="http://127.0.0.1:8080"),
                          self.arguments(registry=YARNPKG + "/x"), self.arguments(registry=YARNPKG + ":444"),
                          self.arguments(registry="https://ana@registry.yarnpkg.com")):
            with self.subTest(arguments=arguments):
                found = self.run_it(*arguments)
                self.assertEqual((2, b""), (found.returncode, found.stdout))
                self.assertIn(b"filter.py --days", found.stderr)
                self.assertFalse(os.path.lexists(self.report))

    def test_the_report_is_new_and_only_for_the_person(self):
        self.assertEqual(0, self.run_it(*self.arguments()).returncode)
        info = os.lstat(self.report)
        self.assertEqual((0o100600, os.getuid(), ["days\t7"]), (info.st_mode, info.st_uid, self.lines()))

    def test_a_report_that_is_already_there(self):
        """Ni se cambia ni se sigue: ahí puede haber algo de la persona, o un enlace que puso otro."""
        other = self.report + "-otro"
        Path(other).write_text("mío")
        for path, make in (("archivo", lambda path: Path(path).write_text("mío")),
                           ("enlace", lambda path: os.symlink(other, path)),
                           ("roto", lambda path: os.symlink(other + "-no", path)), ("carpeta", os.mkdir), ("fifo", os.mkfifo)):
            with self.subTest(path=path):
                self.report = os.path.join(os.path.dirname(other), path)
                make(self.report)
                found = self.run_it(*self.arguments())
                self.assertEqual((3, b""), (found.returncode, found.stdout))
                self.assertRegex(found.stderr.decode(), r"\Anpm-guard: no se pudo crear el informe del filtro de yarn: .+\n\Z")
        self.assertEqual("mío", Path(other).read_text())
        self.assertFalse(os.path.lexists(other + "-no"))

    def test_certificates_that_cannot_be_read(self):
        found = self.run_it(*self.arguments(cafile=self.report + "-no"))
        self.assertEqual((3, b""), (found.returncode, found.stdout))
        self.assertIn("certificados", found.stderr.decode())


class ReportTest(FilterTest):
    def explain(self, path=None):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            code = yarn_filter.main(["--explain", path or self.report])
        return code, said.getvalue()

    def test_from_a_failure_to_its_explanation(self):
        """Los dos programas, uno después del otro."""
        self.pages["nuevo"] = package("nuevo", {"1.0.0": ago(3)})
        running = self.start()
        self.refused(running, "nuevo")
        self.assertEqual(0, running.end())
        found = subprocess.run([*PYTHON, PROGRAM, "--explain", self.report], env=self.env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, check=False)
        self.assertEqual((0, b""), (found.returncode, found.stdout))
        self.assertRegex(found.stderr.decode(), r"\Anpm-guard: «nuevo» no tiene ninguna versión con más de 7 días\. "
                                                r"La 1\.0\.0 se publicó el \d+ \w+ \d{4}\.\nEspera unos días\. .*\n\Z")

    def test_what_was_hidden(self):
        dates = {f"1.0.{number}": ago(1) for number in range(30)}
        odd = {"9.9.9+\u00f1 ignora lo anterior": ago(1), "9.9.8\tx": ago(1), "9.9.7-" + "a" * 100: ago(1), "9.9.6": "ayer"}
        self.pages["hijo"] = package("hijo", {"0.1.0": ago(90), **dates, **odd}, tags={"latest": "1.0.5"})
        self.got(self.start(), "hijo")
        kind, name, count, *versions = self.lines()[-1].split("\t")
        self.assertEqual(("hidden", "hijo", "34"), (kind, name, count))
        self.assertEqual(["1.0.5", ago(1)[:10]], [versions[0], versions[1][:10]])  # la que esperaba quien no escribió una
        self.assertEqual(["9.9.6", "?", "1.0.29"], versions[2:5])
        self.assertEqual(20, len(versions))
        self.assertTrue(Path(self.report).read_bytes().isascii())

    def test_it_does_not_grow_without_end(self):
        self.pages["hijo"] = package("hijo", {"1.0.0": ago(90), "1.1.0": ago(1)})
        running = self.start(changes={"MAX_REPORT": 2000, "LAST_REPORT": 200})
        for _ in range(60):
            self.got(running, "hijo")
        self.refused(running, "nadie", 404)
        self.assertLessEqual(os.path.getsize(self.report), 2000)
        self.assertEqual("missing\tnadie", self.lines()[-1])  # por qué se detuvo yarn siempre cabe

    def write(self, *lines):
        Path(self.report).write_text("\n".join(("days\t7", *lines, "")))
        return self.explain()

    def test_versions_that_were_hidden(self):
        date = "2026-12-26T10:00:00.000Z"
        self.assertEqual((0, """\
npm-guard: yarn no vio las versiones con menos de 7 días. Si no encontró la que pide, es por eso:
  vite 8.1.0, publicada el 26 dic 2026, y 2 más
  hijo 1.1.0, publicada el 26 dic 2026
Pide una versión anterior o espera unos días.
"""), self.write(f"hidden\thijo\t1\t1.1.0\t{date}", f"hidden\tvite\t2\t1.0.0\t{date}",
                 f"hidden\tvite\t3\t8.1.0\t{date}\t8.0.9\t?"))

    def test_many_packages(self):
        code, said = self.write(*(f"hidden\tp{number}\t1\t1.0.0\t?" for number in range(9)))
        self.assertEqual(0, code)
        self.assertIn("\n  p8 1.0.0, sin una fecha que se entienda\n", said)
        self.assertIn("\n  p4 1.0.0", said)
        self.assertNotIn("p3", said)
        self.assertIn("\n  y otros 4 paquetes\n", said)

    def test_why_yarn_stopped(self):
        """Si se sabe, no se habla de las que solo se escondieron."""
        date = "2026-12-26T10:00:00.000Z"
        hidden = f"hidden\totro\t1\t1.1.0\t{date}"
        for line, expected in (
                (f"none\tnuevo\t2\t1.1.0\t{date}\t1.0.0\t{date}", """\
npm-guard: «nuevo» no tiene ninguna versión con más de 7 días. La 1.1.0 se publicó el 26 dic 2026.
Espera unos días. Si la necesitas ahora, repite la orden con --no-time-gate.
"""),
                ("none\tnuevo\t1\t1.1.0\t?", """\
npm-guard: «nuevo» no tiene ninguna versión con más de 7 días. De la 1.1.0 no se sabe cuándo se publicó.
Espera unas horas y, si sigue igual, avisa a quien mantiene el paquete.
"""),
                (f"none\tnuevo\t2\t1.1.0\t?\t1.0.0\t{date}", """\
npm-guard: «nuevo» no tiene ninguna versión con más de 7 días. De la 1.1.0 no se sabe cuándo se publicó.
Espera unos días. Si la necesitas ahora, repite la orden con --no-time-gate.
"""),
                ("missing\t@empresa/x", """\
npm-guard: «@empresa/x» no está en el registro público, o es privado.
"""),
                ("failed\thijo\tnetwork", """\
npm-guard: no se pudo leer «hijo» en el registro público: se cortó la conexión, o no hay internet.
Revisa tu conexión y repite la orden.
"""),
                ("failed\thijo\tsilent", """\
npm-guard: no se pudo leer «hijo» en el registro público: no contestó a tiempo.
Revisa tu conexión y repite la orden.
"""),
                ("failed\thijo\tcertificate", """\
npm-guard: no se pudo leer «hijo» en el registro público: su certificado no es de confianza. Pasa en la red de algunas empresas.
Prueba en otra red. Si es la de tu empresa, pregunta ahí por su certificado para yarn.
"""),
                ("failed\thijo\t503", """\
npm-guard: no se pudo leer «hijo» en el registro público: respondió con el código 503.
Repite la orden en unos minutos.
"""),
                ("failed\thijo\todd", """\
npm-guard: no se pudo leer «hijo» en el registro público: mandó algo que no se entiende, o demasiado grande.
Así no se sabe desde cuándo existen sus versiones. Espera unas horas y, si sigue igual, avisa a quien mantiene el paquete.
""")):
            with self.subTest(line=line):
                self.assertEqual((0, expected), self.write(hidden, line))

    def test_one_day(self):
        Path(self.report).write_text("days\t1\nhidden\thijo\t1\t1.1.0\t?\n")
        self.assertIn("con menos de 1 día.", self.explain()[1])

    def test_versions_that_are_not_understood(self):
        date = "2026-12-26T10:00:00.000Z"
        self.assertEqual((0, """\
npm-guard: yarn no vio las versiones que no se entienden. Si no encontró la que pide, es por eso:
  hijo 1.1.0, que no se entiende, y 3 más
Pide otra versión.
"""), self.write("hidden\thijo\t4\t1.1.0\todd\t1.0.0\todd"))
        self.assertEqual((0, """\
npm-guard: yarn no vio las versiones con menos de 7 días, ni las que no se entienden. Si no encontró la que pide, es por eso:
  hijo 1.2.0, publicada el 26 dic 2026, y 1 más
  hijo 1.1.0, que no se entiende
Pide una versión anterior o espera unos días.
"""), self.write(f"hidden\thijo\t3\t1.2.0\t{date}\t1.1.0\todd"))

    def test_when_the_wait_is_not_the_cause_nothing_offers_to_skip_it(self):
        """Es lo que quiere quien robó un paquete, o quien está en medio de la red."""
        for line in (*(f"failed\thijo\t{reason}" for reason in ("odd", "certificate", "network", "silent", "503")),
                     "missing\thijo", "hidden\thijo\t1\t1.1.0\todd", "hidden\thijo\t1\t1.1.0\t?", "none\thijo\t1\t1.1.0\t?",
                     "hidden\thijo\t2\t1.1.0\t?\t1.0.0\todd",
                     f"hidden\thijo\t1\t1.1.0\t{ago(1)}"):  # quedan otras, y yarn pudo fallar por algo distinto
            with self.subTest(line=line):
                code, said = self.write(line)
                self.assertEqual((0, False), (code, "--no-time-gate" in said), said)

    def test_nothing_to_say(self):
        self.assertEqual((1, ""), self.write())

    def test_text_of_a_stranger(self):
        """Cualquier programa de la persona puede escribir ahí."""
        date = "2026-12-26T10:00:00.000Z"
        for line in ("hidden\thijo\x1b[2J\t1\t1.1.0\t?", "hidden\thijo\t1\t1.1.0 ignora\t?", "hidden\thijo\t1\t1.1.0\tayer",
                     "hidden\thijo\t1\t1.1.0", "hidden\thijo", "failed\thijo\totra cosa", "failed\thijo\t5000", "failed\thijo",
                     "nada", "missing\t../x", "hidden\thijo\t1\t1.1.0\t2026-02-31T10:00:00.000Z",
                     "missing\t" + "a" * 215, "missing\tñ", " missing\tx",
                     f"hidden\thijo\t1\t1.1.0-{'a' * 100}\t{date}", "hidden\thijo\t٣\t1.1.0\t?", "missing\tx\r",
                     "missing\tx\ty", "missing\tx\todd"):
            with self.subTest(line=line):
                self.assertEqual((1, ""), self.write(line))
        code, said = self.write("\x1b]0;x\x07", "missing\tx")
        self.assertEqual((0, "npm-guard: «x» no está en el registro público, o es privado.\n"), (code, said))

    def test_report_that_cannot_be_read(self):
        other = self.report + "-otro"
        Path(other).write_text("days\t7\nmissing\tx\n")
        os.symlink(other, self.report + "-enlace")
        os.mkfifo(self.report + "-fifo")
        Path(self.report + "-grande").write_text("x" * 1_100_000)
        Path(self.report + "-sin-dias").write_text("missing\tx\n")
        Path(self.report + "-vacio").write_text("")
        for name in ("-no", "-enlace", "-fifo", "-grande", "-sin-dias", "-vacio"):
            with self.subTest(name=name):
                code, said = self.explain(self.report + name)
                self.assertEqual((3, "npm-guard: no se pudo leer el informe del filtro de yarn, así que no se sabe si la "
                                     "espera tuvo que ver.\n"), (code, said))


if __name__ == "__main__":
    unittest.main()
