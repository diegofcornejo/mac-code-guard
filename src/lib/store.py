"""Única puerta de escritura a la carpeta de datos.

La vigilancia tiene Acceso total al disco y escribe en una carpeta que cualquier
programa del usuario puede modificar. Por eso nada de aquí sigue enlaces: ni en la
ruta de la carpeta, ni en los archivos que contiene.

Límite conocido: un archivo ajeno que alguien mueva (no enlace) a la carpeta mientras
se abre, y luego saque, pasa las revisiones. macOS no ofrece forma de distinguirlo.

Uso: store.py DATA write|read|remove NAME   (write recibe el texto por stdin)
Sale con 1 si read no encuentra el archivo, 2 si el uso es incorrecto, 4 si pasa del límite o en su lugar hay algo que
no es un archivo normal, y 3 si falla por otra cosa.
"""
import contextlib
import errno
import fcntl
import os
import stat
import sys
import time
from typing import Iterator, Optional, Union

# De <sys/fcntl.h>; Python 3.9 no la expone. Falla si cualquier parte de la ruta es
# un enlace, y no solo la última como O_NOFOLLOW.
O_NOFOLLOW_ANY = 0x20000000

# Enlaces que trae macOS en la raíz; son los únicos que se aceptan.
SYSTEM_ALIASES = ("/var", "/tmp", "/etc")

MAX_BYTES = 32 * 1024 * 1024  # el registro, que es lo más grande, no pasa de 5 MB
# La línea base va a los hallazgos. Una de verdad no pasa de unos cientos de KB. En los dos siguientes, npm-guard deja lo más
# nuevo. En el de los navegadores cabe todo lo que puede encontrar una revisión, y la app lee hasta ahí (Browsers.swift).
LIMITS = {
    "baseline.txt": 1024 * 1024, "projects.json": 1024 * 1024, "npm-answers.json": 256 * 1024, "browsers.json": 256 * 1024,
}
OPEN_ATTEMPTS = 5


class StoreError(Exception):
    """Base de los errores propios."""


class UnsafePath(StoreError):
    """La ruta podría llevar a leer o escribir fuera de la carpeta de datos."""


class LockTimeout(StoreError):
    """Otro proceso no soltó el turno a tiempo."""


class FileTooLarge(StoreError):
    """El archivo pasa del límite."""


def _resolve_system_alias(path: str) -> str:
    path = os.path.abspath(path)
    for alias in SYSTEM_ALIASES:
        if path == alias or path.startswith(alias + "/"):
            return "/private" + path
    return path


def _open_folder(path: str, dir_fd: Optional[int] = None) -> int:
    try:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY | O_NOFOLLOW_ANY, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise UnsafePath(f"{path}: es un enlace o no es una carpeta") from error
        raise


class Store:
    """Archivos de una carpeta privada. La carpeta se crea si falta; su carpeta padre, no.

    Con `create=False` la deja como está, y si falta lanza FileNotFoundError.
    """

    def __init__(self, path: str, create: bool = True) -> None:
        parent, name = os.path.split(_resolve_system_alias(path))
        parent_fd = _open_folder(parent)
        try:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, 0o700, dir_fd=parent_fd)
            self._fd = _open_folder(name, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
        if os.fstat(self._fd).st_uid != os.getuid():
            raise UnsafePath(f"{path}: la carpeta es de otro usuario")
        if create:
            os.fchmod(self._fd, 0o700)

    def __del__(self) -> None:
        if hasattr(self, "_fd"):
            os.close(self._fd)

    def read(self, name: str, limit: Optional[int] = None) -> Optional[str]:
        """Devuelve None si no existe. Los bytes dañados se reemplazan, no fallan. Sin `limit`, vale el de LIMITS."""
        limit = LIMITS.get(name, MAX_BYTES) if limit is None else limit
        try:
            fd = self._open(name, os.O_RDONLY)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as file:
            content = file.read(limit + 1)
        if len(content) > limit:
            raise FileTooLarge(f"{name}: pasa de {limit} bytes")
        return content.decode("utf-8", "replace")

    def lines(self, name: str, limit: int) -> Iterator[bytes]:
        """Las líneas de un archivo, de a una: para uno que entero ocuparía mucha memoria. FileNotFoundError si no existe."""
        with os.fdopen(self._open(name, os.O_RDONLY), "rb") as file:
            if os.fstat(file.fileno()).st_size > limit:
                raise FileTooLarge(f"{name}: pasa de {limit} bytes")
            yield from file

    def write(self, name: str, content: Union[str, bytes]) -> None:
        """Reemplaza el archivo completo: quien lo lea ve el contenido viejo o el nuevo."""
        content = content if isinstance(content, bytes) else content.encode("utf-8", "replace")
        if len(content) > LIMITS.get(name, len(content)):  # después no se podría leer
            raise FileTooLarge(f"{name}: pasa de {LIMITS[name]} bytes")
        self._inspect(name)
        temporary = f".{os.urandom(8).hex()}.tmp"
        fd = self._open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(content)
            os.replace(temporary, name, src_dir_fd=self._fd, dst_dir_fd=self._fd)
        except BaseException:
            with contextlib.suppress(OSError):  # que no tape el error original
                os.unlink(temporary, dir_fd=self._fd)
            raise

    def append(self, name: str, text: str) -> None:
        with os.fdopen(self._open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND), "ab") as file:
            file.write(text.encode("utf-8", "replace"))

    def remove(self, name: str) -> None:
        """No hace nada si no existe."""
        self._inspect(name)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=self._fd)

    @contextlib.contextmanager
    def lock(self, timeout: float = 10) -> Iterator[None]:
        """Turno exclusivo entre procesos. No se puede anidar: se esperaría a sí mismo.

        Cualquier programa del usuario puede quedarse con el turno, así que la espera
        tiene límite: al pasar `timeout` segundos lanza LockTimeout.
        """
        fd = self._open("lock", os.O_WRONLY | os.O_CREAT)
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise LockTimeout(f"otro proceso tiene el turno desde hace {timeout} s") from None
                    time.sleep(0.02)
            yield
        finally:
            os.close(fd)

    def _inspect(self, name: str) -> None:
        """Rechaza un nombre inseguro, o lo que haya en él si no es un archivo propio."""
        if name in ("", ".", "..") or "/" in name or "\0" in name:
            raise UnsafePath(f"{name!r}: nombre no válido")
        with contextlib.suppress(FileNotFoundError):
            self._require_own_file(name, os.lstat(name, dir_fd=self._fd))

    def _open(self, name: str, flags: int) -> int:
        # Un `write` normal de otro proceso también cambia el archivo mientras se abre;
        # por eso se reintenta antes de darlo por inseguro.
        for attempt in range(1, OPEN_ATTEMPTS + 1):
            self._inspect(name)
            try:
                # O_NONBLOCK evita quedarse esperando si ponen una tubería.
                fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=self._fd)
            except OSError as error:
                if error.errno in (errno.ELOOP, errno.ENXIO):
                    raise UnsafePath(f"{name}: es un enlace o una tubería") from error
                # Si varios procesos crean el mismo archivo a la vez, macOS puede contestar que no existe.
                if error.errno == errno.ENOENT and flags & os.O_CREAT and attempt < OPEN_ATTEMPTS:
                    continue
                raise
            try:
                if self._is_still(name, fd):
                    return fd
            except BaseException:
                os.close(fd)
                raise
            os.close(fd)
        raise UnsafePath(f"{name}: cambia cada vez que se abre")

    def _is_still(self, name: str, fd: int) -> bool:
        """Si lo abierto es un archivo propio y sigue siendo el único con ese nombre.

        Revisar solo el descriptor no basta: podría ser un enlace duro a otro archivo,
        borrado justo después de abrirlo para que el conteo vuelva a 1.
        """
        opened = os.fstat(fd)
        self._require_own_file(name, opened)
        try:
            current = os.lstat(name, dir_fd=self._fd)
        except FileNotFoundError:
            return False
        return os.path.samestat(opened, current) and current.st_nlink == 1

    @staticmethod
    def _require_own_file(name: str, info: os.stat_result) -> None:
        if not stat.S_ISREG(info.st_mode):
            raise UnsafePath(f"{name}: es un enlace o no es un archivo")
        if info.st_nlink > 1:
            raise UnsafePath(f"{name}: tiene más de un enlace duro")
        if info.st_uid != os.getuid():
            raise UnsafePath(f"{name}: es de otro usuario")


def read_only(path: str, name: str, limit: Optional[int] = None) -> Optional[str]:
    """Lee un archivo sin crear ni cambiar nada. None si no existe el archivo o la carpeta."""
    try:
        return Store(path, create=False).read(name, limit)
    except FileNotFoundError:
        return None


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[2] not in ("write", "read", "remove"):
        print("Uso: store.py DATA write|read|remove NAME", file=sys.stderr)
        return 2
    data, command, name = sys.argv[1:]
    try:
        if command == "write":
            Store(data).write(name, sys.stdin.buffer.read().decode("utf-8", "replace"))
        elif command == "remove":
            Store(data).remove(name)
        else:
            text = read_only(data, name)
            if text is None:
                return 1
            sys.stdout.buffer.write(text.encode("utf-8"))
            sys.stdout.buffer.flush()
    except Exception as error:  # sin capturar saldría con 1, que significa «no existe»
        print(f"store.py: {str(error) or type(error).__name__}", file=sys.stderr)
        return 4 if isinstance(error, (FileTooLarge, UnsafePath)) else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
