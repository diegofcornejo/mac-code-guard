"""Qué repositorio nombra la dirección que pega la persona.

La pudo escribir un atacante, y lo que sale de aquí termina en órdenes de git. Lo que no tiene una forma conocida se rechaza,
y la negativa no repite nada de la dirección, que puede traer una contraseña.
"""
import re
from typing import Iterable, NamedTuple, Tuple

MAX_ADDRESS = 2048
SITES = ("github.com", "gitlab.com", "bitbucket.org")  # en ellos da igual escribir el dueño con mayúsculas o sin ellas
TWO_PARTS = ("github.com", "bitbucket.org")  # siempre dueño/nombre. En los demás, el dueño puede ser grupo/subgrupo
PAGES = ("tree", "blob", "src")  # las páginas que muestran una rama

VISIBLE = re.compile(r"[!-~]*")
SCHEME = re.compile(r"([a-z][a-z0-9+.-]*)://", re.I)
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
SERVER = re.compile(rf"(?=.{{1,253}}\Z)(?:{LABEL}\.)+(?!localhost\Z)[a-z]{{2,63}}")
PART = re.compile(r"(?!-|\.{1,2}\Z)[A-Za-z0-9._-]+")
REST_PART = re.compile(r"(?!-|\.\Z)[A-Za-z0-9._@+-]+")


class Refused(Exception):
    """La dirección no se acepta. El texto es para la persona."""


class Address(NamedTuple):
    host: str
    owner: str
    name: str
    rest: str  # la rama y quizás una carpeta, sin separar: solo el repositorio sabe dónde termina la rama
    is_ssh: bool

    @property
    def https(self) -> str:
        return f"https://{self.shown}.git"

    @property
    def ssh(self) -> str:
        return f"git@{self.host}:{self.owner}/{self.name}.git"

    @property
    def owner_key(self) -> str:
        """Con lo que se compara un dueño. En un servidor cualquiera, dos pueden distinguirse solo por las mayúsculas."""
        return f"{self.host}/{self.owner.lower() if self.host in SITES else self.owner}"

    @property
    def shown(self) -> str:
        return f"{self.host}/{self.owner}/{self.name}"


def _refused(what: str) -> Refused:
    return Refused(f"La dirección {what}: copia la de la página principal del repositorio.")


def _split(text: str) -> Tuple[bool, str, str]:
    """Si va por ssh, el servidor con lo que tenga alrededor, y el camino."""
    before, colon, path = text.partition(":")
    if colon and "@" in before and "/" not in before:  # git@servidor:dueño/nombre
        return True, before, path
    found = SCHEME.match(text)
    scheme = found[1].lower() if found else "https"
    if scheme not in ("https", "ssh"):
        raise _refused("no empieza por https:// ni por git@")
    after = text[found.end():] if found else text
    if scheme == "https":
        after = re.split("[?#]", after, maxsplit=1)[0]
    server, _, path = after.partition("/")
    return scheme == "ssh", server, path


def _host(server: str, is_ssh: bool) -> str:
    account, at, host = server.rpartition("@")
    if at and not (is_ssh and account == "git"):
        raise _refused("lleva datos de una cuenta antes de la «@»")
    if is_ssh and not at:  # git entraría con el nombre de usuario de la Mac
        raise _refused("no empieza por https:// ni por git@")
    host = host.lower()
    name, colon, _ = host.partition(":")
    if colon and SERVER.fullmatch(name):
        raise _refused("tiene «:» después del servidor, como si llevara un puerto")
    if not SERVER.fullmatch(host):
        raise _refused("no tiene el nombre de un servidor, como github.com")
    return host[4:] if host.startswith("www.") and host[4:] in SITES else host


def _split_path(host: str, path: str) -> Tuple[str, str, str]:
    """El dueño, el nombre y la página, que puede estar vacía."""
    if host in TWO_PARTS:
        owner, _, after = path.partition("/")
        name, _, page = after.partition("/")
    else:
        repository, _, page = path.partition("/-/")
        owner, _, name = repository.rpartition("/")
    return owner, name[:-4] if name.endswith(".git") else name, page


def _is_part(text: str) -> bool:
    """Si puede ser un dueño o un nombre. «.git» no: esa carpeta sería la configuración de git de la carpeta donde se clone."""
    return bool(PART.fullmatch(text)) and not text.lower().endswith(".git")


def _check_rest(rest: str) -> None:
    if ".." in rest or not all(REST_PART.fullmatch(part) for part in rest.split("/")):
        raise _refused("tiene una rama o una carpeta que no se entiende")


def understand(text: str) -> Address:
    """El repositorio de esa dirección. Refused si no es seguro cuál es."""
    if len(text) > MAX_ADDRESS:
        raise _refused("es demasiado larga")
    text = text.strip(" \t\r\n")
    if not VISIBLE.fullmatch(text):
        raise _refused("tiene espacios o letras que no se aceptan")
    is_ssh, server, path = _split(text)
    host = _host(server, is_ssh)
    owner, name, page = _split_path(host, path.rstrip("/"))
    if not all(_is_part(part) for part in [*owner.split("/"), name]):
        raise _refused("no tiene un dueño y un nombre de repositorio válidos")
    kind, _, rest = page.partition("/")
    if page and (is_ssh or kind not in PAGES or not rest):
        raise _refused("es de otra página del repositorio")
    if rest:
        _check_rest(rest)
    return Address(host, owner, name, rest, is_ssh)


def pick_branch(rest: str, branches: Iterable[str]) -> Tuple[str, str]:
    """La rama y la carpeta. Una rama puede tener «/», así que gana la más larga que exista."""
    _check_rest(rest)
    branch = max((one for one in branches if f"{rest}/".startswith(f"{one}/")), key=len, default="")
    if not branch:
        raise _refused("tiene una rama que no está en el repositorio")
    return branch, rest[len(branch) + 1:]
