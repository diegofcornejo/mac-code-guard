"""Si una orden de yarn corre un yarn que trae el proyecto, o al que le agrega código, y la persona todavía no confía en él.

npm-guard.zsh lo llama antes de las que no instalan nada, como `yarn dev`, si hay un archivo que puede elegir otro yarn:
    yarn_own.py yarn|corepack|corepack@VERSIÓN <lo que se escribió después>...
Sale con 32 si no hay nada que revisar, con 4 si además es un yarn 2 que se va a detener, con 5 si es el `check` de yarn 1, que
compara si se instaló sin scripts, y con 3 si hace falta la revisión entera: hay algo que preguntar, o esa orden instala. Con
otro código también hace falta. No escribe nada.

Corre con cada `yarn dev`, así que solo carga lo que hace falta: yarn.py, yarn_brings.py y trusted.py, solo si hay algo
que comparar.
"""
import contextlib
import os
import signal
import sys
from typing import Dict, List, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from yarn_order import read_order  # noqa: E402
from yarn_run import YARNRC, YARNRC_YML, Run, Where, run_of  # noqa: E402

MAX_LOOKING = 20  # segundos. Al pasar, macOS termina este programa, y npm-guard.zsh pide la revisión entera
NOTHING, REVIEW, STOPS, CHECKS = 32, 3, 4, 5
Place = Tuple[str, Tuple[str, ...], str]  # la carpeta, lo que corre ahí y con qué programa


class Runs:
    """Los yarn que corre esa orden, sin mirar qué más dice el proyecto."""

    def __init__(self, words: Sequence[str], program: str) -> None:
        self.folder, self.home, self.program = os.getcwd(), os.path.realpath(os.path.expanduser("~")), program
        first = self._run("", words)
        self.found, order = [first], read_order(words, first.yarn.major)
        if order.folders:
            there = self._run(os.path.join(*order.folders), order.words)
            self.found.append(there)
            if there.yarn.major != first.yarn.major:
                order = read_order(order.words, 0)
        self.installs = bool(order.kind or order.odd)
        if first.command == "workspaces" and "run" in words:  # yarn 1 abre otro en cada una
            inside = words[words.index("run"):]
            self.found += [self._run(place, inside) for place in _members_that_choose(first.where.folder)]

    def _run(self, place: str, words: Sequence[str]) -> Run:
        path, folder = os.environ.get("PATH", "").split(":"), os.path.normpath(os.path.join(self.folder, place))
        return run_of(Where(os.path.realpath(folder), self.home, path, tuple(words), self.program, {}))

    @property
    def own(self) -> List[Place]:
        """Dónde corre uno que no es solo el de la Mac."""
        found: Dict[Place, None] = {(one.where.folder, tuple(one.where.words), self.program): None for one in self.found
                                    if one.yarn.is_own or one.yarn.plugins}
        return list(found)


def _members_that_choose(folder: str) -> List[str]:
    from config_readers import Problem  # noqa: PLC0415
    from workspaces import find_project, has_any, members  # noqa: PLC0415
    root = find_project("yarn", folder).root
    with contextlib.suppress(Problem):  # si no se entiende, yarn tampoco corre
        return [place for place in members("yarn", root) if has_any(place, (YARNRC, YARNRC_YML))] if root else []
    return []


def is_new(place: Place) -> bool:
    """Si la persona no confía en el proyecto, o eso cambió desde entonces."""
    from trusted import open_trusted  # noqa: PLC0415
    from yarn import YarnInForce  # noqa: PLC0415
    from yarn_brings import own_yarn  # noqa: PLC0415
    folder, words, program = place
    in_force = YarnInForce("yarn", folder, words=words, program=program)
    root = in_force.place.root or in_force.folder
    facts, trusted = own_yarn(root, in_force), open_trusted()
    return bool(facts) and (not trusted.is_known(root) or bool(trusted.changed(root, facts)))


def is_stopped(run: Run) -> bool:
    """yarn 2 se detiene por una opción que no conoce, y la protección pone una en el archivo de la persona."""
    source = run.where.read("yarn", os.path.join(run.where.home, YARNRC_YML)) if run.yarn.major == 2 else None
    return bool(source and "npm-minimal-age-gate" in source.options)


def run(argv: Sequence[str]) -> int:
    try:
        runs = Runs(argv[1:], argv[0])
        if runs.installs or any(map(is_new, runs.own)):
            return REVIEW
        last = runs.found[-1]
        checks = last.command == "check" and last.yarn.major == 1 and last.yarn.is_trusted
        return STOPS if any(map(is_stopped, runs.found)) else CHECKS if checks else NOTHING
    except Exception:  # noqa: BLE001  (la revisión entera dice qué pasó)
        return REVIEW


if __name__ == "__main__":
    signal.alarm(MAX_LOOKING)
    sys.exit(run(sys.argv[1:]))
