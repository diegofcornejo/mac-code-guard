"""Después de una orden de yarn que terminó bien: agrega a los sellos de un proyecto de confianza lo que cambió el propio yarn.

yarn 2 y 3 guardan en el proyecto lo que descargan, y sin esto cada `yarn add` haría preguntar al que sigue. npm-guard.py
revisa la orden y dice lo que vio con `memory`; npm-guard.zsh lo tiene en la memoria de la Terminal mientras yarn corre, porque
en el disco lo podría cambiar lo que se instala, y al final llama a este programa:
    yarn_after.py LO_QUE_SE_VIO
Si cambió cualquier otra cosa, si la persona ya no confía o si algo falla, no guarda nada, y la próxima orden pregunta. No
imprime nada, y sale siempre con 0.
"""
import contextlib
import json
import os
import signal
import sys
from typing import List, NamedTuple, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from project import Project  # noqa: E402
from seals import ALREADY, ALWAYS, Fact, seal_of  # noqa: E402
from trusted import MAX_SEALS, identity, open_trusted  # noqa: E402
from yarn import YarnInForce  # noqa: E402
from yarn_run import rc_name  # noqa: E402

MAX_LOOKING = 5  # segundos. Al pasar, macOS termina este programa: la persona ya terminó, y no tiene por qué esperar
MAX_WAITING = 2  # y los que espera su turno para escribir
MAX_SEEN = 200_000  # letras: lo que macOS acepta pasarle a un programa no llega a un millón


class Rule(NamedTuple):
    value: str  # como lo lee yarn_run.py
    since: Tuple[int, int]  # desde qué yarn
    lists: range  # con una lista de esas versiones. -1 es la de yarn 1


# Lo que `yarn install` escribe en el .yarnrc.yml del proyecto, si nada dice esa opción (LOCKFILE_MIGRATION_RULES). También
# escribe enableScripts, approvedGitRepositories y npmMinimalAgeGate, que quitan protecciones. Esas preguntan aunque las
# escriba yarn: con una lista vieja, un `git pull` las quitaría sin que nadie lo vea.
RULES = {
    "node-linker": Rule("node-modules", (3, 0), range(-1, 0)),
    "enable-global-cache": Rule("false", (4, 0), range(1, 8)),
    "compression-level": Rule("mixed", (4, 0), range(1, 8)),
}


# --- Antes de yarn ---


def memory(project: Project, facts: Sequence[Fact], ignored: Sequence[str]) -> str:
    """Lo que hay que recordar de un proyecto de confianza mientras yarn corre. "" si después no habría nada que guardar."""
    in_force = project.in_force
    writes = _may_write(in_force)
    trusted = open_trusted()
    if not trusted.is_known(project.root) or not (
            writes or _keeps_its_files(in_force) or any(fact.is_written for fact in facts)):
        return ""
    if any(fact.seal == ALWAYS for fact in facts):  # ahí se pregunta cada vez
        return ""
    if any(fact.is_written for fact in trusted.changed(project.root, facts)):  # llegó antes, y nadie lo aceptó
        return ""
    seals = sorted(_whole(project, facts))
    text = json.dumps([
        [in_force.folder, in_force.asked, in_force.written, in_force.words, in_force.program], project.root,
        identity(project.root), ignored, writes, seals])
    return text if len(seals) <= MAX_SEALS and len(text) <= MAX_SEEN else ""


def _may_write(in_force: YarnInForce) -> List[str]:
    """Las opciones que esa orden puede escribir en el .yarnrc.yml del proyecto. Ninguna, si no se sabe qué yarn corre."""
    yarn, number = in_force.yarn, in_force.list_format()
    if in_force.run.command not in ("", "install") or yarn.why or not number or any(
            source.problem for source in (*in_force.project, *in_force.person)):
        return []
    return [name for name, rule in RULES.items()
            if yarn[:2] >= rule.since and number in rule.lists and in_force.option(name) is None]


def _keeps_its_files(in_force: YarnInForce) -> bool:
    """Si yarn guarda en el proyecto lo que descarga, o carga de ahí lo que él mismo escribe. Todavía puede no haber nada."""
    return any(in_force.kept_folders().values()) or in_force.has_rules


def _whole(project: Project, facts: Sequence[Fact], wrote: Sequence[str] = ()) -> Set[str]:
    """Los sellos de todo lo que no puede cambiar mientras yarn corre. Además de lo que se cuenta del proyecto: qué yarn corre,
    cada archivo de configuración sin lo que escribió yarn, y los nombres que pone, que se comparan con lo que contesta el
    registro."""
    in_force = project.in_force
    found = {seal_of("yarn", *in_force.yarn)}
    for source in in_force.project:
        options = sorted((name, value) for name, value in source.options.items()
                         if name not in wrote or not _is_of(source, project.root))
        if options or source.problem:
            found.add(seal_of("config", source.part, source.path, options, str(source.problem)))
    found.update(seal_of("given", *key, kind) for key, kind in project.given.items() if kind not in ("alias", "twin"))
    return found | {fact.seal for fact in facts if not fact.is_written and fact.seal not in ("", ALREADY)}


# --- Después ---


def come_back(text: str) -> None:
    order, root, place, ignored, writes, seals = json.loads(text)
    in_force = YarnInForce("yarn", *order)
    project = Project("yarn", in_force.place.root, in_force)
    facts = project.facts(ignored)
    options = next((source.options for source in in_force.project if _is_of(source, root)), {})
    wrote = [name for name in writes if options.get(name) == RULES[name].value]
    if project.root != root or not _whole(project, facts, wrote) <= set(seals):
        return
    signal.alarm(0)  # escribir no se corta a la mitad, y tiene su propio límite
    open_trusted().renew(root, tuple(place), [fact.seal for fact in facts if fact.is_written], MAX_WAITING)


def _is_of(source: object, root: str) -> bool:
    """Si es el .yarnrc.yml de la raíz del proyecto, donde yarn escribe."""
    return source.path == os.path.join(root, rc_name())


def run(argv: Sequence[str]) -> int:
    signal.alarm(MAX_LOOKING)
    with contextlib.suppress(Exception):  # la orden de la persona ya terminó: sin esto, la próxima pregunta
        come_back(argv[0])
    signal.alarm(0)
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
