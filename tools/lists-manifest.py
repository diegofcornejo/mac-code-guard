"""Escribe src/repos/data/lists.json con lo que se sabe de las cinco listas de dominios: su huella, sus entradas, la fecha
de su contenido y la versión de su fuente. Es para quien publica una versión de mac-code-guard y para el Action diario
que actualiza las listas: no se instala.

    /usr/bin/python3 -I -B tools/lists-manifest.py
    /usr/bin/python3 -I -B tools/lists-manifest.py --root RUTA --today 2026-12-29

La fecha de cada lista es la de su contenido: la de su último commit, como la da `git log -1 --format=%cs`, solo si lo que
hay en la carpeta es lo que se guardó en ese commit; si el archivo cambió después, si todavía no tiene commit o si no hay
git, es la de hoy. Así el Action escribe en el mismo commit la versión nueva de una lista y su fecha. `--today` fija la
fecha de hoy, que sin él es la de la Mac. El archivo sale igual cada vez que las listas y sus fechas son las mismas. Sale
con 1 si una lista no valida o no está, y con 2 si la orden está mal escrita.
"""
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/lib")]

import lists_store  # noqa: E402

DATA = "src/repos/data"  # desde la raíz del repositorio
WAIT = 30  # segundos para git


class UsageError(Exception):
    """La orden está mal escrita."""


def usage() -> str:
    return "Uso: lists-manifest.py [--root RUTA] [--today AAAA-MM-DD]\n"


def read_options(arguments: Sequence[str]) -> Tuple[Optional[str], Optional[str]]:
    """La raíz y la fecha que pidió la persona, o None si no las pidió."""
    root, today = None, None
    rest = list(arguments)
    while rest:
        option, equals, value = rest.pop(0).partition("=")
        if option not in ("--root", "--today"):
            raise UsageError
        if not equals:
            if not rest:
                raise UsageError
            value = rest.pop(0)
        if not value:
            raise UsageError
        if option == "--root":
            root = value
        elif lists_store.is_date(value):
            today = value
        else:
            raise UsageError
    return root, today


def run_git(root: Path, arguments: Sequence[str]) -> Optional[subprocess.CompletedProcess]:
    """Lo que contesta git, o None si no está o no se pudo correr."""
    about = ["git", "-C", str(root), "-c", "log.showSignature=false", *arguments]
    env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        return subprocess.run(about, stdin=subprocess.DEVNULL, capture_output=True, timeout=WAIT, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


def committed_on(root: Path, name: str) -> Optional[str]:
    """La fecha del commit de la lista, si lo que hay en la carpeta es justo lo que se guardó en ese commit.

    None si no hay git, si la lista todavía no tiene commit o si cambió después: en esos casos la fecha de su contenido es
    la de hoy, no la de la versión anterior que está en el commit.
    """
    about = f"{DATA}/{name}"
    changed = run_git(root, ["diff", "--quiet", "HEAD", "--", about])
    if not changed or changed.returncode != 0:  # sin git, sin commits, o el archivo no es el del último commit
        return None
    done = run_git(root, ["log", "-1", "--format=%cs", "--", about])
    if not done or done.returncode != 0:
        return None
    when = done.stdout.decode("ascii", "replace").strip()
    return when if lists_store.is_date(when) else None


def build(root: Path, today: str) -> Dict[str, object]:
    """El manifiesto de las cinco listas de esa raíz. La fecha de cada lista es la de su contenido: la de su último
    commit si el archivo es el que se guardó ahí, y si no, la de `today`."""
    dates = {name: committed_on(root, name) or today for name in lists_store.LISTS}
    return lists_store.manifest(str(root / DATA), dates)


def main(arguments: Sequence[str]) -> int:
    try:
        given_root, given_today = read_options(arguments)
    except UsageError:
        sys.stderr.write(usage())
        return 2
    root = Path(given_root) if given_root else ROOT
    today = given_today or date.today().isoformat()
    path = root / DATA / "lists.json"
    try:
        document = build(root, today)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", "utf-8")
    except (OSError, lists_store.Invalid) as error:
        print(f"No se escribió src/repos/data/lists.json: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
