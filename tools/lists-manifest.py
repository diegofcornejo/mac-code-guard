"""Escribe src/repos/data/lists.json con lo que se sabe de las cinco listas de dominios: su huella, sus entradas, la fecha
de su último cambio y la versión de su fuente. Es para quien publica una versión de mac-code-guard y para el Action diario
que actualiza las listas: no se instala.

    /usr/bin/python3 -I -B tools/lists-manifest.py
    /usr/bin/python3 -I -B tools/lists-manifest.py --root RUTA --today 2026-12-29

La fecha de cada lista es la de su último commit, como la da `git log -1 --format=%cs`, y si git no está o el archivo
todavía no tiene commit, la de hoy. Fuera de git, `--today` fija esa fecha. El archivo sale igual cada vez que las listas
y sus fechas son las mismas. Sale con 1 si una lista no valida o no está, y con 2 si la orden está mal escrita.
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


def changed_on(root: Path, name: str) -> Optional[str]:
    """La fecha del último commit que tocó la lista, o None si no hay git o el archivo no está en ningún commit."""
    about = ["git", "-C", str(root), "-c", "log.showSignature=false", "log", "-1", "--format=%cs", "--",
             f"{DATA}/{name}"]
    env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        done = subprocess.run(about, stdin=subprocess.DEVNULL, capture_output=True, timeout=WAIT, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    when = done.stdout.decode("ascii", "replace").strip()
    return when if done.returncode == 0 and lists_store.is_date(when) else None


def build(root: Path, today: str) -> Dict[str, object]:
    """El manifiesto de las cinco listas de esa raíz, con la fecha de su último commit o, si no hay, la de `today`."""
    dates = {name: changed_on(root, name) or today for name in lists_store.LISTS}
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
