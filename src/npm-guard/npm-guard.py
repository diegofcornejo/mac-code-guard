#!/usr/bin/env python3
"""npm-guard: revisa paquetes de npm antes de instalarlos o ejecutarlos.

Lo llama npm-guard.zsh desde las funciones npm, npx, pnpm, pnpx, pn, pnx, bun, bunx, yarn y yarnpkg:
    npm-guard.py <gestor> [opciones] -- <paquete>...
  --exec  el paquete se va a ejecutar (npx, dlx, bunx): si ya está instalado no se revisa, salvo que el proyecto diga que
          npx corra otra cosa
  --init  es un inicializador (npm create vite → create-vite)
  --min-age=N  la espera que se escribió en la orden, en las unidades del gestor
  --NOMBRE=VALOR  una opción de la orden que cambia una protección, de dónde se descarga o qué versión, como --registry,
          --tag o --ignore-scripts=false. Les gana a los archivos
  --folder=RUTA  la carpeta donde se va a instalar, si no es esta; / si es para toda la Mac
  --exact, --no-workspaces  esa carpeta es la del proyecto, o lo es la más cercana aunque sea parte de otro (npm)
  --report  solo muestra la revisión, sin preguntar (npm-guard revisar)
  --project  la orden instala lo que dice el proyecto de esa carpeta. Con --named, además de los paquetes nombrados
  --ignore-scripts, --ignore-pnpmfile  ya van en la orden; con --as-is, no se le pueden agregar
  --trust  solo pregunta si confía en el proyecto, sin instalar (npm-guard confiar)
  --words  (yarn) lo que sigue a -- es todo lo que se escribió después de yarn: qué hace esa orden depende de cuál corre. Lo que
          npm-guard.zsh necesita después sale por la salida normal: una línea para yarn_after.py, y otra, que empieza con
          «filter», para abrir el filtro de yarn 1. Lo que lee la persona, por la de errores
  --by=corepack, --by=corepack@VERSIÓN  el gestor lo abre corepack, y en qué versión si se escribió una. Con «corepack» en el
          lugar del gestor, la orden es `corepack up`: es el que pide el proyecto
Con `npm-guard.py --allowed <archivo>` imprime los paquetes que permite ese .npmrc, uno por línea. Y con
`npm-guard.py --setup <gestor>`, la espera que puso la persona y, en otras líneas, lo que la cambia en esta carpeta. De yarn, la
primera dice también cuál es y qué hace con los scripts.

Los proyectos en que la persona confió:
    npm-guard.py npm --projects [--json]  los muestra (npm-guard proyectos). Con --json, para la ventana:
        {"projects": [{"path": "…", "at": 1766700000, "gone": true|false|null}], "error": null}
        `gone` es si la carpeta ya no está, y null si no se sabe: lo que macOS protege no se mira
    npm-guard.py npm --forget [carpeta]  quita ese y ningún otro, o el más cercano hacia arriba (npm-guard olvidar)
Salen con 1 si la lista no se pudo leer, o si no se quitó nada.

Revisa, por cada paquete: que exista, malware conocido (base OSV, entradas MAL-), versiones
con vulnerabilidades, antigüedad de la versión y del paquete, descargas, scripts de
instalación, si está obsoleto, si cambió quién publica o se perdió la procedencia
verificada, y si el nombre imita a un paquete popular. Del malware dice qué cuenta el reporte y dónde leerlo. La versión es la
que se instalaría con la espera que vale en esa carpeta. Avisa si el proyecto o una variable cambian la espera, el registro o
la regla de los scripts (in_force.py).

De un proyecto dice qué código corre, qué protecciones cambia (project.py) y si alguno de sus paquetes es malware
conocido. Pregunta la primera vez, y cuando cambia algo de eso.

Salida: 0 = seguir con la instalación, 1 = cancelar, 10 = seguir sin correr código del proyecto. Con --go-on-32, seguir es 32,
porque con 0 sale también un programa vacío. Con --words, seguir es 32 o más (yarn_plan.py), y 2 es que la orden no se
entiende. Si hay algo grave pide confirmación; sin terminal interactiva (por ejemplo, un agente) bloquea lo grave y los
proyectos que nadie aprobó, y deja pasar los avisos.
Que un paquete no se pueda revisar es grave si depende de quien lo publica, y un aviso si depende de la red.
Con --report sale con 2 si hay algo grave. Solo usa la biblioteca estándar de Python.

Todo lo que llega de la red lo escribió otra persona, quizás para engañar: se limita cuánto se
recibe, y cada texto pasa por `short` o `visible` antes de mostrarse.
"""
import calendar
import contextlib
import gzip
import http.client
import itertools
import json
import os
import queue
import re
import shlex
import shutil
import signal
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

from answers import ASKS, answer_of, checked, keep_answers, names_in, read_answers  # noqa: E402
from in_force import OTHER, PER_DAY, Document, InForce, Problem, allowed_entries, in_days, parse, read_file  # noqa: E402
from lockfiles import INSTALLED, LOCKS, installed, program_names  # noqa: E402
from names import NAMES  # noqa: E402
from project import NO_WAIT, Project, programs_in, shadows, with_packages  # noqa: E402
from seals import (  # noqa: E402
    ALREADY, ALWAYS, IGNORE_PNPMFILE, IGNORE_SCRIPTS, MAX_SHOWN, SKIP_BUILD, SKIP_BUILDS, Fact, digest, seal_of, some,
)
from specs import ANY, MAX_VERSION, is_pre, lowest, satisfies, understand, vkey, without_typed_password  # noqa: E402
from store import StoreError  # noqa: E402
from tasks import DANGEROUS  # noqa: E402
from trusted import follow, identity, open_trusted, same_path  # noqa: E402
from workspaces import ALONE, BUNDLES, EXACT, members, read_manifest, upwards, usual_manager  # noqa: E402

NO_AGE_OPTION = {"pnpm": "--config.minimumReleaseAge=0", "bun": "--minimum-release-age=0", "yarn": "--no-time-gate"}
WAIT_SEAL = seal_of("wait", "yarn")  # sin el motivo: que yarn no espera se acepta una vez
NEW_PACKAGE_DAYS = 30
LOW_DOWNLOADS = 1000      # por semana
POPULAR_SAFE_DOWNLOADS = 100_000
REGISTRY = "https://registry.npmjs.org/"

SHORT = "application/vnd.npm.install-v1+json"  # el documento corto de un paquete: sin las fechas ni quién publica

# Lo más que se acepta de una respuesta, ya descomprimida. El 2026-12-23 el documento de renovate ocupaba 78 MB, el de
# @prisma/client 69, el de prisma 44, el de vite 39 y el de next 32.
MAX_ANSWER = 200_000_000
MAX_SMALL = 10_000_000    # hasta aquí se leen varias a la vez; los documentos más grandes, de a uno
MAX_PIECE = 4_000_000     # lo que se convierte de una vez: un dato de una versión, o una versión entera
MAX_VERSIONS = 100_000    # los paquetes con más versiones tienen algunas decenas de miles
MAX_READING = 20          # segundos para leer un documento que ya llegó; el de renovate toma cerca de uno
MAX_VALUES = 500_000      # 10 MB de listas vacías ocuparían más de 200 MB
BATCH = 500               # paquetes por pregunta a OSV
MAX_PAGES = 5             # de la respuesta de un paquete
MAX_ASKING = 60           # segundos para preguntar por todos los de un proyecto
MAX_TELLING = 5           # segundos para pedir lo que cuentan los reportes que se muestran, entre todos
MAX_REPORT = 1_000_000    # de un reporte. Casi todos ocupan unos pocos KB
MAX_LINKS = 2             # direcciones de reportes, por paquete de un proyecto
MAX_WEAK = 5              # paquetes de un proyecto con vulnerabilidades que no son malware
MAX_NAMING = 10           # segundos para preguntar qué piden los paquetes que la persona deja correr scripts
MAX_LATEST = 3            # segundos para los que están en names.py: casi todo ya se sabe
MAX_LOOKING = 60          # segundos para leer los archivos de un proyecto. Al pasar, macOS termina este programa (142)
MAX_UNLISTED = 20         # los que pide un proyecto y no están en su lista
WITHOUT_CODE = 10         # con este código, npm-guard.zsh agrega las opciones que frenan el código del proyecto
# La función de zsh de la 1.1.0 sigue en las Terminales que ya estaban abiertas, y con 32 cancela: la nueva dice que lo entiende
GO_ON, KNOWS_32 = 32, "--go-on-32"
YES = ("s", "si", "sí", "y", "yes")
MONTHS = "ene feb mar abr may jun jul ago sept oct nov dic".split()

# Nombres populares que suelen imitarse (typosquatting)
POPULAR = """react react-dom next express lodash axios chalk commander debug moment dayjs typescript
webpack vite eslint prettier jest vitest mocha chai sequelize pg mysql2 mongoose redis ioredis dotenv
cors body-parser jsonwebtoken bcrypt bcryptjs uuid nanoid zod yup joi ajv tailwindcss postcss
autoprefixer sass esbuild rollup nodemon ts-node tsx concurrently cross-env rimraf glob minimist
yargs inquirer ora node-fetch got request ws socket.io socket.io-client puppeteer playwright cheerio
jsdom sharp multer aws-sdk firebase stripe openai discord.js electron react-router react-router-dom
redux zustand swr vue nuxt svelte jquery bootstrap daisyui classnames clsx date-fns luxon underscore
ramda rxjs immer styled-components framer-motion three d3 chart.js recharts nodemailer winston pino
morgan helmet passport prisma typeorm knex sqlite3 better-sqlite3 mongodb graphql husky lint-staged
semver fs-extra colors async bluebird qs cookie-parser express-session mime formidable xlsx pdfkit
marked highlight.js sanitize-html dompurify validator crypto-js web3 ethers hardhat solc bitcoinjs-lib
tronweb bs58 tweetnacl elliptic secp256k1 keccak node-gyp nan prebuild-install core-js tslib
@types/node @babel/core @anthropic-ai/sdk @aws-sdk/client-s3 @prisma/client @tanstack/react-query
@reduxjs/toolkit @solana/web3.js @emotion/react @apollo/client""".split()

INSTALL_SCRIPTS = ("preinstall", "install", "postinstall")
TTY = sys.stderr.isatty()


def c(code, s):
    return f"\033[{code}m{s}\033[0m" if TTY else s


RED, YEL, GRN, DIM, BOLD = (lambda s: c("31;1", s)), (lambda s: c("33", s)), (lambda s: c("32", s)), (lambda s: c("2", s)), (lambda s: c("1", s))


def out(s=""):
    print(s, file=sys.stderr)


IS_MARK = re.compile("HANGUL (JUNG|JONG)SEONG ")  # las partes de una letra coreana que van después de la primera
IS_BLANK = re.compile(r" (BLANK|FILLER|NULL NOTEHEAD)\b")  # como U+2800: ocupan un lugar y no dibujan nada


def visible(text):
    """Sin nada que mueva el cursor, borre lo anterior, tache otra letra o no se vea. Los acentos se quedan."""
    found = []
    for letter in text:
        name = "" if letter.isascii() else unicodedata.name(letter, "")
        if unicodedata.category(letter)[0] == "M" or IS_MARK.match(name):
            whole = unicodedata.normalize("NFC", found[-1] + letter) if found else ""
            if len(whole) == 1:  # una e y su acento son una é
                found[-1] = whole
                continue
            letter = "?"
        found.append(letter if letter.isprintable() and not IS_BLANK.search(name) else "?")
    return "".join(found)


def short(value, limit=140):
    """Un dato ajeno, en una sola línea y con un largo máximo."""
    text = " ".join(value[:4 * limit].split()) if isinstance(value, str) else "?"
    return visible(text[:limit] + ("…" if len(text) > limit else ""))


def clip(text, limit=160):
    """Como `short`, y dice cuánto falta."""
    text = " ".join(text.split())
    return visible(text[:limit]) + (f"… (faltan {len(text) - limit} letras)" if len(text) > limit else "")


class NotFound(Exception):
    pass


class TooBig(Exception):
    """Más de lo que se acepta: bytes, versiones o tiempo para leerlo."""


NETWORK_ERRORS = (OSError, EOFError, http.client.HTTPException, zlib.error)  # OSError incluye los de urllib y el tiempo


reading = threading.Lock()  # para que haya un solo documento grande en la memoria


def next_of(answers, seconds=float("inf")):
    """La próxima respuesta, o TimeoutError si tarda más de `seconds`. Espera de a ratos: Python no ve una señal que llega justo
    antes de esperar, y ese Ctrl-C se perdería hasta que llegara algo.

    `get_nowait` no sobra: en Python 3.9, `get` puede no terminar nunca si el tiempo se acaba apenas empieza, salvo que la cola
    ya se haya visto vacía."""
    deadline = time.monotonic() + seconds
    while True:
        with contextlib.suppress(queue.Empty):
            return answers.get_nowait()
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        with contextlib.suppress(queue.Empty):
            return answers.get(timeout=min(0.5, left))


def within(seconds, work):
    """Lo que devuelve `work`, o TimeoutError si tarda más. El límite de urllib es para cada lectura, y no para todas.

    El trabajo que no terminó se abandona: su hilo es daemon, así que no detiene la salida del programa.
    """
    answers = queue.SimpleQueue()

    def run():
        try:
            answers.put((work(), None))
        except Exception as e:  # noqa: BLE001
            answers.put((None, e))

    threading.Thread(target=run, name="npm-guard", daemon=True).start()
    result, error = next_of(answers, seconds)
    if error:
        raise error
    return result


def download(url, body, timeout, limit, accept="*/*"):
    """Los bytes de una respuesta, ya descomprimidos. `timeout` es para toda la respuesta."""
    headers = {"Accept-Encoding": "gzip", "User-Agent": "npm-guard", "Accept": accept}
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    request = urllib.request.Request(url, data=body, headers=headers)
    deadline = time.monotonic() + timeout

    def read():
        raw = bytearray()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as r:
                stream = gzip.GzipFile(fileobj=r) if r.headers.get("Content-Encoding") == "gzip" else r
                while time.monotonic() < deadline:  # si ya se abandonó, que no siga ocupando memoria
                    piece = stream.read(65536)
                    if not piece:
                        if r.length:  # http.client no avisa que faltó una parte
                            raise EOFError()
                        return raw
                    raw += piece
                    if len(raw) > limit:
                        raw.clear()  # el error guarda las variables de esta función
                        raise TooBig()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound() from e
            raise
        raise TimeoutError()

    return within(timeout, read)


# Convertir un número de millones de cifras tardaría horas
DECODER = json.JSONDecoder(parse_int=lambda digits: int(digits) if len(digits) < 19 else 0)


def fetch(url, body=None, timeout=20, limit=None):
    """Una respuesta en JSON, de las que son chicas."""
    raw = download(url, body, timeout, limit or MAX_SMALL)
    if sum(map(raw.count, (b",", b"[", b"{"))) > MAX_VALUES:
        raise TooBig()
    return DECODER.decode(raw.decode("utf-8"))


def fetch_package(name, use):
    """Lo que devuelve `use` con los bytes del documento de un paquete. Los grandes se bajan y se leen de a uno."""
    url = REGISTRY + urllib.parse.quote(name, safe="@")
    try:
        raw = download(url, None, 40, MAX_SMALL)
    except TooBig:
        raw = None
    with reading:
        return use(download(url, None, 40, MAX_ANSWER) if raw is None else raw)


# ---------- el documento de un paquete ----------
class Reader:
    """Lee un JSON por partes. Entero ocuparía en la memoria hasta ocho veces su tamaño."""

    SPACE = re.compile(rb"[ \t\r\n]*")
    MARK = re.compile(rb'["\[\]{}]')
    MARK_IN_TEXT = re.compile(rb'["\\]')
    FIRST_PIECE = 4096

    def __init__(self, raw):
        self.raw, self.at = raw, 0
        self.deadline = time.monotonic() + MAX_READING

    def peek(self):
        self.at = self.SPACE.match(self.raw, self.at).end()
        return bytes(self.raw[self.at:self.at + 1])

    def take(self, expected):
        sign = self.peek()
        if not sign or sign not in expected:
            raise ValueError("no es JSON")
        self.at += 1
        return sign

    def value(self):
        """El valor que sigue, entero."""
        self.peek()
        size = self.FIRST_PIECE
        while True:
            # En latin-1 cada byte es una letra: donde termina el valor en el texto, termina en los bytes
            text = self.raw[self.at:self.at + size].decode("latin-1")
            is_cut = self.at + size < len(self.raw)
            try:
                value, end = DECODER.raw_decode(text)
            except ValueError:
                if not is_cut:
                    raise
            else:
                if end < len(text) - 2 or not is_cut:  # si no, puede ser un número a medias, como «1.5e-»
                    start, self.at = self.at, self.at + end
                    if not text[:end].isascii():
                        value = None  # para no tener los dos a la vez
                        value = DECODER.decode(self.raw[start:self.at].decode("utf-8"))
                    return value
            if size >= MAX_PIECE:
                raise TooBig()
            size = min(8 * size, MAX_PIECE)

    def skip(self):
        """Pasa el valor que sigue, sin guardarlo. Puede tener cualquier tamaño: no se usa, así que no importa."""
        try:
            self.value()
            return
        except (TooBig, RecursionError):
            if self.peek() not in (b'"', b"[", b"{"):
                raise
        depth, in_text = 0, False
        while True:
            mark = (self.MARK_IN_TEXT if in_text else self.MARK).search(self.raw, self.at)
            if not mark:
                raise ValueError("no es JSON")
            self.at = mark.end()
            if mark[0] == b"\\":
                self.at += 1
            elif mark[0] == b'"':
                in_text = not in_text
            else:
                depth += 1 if mark[0] in (b"[", b"{") else -1
            if not depth and not in_text:
                return
            self.check_time()

    def members(self):
        """Las claves de un objeto. Hay que leer o pasar el valor de cada una antes de pedir la siguiente."""
        count = 0
        sign = self.take(b"{")
        if self.peek() == b"}":
            sign = self.take(b"}")
        while sign != b"}":
            count += 1
            if count > MAX_VERSIONS:
                raise TooBig()
            self.check_time()
            key = self.value()
            if not isinstance(key, str):
                raise ValueError("no es JSON")
            self.take(b":")
            yield key
            sign = self.take(b",}")

    def check_time(self):
        if time.monotonic() > self.deadline:
            raise TooBig()


class Package:
    """El documento de un paquete. Anota dónde está cada versión, y solo convierte las que se piden."""

    def __init__(self, raw, tag):
        """`tag` es la etiqueta que se pidió. De las demás solo se guarda «latest»."""
        self.reader = reader = Reader(raw)
        self.places, self.times, self.tags = {}, {}, {}
        for key in reader.members():
            if key == "versions":
                for version in reader.members():
                    if is_plain(version):
                        reader.peek()
                        self.places[version] = reader.at
                    reader.skip()
            elif key == "time":
                for version in reader.members():
                    if is_plain(version):
                        value = reader.value()
                        self.times[version] = value[:19] if isinstance(value, str) else None  # «unpublished» no es texto
                    else:
                        reader.skip()
            elif key == "dist-tags":
                for name in reader.members():
                    if name in (tag, "latest"):
                        self.tags[name] = reader.value()
                    else:
                        reader.skip()
            else:
                reader.skip()

    def version(self, version):
        """Lo que mira `review` de una versión."""
        self.reader.at = self.places[version]
        kept = {}
        for key in self.reader.members():
            if key in NEEDED:
                kept[key] = NEEDED[key](self.reader.value())
            else:
                self.reader.skip()
        return kept


def names_asked(raw):
    """Los nombres que pide un paquete, en cualquiera de sus versiones. None si no tiene ninguna. `raw` son los bytes de su documento."""
    reader, found = Reader(raw), None
    for key in reader.members():
        if key != "versions":
            reader.skip()
            continue
        for _ in reader.members():
            found = {*(found or ()), *names_in(reader.value())}
    return found


def is_plain(text):
    """Si puede ser una versión. Una que no lo es no se puede instalar, y así no ocupa lugar."""
    return len(text) <= MAX_VERSION and text.isascii()


def brief(value):
    """Un texto, hasta donde lo mira `short`. De lo demás, solo si hay algo."""
    return value[:600] if isinstance(value, str) else bool(value)


def only(*names):
    return lambda value: {name: brief(value[name]) for name in names if name in value} if isinstance(value, dict) else brief(value)


def names_of(people):
    """Quiénes mantienen el paquete. Tomar por «nadie» algo que no se entiende apagaría el aviso de que cambió quién publica."""
    if not isinstance(people, (list, type(None))):
        raise ValueError("maintainers no es una lista")
    return {brief(one.get("name")) for one in people or [] if isinstance(one, dict)}


def keys(value):
    """Los nombres de una tabla. Un «bin» puede ser también un texto."""
    return [one for one in value if isinstance(one, str)] if isinstance(value, (dict, list)) else brief(value)


NEEDED = {
    "description": brief, "deprecated": brief, "gypfile": bool, "repository": bool, "scripts": only(*INSTALL_SCRIPTS),
    "_npmUser": only("name"), "dist": only("attestations"),
    "maintainers": names_of, "_hasShrinkwrap": bool, **dict.fromkeys(("bin", *ASKS, *BUNDLES), keys),
}


# ---------- fechas ----------
def parse_time(s):
    if not isinstance(s, str):
        return None
    try:
        return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def days_ago(t):
    return (time.time() - t) / 86400


def date_of(day):
    return f"{day.tm_mday} {MONTHS[day.tm_mon - 1]} {day.tm_year}"


# ---------- especificación del paquete ----------
EXTERNAL = re.compile(r"^(git\+|git:|github:|gitlab:|bitbucket:|gist:|https?:|file:|\.|/|~/)")


def parse_spec(spec, init=False):
    s = spec.strip()
    m = re.match(r"^(@?[^@]+)@npm:(.+)$", s)              # alias: nombre@npm:real@versión
    if m:
        s = m.group(2)
    if EXTERNAL.match(s) or s.endswith((".tgz", ".tar.gz", ".tar")):
        return ("external", s, None)
    if not s.startswith("@") and "/" in s:
        return ("external", s, None)                        # usuario/repo de GitHub
    i = s.find("@", 1) if s.startswith("@") else s.find("@")
    name, ver = (s[:i], s[i + 1:]) if i > 0 else (s, "")
    if "/" in ver or ":" in name + ver:                     # @a/b@usuario/repo: el nombre no dice de dónde viene
        return ("external", s, None)
    if init:                                                # npm create x → create-x
        if name.startswith("@") and "/" not in name:
            name = name + "/create"
        elif name.startswith("@"):
            scope, base = name.split("/", 1)
            name = f"{scope}/create-{base}"
        else:
            name = "create-" + name
    return ("registry", name, ver)                          # sin versión escrita, ver es ""


def installed_locally(name):
    """npx y bunx usan la copia instalada si existe y no se escribió una versión: no hay descarga que revisar."""
    d = os.getcwd()
    while True:
        if os.path.isfile(os.path.join(d, "node_modules", name, "package.json")):
            return True
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    node = shutil.which("node")
    if node:
        g = os.path.join(os.path.dirname(os.path.realpath(node)), "..", "lib", "node_modules", name, "package.json")
        if os.path.isfile(g):
            return True
    return False


def own_program(texts, name, in_force):
    """El programa de este proyecto que npx correría en vez de descargar ese paquete. "" si no hay, y None si es el de un
    paquete instalado. `texts` son los nombres con los que lo busca."""
    for folder in dict.fromkeys([*in_force.place.folders, in_force.folder]):
        try:
            document = read_manifest(folder)
            brought = {*programs_in(folder, document)}
        except Problem:
            return "package.json, que no se entiende"
        programs = document.get("bin")
        written = programs if isinstance(programs, dict) else ()  # tal cual: no se sabe si bun los lee como npm
        if {*texts, name} & {*written, *brought}:
            return "package.json"
    for folder, text in itertools.product(upwards(in_force.folder), texts):
        path = os.path.join(folder, "node_modules/.bin", text)
        if os.path.lexists(path):
            place = re.match(r"(.*/node_modules/(?:@[^/]+/)?[^/@.][^/]*)/", os.path.realpath(path))
            is_installed = place and os.path.isfile(os.path.join(place[1], "package.json")) or installed_locally(name)
            return None if is_installed and text == name else "node_modules/.bin"
    return None if name in texts and installed_locally(name) else ""


def own_package(name, in_force):
    """Dónde hay un paquete con ese nombre en este proyecto, por su package.json o por la lista de npm: «npm create» y npx pueden
    correr ese y no descargar otro. "" si no hay."""
    file = os.path.join(in_force.folder, "package.json")
    try:
        for root in in_force.place.folders:
            for folder in with_packages([root, *members(in_force.part, root)]):
                file = os.path.join(folder, "package.json")
                if read_manifest(folder).get("name") == name:
                    return "package.json" if folder == root else short(os.path.relpath(folder, in_force.folder), 200)
            file = os.path.join(root, INSTALLED)
            listed = installed(root)
            if name in listed:
                return short(os.path.relpath(os.path.join(root, listed[name]), in_force.folder), 200)
    except (Problem, OSError):  # puede ser cualquiera
        return short(os.path.relpath(file, in_force.folder), 200) + ", que no se entiende"
    return ""


def lev(a, b):
    if abs(len(a) - len(b)) > 2:
        return 9
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# ---------- revisión de un paquete ----------
def check(manager, name, ver, in_force):
    r = {"name": name, "ver": None, "red": [], "yellow": [], "notes": [], "malware": False}
    ver = ver or in_force.tag()
    chosen = None
    registry = in_force.registry(name)
    min_age = in_force.wait(name)
    if min_age and not in_force.waits_for(ver):
        min_age = 0
        r["yellow"].append(f"{manager} no espera cuando se pide una etiqueta como «{short(ver, 80)}»: instala la versión que "
                           "tenga, aunque sea de hoy")
    try:
        chosen = fetch_package(name, lambda raw: choose(r, manager, Package(raw, ver), ver, min_age, in_force.is_strict()))
    except NotFound:
        if not registry:
            r["red"].append("no existe en el registro de npm. ¿Escribiste bien el nombre?")
            return r
        whose = "no se sabe de cuál vendría" if registry.why else f"vendría de {short(registry.host, 80)}"
        r["yellow"].append(f"no está en el registro público de npm, y {whose}: no se pudo revisar")
    except TooBig:
        r["red"].append("su documento en el registro de npm es demasiado grande para un paquete normal: no se pudo revisar")
    except NETWORK_ERRORS as e:
        r["yellow"].append(f"no se pudo consultar el registro de npm ({type(e).__name__}); no está revisado")
    except Exception as e:  # noqa: BLE001
        r["red"].append(wrong_shape(e))
    # Aunque el documento no se pueda leer: si no, bastaría con rellenarlo para esconder un malware conocido
    look_for_malware(r, name, r["ver"] or (re.sub(r"^v|\+.*", "", ver) if vkey(ver) else None))
    if registry and registry.is_usual and registry.host == OTHER:
        r["notes"].append(f"no se entiende qué registro pone {registry.shown}: puede ser otro, y se revisó el del registro "
                          "público de npm")
    elif registry and registry.is_usual:
        r["notes"].append(f"{registry.shown} usa otro registro: vendría de {short(registry.host, 80)}, y se revisó el "
                          "del registro público de npm")
    elif registry and registry.why:
        r["yellow"].append(f"no se sabe de qué registro vendría este paquete: {clip(registry.why)}. Se revisó el del registro "
                           "público de npm")
    elif registry:
        r["yellow"].append(f"{registry.shown} cambia el registro: este paquete vendría de {short(registry.host, 80)}, "
                           "y se revisó el del registro público de npm")
    if chosen:
        try:
            review_package(r, name, chosen["created"])
            if r["ver"]:
                review_version(r, manager, name, in_force, **chosen["version"])
        except Exception as e:  # noqa: BLE001  (lo que ya se encontró no se pierde)
            r["red"].append(wrong_shape(e))
    return r


def wrong_shape(error):
    return f"los datos de este paquete no tienen la forma esperada ({type(error).__name__}): no se pudo revisar completo"


def choose(r, manager, package, ver, min_age, is_strict):
    """Deja en r["ver"] la versión que se instalaría, si se sabe, y devuelve lo que hace falta para revisar el paquete.
    None si ninguna sirve. Sin `is_strict`, el gestor instala aunque ninguna cumpla la espera."""
    versions, times, tags = package.places, package.times, package.tags
    created = parse_time(times.get("created"))
    cutoff = time.time() - min_age * 86400

    def old_enough(v):
        t = parse_time(times.get(v))
        return not min_age or bool(t) and t <= cutoff

    exact = bool(vkey(ver)) and ver in versions
    if ver in tags:
        target = tags[ver]
        cands = [v for v in versions if vkey(v) and vkey(v) <= vkey(target) and (is_pre(target) or not is_pre(v))]
    elif exact:
        cands = [ver]
    elif satisfies("0.0.0", ver) is None:
        r["yellow"].append(f"no se entiende el rango \"{short(ver, 80)}\", así que no se sabe qué versión se instalaría, "
                           "y no se revisó")
        return {"created": created}
    else:
        cands = [v for v in versions if satisfies(v, ver)]
    if not cands:
        r["red"].append(f"no hay ninguna versión que coincida con \"{short(ver, 80)}\"")
        return None
    newest = max(cands, key=vkey)  # sin ordenarlas: las claves de todas a la vez ocuparían cientos de MB
    eligible = [v for v in cands if old_enough(v)]
    if exact:
        v = ver
        if not old_enough(v):
            age = days_ago(parse_time(times.get(v)) or time.time())
            r["yellow"].append(f"la versión {v} se publicó hace {age:.0f} día(s): " + (
                f"con la espera de {in_days(min_age)}, {manager} la rechazaría (si de verdad la necesitas: "
                f"{NO_AGE_OPTION.get(manager, '--min-release-age=0')})" if is_strict else
                f"no cumple la espera de {in_days(min_age)}, y {manager} la instalaría igual"))
    elif eligible:
        v = max(eligible, key=vkey)
        if v != newest:
            age = days_ago(parse_time(times.get(newest)) or time.time())
            r["notes"].append(f"la más reciente ({short(newest, 80)}) tiene {age:.0f} día(s): con la espera de "
                              f"{in_days(min_age)} se instalaría {v}")
    else:
        v = newest
        r["yellow"].append(f"todas las versiones que pediste tienen menos de {in_days(min_age)}" + (
            f": con esa espera, {manager} no instalaría ninguna" if is_strict else
            f", y {manager} instalaría una igual. Se revisó la más nueva"))
    r["ver"] = v  # antes de leer sus datos, que pueden no entenderse

    ordered = sorted((x for x in versions if vkey(x) and not is_pre(x) and parse_time(times.get(x))), key=lambda x: parse_time(times[x]))
    before = ordered[ordered.index(v) - 1] if v in ordered and ordered.index(v) > 0 else None
    return {"created": created, "version": {
        "meta": package.version(v), "previous": package.version(before) if before else None,
        "published": parse_time(times.get(v)),
    }}


def look_for_malware(r, name, version):
    """Malware y vulnerabilidades (OSV incluye la base de paquetes maliciosos de OpenSSF).

    Siempre se pregunta por el nombre, y también por la versión si se sabe cuál es.
    """
    package = {"name": name, "ecosystem": "npm"}
    hits, found, error = None, [], None  # hits: lo que se sabe de esa versión, o None si no se sabe nada
    try:
        answer = known_vulns({"version": version, "package": package}) if version else None
        found = [x for x in answer or [] if is_malware(x)]
        hits = answer
    except Exception as e:  # noqa: BLE001
        error = e
    try:
        named = [x for x in known_vulns({"package": package}) if is_malware(x)]
    except Exception as e:  # noqa: BLE001
        named, error = [], e
    r["malware"] = bool(found or named and hits is None)  # antes de usar el texto de los reportes
    for x in found[:3]:
        r["red"].append([f"MALWARE conocido ({vuln_id(x)}): {about(x)}", *lines_below(x)])
    vulns = [x for x in hits or [] if not is_malware(x)]
    if vulns:
        numbers = ", ".join(vuln_id(x) for x in vulns[:4])
        link = next(filter(None, (report_link(x.get("id")) for x in vulns[:4])), "")
        r["yellow"].append(f"{len(vulns)} vulnerabilidad(es) conocida(s) en {version}: {numbers}" + (link and f". {link}"))
    if named and hits is None:
        # Aunque la entrada nombre versiones: muchos paquetes que son solo malware las tienen todas anotadas
        for x in named[:3]:
            r["red"].append([f"MALWARE conocido en este paquete ({vuln_id(x)}): {about(x)}", *lines_below(x)])
        r["red"].append("no se pudo comprobar si la versión que se instalaría es una de las que tienen malware")
    elif named and not found:
        r["yellow"].append("este paquete tuvo versiones maliciosas (" + ", ".join(vuln_id(x) for x in named[:3])
                           + "); la que se instalaría no figura")
    if error:
        r["yellow"].append(f"no se pudo consultar la base de malware OSV ({type(error).__name__})")


def review_package(r, name, created):
    """Lo que es igual en todas las versiones."""
    if created and days_ago(created) < NEW_PACKAGE_DAYS:
        r["yellow"].append(f"paquete nuevo: existe hace solo {days_ago(created):.0f} día(s)")

    downloads = None
    try:
        downloads = fetch("https://api.npmjs.org/downloads/point/last-week/" + urllib.parse.quote(name, safe="@/"), timeout=10)["downloads"]
    except Exception:  # noqa: BLE001
        pass
    if type(downloads) is not int:
        downloads = None
        r["notes"].append("no se pudo ver cuántas descargas tiene")
    elif downloads < LOW_DOWNLOADS:
        r["yellow"].append(f"poco usado: {downloads} descargas la última semana")
    else:
        r["notes"].append(f"{downloads:,} descargas/semana".replace(",", "."))

    # Nombre parecido a uno popular
    if name not in POPULAR and (downloads is None or downloads < POPULAR_SAFE_DOWNLOADS):
        for p in POPULAR:
            dmax = 1 if len(p) < 8 else 2
            if lev(name, p) <= dmax or name.replace("-", "") == p.replace("-", "") or name in (p + "js", p + ".js", p + "-js"):
                r["yellow"].append(f"el nombre se parece a \"{p}\", un paquete muy popular. ¿Era ese?")
                break


def review_version(r, manager, name, in_force, meta, previous, published):
    version = r["ver"]
    r["needs"] = [one for group in ASKS if isinstance(meta.get(group), list) for one in meta[group]]
    r["programs"] = program_names(meta.get("bin"), name)

    # npm reemplaza los paquetes maliciosos que retira por un marcador vacío "x.y.z-security"
    if version.endswith("-security") or "security holding package" in str(meta.get("description", "")).lower():
        r["red"].append("npm retiró este paquete por contener código malicioso; lo que queda es un marcador vacío")
        r["malware"] = True
    if published:
        r["notes"].append(f"publicada hace {days_ago(published):.0f} días")

    # Scripts de instalación (la vía principal de ataque)
    scripts = dict(meta.get("scripts") or {})
    if not scripts and meta.get("gypfile"):
        scripts = {"install": "node-gyp rebuild (compila código nativo)"}
    if scripts:
        lines = "; ".join(f"{k}: {short(s, 100)}" for k, s in scripts.items())
        if name in in_force.known():
            r["notes"].append(f"tiene scripts de instalación y está en tu lista de permitidos ({lines})")
        else:
            stopped = f" npm la bloqueará hasta que la apruebes (npm-guard permitir {name})"
            if in_force.holds_scripts:
                can_allow = in_force.run.command != "create" and not in_force.skips_scripts
                stopped = " yarn no lo va a correr." + f" Para permitirlo: npm-guard permitir {name}" * can_allow
            elif in_force.part == "yarn":
                meta_of = f'"dependenciesMeta": {{{json.dumps(name)}: {{"built": true}}}}'
                stopped = " yarn no lo va a correr." + (
                    "" if in_force.run.command in ("dlx", "create") else  # ahí no hay un proyecto
                    f" Para permitirlo, agrega esto al package.json de la raíz del proyecto: {meta_of}")
            r["yellow"].append(f"ejecuta código al instalarse: {lines}."
                               f"{stopped if in_force.stops_scripts(name) else ''}")

    if meta.get("deprecated"):
        r["yellow"].append("obsoleto: " + short(meta["deprecated"]))

    # ¿Cambió quién publica o se perdió la procedencia verificada? (señales de cuenta robada)
    verified = (meta.get("dist") or {}).get("attestations")
    if previous:
        publisher = (meta.get("_npmUser") or {}).get("name")
        maintainers = previous.get("maintainers")
        trusted = verified or publisher in ("GitHub Actions", "GitLab CI")
        if publisher and maintainers and publisher not in maintainers and not trusted:
            r["yellow"].append(f"{version} la publicó una cuenta ({short(publisher, 60)}) que no mantenía la versión anterior")
        if (previous.get("dist") or {}).get("attestations") and not verified:
            r["yellow"].append("la versión anterior tenía procedencia verificada y esta no (señal típica de cuenta robada)")
    if verified:
        r["notes"].append("procedencia verificada")
    if not meta.get("repository"):
        r["notes"].append("sin repositorio de código declarado")
    if manager in ("npm", "npx"):
        if any(map(meta.get, BUNDLES)):
            r["notes"].append("trae otros paquetes adentro, sin revisar, y npm corre su código sin pedirte permiso")
        if meta.get("_hasShrinkwrap"):
            r["notes"].append("trae su propia lista de paquetes, que no se revisó")


def in_parallel(work, items, at_once=4):
    """Lo que devuelve `work` con cada uno, o su error, de a cuatro a la vez. Los hilos son daemon: con Ctrl-C nadie espera
    lo que estén bajando."""
    pending, done = queue.SimpleQueue(), queue.SimpleQueue()
    for numbered in enumerate(items):
        pending.put(numbered)

    def run():
        with contextlib.suppress(queue.Empty):
            while True:
                number, item = pending.get_nowait()
                try:
                    done.put((number, work(item)))
                except Exception as e:  # noqa: BLE001  (sin respuesta, quien espera no terminaría nunca)
                    done.put((number, e))

    for _ in range(min(at_once, len(items))):
        threading.Thread(target=run, daemon=True).start()
    results = dict(next_of(done) for _ in items)
    return [results[number] for number in range(len(items))]


def check_all(manager, targets, in_force):
    results = in_parallel(lambda target: check(manager, *target, in_force), targets)
    return [{"name": name, "ver": None, "red": [wrong_shape(result)], "yellow": [], "notes": []}
            if isinstance(result, Exception) else result for (name, _), result in zip(targets, results)]


# Títulos de avisos de malware de GitHub: "Malicious code in x", "x is malware", "Embedded Malicious
# Code in x". No basta con "malicious": muchas vulnerabilidades normales hablan de "malicious input".
MALWARE_SUMMARY = re.compile(r"^(malicious (code|package|version)s? in\b|embedded malicious code\b)|\b(is|contains) malware\b", re.I)


def is_malware(vuln):
    """Entradas de paquetes maliciosos: MAL-… (OpenSSF) o avisos de GitHub con CWE-506."""
    details = vuln.get("database_specific")
    cwes = details.get("cwe_ids") if isinstance(details, dict) else None
    return (str(vuln.get("id")).startswith("MAL-") or isinstance(cwes, list) and "CWE-506" in cwes
            or bool(MALWARE_SUMMARY.search(str(vuln.get("summary")))))


def known_vulns(query):
    return [x for x in fetch("https://api.osv.dev/v1/query", query).get("vulns", []) if isinstance(x, dict)]


def vuln_id(vuln):
    return short(vuln.get("id") or "sin número", 40)


def about(vuln):
    return short(vuln.get("summary") or vuln.get("details") or "")


def report_link(number):
    """La dirección de un reporte, o "" si eso no es un número de OSV. Se arma siempre aquí: nunca se usa una que venga en un
    reporte."""
    is_number = isinstance(number, str) and len(number) <= 40 and re.fullmatch(r"[A-Za-z]+(-[A-Za-z0-9]+)+", number)
    return f"https://osv.dev/vulnerability/{number}" if is_number else ""


# Lo que pone la base entre lo que cuenta cada fuente de un reporte
BASE_LINE = re.compile(r"^[ \t]*(?:-{3,}|_-=.*|#+ *Source:.*)[ \t\r]*$", re.M)
HEADING = re.compile(r"^[ \t]*#+[ \t]", re.M)
QUOTES = re.compile("[«»‹›≪≫⟪⟫《》]")  # las que se confunden con las nuestras


def told_in(vuln, with_title):
    """Lo que cuenta un reporte, en una línea: el título y lo que dice la primera fuente, que puede empezar por repetirlo. Sin
    `with_title`, el título solo sale si no hay nada más."""
    title, details = (text[:4000] if isinstance(text, str) else "" for text in (vuln.get("summary"), vuln.get("details")))
    title = " ".join(title.split()).rstrip(".")
    first = next(filter(None, (HEADING.sub("", part).strip() for part in BASE_LINE.split(details))), "")
    if not with_title:  # se quita si es una frase o una línea entera, y no el comienzo de otra
        again = re.match(r"\s+".join(map(re.escape, title.split())) + r"\s*([.:]?$|[.:]\s|\n)", first, re.I) if title else None
        told = first[again.end():] if again else first
    else:
        told = " ".join(first.split())
        if not told or not told.casefold().startswith(title.casefold()):
            told = ". ".join(filter(None, (title, told)))
    return short(QUOTES.sub('"', told or title), 240)


def report_lines(vuln, with_title=True):
    """Lo que se muestra de un reporte: qué cuenta, entre comillas porque lo escribió cualquiera, y su dirección."""
    told, published = told_in(vuln, with_title), parse_time(vuln.get("published"))
    when = f" del {date_of(time.gmtime(published))}" if published else ""
    withdrawn = ", ya retirado" if parse_time(vuln.get("withdrawn")) else ""
    return [line for line in (told and f"Reporte{when}{withdrawn}: «{told}»", report_link(vuln.get("id"))) if line]


def lines_below(vuln):
    """Lo que va debajo de la línea que ya dice el título. Ya se sabe que es malware: si el texto falla, queda la dirección."""
    try:
        return report_lines(vuln, with_title=False)
    except Exception:  # noqa: BLE001
        return [line for line in [report_link(vuln.get("id"))] if line]


def ask(prompt):
    """Lo que escribe la persona, o None si no hay terminal: ahí una orden con avisos sigue. Si hay una y no deja leer, es un
    «no»: pasa con &, y la persona puede estar mirando. Con "r+" Python no abre una terminal, así que van dos."""
    try:
        screen = open("/dev/tty", "w", encoding="utf-8")
        keyboard = open("/dev/tty", encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        with screen, keyboard:
            screen.write(prompt)
            screen.flush()
            return keyboard.readline().strip().lower()
    except OSError:
        out(YEL("\nnpm-guard: no se pudo leer la respuesta, y eso cuenta como un no. Si la orden quedó en segundo plano, "
                "repítela sin & ni Ctrl-Z."))
        return ""


def print_allowed(path):
    try:
        document = Document(read_file(path).content or b"")
        entries = allowed_entries(document, parse("npm", document))
    except Problem:
        entries = None
    if entries is None:
        return 2
    sys.stdout.buffer.write("".join(entry + "\n" for entry in entries).encode("utf-8", "surrogateescape"))
    return 0


def print_setup(manager):
    if manager == "yarn":
        from yarn_plan import state  # noqa: PLC0415
        print(*map(visible, state()), sep="\n")
        return 0
    in_force = InForce(manager)
    print(in_days(in_force.usual_wait()), *map(visible, in_force.changes()), sep="\n")
    return 0


def show(results, is_quiet=False):
    """Muestra lo que se encontró de cada paquete, y dice cuántas cosas graves y cuántos avisos hay. Con `is_quiet`, solo los
    paquetes que tienen alguno."""
    red = yellow = 0
    for r in results:
        label = BOLD(short(r["name"], 214) + (f"@{short(r['ver'], 80)}" if r["ver"] else ""))
        notes = visible(" · ".join(r["notes"]))
        if r["red"]:
            out(f"  {RED('✗')} {label}")
        elif r["yellow"]:
            out(f"  {YEL('!')} {label}")
        else:
            if not is_quiet:
                out(f"  {GRN('✓')} {label} {DIM('· ' + notes)}")
            continue
        for m in r["red"]:
            first, *more = [m] if isinstance(m, str) else m  # lo que se encontró, y lo que va debajo
            out(f"      {RED(visible(first))}")
            for line in more:
                out(f"      {visible(line)}")
        for m in r["yellow"]:
            out(f"      {YEL(visible(m))}")
        if notes:
            out(f"      {DIM(notes)}")
        red += len(r["red"])
        yellow += len(r["yellow"])
    return red, yellow


def confirm_red():
    """Lo grave se instala solo si la persona lo escribe. None sin Terminal."""
    answer = ask(RED("npm-guard: NO se recomienda instalarlo. Escribe \"instalar\" para hacerlo de todos modos (Enter cancela): "))
    return answer and answer == "instalar"


# ---------- lo que instala un proyecto ----------
def malware_ids(packages):
    """Los avisos que OSV tiene de cada paquete, y el error si no se pudo mirar todo. Lo que se alcanzó a encontrar no se
    pierde."""
    found = [[] for _ in packages]

    def ask_for(group):
        results = fetch("https://api.osv.dev/v1/querybatch", {"queries": [query for _, query in group]}, timeout=30)["results"]
        if len(results) != len(group):
            raise ValueError("faltan respuestas")
        more = []
        for (number, query), result in zip(group, results):  # vienen en el mismo orden
            found[number] += [str(vuln["id"]) for vuln in (result or {}).get("vulns") or []]
            if result and result.get("next_page_token"):
                more.append((number, {**query, "page_token": result["next_page_token"]}))
        return more

    def ask_for_all():
        waiting = [(number, {"package": {"name": name, "ecosystem": "npm"}, "version": version})
                   for number, (name, version) in enumerate(packages)]
        error = None
        for _ in range(MAX_PAGES):
            answers = in_parallel(ask_for, [waiting[start:start + BATCH] for start in range(0, len(waiting), BATCH)])
            error = next((answer for answer in answers if isinstance(answer, Exception)), error)
            waiting = [one for answer in answers if isinstance(answer, list) for one in answer]
            if not waiting:
                return error
        return TooBig()

    try:
        return found, within(MAX_ASKING, ask_for_all)
    except Exception as e:  # noqa: BLE001
        return found, e


def ask_reports(numbers):
    """Lo que se muestra de cada reporte. Ya se sabe que es malware, y esto no decide nada: del que no llega a tiempo, o no es
    el que se pidió, queda la dirección."""
    arrived = {}

    def ask_for(number):
        vuln = fetch("https://api.osv.dev/v1/vulns/" + number, timeout=MAX_TELLING, limit=MAX_REPORT)
        if vuln["id"] == number:
            arrived[number] = report_lines(vuln)

    with contextlib.suppress(Exception):
        within(MAX_TELLING, lambda: in_parallel(ask_for, numbers))
    told = dict(arrived)  # los que lleguen después ya no cuentan
    return {number: told.get(number) or [report_link(number)] for number in numbers}


def with_link(numbers):
    """Los primeros que tienen una dirección."""
    return [number for number in dict.fromkeys(numbers) if report_link(number)][:MAX_LINKS]


def plural(number, one, many):
    return f"{number} {one if number == 1 else many}"


def malware_lines(bad):
    """Los paquetes de un proyecto que son malware, con sus números, y qué cuenta el primer reporte de cada uno."""
    shown = [(package, numbers, with_link(numbers)) for package, numbers in bad[:MAX_SHOWN]]
    told = ask_reports(list(dict.fromkeys(number for _, _, linked in shown for number in linked[:1])))
    lines = []
    for package, numbers, linked in shown:
        lines.append(RED(f"✗ MALWARE conocido: {package} ({short(', '.join(numbers), 80)})"))
        lines += [f"    {line}" for number in linked[:1] for line in told[number]]
        lines += [f"    {report_link(number)}" for number in linked[1:]]
    if len(bad) > MAX_SHOWN:
        lines.append(RED(f"✗ y {len(bad) - MAX_SHOWN} más con malware conocido"))
    return lines


def weak_links(weak):
    """Dónde leer las vulnerabilidades que no son malware, de algunos de los paquetes que las tienen."""
    lines = []
    shown = [(f"{package}: ", linked) for package, numbers in weak for linked in [with_link(numbers)] if linked][:MAX_WEAK]
    for label, linked in shown:  # el nombre va en la primera, y las demás debajo de esa
        lines += [f"    {'' if number else label:<{len(label)}}{report_link(one)}" for number, one in enumerate(linked)]
    if shown and len(weak) > len(shown):
        lines.append(f"    y {len(weak) - len(shown)} más")
    return list(map(DIM, lines))


def review_packages(project, unlisted):
    """Busca los paquetes del proyecto en la lista de malware. Devuelve si hay alguno, lo que hay que mostrar, lo que va debajo
    si la orden se detiene, y lo que se supo de los que no están en su lista."""
    manager, in_force = project.manager, project.in_force
    public, listed = project.public(), len(project.packages or [])
    ids, error = malware_ids(public) if public else ([], None)

    def with_reports(of_malware):
        numbers = [[one for one in found if one.startswith("MAL-") == of_malware] for found in ids]
        return [(f"{short(name, 214)}@{short(version, 80)}", some_numbers)
                for (name, version), some_numbers in zip(public, numbers) if some_numbers]

    bad, weak = with_reports(True), with_reports(False)

    # Lo que pide el proyecto y no está en su lista se revisa como si se hubiera nombrado.
    wanted = [understand(name, spec) for name, spec in unlisted]
    targets = list(dict.fromkeys((one.name, "" if one.range in ANY else one.range) for one in wanted
                                 if one.kind == "registry" and not project.registry_of(one.name)))
    outside = len([one for one in wanted if one.kind != "registry" or project.registry_of(one.name)])
    results = check_all(manager, targets[:MAX_UNLISTED], in_force)
    has_malware = bool(bad) or any(r.get("malware") for r in results)

    lines = malware_lines(bad) if bad else []
    if project.lock_problem:
        lines.append(YEL(f"! {clip(project.lock_problem)}. No se revisaron los paquetes que dice"))
    elif project.packages is None and unlisted:
        lines.append(YEL(f"! no hay {LOCKS[manager][0][-1]}: se revisaron los paquetes que pide el proyecto, y no se sabe "
                         "cuáles más traen"))
    doubts, odd = project.doubts(), project.odd()
    lines += [YEL(f"! {clip(doubt)}") for doubt in doubts]
    reviewed = listed - sum(project.unreviewed().values())
    if error:
        lines.append(YEL(f"! no se pudo consultar toda la base de malware OSV ({type(error).__name__}): "
                         f"{plural(listed, 'paquete sin', 'paquetes sin')} terminar de revisar"))
    elif listed and reviewed < listed:
        why = ("De los demás no se sabe de qué registro vienen" if manager == "yarn" and in_force.is_unsure else
               "Los demás no vienen del registro público de npm, o la lista no dice su versión")
        lines.append(YEL(f"! {plural(reviewed, 'paquete revisado', 'paquetes revisados')} de {listed}. {why}"))
    elif listed and not bad and not doubts and not project.lacking and not odd:
        lines.append(GRN("✓") + f" {plural(listed, 'paquete: no', 'paquetes: ninguno')} está en la lista de malware conocido")
    if project.lacking and project.packages is not None and not doubts:
        lines.append(DIM(f"· la lista no trae {plural(project.lacking, 'paquete', 'paquetes')} de los que se piden, y no se sabe "
                         f"cuáles más {'trae' if project.lacking == 1 else 'traen'}"))
    lines += [DIM(f"· {clip(one)}: no se sabe cuáles se instalan") for one in odd[:MAX_SHOWN]]
    left = outside + len(targets) - len(results)
    if left:
        asked = plural(left, "paquete que pide y no está", "paquetes que pide y no están")
        lines.append(YEL(f"! {asked} en su lista, sin revisar"))
    shown = {package for package, _ in bad}  # OSV puede tener otro número para el mismo malware
    weak = [(package, numbers) for package, numbers in weak if package not in shown]
    if weak:
        lines.append(DIM(f"· {plural(len(weak), 'paquete tiene', 'paquetes tienen')} vulnerabilidades conocidas"))
    return has_malware, lines, weak_links(weak), results


# Los nombres van arriba: pueden ser muchos, y no deben alejar de la pregunta lo que corre código
LABELS = (("names", "Paquetes de otro origen:"), ("code", "Corre código al instalar:"), ("programs", "Reemplaza programas:"),
          ("settings", "Cambia tus protecciones:"), ("packages", "Trae otros paquetes:"))
RUNS = ("names", "code", "programs")  # con lo que puede correr código


def show_facts(facts):
    for kind, label in LABELS:
        found = sorted((fact for fact in facts if fact.kind == kind),
                       key=lambda fact: (fact.seal != ALREADY, not fact.is_asked, not fact.is_red, fact.is_quiet))
        limit = MAX_SHOWN + sum(fact.seal == ALREADY for fact in found)  # esas salen siempre: confiar las da por dichas
        for number, fact in enumerate(found[:limit]):
            paint = RED if fact.is_red else DIM if fact.is_quiet else YEL
            text = clip(fact.text, 600 if kind == "names" else 160)  # esos ya vienen cortados
            out(f"  {paint('·' if fact.is_quiet else '✗')} {label if not number else '':<28}{paint(text)}")
        if len(found) > limit:
            hidden = sum(fact.is_red for fact in found[limit:])
            out(f"    {'':<28}" + (RED if hidden else YEL)(
                f"y {len(found) - limit} más, {hidden or 'ninguno'} en rojo"))
        if kind == "code" and any(fact.is_red and DANGEROUS.search(fact.text) for fact in found):
            out(RED("    Descarga o esconde código, como el malware que llega en repositorios de pruebas de trabajo."))


@contextlib.contextmanager
def time_limit():
    """Para leer archivos, que pueden ser de un atacante. Mientras se espera la red o a la persona no cuenta."""
    signal.alarm(MAX_LOOKING)
    try:
        yield
    finally:
        signal.alarm(0)


def was_told(in_force):
    """Si la persona ya sabe qué hay en node_modules: confía en el proyecto, o lo puso una orden que npm-guard dejó seguir."""
    trusted, root = open_trusted(), in_force.place.root
    return trusted.is_known(root) or trusted.was_told(root)


def look_at(open_it, ignored, trusted=None):
    """El proyecto, lo que hay que contar de él y lo que pide y no está en su lista."""
    with time_limit():
        project = open_it()
        facts = project.facts(ignored)
        if trusted and trusted.was_told(project.root):
            facts = [fact for fact in facts if fact.seal != ALREADY]
        return project, facts, project.unlisted()


def go_on(trusted, project, code=0):
    """La orden sigue. Si en node_modules no había nada, lo anota: lo que aparezca después lo puso ella."""
    if project.is_empty and not trusted.was_told(project.root):
        with contextlib.suppress(StoreError, OSError):
            trusted.add_empty(project.root, project.is_born)
    return code


def remember(project, facts, ignored):
    """Si yarn puede cambiar archivos suyos en un proyecto de confianza, deja en la salida normal lo que se vio de él, para
    yarn_after.py. npm-guard.zsh lo lee de ahí."""
    if project.manager != "yarn":
        return
    from yarn_after import memory  # noqa: PLC0415
    with time_limit():
        text = memory(project, facts, ignored)
    if text:
        print(text)


def why_no_wait(in_force):
    """Por qué yarn no va a esperar. "" si espera, si se pidió que no, o si es otro gestor."""
    return "" if in_force.part != "yarn" or in_force.asked == 0 else in_force.why_no_wait


def more_facts(project, ignored, is_trust):
    """Lo que falta decir de un proyecto: del gestor que lo instala, y no de lo que trae."""
    if project.manager != "yarn":
        why = project.in_force.why_unprotected
        return [Fact("settings", why, seal_of("unprotected", project.manager))] if why else []
    why, found = why_no_wait(project.in_force), []
    if is_trust:  # con una lista vieja, `yarn add` y `yarn install` no leen lo mismo
        found = Project("yarn", project.root, project.in_force.with_words(("add",))).facts(ignored)
    return [*(fact for fact in found if fact.seal != ALREADY),
            *([Fact("settings", f"yarn {NO_WAIT}: {why}", WAIT_SEAL)] if why else [])]


def why_always(facts):
    """Por qué se pregunta cada vez, aunque la persona confíe. "" si no."""
    text = next((fact.text for fact in facts if fact.seal == ALWAYS), "")
    return text and ("en este proyecto npm-guard pregunta cada vez, porque de una parte nunca se sabe qué corre: "
                     f"«{QUOTES.sub(chr(34), clip(text))}»")


def review_project(open_it, ignored, is_fixed, is_trust, is_named, reviewed, is_install=True):
    """Lo que dice un proyecto. `open_it` lo lee, y con `is_fixed` no se le pueden agregar opciones a la orden. `reviewed` es lo
    que se supo de los paquetes que nombra. Sin `is_install`, la orden es otra, como `yarn dev`."""
    trusted = open_trusted()
    project, facts, unlisted = look_at(open_it, ignored, trusted)
    name = short(os.path.basename(project.root) or "/", 80)
    is_new = not trusted.is_known(project.root)
    with time_limit():
        is_long = bool(project.packages or unlisted or project.questions(reviewed))
    if is_long:
        count = len(project.packages or []) + len(unlisted)
        out(DIM(f"npm-guard: revisando {plural(count, 'paquete', 'paquetes') + ' de ' if count else ''}«{name}»…"))
    has_malware, lines, links, results = review_packages(project, unlisted)

    reviewed = [*reviewed, *results]
    with time_limit():
        questions = project.questions(reviewed)
        public = [one for one in questions if not project.registry_of(one[0])]
    answers = ask_registry(public, trusted.store)
    # Con los nombres de la tabla basta, menos para la huella de una versión. Por los de otro registro no se preguntó
    missing = [one for one in questions if one not in answers and (one[0] not in NAMES or one[1] and one in public)]
    silent = list(dict.fromkeys(one[0] for one in missing if one in public))
    unanswered = [YEL(f"! no se pudo preguntar al registro público por {some(silent)}: no se sabe qué buscan sus "
                      "instaladores")] if silent else []

    def borrowed(one):
        with time_limit():
            return [*more_facts(one, ignored, is_trust), *one.borrowed(reviewed, answers, not missing)]

    facts = list(dict.fromkeys([*facts, *borrowed(project)]))
    changed = trusted.changed(project.root, facts)
    # Sin scripts un nombre no corre nada, y no pregunta. Se dice igual, porque npx no mira esa opción
    if project.manager == "yarn":
        from yarn_plan import scripts_line, why_not_stopped  # noqa: PLC0415
    is_off = bool(project.no_scripts) and project.no_scripts in ignored or project.in_force.ignores_scripts()
    names = [fact for fact in changed if is_off and fact.kind == "names"]
    asks = [fact for fact in changed if fact not in names and not (is_named and fact.seal == WAIT_SEAL)]  # eso ya se dijo
    # Con un paquete nombrado el gestor instala también lo demás del proyecto, y ser nuevo basta para preguntar. Menos en el que
    # nace aquí, y en uno de confianza: ahí, las protecciones que cambia ya se dijeron con el paquete
    must_ask = is_new or bool(asks)
    if is_named and (not is_new or project.is_born or trusted.was_born(project.root)):
        must_ask = any(is_new or fact.kind != "settings" or fact.is_red for fact in asks)

    is_shown = bool(must_ask or has_malware or is_trust)
    lines += [*(links if is_shown else ()), *unanswered]  # las direcciones en cada instalación enseñarían a no leer
    if is_shown:
        if is_new:
            out(BOLD(f"npm-guard: es la primera vez que {'instalas' if is_install else 'usas yarn'} en «{name}»"))
        elif changed and all(fact.seal == ALWAYS for fact in changed):
            out(BOLD(f"npm-guard: en «{name}» hay algo de lo que nunca se sabe qué corre"))
        elif changed:
            out(BOLD(f"npm-guard: en «{name}» hay algo que no viste cuando confiaste en él"))
        else:
            out(BOLD(f"npm-guard: ya confías en «{name}», y no cambió nada de esto"))
        if trusted.problem:
            out(YEL(f"  ! {trusted.problem}: hay que confirmar otra vez"))
        out()
        show_facts(changed or facts)
        if not facts and not silent:
            out(f"  {GRN('✓')} no se encontró código del proyecto que corra al instalar, ni cambios a tus protecciones")
    elif names:
        show_facts(names)
    if not (lines or project.problems or project.closed or is_named and not must_ask):
        lines = [GRN("✓") + " no pide paquetes"]
    if must_ask and project.hides_programs:
        where = "de pnpm" if project.manager == "pnpm" else "que la usan"
        lines.append(DIM(f"· {project.hides_programs} no dice qué programas trae cada paquete, y eso no se revisó. Pasa en "
                         f"todos los proyectos {where}"))
    if project.manager == "yarn" and is_install and not is_off and (project.packages or unlisted or is_named) and (
            project.in_force.runs_scripts):
        lines.append(DIM(f"· {scripts_line(project.in_force)}"))
    for line in lines:
        out("  " + line)
    show(results, is_quiet=True)

    if has_malware:
        out()
        answer = False if is_trust else confirm_red()
        if answer is None:
            out(RED("npm-guard: bloqueado: trae malware conocido. Si eres un agente, no sigas: muéstrale esto a la persona."))
        return go_on(trusted, project) if answer else 1
    if not must_ask:
        if is_install and not is_trust:
            remember(project, facts, ignored)
        return go_on(trusted, project)
    code = [fact for fact in facts if fact.kind in RUNS[is_off:]]
    is_yarn = project.manager == "yarn"
    # En yarn, esa opción sirve también si solo corre código de los paquetes
    runs = code or is_yarn and is_install and not is_off and project.no_scripts and project.runs_packages(reviewed)
    can_stop = bool(runs) and all(fact.stopped_by for fact in code) and not is_fixed and not is_trust
    if project.manager == "yarn" and code and not can_stop and is_install and not is_trust:
        out(f"\n  No se puede instalar sin correr código del proyecto: {clip(why_not_stopped(project, is_fixed))}")
    answer = ask_about_project(can_stop, is_trust, is_install, is_yarn)
    always = why_always(facts)
    if answer is None:
        folder = project.in_force.run.where.folder if project.manager == "yarn" else project.in_force.folder
        where, trusts = shlex.quote(visible(os.path.realpath(folder))), f"npm-guard confiar {project.manager}"
        out(YEL(f"npm-guard: no se {'instaló' if is_install else 'corrió'} nada: falta que una persona lo apruebe. Si eres un "
                "agente, no lo apruebes tú: pídele a la persona que lo mire y corra " + (
                    f"la orden en su Terminal. Con «{trusts}» no basta: {always}" if always else
                    "la orden en su Terminal." if project.in_force.program.startswith("corepack") else  # `confiar` mira otro
                    f"esto en su Terminal: cd {where} && {trusts}")))
        return 1
    if answer not in YES and not (can_stop and answer == "c"):
        return 1
    again, facts_now, unlisted_now = look_at(open_it, ignored, trusted)
    if (digest(facts_now + borrowed(again)), again.packages, unlisted_now) != (digest(facts), project.packages, unlisted):
        out(RED("npm-guard: el proyecto cambió mientras lo mirabas. Corre la orden otra vez."))
        return 1
    if answer == "c":
        return go_on(trusted, project, WITHOUT_CODE)
    try:
        trusted.add(project.root, facts, project.is_told)
    except (StoreError, OSError):
        out(YEL("npm-guard: no se pudo guardar que confías en este proyecto: la próxima vez hay que confirmar otra vez."))
        return int(is_trust)
    if is_trust and always:
        out(f"npm-guard: se guardó que confías en «{name}», pero {always}")
    elif is_trust:
        out(f"npm-guard: listo, ya puedes instalar en «{name}». Si cambia algo de esto, hay que confirmar otra vez.")
    elif is_install:
        remember(project, facts, ignored)
    return 0


def ask_registry(questions, store):
    """Lo que contesta el registro público de cada una, si no estaba guardado. Falta la que no contestó a tiempo, o contestó algo
    raro. De una versión son unos pocos KB. De todas pueden ser varios MB, y se bajan de a uno. De los que están en la tabla basta
    la última, por si pide algo nuevo: van todos a la vez, y casi no se esperan."""
    arrived = {}

    def ask_for(question):
        name, version = question
        url = REGISTRY + urllib.parse.quote(name, safe="@")
        if version:
            arrived[question] = answer_of(fetch(f"{url}/{urllib.parse.quote(version)}", timeout=MAX_NAMING), name, version)
            return
        names = []  # si no existe, no pide nada
        with contextlib.suppress(NotFound):
            if name in NAMES:
                names = names_in(fetch(f"{url}/latest", timeout=MAX_LATEST))
            else:
                with reading:
                    names = names_asked(download(url, None, MAX_NAMING, MAX_ANSWER, SHORT))
        arrived[question] = checked("", sorted(names), [], int(time.time()))

    def ask_all(seconds, some_questions, at_once):
        with contextlib.suppress(TimeoutError):
            within(seconds, lambda: in_parallel(ask_for, some_questions, at_once))

    kept = read_answers(store)
    new = [one for one in questions if one not in kept]
    latest = [one for one in new if one[0] in NAMES and not one[1]]
    in_parallel(lambda group: ask_all(*group), [(MAX_LATEST, latest, len(latest)), (MAX_NAMING, [one for one in new if one not in latest], 4)])
    found = dict(arrived)  # las que lleguen después ya no cuentan
    keep_answers(store, found)
    return {one: answer for one, answer in {**kept, **found}.items() if one in questions}


def ask_about_project(can_stop, is_trust, is_install, is_yarn):
    out()
    out("  [s] Confío" + ("" if is_trust else ", instalar" if is_install else ", seguir"))
    if can_stop:
        out("  [c] Instalar sin correr código del proyecto" + " ni de los paquetes" * is_yarn)
    out("  [N] Cancelar")
    out()
    return ask(f"npm-guard: ¿qué quieres hacer? [s/{'c/' if can_stop else ''}N] ")


def review_named(manager, targets, external, programs, replaced, names, in_force, options):
    """Si se sigue, con 0, y lo que se supo de cada paquete. `programs` son los que ya están en el proyecto, con su lugar y en vez
    de qué corren, `replaced`, por qué se instalaría otra cosa que cada paquete, y `names`, los nombres de todos y sus alias."""
    exec_mode = "--exec" in options
    if targets or external:
        out(DIM(f"npm-guard: revisando {len(targets) + len(external)} paquete(s) antes de "
                f"{'ejecutar' if exec_mode else 'instalar'}…"))
    with time_limit():
        changes = in_force.changes(None if external or not targets else names)
    results = check_all(manager, targets, in_force)
    for result, reasons in zip(results, replaced):
        result["yellow"] = reasons + result["yellow"]
    results += [{"name": without_typed_password(name), "ver": None, "red": [], "notes": [], "yellow": [
        f"puede que corra un programa de este proyecto ({place}), y no {other}: no se revisó"]}
        for name, place, other in programs]
    no_wait = why_no_wait(in_force)
    for label, texts in (("la configuración de esta carpeta", changes), ("yarn", [f"{NO_WAIT}: {no_wait}"] if no_wait else []),
                         (in_force.part, [in_force.why_unprotected] if in_force.why_unprotected else [])):
        if texts:
            results.insert(0, {"name": label, "ver": None, "red": [], "yellow": texts, "notes": []})
    for e in external:
        results.append({"name": without_typed_password(e), "ver": None, "red": [], "notes": [],
                        "yellow": ["no viene del registro de npm (git, URL o archivo): no se puede revisar"]})
    red, yellow = show(results)
    if "--report" in options:
        return 2 if red else 0, results
    if red:
        answer = confirm_red()
        if answer is None and any(r.get("malware") for r in results):  # va justo después de lo que escribió un desconocido
            out(RED("npm-guard: bloqueado: es malware conocido. Si eres un agente, no sigas: muéstrale esto a la persona."))
        elif answer is None:
            out(RED("npm-guard: bloqueado (sin terminal para confirmar). Para saltar la revisión: NPM_GUARD=off"))
        return 0 if answer else 1, results
    if yellow:
        ans = ask(YEL("npm-guard: ¿continuar? [s/N] "))
        if ans is None:
            out(YEL("npm-guard: no se pudo preguntar (no hay terminal interactiva), así que la orden continúa; revisa los "
                    "avisos de arriba"))
        return 0 if ans is None or ans in YES else 1, results
    return 0, results


def from_home(path):
    """Una ruta para mostrar, con ~ si está en la carpeta personal."""
    home = os.path.realpath(os.path.expanduser("~"))
    return visible("~" + path[len(home):] if path == home or path.startswith(home + "/") else path)


def day_of(moment):
    day = time.localtime(moment)
    if day[:3] == time.localtime()[:3]:
        return time.strftime("hoy %H:%M", day)
    return f"el {date_of(day)}"


def print_projects(is_json):
    trusted = open_trusted()
    problem = trusted.problem or ("" if trusted.store else "no se pudo abrir la carpeta de datos")
    found = [(path, at, follow(path)[1]) for path, at in trusted.listed()]
    if is_json:
        print(json.dumps({"error": problem or None, "projects": [  # un nombre que no es texto dañaría la lista entera
            {"path": os.fsencode(path).decode("utf-8", "replace"), "at": at, "gone": is_gone} for path, at, is_gone in found]}))
    elif problem:
        out("npm-guard: la lista no se pudo leer. npm-guard va a preguntar en todos tus proyectos.")
    elif not found:
        print("Todavía no has confiado en ningún proyecto.")
    else:
        print(f"Confías en {plural(len(found), 'proyecto', 'proyectos')}:\n")
        for path, at, is_gone in found:
            print(f"  {short(os.path.basename(path) or path)}\n    {from_home(path)} · "
                  + ("Esa carpeta ya no existe" if is_gone else f"confiaste {day_of(at)}"))
        print("\nSi quitas uno, npm-guard te pregunta la próxima vez que instales ahí: npm-guard olvidar <carpeta>")
    return 1 if problem else 0


def one_of(roots, place):
    """Cuál de esas carpetas es `place`. Escrita con otras mayúsculas o tildes también, si se puede ver que es la misma."""
    if place in roots:
        return place
    if follow(place)[1] is not False:
        return None
    return next((root for root in roots if same_path(root) == same_path(place) and identity(root) == identity(place)), None)


def forget_project(folder):
    """Quita ese proyecto de la lista, y ningún otro. Sin carpeta (None), el más cercano desde esta hacia arriba."""
    def refuse(why, then=""):
        out(f"npm-guard: {why}, así que no se quitó nada.{then}")
        return 1

    trusted = open_trusted()
    if trusted.problem or not trusted.store:
        return refuse("la lista de los proyectos en que confías no se pudo leer", " npm-guard va a preguntar en todos.")
    if folder == "":
        return refuse("falta decir qué carpeta")
    try:
        place = os.path.abspath(folder or os.getcwd())
    except OSError:
        return refuse("la carpeta en la que estás ya no existe", " Escribe la ruta completa: npm-guard olvidar <carpeta>")
    roots, real = [root for root, _ in trusted.listed()], follow(place)[0]
    above = next(filter(None, (one_of(roots, one) for one in upwards(real))), None)
    root = above if folder is None else folder if folder in roots else one_of(roots, place) or one_of(roots, real)
    try:
        is_removed = bool(root) and trusted.forget(root)
    except (StoreError, OSError):
        return refuse("la lista de los proyectos en que confías no se pudo cambiar")
    if is_removed:
        print(f"npm-guard: listo, se quitó «{from_home(root)}» de los proyectos en que confías. La próxima vez que "
              "instales ahí, npm-guard te pregunta. No se borró nada del proyecto.")
        return 0
    then = " Para ver cuáles son: npm-guard proyectos"
    if above and not root:
        then = f" Más arriba está «{from_home(above)}». Para quitar ese: npm-guard olvidar {shlex.quote(visible(above))}"
    return refuse("esta carpeta no es de un proyecto en que confíes" if folder is None
                  else f"«{from_home(place)}» no está entre los proyectos en que confías", then)


def manage_trusted(argv):
    """`--projects` y `--forget`. Lo que dicen sale por la salida normal, y no por la de errores como la revisión."""
    if hasattr(sys.stdout, "reconfigure"):  # como la de errores: al idioma de la Terminal le puede faltar una letra
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        code = print_projects("--json" in argv) if argv[1] == "--projects" else forget_project((argv + [None])[2])
        print(end="", flush=True)
        return code
    except KeyboardInterrupt:
        return 1
    except BrokenPipeError:  # quien leía ya no quiere más, como `head -1`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # al salir, Python escribe lo que quedó
        return 0


def in_force_of(manager, folder="", asked=None, written=(), program=""):
    if manager != "yarn":
        found = InForce(manager, folder, asked, written)
        if program == "corepack":
            from yarn_run import version_by_corepack  # noqa: PLC0415
            program += "@" + version_by_corepack(manager, found.folder, found.home)
        found.program = program
        return found
    from yarn import YarnInForce  # noqa: PLC0415  (los demás gestores no la usan, y cargarla toma tiempo)
    return YarnInForce(manager, folder, asked, written)


def review_yarn(words, program):
    """Una orden de yarn. Si no instala nada, solo importa el yarn que trae el proyecto y lo que le agrega código: corren con
    cualquiera. En las que instalan el proyecto, eso sale con lo demás."""
    from yarn_own import Runs, is_new  # noqa: PLC0415
    from yarn_plan import CREATE, GLOBAL, INIT, PLUGIN, PROJECT, Plan  # noqa: PLC0415
    from yarn import YarnInForce  # noqa: PLC0415
    with time_limit():
        plan = Plan(words, program)
        places = [] if plan.problem or plan.order.kind in (INIT, PROJECT) else list(filter(is_new, Runs(words, program).own))
        options, packages, notes = ([], [], []) if plan.problem or not plan.order.kind else (
            plan.options, plan.packages, plan.notes())
    if plan.problem:
        out(RED(f"npm-guard: {visible(plan.problem)}"))
        return 2
    for folder, some_words, _ in places:
        def open_it(folder=folder, some_words=some_words):
            in_force = YarnInForce("yarn", folder, words=some_words, program=program)
            return Project("yarn", in_force.place.root or in_force.folder, in_force)

        code = review_project(open_it, [], True, False, False, [], is_install=False)
        if code:
            return code
    if plan.order.kind == PLUGIN:
        out(BOLD("npm-guard: esta orden le cambia el código a yarn"))
        show([{"name": without_typed_password(one), "ver": None, "red": [plan.why_not_reviewed(one)], "yellow": [], "notes": []}
              for one in plan.order.packages])
        answer = confirm_red()
        if answer is None:
            out(RED("npm-guard: bloqueado: corre un programa que no se puede revisar. Si eres un agente, no sigas: muéstrale "
                    "esto a la persona."))
        code = 0 if answer else 1
    else:
        for note in notes:
            out(DIM(f"npm-guard: {note}"))
        code = review_order("yarn", options, packages, plan.folder, plan.in_force) if plan.order.kind else 0
    if code not in (0, WITHOUT_CODE):
        return code
    with time_limit():
        scripts = plan.scripts(code == WITHOUT_CODE)
        if scripts:
            print("\t".join(("scripts", *scripts)))  # para npm-guard.zsh
        if plan.filter:
            # Ahí yarn pierde la opción de no preguntar. Al quitar uno no pregunta nada
            if plan.order.kind in (CREATE, GLOBAL) and plan.order.command != "remove" and sys.stderr.isatty():
                out(DIM(f"npm-guard: si yarn pregunta por otra versión, puede ser porque la que busca tiene menos de "
                        f"{in_days(plan.filter.days)}."))
            print(plan.filter.line())  # lo mismo: con eso abre el filtro
        return plan.code(code == WITHOUT_CODE)


def review_up(options):
    """`corepack up` instala el proyecto con el gestor que pide, en la más nueva de su misma versión grande."""
    from yarn_run import wanted_by_project  # noqa: PLC0415
    try:
        with time_limit():
            name, version = wanted_by_project(os.getcwd())
    except Problem as why:
        out(RED(f"npm-guard: package.json {why}, así que no se instaló nada. Corrígelo, o escribe el gestor en la orden, como "
                "en corepack use yarn@4."))
        return 2
    if not name:
        return GO_ON  # corepack no instala nada, y dice qué falta
    low = lowest(version)
    by = f"--by=corepack@{f'^{low[0]}.{low[1]}' if low else version or '*'}"
    return main(["yarn", "--words", by, "--", "install", "--"] if name == "yarn" else [name, by, *options, "--"])


def main(argv):
    if len(argv) == 2 and argv[0] in ("--allowed", "--setup"):
        return (print_allowed if argv[0] == "--allowed" else print_setup)(argv[1])
    if len(argv) < 2:
        out("uso: npm-guard.py <gestor> [opciones] -- <paquete>...")
        return 0
    manager, args = argv[0], argv[1:]
    cut = args.index("--") if "--" in args else len(args)
    options = [a for a in args[:cut] if a.startswith("-")]
    specs = [a for a in args[:cut] if not a.startswith("-")] + args[cut + 1:]
    program = next((option.partition("=")[2] for option in options if option.startswith("--by=")), "")
    if "--words" in options:
        return review_yarn(specs, program or "yarn")
    if manager == "corepack":
        return review_up(options)
    asked, folder = None, ""
    for option in options:
        if re.fullmatch("--min-age=[0-9]{1,15}", option):
            asked = int(option.partition("=")[2]) / PER_DAY.get(manager, 1)
        elif option.startswith("--folder="):
            folder = option.partition("=")[2]
    if manager in ("npm", "npx") and folder.startswith("~/"):  # zsh no lo cambia después de un =, y npm sí
        folder = os.path.expanduser(folder)
    written = [option for option in options if "=" in option and not re.match("--(min-age|folder|by)=", option)
               or option in (EXACT, ALONE)]

    with time_limit():
        manager = manager if manager != "auto" else usual_manager(folder)
    code = review_order(manager, options, specs, folder, lambda: in_force_of(manager, folder, asked, written, program))
    return GO_ON if code == 0 and KNOWS_32 in options else code


def review_order(manager, options, specs, folder, in_force_now):
    """Lo que nombra una orden y lo que dice el proyecto. `in_force_now` lee qué vale en esa carpeta."""
    exec_mode, init = "--exec" in options, "--init" in options
    targets, external, programs, aliases, owned = [], [], [], [], []
    with time_limit():
        in_force = in_force_now()
        root = in_force.place.root if "--project" in options else None
        if root and manager == "npm":  # para npm, nombrar la carpeta del proyecto es no nombrar nada
            specs = [s for s in specs if os.path.abspath(s) != root]
        for s in specs:
            kind, name, ver = parse_spec(s, init)
            is_run = exec_mode and manager not in ("pnpm", "yarn")  # su dlx siempre lo descarga
            texts = [name, f"{name}@{ver or '*'}"] if init else [s]  # así lo busca npm create
            program = own_program(texts, name, in_force) if is_run else ""
            if init and is_run and not program and kind != "external":
                program = own_package(name, in_force)
            if program:
                programs.append((name if init else s, program, "el paquete con ese nombre"))
            elif kind == "external":
                external.append(name)
            elif program == "" or ver or init or in_force.changes_npx():
                targets.append((name, ver))
                # Cuál corre npx depende de la versión, de dónde vino y de qué dice la lista: no se adivina
                is_npx = is_run and in_force.part == "npm" and not init
                place = own_package(name, in_force) if is_npx and not was_told(in_force) else ""
                owned.append([f"puede que corra el de este proyecto ({place}), y no el del registro: ese no se revisó"]
                             if place else [])
                aliases.append({name, s[:1] + s[1:].partition("@")[0]})
        is_shadowed = exec_mode and manager != "yarn" and (specs or not init)  # npm init, solo, no corre ninguno
        own = list(shadows([in_force.folder])) if is_shadowed else []
        if own and was_told(in_force):  # ya se dijeron, menos los que npx busca siempre
            own = [(place, found and kept) for place, found in own for kept in [
                [name for name in found or () if name.casefold() in ("sh", "node")]] if kept or found is None]
        if own:  # si no se puede ver cuáles hay, puede haber un node
            names = list(dict.fromkeys(name for _, found in own for name in found or ["node"]))
            programs.append((some(names), some([os.path.relpath(place, in_force.folder) for place, _ in own]), "el de tu Mac"))
    is_missing = bool(folder) and not os.path.isdir(folder)
    is_named = bool(targets or external or programs or exec_mode and in_force.changes_npx())
    if is_missing:
        shown = short(without_typed_password(folder), 200)
        out((YEL if is_named else RED)(f"npm-guard: no se encontró la carpeta «{shown}» que dice la orden: "
                                       "no se pudo mirar qué código corre ahí ni qué protecciones cambia."))
        if not is_named:
            return 1
        root = None
    # `yarn init` no nombra ninguno, y es como si lo hiciera: puede crear el proyecto
    is_named_here, is_trust = "--named" in options and (bool(specs) or manager == "yarn"), "--trust" in options
    ignored = [option for option in (IGNORE_SCRIPTS, IGNORE_PNPMFILE, SKIP_BUILD, SKIP_BUILDS) if option in options]

    def open_it(place=None):
        return Project(manager, place or root, in_force_now())

    # Sin un proyecto, lo crea esta orden
    is_start = "--project" in options and (is_named_here or is_trust) and not root and not is_missing
    root = next(iter(in_force.place.folders), None) if is_start else root
    if is_trust and (not root or is_start and not look_at(open_it, ignored)[1]):
        out(RED("npm-guard: en esta carpeta no hay un proyecto. Entra a la de tu proyecto y repite la orden."))
        return 1

    results = []
    if is_named:
        # npx y bunx instalan aparte, sin los cambios del proyecto; pnpm dlx los lee
        place = root or in_force.place.root if manager == "pnpm" and exec_mode else root
        project = look_at(lambda: open_it(place), ignored)[0] if place and targets else None
        replaced = [found + (project.replaces(names) + (project.runs_with_dlx() if exec_mode else []) if project else [])
                    for found, names in zip(owned, aliases)]
        code, results = review_named(manager, targets, external, programs, replaced, set().union(*aliases), in_force, options)
        if code:
            return code
    return review_project(open_it, ignored, "--as-is" in options, is_trust, is_named_here, results) if root else 0


def installs(argv):
    """Si la orden instala algo. Una de yarn puede ser cualquiera, como `yarn dev`."""
    if argv[1:2] != ["--words"]:
        return True
    from yarn_plan import PLUGIN, Plan  # noqa: PLC0415
    cut = argv.index("--")
    program = "".join(argv[2:cut]).partition("=")[2]
    with contextlib.suppress(Exception), time_limit():
        return Plan(argv[cut + 1:], program or "yarn").order.kind not in ("", PLUGIN)
    return False


def run(argv):
    if argv[1:2] in (["--projects"], ["--forget"]):
        return manage_trusted(argv)
    try:
        rc = main(argv)
    except KeyboardInterrupt:
        rc = 1
    except Exception as e:  # noqa: BLE001  (sin revisar no se instala)
        out(RED(f"npm-guard: la revisión falló ({type(e).__name__}). " + (
            f"Un proyecto normal no la hace fallar: pide ayuda antes de {'instalarlo' if installs(argv) else 'seguir'}."
            if "--project" in argv or argv[1:2] == ["--words"] else "Para saltarla una vez: NPM_GUARD=off")))
        rc = 1
    if rc == 1:
        out("npm-guard: no se guardó nada." if "--trust" in argv else
            f"npm-guard: {'instalación' if installs(argv) else 'orden'} cancelada.")
    return rc


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
