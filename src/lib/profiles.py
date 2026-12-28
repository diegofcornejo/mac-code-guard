"""Qué perfil usa un navegador que otro programa controla: el de la persona o uno vacío.

La carpeta la elige quien abrió el navegador, y puede estar hecha para que leerla no termine nunca:
hay un límite de tiempo, y de ahí no sale nada más que la respuesta. Si no se puede saber, es el real.
"""
import contextlib
import errno
import os
import re
import sqlite3
import stat
import time
from typing import Dict, List, Optional, Set

from browser_files import BROWSERS, SUPPORT, Unreadable, child, open_regular, read_json, subfolders

# Los de las pruebas automáticas, por su ejecutable. Con un perfil vacío no se informan.
TEST_BROWSERS = ("Google Chrome for Testing", "chrome-headless-shell", "headless_shell")
CHROME_FOR_TESTING_FOLDER = "Google/Chrome for Testing"  # la que usa si no se le da otra
EXECUTABLES = {**{app: app for app in TEST_BROWSERS}, **{browser.app: browser.name for browser in BROWSERS}}

MAX_SECONDS = 2  # para todos los procesos: corre cada 10 s
MAX_DATABASE = 32 * 1024 * 1024  # Chromium guarda 3300 cookies, de 4 KB como máximo
MAX_PATH = 4096  # macOS acepta 1024, pero ps escribe cada letra con tilde como «M-CM-)»
USER_DATA_DIR = re.compile(r" --?user-data-dir=")  # Chromium acepta uno o dos guiones
MAX_USER_DATA_DIRS = 10
COOKIES = ("Cookies", "Network/Cookies")  # cambia con la versión
ESCAPED = re.compile(rb"\\([0-7]{3})|(M?)\^(.)|M-(.)", re.S)


def unescape(text: str) -> str:
    """Deshace lo que escribe `ps` en lugar de lo que no es ASCII: «M-CM-)» es «é»."""

    def byte(match: "re.Match[bytes]") -> bytes:
        if match[1]:
            return bytes([int(match[1], 8) & 0xFF])
        return bytes([match[4][0] | 0x80 if match[4] else match[3][0] ^ 0x40 | (0x80 if match[2] else 0)])

    return ESCAPED.sub(byte, text.encode("utf-8", "surrogateescape")).decode("utf-8", "surrogateescape")


def is_folder(path: str) -> bool:
    """También si está en un lugar cerrado y no se puede saber."""
    try:
        return stat.S_ISDIR(os.stat(path).st_mode)
    except ValueError:  # tiene un NUL
        return False
    except OSError as error:
        return error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ENAMETOOLONG)


def find_folder(text: str) -> Optional[str]:
    """La ruta más larga que existe al comienzo del texto: `ps` no separa los argumentos y puede llevar espacios."""
    words = text[:MAX_PATH].split(" ")
    for end in range(len(words), 0, -1):
        written = " ".join(words[:end])
        for path in (written, unescape(written)):
            if is_folder(path):
                return path
    return None


class Profiles:
    """Distingue el perfil de la persona, o una copia, de uno vacío como los de las pruebas automáticas."""

    def __init__(self, home: str) -> None:
        self.support = f"{home.rstrip('/')}/{SUPPORT}"
        self.deadline = time.monotonic() + MAX_SECONDS
        self.kinds: Dict[Optional[str], str] = {}
        self.real_cookies: Optional[List[str]] = None

    def profile_kind(self, user_data_dir: Optional[str]) -> str:
        """«real» o «empty». Sin carpeta indicada, el navegador usa el real. Si no se puede saber, cuenta como real."""
        if user_data_dir is None:
            return "real"
        if user_data_dir not in self.kinds:
            try:
                real = self.is_real(user_data_dir)
            except (Unreadable, OSError, sqlite3.Error, MemoryError):
                real = True
            self.kinds[user_data_dir] = "real" if real else "empty"
        return self.kinds[user_data_dir]

    def is_real(self, user_data_dir: str) -> bool:
        if time.monotonic() > self.deadline:
            raise Unreadable(user_data_dir)
        folders = subfolders(user_data_dir)
        if any(self.is_inside_a_browser(folder) for folder in folders[:1] + list(filter(os.path.islink, folders[1:]))):
            return True
        accounts = child(read_json(f"{user_data_dir}/Local State") or {}, "profile", "info_cache").values()
        if any(isinstance(account, dict) and account.get("user_name") for account in accounts):
            return True
        return any(self.has_real_cookies(f"{folder}/{name}") for folder in folders for name in COOKIES)

    def is_inside_a_browser(self, path: str) -> bool:
        """Compara carpetas y no textos: el disco no distingue mayúsculas, y puede haber enlaces."""
        roots = []
        for browser in BROWSERS:
            with contextlib.suppress(FileNotFoundError, NotADirectoryError):
                roots.append(os.stat(f"{self.support}/{browser.folder}"))
        path = os.path.realpath(path)
        while True:
            with contextlib.suppress(FileNotFoundError):  # un enlace a algo que ya no está
                here = os.stat(path)
                if any(os.path.samestat(here, root) for root in roots):
                    return True
            if path == "/":
                return False
            path = os.path.dirname(path)

    def has_real_cookies(self, path: str) -> bool:
        if not self.query([path], "SELECT 1 FROM main.cookies NOT INDEXED LIMIT 1"):
            return False
        if self.real_cookies is None:
            self.real_cookies = [
                f"{folder}/{name}" for browser in BROWSERS for folder in subfolders(f"{self.support}/{browser.folder}")
                for name in COOKIES
            ]
        return any(self.query([path, real], """
            SELECT 1 FROM main.cookies AS copy NOT INDEXED CROSS JOIN real.cookies AS original
            WHERE original.host_key = copy.host_key AND original.name = copy.name
            AND original.creation_utc = copy.creation_utc LIMIT 1""") for real in self.real_cookies)

    def query(self, paths: List[str], sql: str) -> bool:
        """Si la consulta encuentra algo en esas bases: la copia (main) y la del perfil real (real)."""
        with contextlib.ExitStack() as opened:
            uris = []
            for path in paths:
                file = open_regular(path, MAX_DATABASE)
                if file is None:
                    return False
                opened.enter_context(file)
                # Por su descriptor: si se abriera otra vez por su ruta, ya podría ser otra cosa.
                uris.append(f"file:/dev/fd/{file.fileno()}?mode=ro&immutable=1")
            for _ in range(2):
                with contextlib.suppress(sqlite3.Error):
                    return self.query_once(uris, sql)
                time.sleep(0.05)  # quizá el navegador la estaba escribiendo
            return self.query_once(uris, sql)

    def query_once(self, uris: List[str], sql: str) -> bool:
        with contextlib.closing(sqlite3.connect(uris[0], uri=True)) as database:
            # La copia puede estar hecha para que leerla no termine nunca o gaste toda la memoria.
            database.set_progress_handler(lambda: time.monotonic() > self.deadline, 1000)
            database.execute("PRAGMA trusted_schema=OFF")
            for uri in uris[1:]:
                database.execute("ATTACH ? AS real", (uri,))
            has_cookies = [self.has_cookies(database, schema) for schema in ("main", "real")[:len(uris)]]
            return all(has_cookies) and database.execute(sql).fetchone() is not None

    @staticmethod
    def has_cookies(database: sqlite3.Connection, schema: str) -> bool:
        """Falla si `cookies` no es una tabla normal: una vista o una columna calculada las evalúa SQLite al leerlas."""
        kinds = database.execute(
            f"SELECT type = 'table' AND rootpage > 0 FROM {schema}.sqlite_master WHERE name = 'cookies' COLLATE NOCASE"
        ).fetchall()
        calculated = database.execute("SELECT 1 FROM pragma_table_xinfo('cookies', ?) WHERE hidden", (schema,))
        if calculated.fetchone() or any(not plain for plain, in kinds):
            raise Unreadable("cookies")
        return bool(kinds)


def identify(executable: str) -> str:
    """El nombre del navegador, o el del programa si no es uno. `ps` lo corta a 16 letras."""
    for app in sorted(EXECUTABLES, key=len, reverse=True):
        if executable == app[:16] or executable.startswith(f"{app} "):  # «Google Chrome Helper»
            return EXECUTABLES[app]
    return executable.split(" Helper")[0]


def names_of(executable: str, command: str) -> Set[str]:
    """Cómo se le dice a la persona. El programa auxiliar de Arc se llama igual que el de Dia, y `identify` lo deja en
    «Browser», que es su clave. Si la orden no dice de cuál es, son los dos. De memoria: no se pudo comprobar en esas apps."""
    if not f"{executable} ".startswith("Browser Helper "):
        return {identify(executable)}
    owners = {"Arc", "Dia"}
    return {name for name in owners if f"/{name}.app/" in command.split(" --")[0]} or owners


def kind_of(program: str, command: str, profiles: Profiles) -> str:
    """El perfil que usa: «real», «empty» o «unknown»."""
    is_browser = program in EXECUTABLES.values()
    starts = [match.end() for match in USER_DATA_DIR.finditer(command)]
    if len(starts) > MAX_USER_DATA_DIRS or time.monotonic() > profiles.deadline:
        return "real"
    values = {command[start:start + MAX_PATH] for start in starts} - {""}
    if not values:
        own = f"{profiles.support}/{CHROME_FOR_TESTING_FOLDER}"
        if program == "Google Chrome for Testing" and is_folder(own):
            return profiles.profile_kind(own)
        # Otro programa solo menciona la opción, o es un navegador con otro nombre.
        return "real" if is_browser and program not in TEST_BROWSERS else "unknown"
    kinds = set()
    for value in values:
        folder = find_folder(value) if value[0] == "/" else None
        if folder:
            kinds.add(profiles.profile_kind(folder))
        else:  # ya no existe, o es relativa a una carpeta que no conocemos
            kinds.add("real" if is_browser and value[0] != "/" else "unknown")
    return next(kind for kind in ("real", "unknown", "empty") if kind in kinds)
