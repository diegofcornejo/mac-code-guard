"""Lo que el registro público dice de los paquetes que la persona deja correr scripts: qué piden, que es lo que van a buscar
sus instaladores, y la huella de cada versión. Sale de ahí, porque la lista del proyecto la pudo escribir un atacante.

La red está en npm-guard.py. Aquí se entiende la respuesta y se guarda: la de una versión no cambia nunca, y la de cualquiera vale
un día. A esa carpeta puede escribir cualquier programa de la persona: al leerlas se comprueban, y por una rara se pregunta otra vez.
"""
import base64
import contextlib
import json
import os
import re
import sys
import time
from typing import Dict, Iterator, List, NamedTuple, Optional, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from lockfiles import NAME  # noqa: E402
from store import LIMITS, Store, StoreError  # noqa: E402

FILE = "npm-answers.json"
DAY = 86400
ASKS = ("dependencies", "optionalDependencies", "peerDependencies")
HASH = re.compile(r"sha\d+-[\w+/]+={0,2}", re.A)

Question = Tuple[str, str]  # un paquete y su versión. "" es cualquiera


class Answer(NamedTuple):
    names: List[str]  # lo que pide
    hashes: List[str]  # de esa versión. Ninguna si es cualquiera
    at: int


def names_in(version: Dict[str, object]) -> Iterator[str]:
    for group in ASKS:
        yield from dict(version.get(group) or {})


def checked(version: str, names: List[str], hashes: List[str], at: int) -> Answer:
    """Falla si no es lo que contesta el registro, o ya no vale."""
    age = time.time() - at
    if not (type(names) is type(hashes) is list and all(map(NAME.fullmatch, names)) and all(map(HASH.fullmatch, hashes))
            and bool(version) == bool(hashes) and -60 < age and (version or age < DAY)):
        raise ValueError
    return Answer(names, hashes, at)


def answer_of(document: Dict[str, object], name: str, version: str) -> Answer:
    if (document["name"], document["version"]) != (name, version):
        raise ValueError
    dist = document["dist"]
    short = [bytes.fromhex(dist["shasum"])] if dist.get("shasum") else []  # las listas viejas de npm solo tienen esa
    hashes = [*(dist.get("integrity") or "").split(), *("sha1-" + base64.b64encode(one).decode() for one in short)]
    return checked(version, list(names_in(document)), hashes, int(time.time()))


def is_from(text: str, hashes: List[str]) -> bool:
    """Si cada huella de esa entrada de la lista es una del registro: con cualquiera, npm puede sacar de su caché otro paquete. Si el
    registro solo tiene la corta, la larga la puso npm al descargarlo, y no se puede comparar."""
    is_short = all(one.startswith("sha1-") for one in hashes)
    found = {one.partition("?")[0] for one in text.split()}
    return {one for one in found if not is_short or not one.startswith("sha512-")} <= set(hashes)


def read_answers(store: Optional[Store]) -> Dict[Question, Answer]:
    found = {}
    with contextlib.suppress(StoreError, OSError, ValueError, TypeError, RecursionError):
        for name, version, *answer in json.loads(store and store.read(FILE) or "[]"):
            with contextlib.suppress(ValueError):  # la que ya no vale no se lleva a las demás
                found[name, version] = checked(version, *answer)
    return found


def keep_answers(store: Optional[Store], answers: Dict[Question, Answer]) -> None:
    """Las más nuevas, hasta donde quepan. Si no se pueden guardar, se pregunta otra vez."""
    with contextlib.suppress(StoreError, OSError):
        if store and answers:
            with store.lock(1):
                found = sorted({**read_answers(store), **answers}.items(), key=lambda one: -one[1].at)
                lines = [json.dumps([*question, *answer]) for question, answer in found]
                while sum(map(len, lines)) + 2 * len(lines) > LIMITS[FILE]:
                    lines.pop()
                store.write(FILE, "[" + ",\n".join(lines) + "]")
