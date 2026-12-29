"""Qué hay que revisar de una orden de yarn, en qué carpeta, y cómo tiene que correr después."""
import contextlib
import json
import os
import re
import sys
from functools import cached_property
from typing import List, Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from config_readers import Problem  # noqa: E402
from in_force import in_days  # noqa: E402
from project import NO_WAIT, Project  # noqa: E402
from seals import SKIP_BUILD, SKIP_BUILDS  # noqa: E402
from specs import without_typed_password  # noqa: E402
from workspaces import MANIFEST, has_file, read_manifest  # noqa: E402
from yarn import FilterPlan, YarnInForce, plan_filter  # noqa: E402
from yarn_own import is_stopped  # noqa: E402
from yarn_order import CREATE, GLOBAL, INIT, PLUGIN, PROJECT, RUN, WITH_PROJECT, as_npm, created, read_order  # noqa: E402
from yarn_run import FLAGS, MINIMUM, Yarn, linked_at  # noqa: E402

# Con este código la orden sigue, y se le suma lo que npm-guard.zsh le cambia: le quita --no-time-gate, pone una de las dos
# variables, le agrega --mode=skip-build o, si falla, explica por qué se detiene yarn 2. Las dos de los scripts juntas son
# --skip-builds, la de yarn 2. Con la última, yarn 1 corre detrás del filtro
GO_ON, DROPS_OPTION, STOPS_WAIT, STOPS_SCRIPTS, SKIPS_BUILD, EXPLAINS, FILTERS = 32, 1, 2, 4, 8, 16, 64

KINDS = {PROJECT: ("--project",), INIT: ("--project", "--named"), RUN: ("--exec",), CREATE: ("--exec",), GLOBAL: (),
         PLUGIN: ()}
WITH_OPTION = (4, 15), ("add", "up")  # desde qué yarn, y qué órdenes, entienden --no-time-gate
TYPES = "ts-enable-auto-types"


class Plan:
    """`words` es lo que se escribió después de yarn, y `program`, lo mismo que en Where. Si `problem` no está vacío, no se sabe
    qué revisar."""

    def __init__(self, words: Sequence[str], program: str = "yarn") -> None:
        self.folder, self.problem, self.program = "", "", program
        start = YarnInForce("yarn", words=words, program=program)
        self.order = read_order(words, start.yarn.major)
        self.words = self.order.words
        if self.order.folders:
            self.folder = os.path.normpath(os.path.join(*self.order.folders))
            self._move(start)
        if self.order.odd:
            self.problem = (f"no se entiende «{without_typed_password(self.order.odd)}» en esta orden, así que no se corrió "
                            f"nada. {self.order.advice}")

    def _move(self, start: YarnInForce) -> None:
        """Otra carpeta que la de donde se escribe: el yarn, y el código que se le agrega, los elige la primera. Si las dos no
        eligen lo mismo, solo sigue si alcanza con creer que corre lo peor."""
        there = self.in_force()
        read, reads = ({source.path for source in one.project} for one in (start, there))
        is_same = start.yarn[:2] == there.yarn[:2] or not there.yarn.is_trusted
        if start.yarn.major != there.yarn.major:
            self.order = read_order(self.words, 0)
        if self.order.kind and not (read <= reads and is_same):
            self.problem = ("esta orden empieza en una carpeta y corre en otra, y cada una elige su propio yarn: no se sabe "
                            "cuál corre, así que no se corrió nada. Entra a esa carpeta con cd, y repite la orden.")

    @property
    def asked(self) -> Optional[float]:
        """Los días que pide la orden."""
        return 0 if self.order.skips_wait else None

    @cached_property
    def filter(self) -> Optional[FilterPlan]:
        """El filtro que hay que abrir, si esta orden espera con uno."""
        in_force = self.in_force()
        if not self.order.kind or self.order.kind == PLUGIN or self.order.skips_wait or in_force.yarn.major != 1:
            return None
        found = plan_filter(in_force, self.words, self.packages)
        return None if found.reason else found

    def in_force(self, words: Optional[Sequence[str]] = None) -> YarnInForce:
        return YarnInForce(
            "yarn", self.folder, self.asked, self.order.written, self.words if words is None else words, self.program)

    @cached_property
    def options(self) -> List[str]:
        """Las de npm-guard.py."""
        found = list(KINDS[self.order.kind])
        if self.order.kind == PROJECT and self.order.packages:
            found.append("--named")
        if self.order.kind == INIT and self.order.packages:
            found.append("--exec")
        if not self.order.can_add and self.in_force().yarn.major != 1:  # al 1 se le pide con una variable
            found.append("--as-is")
        return found + [SKIP_BUILD, SKIP_BUILDS] * self.order.skips_build

    @cached_property
    def packages(self) -> List[str]:
        """Los que nombra, como los escribiría npm."""
        in_force, found = self.in_force(), []
        for one in self.order.packages:
            if self.order.kind == CREATE:
                found += [spec for name in created(one, in_force.yarn.major) for spec in as_npm(name, in_force.yarn.major)]
            elif in_force.may_be_1 and not set(one) & set(":@") and has_file(os.path.join(in_force.nearest, one), (MANIFEST,)):
                found.append(f"./{one}")  # yarn 1 instala esa carpeta
            else:
                found += as_npm(one, in_force.yarn.major)
        return found

    def why_not_reviewed(self, asked: str) -> str:
        """Por qué no se puede revisar un complemento de yarn, o el yarn que se hace en el momento."""
        what = "programa" if self.order.command == "set" else "complemento"
        does = f"corre ese {what}" if re.match(r"\.{0,2}[\\/]", asked) else f"descarga ese {what} y lo corre"
        return f"yarn {does} en el acto, y no se puede revisar antes"

    def adds_types(self) -> bool:
        """Si yarn 4 puede agregar los tipos de TypeScript de lo que se nombra."""
        in_force = self.in_force()
        if self.order.command != "add" or in_force.yarn.major < 4 or all(one.startswith("@types/") for one in self.packages):
            return False
        said, folders = in_force.option(TYPES), {in_force.run.folder, *in_force.project_folders.folders}
        return any(has_file(one, ("tsconfig.json",)) for one in folders) if said is None else FLAGS.get(said) is not False

    def notes(self) -> List[str]:
        """Lo que hay que decir de la orden, además de lo que se revisa."""
        found = []
        if self.adds_types():
            found.append("yarn puede agregar también los tipos de TypeScript de lo que instalas (@types/…), y eso no se revisó")
        if self.order.skips_wait and self._may_know(self.in_force().yarn):
            version = ".".join(map(str, WITH_OPTION[0]))
            found.append(f"--no-time-gate es de yarn {version} o más nuevo, y no se sabe qué yarn va a correr. Si yarn no la "
                         "entiende, quítala.")
        return found

    @staticmethod
    def _may_know(yarn: Yarn) -> bool:
        """Si no se sabe si entiende --no-time-gate, porque de cuál corre solo se sabe la versión grande, o ni eso."""
        return bool(yarn.why) and yarn.major in (0, WITH_OPTION[0][0]) and yarn[:2] < WITH_OPTION[0]

    @cached_property
    def holds_scripts(self) -> bool:
        """Si en esta orden npm-guard hace que yarn 1 no corra ningún script."""
        return self.order.kind in (PROJECT, GLOBAL, CREATE) and self.in_force().holds_scripts

    def scripts(self, is_off: bool) -> List[str]:
        """Con qué corre npm-guard.zsh a yarn_scripts.py, que corre los que yarn no. Vacío si no tiene que correr ninguno."""
        in_force, order = self.in_force(), self.order
        if is_off or not self.holds_scripts or in_force.skips_scripts or order.command == "import":  # esa no instala
            return []
        is_project, yarn = order.kind == PROJECT, in_force.yarn
        folder = in_force.nearest if is_project else in_force.run.folder
        facts = {"--without-project": not is_project, "--removed": order.kind == GLOBAL and order.command == "remove",
                 "--production": in_force.is_production, "--force": in_force.is_forced, "--lost": in_force.moves_folder,
                 "--moved": in_force.has_other_modules,
                 "--preinstall": is_project and self._has_preinstall(folder)}
        root = in_force.project_folders.root or folder
        return ["--folder", json.dumps(folder), "--order", order.command if is_project else order.kind, "--linked",
                linked_at(root), "--yarn", f"{yarn.major}.{yarn.minor}",
                "--by", self.program if self.program.startswith("corepack") else "", *(name for name in facts if facts[name])]

    def _has_preinstall(self, folder: str) -> bool:
        with contextlib.suppress(Problem):
            scripts = read_manifest(folder).get("scripts")
            return self.order.command in WITH_PROJECT and isinstance(scripts, dict) and bool(scripts.get("preinstall"))
        return False

    def code(self, is_off: bool) -> int:
        """Con cuál sale npm-guard si la orden sigue. Con `is_off`, sin correr el código del proyecto."""
        in_force = self.in_force()
        yarn, changes = in_force.yarn, EXPLAINS * is_stopped(in_force.run)
        version, orders = WITH_OPTION
        if self.order.skips_wait and not self._may_know(yarn) and not (
                yarn[:2] >= version and self.order.command in orders):
            changes += DROPS_OPTION + STOPS_WAIT * (yarn[:2] >= MINIMUM)
        if self.holds_scripts:
            changes += STOPS_SCRIPTS
        elif is_off:
            changes += STOPS_SCRIPTS + SKIPS_BUILD if yarn.major == 2 else SKIPS_BUILD
        return GO_ON + changes + FILTERS * (self.filter is not None)


def why_not_stopped(project: Project, is_fixed: bool) -> str:
    """Por qué no hay una opción para instalar sin correr el código del proyecto. "" si la hay."""
    yarn = project.in_force.yarn
    if yarn.is_own:
        return "el proyecto trae su propio yarn, que puede no respetar esa opción"
    if yarn.plugins:
        return f"{yarn.plugins} le puede agregar código a yarn, que corre igual"
    if not yarn.major:
        return f"no se sabe qué yarn va a correr ({yarn.why})"
    if yarn.major == 2 and not project.no_scripts:
        return f"yarn 2.{yarn.minor} no tiene una opción para eso"
    if is_fixed:
        return "esta orden de yarn no acepta la opción que lo frena"
    return "una parte corre también con la opción que lo frena"


def scripts_line(in_force: YarnInForce) -> str:
    """Que van a correr los scripts de los paquetes, y cómo cerrarlos si se puede."""
    who, runs = in_force.yarn, "los scripts de los paquetes que instala"
    if who.major == 1:
        return "yarn 1 corre los scripts de todos los paquetes que instala"
    if not who.major:
        return f"yarn puede correr {runs}: no se sabe cuál es"
    if in_force.is_off_by_person:
        return f"yarn corre {runs}: lo pide el proyecto (enableScripts)"
    return f"yarn corre {runs}. Para que no los corra: enableScripts: false en ~/.yarnrc.yml"


def state() -> List[str]:
    """Para `mcg npm-guard estado`: el yarn de la Mac con lo que puso la persona y, en otras líneas, lo que cambia aquí."""
    usual, here = YarnInForce("yarn", "/"), YarnInForce("yarn")
    if usual.yarn.major:
        days, scripts = usual.usual_wait(), "corre los scripts de todos los paquetes"
        why = "" if days or not usual.why_no_wait else f", porque {usual.why_no_wait}"
        if not usual.runs_scripts:
            scripts = "scripts de dependencias bloqueados" + " por defecto" * bool(usual.known())
        found = [f"yarn {usual.yarn.major}.{usual.yarn.minor}: edad mínima: {in_days(days)}{why} ({scripts})"]
    else:
        found = [f"yarn: no se sabe qué yarn va a correr: {usual.yarn.why}"]
    if here.yarn != usual.yarn:
        found.append("corre el yarn que trae el proyecto" if here.yarn.is_own else
                     f"corre yarn {here.yarn.major}.{here.yarn.minor}" if here.yarn.major else
                     f"no se sabe qué yarn va a correr: {here.yarn.why}")
        if here.yarn.major and here.why_no_wait not in ("", usual.why_no_wait):
            found.append(f"yarn {NO_WAIT}: {here.why_no_wait}")
    return found + here.changes()
