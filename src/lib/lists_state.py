"""Lo que se sabe de las listas nuevas: cuándo se consultó y cuáles son distintas de las de esta Mac.

check-update.zsh corre `check` después de traer main: compara el manifiesto del repositorio (el archivo que se le pasa)
con las listas que valen en la raíz instalada (`etc/lists` y, si una no está ahí, `repos/data`) y guarda en
DATA/lists-check.json, junto a update.json:

    {"checked": "2026-12-29T10:00:00-03:00", "commit": "<40 hex, o «» si no se sabe>",
     "available": {"known.txt": {"sha256", "count", "date", "version"}}, "error": null}

`available` son solo las listas que cambiarían, con lo que dice el manifiesto del repositorio; el resto no está. Una
lista de la Mac que falta, que no se puede leer o que no valida cuenta como distinta —así se puede volver a la buena—
sin romper la consulta. `commit` es de dónde salió el manifiesto, si quien llama lo sabe.

Cuando la consulta falla (main sin el archivo, un manifiesto que no se entiende, o no se pudo guardar), este programa no
sabe nada nuevo: `failed` escribe el motivo en `error` y deja `checked`, `commit` y `available` como estaban. `error` es
un texto corto, en una línea, para la persona. Nada de acá toca las listas instaladas ni pide permisos.

Cualquier programa de la persona puede cambiar lists-check.json: lo que no se entiende cuenta como vacío, sin
excepción, y una consulta buena reemplaza todo. Nada de lo que se lee se ejecuta ni se interpreta.

Uso: lists_state.py check DATA MANIFIESTO ROOT [COMMIT]   sale con 0 si guardó, 1 si el manifiesto no sirve y 3 si no
                                                          pudo guardar; el motivo de un fallo va por stderr, en una línea
     lists_state.py failed DATA MOTIVO                    MOTIVO es una de las claves de REASONS o un texto corto
Sale con 2 si el uso es incorrecto.
"""
import hashlib
import json
import os
import re
import stat
import sys
from typing import Any, Dict, Optional, Sequence

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)  # con -I, Python no busca en la carpeta del programa

import lists_store  # noqa: E402
from events import iso, local_time, parse_object, parse_time  # noqa: E402
from store import Store, StoreError, read_only  # noqa: E402

STATE = "lists-check.json"
MAX_FILE = 64 * 1024  # bytes de lists-check.json, lo mismo que lee la app
MAX_MANIFEST = 64 * 1024  # bytes del manifiesto candidato
MAX_ERROR = 200  # caracteres del motivo que ve la persona
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
# El motivo, para quien llama con una clave, y el texto que lee la persona.
REASONS = {
    "read": "No se pudo leer el manifiesto de listas del repositorio.",
    "other": "No se pudieron consultar las listas nuevas.",
}
USAGE = "Uso: lists_state.py check DATA MANIFIESTO ROOT [COMMIT] | lists_state.py failed DATA MOTIVO\n"


def empty() -> Dict[str, Any]:
    """El estado de una Mac donde todavía no se consultó nada."""
    return {"checked": None, "commit": "", "available": {}, "error": None}


def _clean(text: Any) -> str:
    """Un texto corto, en una línea y sin caracteres que engañen a la Terminal."""
    if not isinstance(text, str):
        return ""
    safe = "".join(letter if letter.isprintable() else " " for letter in text)
    return " ".join(safe.split())[:MAX_ERROR]


def _entry(name: str, entry: Any) -> Optional[Dict[str, Any]]:
    """La parte de una lista en el manifiesto, con los datos que sirven, o None si no sirve."""
    if lists_store.entry_errors(name, entry):
        return None
    return {key: entry[key] for key in lists_store.ENTRIES}


# --- Lo que se sabe ---


def load(data: str) -> Dict[str, Any]:
    """Lo que dice lists-check.json. Vacío si falta, está dañado, no se puede leer o no se entiende."""
    state = empty()
    try:
        raw = parse_object(read_only(data, STATE, MAX_FILE) or "") or {}
    except (StoreError, OSError):
        return state
    checked = raw.get("checked")
    if parse_time(checked):
        state["checked"] = checked
    commit = raw.get("commit")
    if isinstance(commit, str) and COMMIT.fullmatch(commit):
        state["commit"] = commit
    available = raw.get("available")
    if isinstance(available, dict):
        for name, entry in available.items():
            if name in lists_store.LISTS:
                good = _entry(name, entry)
                if good is not None:
                    state["available"][name] = good
    error = _clean(raw.get("error"))
    if error:
        state["error"] = error
    return state


def save(store: Store, state: Dict[str, Any]) -> None:
    store.write(STATE, json.dumps(state, ensure_ascii=False) + "\n")


# --- Consultar ---


def _sha(name: str, data_dir: str, overlay: str) -> Optional[str]:
    """La huella de la lista que vale en la Mac, o None si falta o no se puede leer."""
    try:
        raw = lists_store.read(name, data_dir, overlay)
    except (lists_store.Invalid, OSError):
        return None
    return hashlib.sha256(raw).hexdigest()


def _manifest_of(path: str) -> Dict[str, Any]:
    """El manifiesto candidato, ya revisado, o un ValueError con el motivo para la persona."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise ValueError(REASONS["read"]) from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError(REASONS["read"])
        pieces = []
        left = MAX_MANIFEST + 1
        while left > 0:
            piece = os.read(descriptor, min(left, 1 << 16))
            if not piece:
                break
            pieces.append(piece)
            left -= len(piece)
    except OSError as error:
        raise ValueError(REASONS["read"]) from error
    finally:
        os.close(descriptor)
    raw = b"".join(pieces)
    if len(raw) > MAX_MANIFEST:
        raise ValueError(REASONS["read"])
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("El manifiesto de listas del repositorio no se entiende.") from None
    document = parse_object(text)
    if document is None:
        raise ValueError("El manifiesto de listas del repositorio no se entiende.")
    problem = lists_store.manifest_errors(document)
    if problem:
        raise ValueError(problem)
    return document


def check(data: str, manifest_path: str, root: str, commit: str = "", *, data_dir: Optional[str] = None,
          overlay: Optional[str] = None) -> Dict[str, Any]:
    """Compara el manifiesto de `manifest_path` con las listas que valen en `root` y lo guarda en DATA.

    Lanza ValueError si el manifiesto no se puede leer o no sirve: entonces no se guarda nada y queda lo que se sabía.
    """
    manifest = _manifest_of(manifest_path)
    data_dir = data_dir if data_dir is not None else os.path.join(root, "repos", "data")
    overlay = overlay if overlay is not None else os.path.join(root, "etc", "lists")
    available: Dict[str, Dict[str, Any]] = {}
    for name in lists_store.LISTS:
        entry = manifest["lists"][name]
        if _sha(name, data_dir, overlay) == entry["sha256"]:
            continue
        available[name] = {key: entry[key] for key in lists_store.ENTRIES}
    state = {
        "checked": iso(local_time()),
        "commit": commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else "",
        "available": available,
        "error": None,
    }
    store = Store(data)
    with store.lock():
        save(store, state)
    return state


def failed(data: str, motive: str = "other") -> Dict[str, Any]:
    """Guarda por qué no se pudo consultar, sin cambiar lo que ya se sabía de la última consulta buena."""
    reason = REASONS.get(motive) or _clean(motive) or REASONS["other"]
    store = Store(data)
    with store.lock():
        state = load(data)
        state["error"] = reason
        save(store, state)
    return state


# --- La orden ---


def _usage() -> int:
    sys.stderr.write(USAGE)
    return 2


def main(arguments: Sequence[str]) -> int:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="backslashreplace")
    if not arguments:
        return _usage()
    command, rest = arguments[0], list(arguments[1:])
    if any(argument.startswith("-") for argument in rest):
        return _usage()
    if command == "check" and len(rest) in (3, 4):
        try:
            check(rest[0], rest[1], rest[2], rest[3] if len(rest) == 4 else "")
        except ValueError as error:
            print(_clean(str(error)) or REASONS["other"], file=sys.stderr)
            return 1
        except Exception:  # noqa: BLE001  (no se pudo guardar: no hay un motivo más preciso para la persona)
            print(REASONS["other"], file=sys.stderr)
            return 3
        return 0
    if command == "failed" and len(rest) == 2:
        try:
            failed(rest[0], rest[1])
        except Exception:  # noqa: BLE001
            print(REASONS["other"], file=sys.stderr)
            return 3
        return 0
    return _usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
