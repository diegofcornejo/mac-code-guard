"""Lo que dejó la vigilancia en la carpeta de datos, para los programas de la instalación. No crea ni cambia nada.

Uso: state.py DATA watch        «HORA PERMISO INCOMPLETA»: la última vez que guardó, en segundos (0 si nunca), y dos
                                respuestas: yes, no o unknown
     state.py DATA unread       los títulos de lo que sigue sin poder leer y nadie revisó, uno por línea
     state.py DATA unread_seen  los de lo que sigue sin poder leer y alguien ya revisó: `--pending` no los muestra
     state.py DATA alerts       los de las alertas abiertas, también las que alguien marcó como revisadas
     state.py DATA waiting      los de las que nadie revisó. Son las que muestra `mac-code-guard --pending`. Sale con 1 si el
                                ícono está rojo y no se sabe por cuál
     state.py DATA reviewed     los de las que alguien ya revisó
     state.py DATA own LISTA    lo que la persona agregó a la lista de dominios y archivos
Sale con 1 si algo no se pudo leer, y con 2 si el uso es incorrecto.
"""
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "lib"), str(ROOT / "src" / "lib")]  # instalado, o en el repositorio

import own_list  # noqa: E402
from events import OPEN, STATUS, parse_entry, parse_object, parse_time, visible  # noqa: E402
from store import read_only  # noqa: E402

ANSWERS = {True: "yes", False: "no"}
CHOICES: Dict[str, Callable[[Dict[str, Any]], bool]] = {
    "unread": lambda entry: entry["code"] == "blocked" and not entry["reviewed"],
    "unread_seen": lambda entry: entry["code"] == "blocked" and entry["reviewed"],
    "alerts": lambda entry: entry["level"] == "alerta",
    "waiting": lambda entry: entry["level"] == "alerta" and not entry["reviewed"],
    "reviewed": lambda entry: entry["level"] == "alerta" and entry["reviewed"],
}


def load(data: str, name: str) -> Dict[str, Any]:
    """Vacío si no existe. Un archivo dañado es un error: no se sabe qué decía."""
    text = read_only(data, name)
    value = {} if text is None else parse_object(text)
    if value is None:
        raise ValueError(name)
    return value


def titles(data: str, is_wanted: Callable[[Dict[str, Any]], bool]) -> List[str]:
    entries = [parse_entry(key, raw) for key, raw in load(data, OPEN).items()]
    if None in entries or (not entries and load(data, STATUS).get("unreviewed") not in (None, 0)):
        raise ValueError(OPEN)
    return [entry["title"] for entry in entries if is_wanted(entry)]


def answer(data: str, order: str, *rest: str) -> List[str]:
    if order == "watch":
        status = load(data, STATUS)
        time = parse_time(status.get("ts"))
        return [" ".join((
            str(int(time.timestamp()) if time else 0),
            ANSWERS.get(status.get("fda"), "unknown"),
            ANSWERS.get(status.get("incomplete"), "unknown"),
        ))]
    if order in CHOICES:
        found = titles(data, CHOICES[order])
        if order == "waiting" and not found and load(data, STATUS).get("state") == "alert":
            raise ValueError(STATUS)
        return found
    own = own_list.load(rest[0])
    return [*own.domains, *(f"~/{path}" for path in own.files)]


def main(arguments: List[str]) -> int:
    if len(arguments) not in (2, 3) or arguments[1] not in ("watch", *CHOICES, "own"):
        return 2
    if (len(arguments) == 3) != (arguments[1] == "own"):
        return 2
    try:
        lines = answer(*arguments)
    except Exception:  # lo que sea: quien pregunta tiene que saber que no se pudo mirar
        return 1
    text = "".join(visible(line.replace("\n", " ")) + "\n" for line in lines)
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
