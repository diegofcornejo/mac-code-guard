"""Cómo se lee el texto de un script: qué palabras tiene, a qué carpetas cambia y a dónde lleva cada ruta.

Lo pudo escribir un atacante: nada se corre, y todo tiene un límite.
"""
import errno
import functools
import itertools
import os
import re
from typing import Dict, Iterable, Iterator, List, Optional

CALLS = re.compile(r"\b(?:npm|pnpm|yarn|bun|run)")  # npm run x, yarn x, run-s x y
YARN_ALONE = re.compile(r"\byarn(?:pkg)?(?=\s*(?:$|[;&|)\"'`]|\s-))", re.M)  # también instala, sin decirlo
AND_TEST = ("it", "cit", "sit", "install-test", "install-ci-test", "clean-install-test")
AS_INSTALL = ("i", "ci", "clean-install", "install-clean", *AND_TEST)
INSTALLS = ("install", "prepublish", "prepare")  # los que corre `npm install`, con sus pre y sus post
OTHER_NAMES = {  # los scripts que npm corre con otro nombre, o con una parte del suyo
    "test": ("t", "tes", "tst", *AND_TEST), "stop": ("sto", "restart"), "start": ("restart",),
    "install": AS_INSTALL, "prepublish": ("install", *AS_INSTALL), "prepare": ("install", *AS_INSTALL)}
# La de «cd x». No una que empiece con / o ~, que puede cambiar sin que cambie el proyecto
FOLDER = re.compile(r"\b(?:cd|pushd)\s+(?:--\s+)?[\"']?([^\s\"'`;&|()<>$~/][^\s\"'`;&|()<>]*)")
MAX_FOLDERS = 32  # de un script. Con más, o con más palabras, no se sabe qué corre
# Lo mismo, y las opciones de npm, pnpm, yarn y bun para correr un script de otra carpeta
CALLED_FROM = re.compile(r"(?:\b(?:cd|pushd)\s+(?:--\s+)?|(?<!\S)(?:--cwd|--prefix|--dir|-C)[\s=]+"
                         r"|\byarn(?:pkg)?\s+(?=[^\s@]*/))[\"']?([^\s\"'`;&|()<>]+)")
# Y las variables con las que npm y pnpm hacen lo mismo
FOLDER_VARIABLE = re.compile(r"\bp?npm_config_(?:workspace\w*|filter\w*|recursive|prefix|dir)\b", re.I)
# Las que nombran uno del área de trabajo, y las palabras con las que corre el de todos
MEMBERS = ("workspace", "--workspace", "-w", "--filter", "-F")
EVERYONE = ("workspaces", "--workspaces", "-ws", "recursive", "--recursive", "lerna", "turbo", "nx")
ROOT_ONLY = ("-T", "--top-level", "--workspace-root")
WORDS = re.compile(r"[^\s\"'`;&|()<>=,]+")
MAX_WORDS = 1000  # de un script
MAX_CALLED = 5_000_000  # letras de los que llama uno: con turbo, el «build» de miles de paquetes
MAX_NAMED = 10_000  # archivos o carpetas que se encuentran con lo que dice uno: cada palabra se busca en cada carpeta
MAX_NAMED_BY_ALL = 100_000  # lo mismo, entre todos los que llama uno
MAX_LINKS, MAX_PATH, MAX_PART = 32, 1024, 255  # como macOS


def moves_in(text: str, pattern: "re.Pattern[str]" = CALLED_FROM) -> List["re.Match[str]"]:
    """Los cambios de carpeta de un script. Si pasa el límite, uno más."""
    return list(itertools.islice(pattern.finditer(text), MAX_FOLDERS + 1))


def all_words(text: str) -> Iterator[str]:
    return (word[0] for word in WORDS.finditer(text))


def words_in(text: str) -> List[str]:
    """Las de un script. Si pasa el límite, una más."""
    return list(itertools.islice(all_words(text), MAX_WORDS + 1))


def is_too_long(path: str) -> bool:
    """Si macOS no acepta esa ruta, aunque el archivo exista."""
    return len(path.encode("utf-8", "replace")) >= MAX_PATH


def is_there(path: str) -> Optional[bool]:
    """Si hay algo ahí. None si no se puede ver: por falta de permiso, o porque macOS no acepta esa ruta, que es muy larga o
    pasa por demasiados enlaces."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError as error:  # ningún nombre es tan largo: ahí no hay nada
        is_name = not is_too_long(path) or any(len(part) > MAX_PART for part in path.split("/"))
        return False if error.errno == errno.ENAMETOOLONG and is_name else None
    return True


def folder_in(folder: str, name: str) -> str:
    """La carpeta a la que lleva `name` desde otra, las dos sin enlaces. "" si no hay. Va de a un paso, como el disco: lo que
    está escrito puede no caber en una ruta, y a donde lleva sí. Si eso no se puede ver, da la ruta hasta ahí."""
    for part in name.split("/"):
        if part == "..":
            folder = os.path.dirname(folder)
        elif part not in ("", "."):
            folder = os.path.join(folder, part)
            folder = os.path.realpath(folder) if os.path.islink(folder) else folder
            if not os.path.isdir(folder):
                return folder if is_there(folder) is None else ""
    return folder


def file_in(folder: str, name: str) -> str:
    """Lo mismo con la carpeta de un archivo."""
    before, _, last = name.rpartition("/")
    place = folder_in("/" if name[0] == "/" else folder, before)
    return os.path.join(place, last) if place else ""


def places_in(folder: str, moves: Iterable[str]) -> Dict[str, str]:
    """Las carpetas donde puede estar un script de esa con esos «cd»: cada una, desde la suya y desde la anterior. Va cómo se
    llama en el sello, que es como está escrita si macOS la encuentra así, y cuál es de verdad. También las que solo encuentra
    la shell: cuenta los «..» en lo que se escribió, y si no hay una carpeta se queda donde estaba. Si una no se puede ver, no
    se sabe dónde corre lo que sigue, y termina ahí."""
    start = here = shell = os.path.realpath(folder)
    places, known, written = {"": start}, {start}, ""
    # Un archivo hostil puede ir y volver cien mil veces
    look, real = (functools.lru_cache(maxsize=1000)(one) for one in (folder_in, os.path.realpath))
    for name in moves:
        here = here and look(here, name)
        written = written if is_too_long(os.path.join(folder, written)) else os.path.join(written, name)
        for one, place in ((name, look(start, name)), (written, here)):
            if place:
                places.setdefault(one if os.path.isdir(os.path.join(folder, one)) else place, place)
                known.add(place)
        here = here if os.path.isdir(here) else ""
        there = os.path.normpath(os.path.join(shell, name))
        shell, is_lost = there if os.path.isdir(there) else shell, is_there(there) is None
        place = there if is_lost else real(shell)
        if place not in known:
            known.add(place)
            places[place] = place
        if is_lost or len(places) > MAX_NAMED:
            break
    return places
