"""Lee proyectos y paquetes populares con el lector de src/repos, y dice qué conclusión sale de cada uno. Es para quien publica
una versión de mac-code-guard: un «No lo clones» falso haría que nadie le creyera. No se instala, y nada lo corre solo.

    /usr/bin/python3 -I -B tools/false-positives.py [CARPETA]

Están en tools/popular.txt, cada uno con su versión. Se bajan de a uno y se leen de a dos, y no se corre nada de lo que traen:
se escriben en una carpeta temporal en la que nadie entra, y se borran al terminar de leerlos. En CARPETA, que ya existe, queda
cada uno comprimido, como se bajó, para no pedirlo la próxima vez.

No pregunta la fecha de ningún dominio ni mira la lista pública de sitios peligrosos: lo que saldría por eso no está aquí.

Sale con 1 si algo popular da «No lo clones», si son demasiados los proyectos con «Revisa antes» por algo que no es lo habitual,
o si algo no se pudo medir.
"""
import base64
import errno
import gzip
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/repos"), str(ROOT / "src/lib")]

from domain_checks import Seen, check  # noqa: E402
from download import SameServer, TooBig  # noqa: E402
from findings import CONCLUSIONS, DOMAINS, LEVELS, MAX_LINE, accept, conclude, explain  # noqa: E402

LIST = ROOT / "tools/popular.txt"
READER = ROOT / "src/repos/reader.py"
INDICATORS = ROOT / "src/lib/indicators.zsh"
CODELOAD, REGISTRY = "https://codeload.github.com/", "https://registry.npmjs.org/"
GROUPS = {"proyecto": "Proyectos populares", "paquete": "Paquetes populares de npm", "seguridad": "Proyectos de seguridad",
          "shell": "Proyectos de shell"}
POPULAR = ("proyecto", "paquete")  # los demás se cuentan, y no deciden
# Lo habitual no cambia la conclusión. De los avisos, se cuentan aparte las lecturas incompletas.
USUAL = ("compiled", "not_text", "too_big", "submodule", "limit")
MAX_ODD = 15  # proyectos con «Revisa antes» por algo más. Si suben, hay una regla que avisa de más

MAX_DOWNLOAD, MAX_MEMORY = 1_000_000_000, 2_000_000_000  # bytes. Son los límites de una lectura en el producto
MAX_ABOUT = 5_000_000  # bytes de lo que dice el registro de una versión
MAX_UNPACKED, MAX_ENTRIES = 3_000_000_000, 200_000  # más de lo que mira el lector: que se llegue a sus límites, y no a estos
WAIT, WAIT_READ = 900, 60  # segundos para una descarga, y para cada parte
PAUSE = 1  # segundos antes de cada una
AT_ONCE = 2  # lecturas
# Dos nombres que para una Mac son el mismo, y los que no admite. En un clon también faltan
NOT_IN_A_MAC = {errno.EEXIST, errno.ENOTDIR, errno.EILSEQ, errno.ENAMETOOLONG}

KEPT = re.compile(r"[0-9a-f]{64}\.tar\.gz")  # cómo termina el nombre de uno guardado
DOWNLOADING, LOOKING = threading.Lock(), threading.Lock()  # una descarga a la vez, y un ps
STOPPED = threading.Event()  # se interrumpió: lo que está a medias termina ya


class One(NamedTuple):
    group: str
    name: str
    version: str  # el commit, si es un proyecto


class Reading(NamedTuple):
    found: list
    missing: list
    seconds: float
    memory: int  # bytes
    skipped: int = 0  # lo que no se pudo escribir

    @property
    def end(self):
        return conclude(self.found, self.missing)

    @property
    def serious(self):
        return [one for one in self.found if one.level not in ("info", "solo")]

    @property
    def is_odd(self):
        return self.end == "review" and bool(self.missing or {one.code for one in self.serious} - {*USUAL})


def wanted(file):
    return [One(*line.split()) for line in file.read_text("utf-8").splitlines() if line and not line.startswith("#")]


# ---------- la descarga ----------
def fetch(url, file, limit):
    """Escribe en `file` lo que contesta una dirección, con un segundo intento si se corta. Si el servidor dice que no, no se
    insiste: puede ser su límite."""
    try:
        fetch_once(url, file, limit)
    except (EOFError, ConnectionError, http.client.HTTPException):
        file.seek(0)
        file.truncate()
        fetch_once(url, file, limit)


def fetch_once(url, file, limit):
    """`download` lo guardaría entero en la memoria."""
    time.sleep(PAUSE)
    until = time.monotonic() + WAIT
    request = urllib.request.Request(url, headers={"User-Agent": "research-script"})
    with urllib.request.build_opener(SameServer).open(request, timeout=WAIT_READ) as answer:
        for piece in iter(lambda: answer.read(1 << 16), b""):
            file.write(piece)
            if file.tell() > limit:
                raise TooBig()
            if time.monotonic() > until or STOPPED.is_set():
                raise TimeoutError()
        if answer.length:  # http.client no avisa que faltó una parte
            raise EOFError()


def fetch_package(one, file):
    """El de esa versión, si es el que anunció el registro."""
    about = io.BytesIO()
    fetch(f"{REGISTRY}{urllib.parse.quote(one.name, safe='@')}/{one.version}", about, MAX_ABOUT)
    dist = json.loads(about.getvalue())["dist"]
    if not dist["tarball"].startswith(REGISTRY):
        raise ValueError("el paquete está en otro sitio")
    fetch(dist["tarball"], file, MAX_DOWNLOAD)
    if "sha512-" + base64.b64encode(digest_of(file, "sha512").digest()).decode() not in dist["integrity"].split():
        raise ValueError("no es el paquete que anunció el registro")


def digest_of(file, kind):
    file.seek(0)
    digest = hashlib.new(kind)
    for piece in iter(lambda: file.read(1 << 16), b""):
        digest.update(piece)
    file.seek(0)
    return digest


def bring(one, folder):
    """El archivo comprimido de uno, abierto. Queda en `folder` con su suma en el nombre: si ya está y es el mismo, no se
    pide."""
    start = f"{one.group}-{one.name.replace('/', '+')}-{one.version}-"
    for path in folder.iterdir():
        if path.name.startswith(start) and KEPT.fullmatch(path.name, len(start)):
            if not path.is_symlink():
                file = path.open("rb")
                if path.name == f"{start}{digest_of(file, 'sha256').hexdigest()}.tar.gz":
                    return file
                file.close()
            path.unlink()
    file = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    try:
        with DOWNLOADING:
            if one.group == "paquete":
                fetch_package(one, file)
            else:
                fetch(f"{CODELOAD}{one.name}/tar.gz/{one.version}", file, MAX_DOWNLOAD)
        os.rename(file.name, folder / f"{start}{digest_of(file, 'sha256').hexdigest()}.tar.gz")
        return file
    except BaseException:
        file.close()
        os.unlink(file.name)
        raise


class Limited:
    """Lo que sale de un archivo comprimido, con un límite: con pocos bytes se pueden escribir muchos."""

    def __init__(self, file, limit):
        self.file, self.left = file, limit

    def read(self, size):
        piece = self.file.read(size)
        self.left -= len(piece)
        if self.left < 0:
            raise TooBig()
        return piece


def unpack(file, folder):
    """Escribe en `folder` lo que hay en un .tar.gz, y dice cuántas cosas no se pudieron escribir.

    Nada sale de la carpeta: una ruta que lo pide es un error. Los enlaces quedan como en un clon, lleven a donde lleven, pero
    se hacen al final, y así nunca hay uno en el camino de lo que se escribe. Ningún archivo se puede correr."""
    links, skipped = [], 0
    with gzip.GzipFile(fileobj=file) as whole:
        plain = Limited(whole, MAX_UNPACKED)
        with tarfile.open(fileobj=plain, mode="r|", bufsize=tarfile.BLOCKSIZE) as tar:
            for number, entry in enumerate(tar):
                if number >= MAX_ENTRIES:
                    raise TooBig()
                parts = entry.name.split("/")
                if entry.name.startswith("/") or ".." in parts:
                    raise ValueError("una ruta sale de la carpeta")
                path = os.path.join(folder, *parts[1:])  # la primera la puso quien armó el archivo
                try:
                    os.makedirs(path if entry.isdir() else os.path.dirname(path), exist_ok=True)
                    if entry.issym():
                        links.append((path, entry.linkname))
                    elif entry.isreg() and not entry.issparse():
                        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                        with open(fd, "wb") as copy:
                            shutil.copyfileobj(tar.extractfile(entry), copy)
                    elif not entry.isdir():
                        skipped += 1
                except OSError as error:
                    if error.errno not in NOT_IN_A_MAC:
                        raise
                    skipped += 1
        # Con una entrada dañada, tarfile termina como si fuera la última
        if any(piece.strip(b"\0") for piece in iter(lambda: plain.read(1 << 16), b"")):
            raise ValueError("el archivo está dañado")
    for path, target in links:
        try:
            os.symlink(target, path)
        except OSError as error:
            if error.errno not in NOT_IN_A_MAC:
                raise
            skipped += 1
    return skipped


# ---------- la lectura ----------
def indicators():
    """Las variables de indicators.zsh: el lector las recibe así, y ninguna más."""
    said = subprocess.run(["/bin/zsh", "-fc", 'source "$1" && env', "-", str(INDICATORS)], env={}, capture_output=True,
                          text=True, check=True, timeout=20).stdout
    return dict(line.split("=", 1) for line in said.splitlines() if "=" in line)


def wait_for(reader, is_over):
    """La memoria que llegó a usar. macOS no le pone un límite a un proceso: se mira con ps, como en tests/run.zsh."""
    while True:
        pid, reader.returncode, usage = os.wait4(reader.pid, os.WNOHANG)
        if pid:
            return usage.ru_maxrss
        with LOOKING:
            used = subprocess.run(
                ["/bin/ps", "-o", "rss=", "-p", str(reader.pid)], env={}, capture_output=True, text=True).stdout
        if is_over.wait(0.2) or STOPPED.is_set() or int(used.strip() or 0) * 1024 > MAX_MEMORY:
            os.kill(reader.pid, signal.SIGKILL)


def read(folder, environment):
    """Lo mismo que hace el producto: el lector en su propio proceso, y sus líneas miradas como el texto de un atacante."""
    start, is_over = time.monotonic(), threading.Event()
    reader = subprocess.Popen([sys.executable, "-I", "-B", str(READER), folder], cwd="/", env=environment,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    with ThreadPoolExecutor(1) as pool, reader.stdout:
        memory = pool.submit(wait_for, reader, is_over)
        try:
            raws, missing = accept(iter(lambda: reader.stdout.readline(MAX_LINE + 1), b""))
        finally:
            seconds = time.monotonic() - start
            is_over.set()
    seen = [Seen(raw.name, raw.path, raw.line, raw.code == "domain", False) for raw in raws if raw.code in DOMAINS]
    notes, _ = check(seen, date.today(), no_answer, None, 0)  # con 0 segundos no pregunta nada
    return Reading(explain(raws, notes), missing, seconds, memory.result())


def no_answer(url, seconds, limit):
    raise OSError("esta medida no pregunta nada")


def measure(one, environment, kept):
    folder = Path(tempfile.mkdtemp(prefix="mac-code-guard-"))
    try:
        with bring(one, kept or folder) as file:
            tree = folder / "tree"
            tree.mkdir()
            skipped = unpack(file, str(tree))
        return read(str(tree), environment)._replace(skipped=skipped)
    finally:
        shutil.rmtree(folder)


# ---------- lo que se cuenta ----------
def show(name, reading):
    """Una línea por cada cosa, para que una persona las mire."""
    if reading.skipped:
        print(f"{name}: {reading.skipped} cosas no se pudieron escribir, y no se leyeron")
    print(f"{name}: {CONCLUSIONS[reading.end].title}")
    for one in reading.found:
        if one.level == "info":
            continue
        also = f"también en {one.also}" if one.code == "autorun" and one.also else ""
        print("  " + " | ".join(filter(None, (
            name, one.level, one.code, one.place or "todo el repositorio", one.what, one.fragment or one.title, also))))
    for text in reading.missing:
        print(f"  {name} | sin completar | {text}")


def show_group(title, readings):
    ends = Counter(one.end for one in readings)
    print(f"\n== {title}: {len(readings)}")
    for end, said in CONCLUSIONS.items():
        print(f"{ends[end]:5}  {said.title}")
    print(f"{sum(one.is_odd for one in readings):5}  «{CONCLUSIONS['review'].title}» por algo más que {', '.join(USUAL)}")
    counts = Counter(what for one in readings for what in {(found.level, found.code, found.title) for found in one.found})
    print("Cuántos tienen cada cosa:" if counts else "No tienen nada.")
    for level in LEVELS:
        for (its_level, code, about), count in counts.most_common():
            if its_level == level:
                print(f"{count:5}  {level:<11}  {code:<20}  {about}")


def main(file=LIST, kept=None):
    environment, readings, failed = indicators(), {}, []
    STOPPED.clear()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        waiting = {one: pool.submit(measure, one, environment, kept) for one in wanted(file)}
        try:
            for one, reading in waiting.items():
                try:
                    readings[one] = reading.result()
                except Exception as error:  # noqa: BLE001  (uno que falla no detiene a los demás, y se dice)
                    failed.append(one.name)
                    print(f"{one.name}: no se pudo medir ({ascii(error)[:200]})", flush=True)
                    continue
                show(one.name, readings[one])
                sys.stdout.flush()
        except BaseException:
            STOPPED.set()
            for reading in waiting.values():
                reading.cancel()
            raise
    for group, title in GROUPS.items():
        if any(one.group == group for one in wanted(file)):
            show_group(title, [reading for one, reading in readings.items() if one.group == group])
    slowest = sorted(readings, key=lambda one: -readings[one].seconds)[:3]
    print("\nLo que más tardó: " + ", ".join(
        f"{one.name} ({readings[one].seconds:.1f} s, {readings[one].memory // 1_000_000} MB)" for one in slowest))
    print("No se preguntó la fecha de ningún dominio, ni se miró la lista pública de sitios peligrosos.")
    wrong = [one.name for one, reading in readings.items() if one.group in POPULAR and reading.end == "no"]
    if wrong:
        print(f"«{CONCLUSIONS['no'].title}» para algo popular: {', '.join(wrong)}")
    odd = [one.name for one, reading in readings.items() if one.group == "proyecto" and reading.is_odd]
    if len(odd) > MAX_ODD:
        print(f"«Revisa antes» por algo más en {len(odd)} proyectos, y el máximo es {MAX_ODD}: {', '.join(odd)}")
    if failed:
        print(f"No se pudieron medir {len(failed)}: {', '.join(failed)}")
    return 1 if wrong or failed or len(odd) > MAX_ODD else 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # así también se borra la carpeta temporal
    sys.exit(main(kept=Path(sys.argv[1]).resolve(strict=True) if sys.argv[1:] else None))
