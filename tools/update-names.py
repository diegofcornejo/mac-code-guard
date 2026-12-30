"""Escribe otra vez la tabla de src/npm-guard/names.py, con lo que dice hoy el registro público de npm. Es para quien publica una
versión de mac-code-guard: no se instala, y nada lo corre solo.

    /usr/bin/python3 -I -B tools/update-names.py

Baja el documento corto de cada paquete, de a uno, y lo lee versión por versión: entero ocuparía mucha memoria.
"""
import importlib.util
import re
import sys
import textwrap
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Los paquetes de los que la tabla guarda los nombres. La instalación ya no permite ninguno de fábrica: estos son los ocho
# que permitía hasta la 1.4.0, y la tabla sigue sirviendo cuando la persona permite uno de ellos.
PACKAGES = ("esbuild", "sharp", "prisma", "@prisma/client", "@prisma/engines", "bcrypt", "@swc/core", "fsevents")

spec = importlib.util.spec_from_file_location("npm_guard", ROOT / "src/npm-guard/npm-guard.py")
npm_guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(npm_guard)

FILE = ROOT / "src/npm-guard/names.py"
START, END = "NAMES = {\n", "}\n\n\n"
PLAIN = re.compile(r"(@[\w.~-]+/)?[\w.~-]+", re.A)  # va a quedar escrito en un programa
MIN_SAVED = 30  # letras que tiene que ahorrar un comienzo para escribirse aparte
WAIT = 60       # segundos para cada paquete


def shorten(names):
    """Los nombres en orden. Los que empiezan igual van juntos, y primero el comienzo que más ahorra."""
    left, found = sorted(names), []
    while True:
        starts = {name[:one.end()] for name in left for one in re.finditer("[/-]", name)}
        saved, start = max(((len(one) * (sum(name.startswith(one) for name in left) - 1), one) for one in starts), default=(0, ""))
        if saved < MIN_SAVED:
            return found + left
        found.append(start + "{" + " ".join(name[len(start):] for name in left if name.startswith(start)) + "}")
        left = [name for name in left if not name.startswith(start)]


def with_table(text, table):
    """El texto del programa, con esa tabla en lugar de la que tenía."""
    before, _, rest = text.partition(START)
    lines = "".join(textwrap.fill(" ".join(shorten(names)), 128, initial_indent=f'    "{name}": """', subsequent_indent="        ",
                                  break_long_words=False, break_on_hyphens=False) + '""",\n' for name, names in sorted(table.items()))
    return before + START + lines + END + rest.partition(END)[2]


def names_of(name):
    url = npm_guard.REGISTRY + urllib.parse.quote(name, safe="@")
    names = npm_guard.names_asked(npm_guard.download(url, None, WAIT, npm_guard.MAX_ANSWER, npm_guard.SHORT))
    if not all(map(PLAIN.fullmatch, names)):
        raise ValueError
    return names


def main(file=FILE):
    table = {}
    for name in PACKAGES:
        try:
            table[name] = names_of(name)
        except Exception:  # noqa: BLE001  (con una tabla a medias, npm-guard dejaría de avisar)
            print(f"no cambié nada: no entendí lo que dice el registro de {name}", file=sys.stderr)
            return 1
        print(f"{name}: {len(table[name])} nombres")
    file.write_text(with_table(file.read_text(), table))
    return 0


if __name__ == "__main__":
    sys.exit(main())
