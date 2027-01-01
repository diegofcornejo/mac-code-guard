"""Versiones nuevas: guarda lo que check-update.zsh encontró en el clon y avisa una vez de cada versión.

Todo está en update.json. La app lee version, summary, error y checked, que es la hora de la última búsqueda buena.
Lo demás es de este programa: failed es el último día con un fallo en el registro y announced, la última versión que
se avisó.
Cualquier programa puede escribir ahí: lo que no se entiende cuenta como no sabido, y se busca o se avisa otra vez.

Uso: updates.py DATA recent           sale con 0 si la última búsqueda salió bien hace menos de 20 horas, y si no con 1
     updates.py DATA clone            imprime la ruta del clon; sale con 1 si config.json no la tiene
     updates.py DATA newest           imprime la versión que se encontró; sale con 1 si no es más nueva que la instalada
     updates.py DATA found CARPETA    guarda lo que hay en la última etiqueta: CARPETA tiene su VERSION y, si hay, su CHANGELOG.md
     updates.py DATA failed MOTIVO    guarda por qué no se pudo buscar: una de las claves de REASONS
found y failed imprimen el resultado para la persona. Sale con 2 si el uso es incorrecto y con 3 si algo falla.
"""
import json
import re
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con -I, Python no busca en la carpeta del programa

from advice import FAILURE, IF_REPEATED  # noqa: E402
from events import (  # noqa: E402
    MAX_TEXT, iso, local_time, log_event, parse_object, parse_time, read_version, visible,
)
from store import Store, StoreError, read_only  # noqa: E402

UPDATE = "update.json"
FIELDS = ("version", "summary", "error", "checked", "failed", "announced")
MAX_FILE = 64 * 1024  # lo mismo que lee la app
SEARCH_AGE = timedelta(hours=20)

VERSION = re.compile(r"[0-9]{1,4}(\.[0-9]{1,4}){2}")
SECTION = "Qué cambia para ti"
NO_EXPLANATION = "Esta versión no trae explicación."
# Va siempre primero, y lo que se corta es el final. Los cambios los escribe quien publica: si alguien le quita la cuenta,
# el aviso llega con su texto a todas las Mac.
NOTICE = (
    "Este aviso nunca te pide pegar un comando ni escribir una contraseña. Si más abajo te lo piden, no lo hagas. "
    "Todo lo que sigue lo escribió quien publicó la versión.")

# Iguales a los de app/bar/Model.swift, que encuentra el evento por su título.
TITLE = "Hay una versión nueva ({})"
ACTION = "Para instalarla, abre mac-code-guard y pulsa «Instalar»."

FAILED = "No se pudieron buscar actualizaciones: {}"
CALM = "La vigilancia no depende de esto y sigue igual. En unas horas se intenta otra vez."
LOOK = "Abre la Terminal, entra a la carpeta del clon y corre «git fetch»: ahí git dice qué falta."
# El motivo, que cabe en una línea del menú, y qué hacer.
REASONS = {
    "offline": ("no hay conexión con GitHub", "Si la Mac estaba sin internet, no tienes que hacer nada."),
    "slow": ("tardó demasiado", f"Si internet estaba lento, no tienes que hacer nada. ¿Se repite? {LOOK}"),
    "access": ("GitHub no te da acceso", LOOK),
    "unknown": ("no se sabe dónde está el clon", "Vuelve a instalar mac-code-guard desde la carpeta del clon."),
    "missing": (
        "no se encontró el clon",
        "Si lo moviste o lo borraste, vuelve a instalar mac-code-guard desde el clon que tengas ahora."),
    "forbidden": (
        "macOS no deja leer el clon",
        "Ponlo fuera de Escritorio, Documentos, Descargas e iCloud Drive, y vuelve a instalar mac-code-guard desde "
        "ahí."),
    "release": (
        "no hay una versión publicada",
        f"El repositorio no tiene ninguna etiqueta vX.Y.Z. {IF_REPEATED}"),
    "version": (
        "la versión publicada está mal",
        f"El archivo VERSION de la etiqueta no coincide con su nombre o está mal. {IF_REPEATED}"),
    "locked": (
        "otro programa usa el clon", f"Si estabas usando git, no tienes que hacer nada. ¿Se repite? {LOOK}"),
    "hidden": (  # solo lo dice check-prereqs.zsh
        "git puede no mostrar un cambio",
        "Clona el repositorio otra vez, en una carpeta nueva, e instala desde ahí."),
    "broken": ("la instalación está incompleta", "Vuelve a instalar mac-code-guard."),
    "other": ("hubo un error inesperado", f"{LOOK} Si git no dice nada y se repite, {FAILURE}"),
}

Numbers = Tuple[int, ...]


def numbers(version: Optional[str]) -> Optional[Numbers]:
    """Las tres partes, para comparar. None si no es una versión, con la misma regla que la app."""
    return tuple(map(int, version.split("."))) if version and VERSION.fullmatch(version) else None


# --- El registro de cambios ---


def read_changes(changelog: str) -> Dict[Numbers, str]:
    """Lo que dice «Qué cambia para ti» de cada versión, o nada si no lo tiene."""
    changes: Dict[Numbers, str] = {}
    for entry in re.split("^## ", changelog, flags=re.M)[1:]:
        heading, _, body = entry.partition("\n")
        version = numbers(heading.split(" ", 1)[0])
        if not version:
            continue
        sections = (section.partition("\n") for section in re.split("^### ", body, flags=re.M)[1:])
        texts = [text.strip() for name, _, text in sections if name.strip() == SECTION]
        changes[version] = changes.get(version) or "\n".join(texts)
    return changes


def quote(text: str) -> str:
    """Con «>» en cada línea y sin huecos largos, para que nada de lo que diga parezca escrito por mac-code-guard."""
    lines = re.sub("[ \u00a0]{3,}", "  ", visible(text)).split("\n")
    return "\n".join(f"> {line}" if line else ">" for line in lines)


def summarize(changelog: str, installed: Numbers, found: Numbers) -> str:
    changes = read_changes(changelog)
    changes.setdefault(found, "")
    newer = sorted((version for version in changes if installed < version <= found), reverse=True)
    texts = [quote(changes[version]) if changes[version] else NO_EXPLANATION for version in newer]
    if len(newer) > 1:
        texts = [f"Versión {'.'.join(map(str, version))}\n{text}" for version, text in zip(newer, texts)]
    return "\n\n".join([NOTICE, *texts])[:MAX_TEXT]


# --- Lo que se sabe ---


def load(data: str, name: str) -> Dict[str, Any]:
    """Vacío si falta, está dañado o no se puede leer."""
    try:
        return parse_object(read_only(data, name, MAX_FILE) or "") or {}
    except (StoreError, OSError):
        return {}


def load_known(data: str) -> Dict[str, Optional[str]]:
    raw = load(data, UPDATE)
    known = {name: raw[name] if isinstance(raw.get(name), str) else None for name in FIELDS}
    if not numbers(known["version"]):
        known.update(version=None, summary=None)
    return known


def save(store: Store, known: Dict[str, Optional[str]]) -> None:
    store.write(UPDATE, json.dumps(known, ensure_ascii=False) + "\n")


def is_recent(data: str) -> bool:
    known = load_known(data)
    checked = parse_time(known["checked"])
    if known["error"] is not None or checked is None:
        return False
    return timedelta(0) <= local_time() - checked < SEARCH_AGE


def newest(data: str) -> Optional[str]:
    """La versión que ofrece la app. Ya es solo números y puntos, así que se puede poner en una orden."""
    version = load_known(data)["version"]
    found, current = numbers(version), numbers(read_version())
    return version if found and current and found > current else None


def clone_path(data: str) -> Optional[str]:
    path = load(data, "config.json").get("clone")
    return path if isinstance(path, str) and path.startswith("/") and "\0" not in path else None


# --- El resultado ---


def save_found(data: str, folder: str) -> str:
    def read(name: str) -> str:
        path = Path(folder, name)
        return path.read_text("utf-8", "replace") if path.exists() else ""

    version, installed = read("VERSION").strip(), read_version()
    found, current = numbers(version), numbers(installed)
    if not found or not current:
        return save_failure(data, "broken" if found else "version")
    title = TITLE.format(version)
    summary = summarize(read("CHANGELOG.md"), current, found) if found > current else None
    store = Store(data)
    with store.lock():
        known = load_known(data)
        known.update(version=version, summary=summary, error=None)
        try:
            if summary and known["announced"] != version:
                log_event(store, "actualizacion", title, summary, ACTION)
                known["announced"] = version
            known["checked"] = iso(local_time())
        finally:  # si no se pudo anunciar, la app ya la muestra, y la próxima búsqueda no espera 20 horas
            save(store, known)
    return f"{title}\n\n{summary}\n\n{ACTION}" if summary else f"No hay una versión nueva: tienes la {installed}."


def save_failure(data: str, name: str) -> str:
    reason, action = REASONS[name]
    store = Store(data)
    with store.lock():
        known = load_known(data)
        today = f"{local_time():%Y-%m-%d}"
        is_first = known["failed"] != today
        known.update(error=reason, failed=today)
        save(store, known)  # antes que el registro: si no se puede guardar, habría una entrada cada vez
        if is_first:
            log_event(store, "info", FAILED.format(reason), CALM, action)
        return f"{FAILED.format(reason)}.\n{action}"


def main(argv: List[str]) -> int:
    data, command, *args = argv if len(argv) > 1 else ("", "")
    try:
        if command == "recent" and not args:
            return 0 if is_recent(data) else 1
        if command == "clone" and not args:
            answer = clone_path(data)
        elif command == "newest" and not args:
            answer = newest(data)
        elif command == "found" and len(args) == 1:
            answer = save_found(data, args[0])
        elif command == "failed" and len(args) == 1 and args[0] in REASONS:
            answer = save_failure(data, args[0])
        else:
            print(__doc__[__doc__.index("Uso:"):], end="", file=sys.stderr)
            return 2
    except Exception as error:  # sin capturar saldría con 1, que es una respuesta
        print(f"updates.py: {str(error) or type(error).__name__}", file=sys.stderr)
        return 3
    if answer is None:
        return 1
    sys.stdout.buffer.write((answer + "\n").encode("utf-8", "replace"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
