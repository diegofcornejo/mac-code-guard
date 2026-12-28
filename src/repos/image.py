"""La imagen del sandbox, descargada de la distribución protegida y comprobada por su huella.

El manifiesto (sandbox/image.lock) y la receta (sandbox/Containerfile) son de la distribución protegida, no del proyecto
que se analiza. Un manifiesto que no tenga esa forma exacta, o una imagen que no coincida con su huella, se rechaza antes de
cargar nada. La imagen se guarda en una caché privada por versión, con escritura atómica: una descarga corrompida o cortada
nunca sustituye a una imagen válida.
"""
import hashlib
import json
import os
import re
import tempfile
from typing import Dict, List, NamedTuple, Protocol, Tuple

VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_MANIFEST = 64 * 1024  # bytes; el manifiesto es chico, y uno enorme es de un atacante
FIELDS = {"v", "guard", "images", "base", "tools"}  # base y tools son el inventario; lo que se comprueba es images


class BadImage(ValueError):
    """La imagen no se puede cargar: manifiesto ajeno, versión sin fijar o huella que no coincide."""


class Image(NamedTuple):
    """La imagen que se entrega, identificada por su arquitectura, la versión del guard y su huella."""
    arch: str
    version: str
    fingerprint: str  # SHA-256 del archivo de imagen


class Progress(Protocol):
    def report(self, done: int, total: int, used: int) -> None:
        """Bytes descargados, total y espacio ocupado hasta ahora."""
        ...


class Source(Protocol):
    """El origen de la distribución protegida, nunca datos del proyecto analizado."""

    def manifest(self) -> bytes:
        """El manifiesto fijado (image.lock), de la distribución protegida."""
        ...

    def fetch(self, arch: str, progress: Progress) -> bytes:
        """Descarga el archivo de imagen para esa arquitectura, informando el progreso."""
        ...

    def cache(self, version: str) -> str:
        """La carpeta privada de la caché para esa versión del guard. Distinta por versión."""
        ...


def _once(pairs: List[Tuple[str, object]]) -> Dict[str, object]:
    found = dict(pairs)
    if len(found) < len(pairs):
        raise ValueError("un nombre está dos veces")
    return found


def _manifest(manifest: bytes) -> Dict[str, object]:
    """El manifiesto protegido, con su forma exacta. Cualquier otra cosa es un dato ajeno."""
    if type(manifest) is not bytes or len(manifest) > MAX_MANIFEST:
        raise BadImage
    try:
        value = json.loads(manifest.decode("ascii"), object_pairs_hook=_once,
                           parse_int=lambda digits: int(digits) if len(digits) < 10 else -1)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise BadImage from None
    if type(value) is not dict or not ({"v", "guard", "images"} <= set(value) <= FIELDS):
        raise BadImage
    if type(value["v"]) is not int or value["v"] != 1:
        raise BadImage
    if type(value["guard"]) is not str or not VERSION.fullmatch(value["guard"]):
        raise BadImage
    if "base" in value and type(value["base"]) is not str:
        raise BadImage
    if "tools" in value:
        tools = value["tools"]
        if type(tools) is not dict or not tools:
            raise BadImage
        for name, entry in tools.items():
            if type(name) is not str or not name or type(entry) is not dict or "version" not in entry:
                raise BadImage
    images = value["images"]
    if type(images) is not dict or not images:
        raise BadImage
    for name, fingerprint in images.items():
        if type(name) is not str or not name or type(fingerprint) is not str \
                or not SHA256.fullmatch(fingerprint):
            raise BadImage
    return value


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        raise BadImage from None
    return digest.hexdigest()


def verify_image(archive: str, manifest: bytes, arch: str) -> Image:
    """Comprueba el manifiesto y la huella del archivo antes de entregarlo. Nada se carga si algo no coincide."""
    value = _manifest(manifest)
    if type(arch) is not str or arch not in value["images"]:
        raise BadImage
    fingerprint = _sha256_file(archive)
    if fingerprint != value["images"][arch]:
        raise BadImage
    return Image(arch, value["guard"], fingerprint)


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def prepare_image(source: Source, arch: str, progress: Progress) -> Image:
    """Descarga desde el origen fijado y comprueba antes de guardar. La caché es privada por versión y se escribe de una vez."""
    manifest = source.manifest()
    guard = _manifest(manifest)["guard"]
    directory = source.cache(guard)
    if type(directory) is not str or not directory:
        raise BadImage
    path = os.path.join(directory, arch)
    try:
        return verify_image(path, manifest, arch)
    except BadImage:
        pass
    data = source.fetch(arch, progress)
    if type(data) is not bytes:
        raise BadImage
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError:
        raise BadImage from None
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix="." + arch + ".", suffix=".tmp")
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        image = verify_image(tmp, manifest, arch)  # comprobar antes de mover: nunca se sustituye una imagen válida
        os.replace(tmp, path)
        tmp = None
        return image
    except OSError:
        raise BadImage from None
    finally:
        if tmp is not None:
            _unlink(tmp)
