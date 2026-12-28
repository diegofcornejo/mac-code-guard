"""Qué pide un package.json cuando nombra un paquete: una versión, una carpeta, una dirección… Y qué versiones cumplen un
rango, como en semver.

Lo escribió otra persona, quizás para engañar. Lo que no tiene una forma conocida queda como «unknown», y quien lo usa
tiene que decirlo.
"""
import functools
import re
import unicodedata
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple
from urllib.parse import unquote

MAX_VERSION = 256  # el límite de semver
MAX_RANGE = 2000

# --- Versiones y rangos ---

SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?\Z", re.A)
# Solo las formas que escribe todo el mundo. Las demás, los gestores las leen de otra manera de la que parece: para npm,
# «^v 1.0.5» es solo la 1.0.5, y «1.x.3» es 1.x.
PLAIN = re.compile(r"[\w.+*^~<>=| \t-]*", re.A)
PARTIAL = r"v?(\d+|[xX*])(?:\.(\d+|[xX*])(?:\.(\d+|[xX*])(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?)?)?"
COMPARATOR = re.compile(rf"(\^|~>?|[<>]=?|=)?\s*{PARTIAL}(?:\s+|$)", re.A)
HYPHEN = re.compile(rf"\s*{PARTIAL}\s+-\s+{PARTIAL}\s*", re.A)
ANY = ("", "*")  # para los gestores, cualquier versión sirve, también las de prueba

Key = Tuple[int, int, int, int, tuple]
Limits = Tuple[Tuple[str, Key], ...]  # (">=", clave) y ("<", clave): tienen que cumplirse todos


def _prerelease(text: str) -> tuple:
    return tuple((0, int(one), "") if one.isdigit() else (1, 0, one) for one in text.split("."))


def vkey(version: Optional[str]) -> Optional[Key]:
    """Con lo que se comparan dos versiones. None si no es una."""
    found = SEMVER.match(version or "") if len(version or "") <= MAX_VERSION else None
    if not found:
        return None
    return (int(found[1]), int(found[2]), int(found[3]), 0 if found[4] else 1, _prerelease(found[4]) if found[4] else ())


def is_pre(version: str) -> bool:
    key = vkey(version)
    return bool(key) and key[3] == 0


def _first(major: int, minor: int = 0, patch: int = 0) -> Key:
    """La más baja de todas las que empiezan así: 2.0.0-0."""
    return major, minor, patch, 0, ((0, 0, ""),)


def _is_mixed(parts: Sequence[Optional[str]]) -> bool:
    """Si después de una x hay un número, o el nombre de una versión de prueba."""
    is_free = [one in (None, "x", "X", "*") for one in parts[:3]]
    return is_free != sorted(is_free) or any(is_free) and bool(parts[3])


def _limits(operator: str, parts: Sequence[Optional[str]]) -> List[Tuple[str, Key]]:
    """Lo que quiere decir «^1.2», «>=1» o «1.x»."""
    major, minor, patch = (None if one in (None, "x", "X", "*") else int(one) for one in parts[:3])
    if major is None:
        return [("<", _first(0))] if operator in ("<", ">") else []
    is_short = minor is None or patch is None
    start = (major, minor or 0, 0 if is_short else patch, 0 if parts[3] and not is_short else 1,
             _prerelease(parts[3]) if parts[3] and not is_short else ())
    following = _first(major + 1) if minor is None else _first(major, minor + 1)  # la que sigue a todas las de 1 o de 1.2
    if operator in ("", "=") and not is_short:
        return [(">=", start), ("<=", start)]
    if operator == ">":
        return [(">=", (*following[:3], 1, ()))] if is_short else [(">", start)]
    if operator == ">=":
        return [(">=", start)]
    if operator == "<":
        return [("<", _first(major, minor or 0) if is_short else start)]
    if operator == "<=":
        return [("<", following) if is_short else ("<=", start)]
    if operator == "^" and minor is not None:
        following = _first(major + 1) if major else _first(0, minor + 1) if minor or is_short else _first(0, 0, patch + 1)
    return [(">=", start), ("<", following)]


@functools.lru_cache(maxsize=4096)
def limits_of(text: str) -> Optional[Tuple[Limits, ...]]:
    """Cada parte entre ||, con los límites que hay que cumplir. None si no es un rango."""
    if len(text) > MAX_RANGE or not PLAIN.fullmatch(text) or max(map(len, re.findall(r"\d+", text)), default=0) > 16:
        return None
    found = []
    for part in text.split("||"):
        part = " ".join(part.split())
        hyphen = HYPHEN.fullmatch(part)
        if hyphen and not _is_mixed(hyphen.groups()[:4]) and not _is_mixed(hyphen.groups()[4:]):
            found.append((*_limits(">=", hyphen.groups()[:4]), *_limits("<=", hyphen.groups()[4:])))
            continue
        limits: List[Tuple[str, Key]] = []
        position = 0
        while position < len(part):
            one = COMPARATOR.match(part, position)
            if not one or _is_mixed(one.groups()[1:]):
                return None
            limits += _limits((one[1] or "").replace("~>", "~"), one.groups()[1:])
            position = one.end()
        found.append(tuple(limits))
    return tuple(found)


def _meets(key: Key, limit: Tuple[str, Key]) -> bool:
    operator, other = limit
    if operator in (">=", ">"):
        return key >= other if operator == ">=" else key > other
    return key < other if operator == "<" else key <= other


def satisfies(version: str, text: str) -> Optional[bool]:
    """Si esa versión cumple ese rango. None si no se entiende el rango."""
    key = vkey(version)
    if not key:
        return False
    parts = limits_of(text)
    if parts is None:
        return None
    # Una versión de prueba solo cumple si el rango nombra otra de la misma versión.
    return any(all(_meets(key, limit) for limit in limits)
               and (key[3] == 1 or any(limit[1][3] == 0 and limit[1][:3] == key[:3] for limit in limits)) for limits in parts)


def lowest(text: str) -> Optional[Tuple[int, int]]:
    """La versión más baja que cumple ese rango, si todas las que cumplen son de la misma grande. None si no se sabe."""
    found = []
    for limits in limits_of(text) or ((),):
        low = max((key for operator, key in limits if operator[0] == ">"), default=None)
        high = min((key for operator, key in limits if operator[0] == "<"), default=None)
        if not low or not high or not low[3] or not low <= high <= _first(low[0] + 1):
            return None
        found.append(low[:2])
    return min(found) if len({major for major, _ in found}) == 1 else None


def is_older(version: str, text: str) -> Optional[bool]:
    """Si es más vieja que la primera que cumple ese rango. None si no se entiende alguno de los dos."""
    key, parts = vkey(version), limits_of(text)
    if key is None or parts is None:
        return None
    return all(any(limit[0] in (">=", ">") and not _meets(key, limit) for limit in limits) for limits in parts)


def is_tag(text: str) -> bool:
    """Si es una etiqueta, como «latest». Lo que parece una versión y no es un rango sencillo, como «1.x.3» o «vv1.0.5», no."""
    return bool(re.fullmatch(r"(?![vV]+[\d.xX*]|[xX](?:[\d.xX*]|$))[A-Za-z][\w.!~*'()-]*", text, re.A))


# --- Lo que se pide ---

PREFIX = re.compile(r"(?:file|link|portal|root|workspace):", re.I)
ARCHIVE = re.compile(r"\.(?:tgz|tar\.gz|tar)$", re.I)
GIT = re.compile(r"git[+:@]|ssh:|(?:github|gitlab|bitbucket|gist|sourcehut):|[^@/:\s]+@[^:./\s]+\.[^:\s]+:.", re.I)
SHORT_GIT = re.compile(r"[^\s@:/#.][^\s@:/#]*/(?!\.{1,2}(?:#|$))[^\s@:/#]+(?:#.*)?")  # usuario/repo
SITES = {"github": "github.com", "gitlab": "gitlab.com", "bitbucket": "bitbucket.org", "gist": "gist.github.com",
         "sourcehut": "git.sr.ht"}
SITE = re.compile(rf"({'|'.join(SITES)}):(?!//)(?:.*@)?", re.I)
# git+ssh://algo:algo@sitio/x. Si npm no conoce el sitio, o ahí no ve un repositorio, le pasa a git lo que sigue a las barras, y
# git se conecta a lo que está antes de los dos puntos. GitHub.com, con mayúsculas, ahí no lo conoce. Si antes de los dos puntos
# hay una barra, para git es una carpeta
SCP = re.compile(r"(?i:git\+ssh)://(?:[^/#:]*/[^#:]*:|[^/#:]*:[^/#@]*@"
                 rf"(?!(?:www\.)?(?:{'|'.join(map(re.escape, SITES.values()))})/[\w-][\w.-]*/[\w-][\w.-]*(?:#[^%]*)?\Z))", re.A)
HOSTS = {"www.github.com": "github.com", "codeload.github.com": "github.com", "raw.githubusercontent.com": "github.com"}
AFTER_REPOSITORY = {  # lo que sigue al repositorio en la dirección de un archivo suyo
    "github.com": re.compile(r"(?<=/)([^/]+/[^/]+)/.*"), "bitbucket.org": re.compile(r"(?<=/)([^/]+/[^/]+)/.*"),
    # Solo desde el comienzo: si ahí no está, más adelante tampoco, y buscarlo en cada / de un texto largo tarda mucho
    "gitlab.com": re.compile(r"(?<=\A/)(?:api/v4/projects/)?(.+?)/(?:-|repository)/.*"),
    "gist.github.com": re.compile(r"(?<=/)[^/]+/([^/]+)"),
}
# En los sitios que conoce, npm decide por la ruta si es un repositorio o un archivo: las de cada uno
NPM_SITES = {
    "github.com": (r"[^/]+/[^/]+", r"[^/]+/[^/]+/(?!tree(?:/|\Z))[^/].*"),
    "bitbucket.org": (r"[^/]+/[^/]+", r"[^/]+/[^/]+/get/.*"), "git.sr.ht": (r"[^/]+/[^/]+", r"[^/]+/[^/]+/archive/.*"),
    "gist.github.com": (r"(?:[^/]+/)?[^/]+", r"[^/]+/[^/]+/raw(?:/.*)?"),
    "gitlab.com": (r"[^/]+(?:/[^/]+)+", r"[^/].*(?:/-/|/archive\.tar\.gz).*")}
PAGE = re.compile(r"https?:/+(?:[^/?#]*@)?([^/?#]*?)(?::\d*)?(?:/+([^?#]*))?(?:[?#]|\Z)", re.I | re.A)
UPWARDS = re.compile(r"(?:\A|/)(?:\.|%2e){1,2}(?:/|\Z)", re.I)
TAG = re.compile(r"[\w.!~*'()-]+", re.A)  # latest, next o cualquier cosa que no sea un rango, como «11.10.»
NAME = re.compile(r"(?:@[^\s/@:]+/)?[^\s/@:]+")


class Spec(NamedTuple):
    # "registry", "folder", "archive" (un .tgz de esta Mac), "git", "web", "workspace", "catalog" o "unknown". Con yarn también
    # "made": lo hace un programa del proyecto
    kind: str
    name: str = ""  # de «registry»: el paquete que se descarga, que puede no ser el nombre con el que se pide
    range: str = ""


def understand(name: str, text: str) -> Spec:
    """Qué quiere decir «nombre: texto» para npm, pnpm y bun."""
    text = text.strip()
    lower = text.lower()
    if lower.startswith("npm:"):
        real, _, wanted = text[5:].partition("@")
        real = text[4:5] + real
        inner = understand(real, "" if ":" in wanted else wanted)  # uno dentro de otro no se sigue: puede haber miles
        # npm:1.0.0 es otro paquete para npm, y una versión de este para los demás
        is_clear = NAME.fullmatch(real) and limits_of(real) is None and inner.kind == "registry" and ":" not in wanted
        return inner if is_clear else Spec("unknown")
    if lower.startswith("catalog:"):
        return Spec("catalog")
    if lower.startswith("workspace:"):
        return Spec("folder" if re.match(r"\.{0,2}/|~/", text[10:]) else "workspace")
    if PREFIX.match(text) or re.match(r"\.|/|~/", text):
        return Spec("archive" if ARCHIVE.search(text) and not lower.startswith(("link:", "portal:")) else "folder")
    if GIT.match(text) or SHORT_GIT.fullmatch(text):
        return Spec("unknown" if SCP.match(text) else "git")
    if re.match("https?://", lower):
        return Spec("web")
    if ":" in text or "\\" in text:
        return Spec("unknown")
    if "/" in text or ARCHIVE.search(text):
        return Spec("archive" if ARCHIVE.search(text) else "folder")
    return Spec("registry", name, text) if limits_of(text) is not None or TAG.fullmatch(text) else Spec("unknown")


def repository_of(address: str) -> str:
    """De qué repositorio de git viene, como github.com/u/r: sin la versión, la contraseña ni la forma de descargarlo. Vacío si
    no viene de uno. Ante una dirección rara queda entera: así no parece otra."""
    kind, text = understand("", address).kind, address.strip().partition("#")[0]
    if kind not in ("git", "web"):
        return ""
    site = SITE.match(text)
    if site:
        text = f"{SITES[site[1].lower()]}/{text[site.end():]}"
    elif SHORT_GIT.fullmatch(address.strip()):
        text = "github.com/" + text
    else:
        text = re.sub(r"^(?:git\+)?(?:[a-z]+://)?(?:[^/\\?]*@)?", "", text, flags=re.I)
        text = re.sub(r"^([^/:]+):(?!\d+/)", r"\1/", text)
    host, _, path = text.partition("/")
    host = HOSTS.get(host.lower(), host.lower())
    if host in AFTER_REPOSITORY:
        plain = unquote(path)
        if re.fullmatch(r"[\w.+~%@/?=&-]+", plain, re.A) and ".." not in plain:
            path = AFTER_REPOSITORY[host].sub(r"\1", "/" + plain)[1:].lower()
    elif kind == "web":
        return ""
    return re.sub(r"(?:\.git)?(?<!/)/*$", "", f"{host}/{path}")  # sin empezar en cada / de una fila de ellas


def is_git_in_npm(address: str) -> bool:
    """Si es la página de un repositorio en un sitio que npm conoce: la descarga con git, y para prepararlo corre sus scripts.
    De una escrita de una forma rara, que npm arregla antes de mirarla, se cree que sí."""
    found = PAGE.match(re.sub(r"[\t\r\n]", "", address.strip()).replace("\\", "/"))
    if not found:
        return False
    host = unicodedata.normalize("NFKC", unquote(found[1])).lower()
    paths = NPM_SITES.get(host[4:] if host.startswith("www.") else host)
    path = found[2] or ""
    return not re.fullmatch(r"[\w.:\[\]-]*", host, re.A) or paths is not None and (
        bool(UPWARDS.search(path)) or not re.fullmatch(paths[1], path))


def without_password(text: str) -> str:
    return re.sub(r"//[^/\s]*@", "//@", text)


def unwrapped(text: str) -> str:
    """Un «patch:» de yarn lleva adentro otra dirección, con unos signos escritos con %, y esa puede llevar otra. Se leen todas,
    para quitarle la contraseña a la última. Se quita en cada paso: en el que sigue, una / de la contraseña ya no llevaría %."""
    text = without_password(text)
    while text.startswith("patch:") and unquote(text) != text:  # termina: cada vez queda menos texto
        text = without_password(unquote(text))
    return text


MAX_TYPED = 2000  # nadie escribe una palabra así de larga
# Lo que va antes de «:» y no es el nombre de nadie
NOT_USERS = "bitbucket|builtin|catalog|exec|file|gist|git|github|gitlab|https?|jsr|link|npm|patch|portal|workspace"
# Las barras pueden faltar, o ser otras. La clave puede tener una, y un puerto no es una clave
TYPED_ADDRESS = re.compile(
    r"((?:https?|ssh|git|ftps?):[/\\]*|//)"
    r"(?:[^/\\]*@|[^/\\:@]*:(?!\d+(?:[/\\?#]|$))[^@]*@(?:[^/\\]*@)?)", re.I)
TYPED_USER = re.compile(rf"(^|[/\\@:=])(?!(?:{NOT_USERS}):)[^/\\@:=]+:[^/\\]*@", re.I)
# «?» y «#» también pueden venir codificados
TYPED_MARK = re.compile(r"(\?|%3F|%23)", re.I)
# Lo que sigue a # dice qué versión es, menos el valor de un nombre que no es de npm ni de yarn, como en #access_token=…
TYPED_VALUE = re.compile(
    r"(?:^|(?<=[&;?])|(?<=%3[Ff])|(?<=%23))(?!(?:semver|commit|tag|head|workspace|path|cwd)=)([^&;?=]*?(?:=|%3[Dd]))[^&;]+")


def without_typed_password(text: str) -> str:
    """Una palabra de una orden, para mostrarla. Puede estar mal escrita: también cuenta x@ana:clave@a.example/x, sin «//»."""
    if len(text) > MAX_TYPED:
        return re.split(r"[/\\@:=?#%]", text[:MAX_TYPED])[0] + "…"
    before, patch, after = text.partition("patch:")
    text = TYPED_USER.sub(r"\1@", TYPED_ADDRESS.sub(r"\1@", before + unwrapped(patch + after)))
    address, mark, revision = text.partition("#")
    place, question, asked = [*TYPED_MARK.split(address, 1), "", ""][:3]  # de lo que se le pide al servidor quedan los nombres
    asked = re.sub(r"([^&;=%]*=)[^&;]*|[^&;]+", lambda one: (one[1] or "") + "…", asked)
    return place + question + asked + mark + TYPED_VALUE.sub(r"\1…", revision)


def from_jsr(name: str, spec: str) -> Tuple[str, str]:
    """Lo que yarn 4 busca en el registro para «jsr:^1» o «jsr:@s/x@^1»: @jsr/x o @jsr/s__x. Lo mismo si no lo acepta."""
    real, wanted = name, spec[len("jsr:"):]
    if limits_of(wanted) is None:
        rest, _, limits = wanted[1:].partition("@")
        real, wanted = wanted[:1] + rest, limits
        if not NAME.fullmatch(real) or not limits or limits_of(limits) is None and not is_tag(limits):
            return name, spec
    return "@jsr/" + real.lstrip("@").replace("/", "__"), wanted


def revision_of(address: str) -> str:
    """Qué versión de su repositorio de git: el commit, o la dirección entera si es la de un archivo."""
    text, _, revision = address.strip().partition("#")
    return "" if not repository_of(address) else revision or (text if text.lower().startswith("http") else "")


def folders_in(text: str) -> List[str]:
    """Las carpetas que puede nombrar ese texto. Cada gestor entiende a su manera los / del comienzo y los %, así que
    valen todas."""
    found: Dict[str, None] = {}
    for one in (text, text.strip(), PREFIX.sub("", text.strip(), count=1)):
        for plain in (one, unquote(one), re.split("[?#]", one)[0]):
            rest = plain.lstrip("/")
            found.update(dict.fromkeys([plain, rest] if plain == rest else [plain, "/" + rest, rest]))
    return list(found)
