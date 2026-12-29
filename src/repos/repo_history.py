"""Borra un informe de «Repositorios» por su identificador, en la carpeta de datos.

Uso: repo_history.py remove IDENTIFICADOR  (un JSON en la salida normal)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(SRC, "lib")]

from store import Store  # noqa: E402

NAME = "repositories.json"


def main(argv):
    wanted = argv[1] if len(argv) == 2 and argv[0] == "remove" else ""
    if not wanted or len(wanted) > 80:
        sys.stdout.write(json.dumps({"ok": False, "removed": 0, "message": "Uso: repo_history.py remove ID"}) + "\n")
        return 2
    folder = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "MacCodeGuard")
    try:
        store = Store(folder)
        raw = store.read(NAME, 8_000_000)
        if not raw:
            raise ValueError
        value = json.loads(raw)
        if type(value) is not dict or value.get("v") != 1 or type(value.get("reports")) is not list:
            raise ValueError
        reports = [one for one in value["reports"] if type(one) is dict]
        kept = [one for one in reports if one.get("id") != wanted]
        removed = len(reports) - len(kept)
        if removed:
            store.write(NAME, json.dumps({"v": 1, "reports": kept[:50]}, ensure_ascii=False))
        sys.stdout.write(json.dumps({"ok": True, "removed": removed}) + "\n")
        return 0
    except Exception:
        sys.stdout.write(json.dumps({"ok": False, "removed": 0,
                                     "message": "No se pudo leer o cambiar el historial."}) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
