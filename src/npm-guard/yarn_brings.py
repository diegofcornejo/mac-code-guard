"""El código que un proyecto le da a yarn: el yarn que trae, lo que le agrega, lo que yarn carga de él, y las variables y los
programas con los que corre.

yarn_own.py lo usa con cada `yarn dev` de un proyecto que trae su yarn, así que carga lo menos que puede.
"""
import contextlib
import os
import re
import sys
from typing import TYPE_CHECKING, Dict, Iterator, List, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import Problem, bare, read_file  # noqa: E402
from in_force import ODD, InForce, Said  # noqa: E402
from lockfiles import source_of  # noqa: E402
from seals import ALWAYS, MAX_NAMED_FILE, SAME_NAME, Fact, Seals, cut, seal_of, some  # noqa: E402
from specs import without_password  # noqa: E402
from workspaces import MANIFEST, YARN_MARKS, has_any, read_manifest  # noqa: E402
if TYPE_CHECKING:  # solo hace falta con una instalación, y quien la revisa ya lo cargó
    from asked import Asked

YARN_LOADER, NEWER_LOADER, MODULE_LOADER = ".pnp.js", ".pnp.cjs", ".pnp.loader.mjs"
YARN_RULES, OLD_RULES = "yarn.config.cjs", "constraints.pro"
PACKAGE_MAP = "node_modules/.package-map.json"  # dónde está cada paquete, para node
# Lo que yarn escribe al comienzo de un archivo que después carga, según de qué configuración sale: la opción, qué archivo es y
# cómo es una línea que no corre nada
STARTS = {"yarn": ("pnp-shebang", NEWER_LOADER, r"#![\w ./=@+-]*"),
          **dict.fromkeys(("npm", "yarnrc"), ("plugnplay-shebang", YARN_LOADER, r"[\w ./=@+-]*"))}
YARN_RELEASES, YARN_PLUGINS = ".yarn/releases", ".yarn/plugins/"
# Las líneas de un archivo con variables que las ponen, y lo que para JavaScript también termina una línea o es un espacio
VARIABLE = re.compile(r"^[^\S\n]*(?:export\s+)?([A-Za-z0-9_.-]+)(?:\s*=|:\s)", re.M)
OTHER_ENDS = str.maketrans("\r\u2028\u2029\ufeff", "\n\n\n ")
LOST = {"outside": "dice que hay programas fuera de su paquete", "elsewhere": "hace que yarn saque paquetes de otro lugar"}
REMOTE = "_remote"  # donde guarda yarn 1 de dónde sale un paquete, encima de lo que dice su package.json


class YarnBrings:
    """`seals` y `manifests` son los del proyecto. Lo que no se pudo revisar queda en `seals`."""

    def __init__(self, seals: Seals, manifests: Dict[str, Dict[str, object]]) -> None:
        self.root, self.in_force, self.manifests, self.problems = seals.root, seals.in_force, manifests, seals.problems
        self.is_yarn_1, self.is_newer_yarn, self.is_only_newer = seals.is_yarn_1, seals.is_newer_yarn, seals.is_only_newer
        self.no_scripts, self._files, self._seal_options = seals.no_scripts, seals.files, seals.seal_options
        self._shown, self._name_of, self._doubt = seals.shown, seals.name_of, seals.doubt
        self._print, self._prints_of, self._prints_in = seals.print_of, seals.prints_of, seals.prints_in

    def _lost(self, asked: "Asked") -> Iterator[Fact]:
        """Lo que ningún proyecto honesto hace en yarn, y sería largo de seguir."""
        texts = [f"{self._name_of(source)} {text}" for source, text in self.in_force.lost()]
        for base, seen in asked.lists:
            texts += [f"{self._shown(os.path.join(base, seen.name))} {text} ({some(sorted(map(cut, seen.strange[kind])))})"
                      for kind, text in LOST.items() if seen.strange.get(kind)]
        texts += [f"{self._shown(os.path.join(folder, MANIFEST))} dice de dónde baja yarn ese paquete ({REMOTE})"
                  for folder, document in self.manifests.items() if REMOTE in document and not self.is_only_newer]
        yield from (Fact("code", f"{text}: no se sabe qué corre", ALWAYS, True) for text in texts)

    def code(self, asked: "Asked") -> Iterator[Fact]:
        yield from self._lost(asked)
        yield from (Fact("code", f"{self._name_of(source)} {said.text}", self._seal_options(source, said))
                    for source, said in self.in_force.added_by_init())
        yield from self._own_yarn()
        yield from self._yarn_plugins()
        loaders = [YARN_LOADER] if self.is_yarn_1 else []
        yield from self._files(loaders, "que yarn 1 carga antes de cada script", self.no_scripts, True)
        programs = self._made(asked)
        if self.is_newer_yarn:
            yield from self._newer_loaders(bool(programs))
        yield from self._starts()
        yield from self._yarn_variables()
        for file, name in programs:
            yield Fact("code", f"{file}, un programa del proyecto que corre para hacer el paquete {name} (exec:)",
                       seal_of("made", file, name, self._print(os.path.join(self.root, file))))
        made = self.in_force.made_folder()
        for base, seen in asked.lists if made else ():
            found = seen.strange.get("prebuiltVariants", {})
            if found:
                shown = self._shown(os.path.join(base, seen.name))
                files = {one: self._print(os.path.join(made, f"{one}.tgz")) for variants in found.values() for one in variants}
                yield Fact("code", f"{shown} cambia paquetes por archivos del proyecto, que se instalan en su lugar: "
                           f"{some(sorted({one[:1] + one[1:].partition('@')[0] for one in found}))} (prebuiltVariants)",
                           seal_of("prebuilt", shown, found, files))

    def _newer_loaders(self, has_programs: bool) -> Iterator[Fact]:
        """Lo que yarn 2 o más nuevo carga del proyecto. Antes de cargar .pnp.cjs lo escribe otra vez, o lo borra, menos en
        estos casos."""
        mode, linker = (self.in_force.option(name) for name in ("pnp-mode", "node-linker"))
        before, why = "que yarn carga antes de los programas de exec:", ""
        has_map = self.in_force.option("node-experimental-package-map") not in (None, "false", "0")
        yield from self._files([PACKAGE_MAP] if has_programs and has_map and linker != "pnp" else (), before, "")
        has_programs = has_programs and linker in (None, "pnp", ODD)
        if self.in_force.has_rules:
            why = "que yarn carga al terminar de instalar (enableConstraintsChecks)"
        elif mode not in (None, "strict", "loose"):
            why = "que yarn carga al correr un script, como está en el proyecto (pnpMode)"  # no al instalar: ahí se detiene
        elif has_programs and re.search(r"\s", self.root):  # sin un espacio en la ruta, se lo quita a esos programas
            why = before
        loaders = (YARN_LOADER, NEWER_LOADER) if self.in_force.yarn.major == 2 else (NEWER_LOADER,)
        yield from self._files(loaders if why else (), why, "", True)
        if has_programs and has_any(self.root, loaders):
            yield from self._files([MODULE_LOADER], before, "")
        if self.in_force.has_rules:
            places = self.in_force.paths_of("constraints-path") or [OLD_RULES]
            if ODD in places:
                self._doubt(os.path.join(self.root, YARN_MARKS[0]), Problem(
                    "no dice claro qué reglas corre yarn al terminar (constraintsPath)"))
            rules = [YARN_RULES, *(place for place in places if place != ODD)]
            yield from self._files(rules, "que yarn corre al terminar de instalar (enableConstraintsChecks)", "")

    def _starts(self) -> Iterator[Fact]:
        """El código que pone una opción en lo que yarn escribe y después carga."""
        for source in self.in_force.project:
            name, loader, plain = STARTS.get(source.part, ("", "", ""))
            value = source.options.get(name, "")
            if value and not re.fullmatch(plain, bare(value), re.A) and self.in_force.is_new(name, value):
                shown, stopped_by = ("pnpShebang", "") if source.part == "yarn" else (name, self.no_scripts)
                yield Fact("code", f"{self._name_of(source)} → lo que yarn escribe al comienzo de {loader}, y corre al "
                           f"cargarlo ({shown})", self._seal_options(source, Said("", (name,), True)), False, stopped_by)

    def own_yarn(self) -> List[Fact]:
        found = [*self._own_yarn(), *self._yarn_plugins()]
        return [*self.problems.values(), *found]

    def _own_yarn(self) -> Iterator[Fact]:
        """El yarn que trae el proyecto. De uno que está donde yarn guarda el suyo no se puede decir más: es un programa
        entero."""
        yarn = self.in_force.yarn
        if not yarn.is_own:
            return
        files = self.in_force.chosen_files()
        shown = some(list(dict.fromkeys(self._shown(file.path) for file in files)))
        why = next((file.why for file in files if file.why), "" if files else yarn.why)
        text = "el proyecto elige qué yarn corre con cada orden: "
        if why:
            text += why.replace(self.in_force.where.shown(self.root) + "/", "")
        elif all(os.path.dirname(file.path).endswith("/" + YARN_RELEASES) for file in files):
            text = ("el proyecto trae su propio yarn: ese programa corre con cada orden, y no se puede comprobar que sea el "
                    f"oficial ({shown})")
        else:
            text += f"{shown}, que no está donde yarn guarda el suyo"
        # Lo que node encuentra con ese nombre, y lo demás de lo que depende. Un programa de node_modules cambia al instalar
        places = [file.path + end for file in files for end in SAME_NAME if not end or os.path.exists(file.path + end)] + [
            file for file in self.in_force.files_that_choose() if "node_modules" not in file.split("/")]
        prints = {self._shown(place): self._prints_of(place) for place in places}
        asked = without_password(str(self.manifests.get(self.root, {}).get("packageManager")))
        yield Fact("code", text, seal_of("yarn", text, asked, {place: one for place, one in prints.items() if one}))

    def _yarn_plugins(self) -> Iterator[Fact]:
        is_told = False
        for source in self.in_force.project:
            paths, addresses = self.in_force.plugins_in(source)
            if not paths and not addresses:
                continue
            is_told = True
            files = [os.path.normpath(os.path.join(os.path.dirname(source.path), path)) for path in paths]
            names = [re.sub(rf"\A{re.escape(YARN_PLUGINS)}(.*)\.cjs\Z", r"\1", self._shown(file)) for file in files]
            # Una línea larga se corta: primero los que no tienen el nombre de los de yarn
            in_order = sorted(names, key=lambda name: name.startswith("@yarnpkg/"))
            who = "no se entiende cuáles" if ODD in paths or not paths else some(in_order)
            # Si falta uno, yarn lo baja sin preguntar
            hosts = sorted({source_of(one) for one in addresses if re.match("https?://", one)}) if not all(
                map(os.path.isfile, files)) else []
            more = f", y si falta uno lo descarga de {some(hosts)}" if hosts else ""
            shown = self._name_of(source)
            prints = list(map(self._prints_of, files))
            yield Fact("code", f"{shown} → complementos de yarn, que corren con cada orden{more}: {who} (plugins)",
                       seal_of("plugins", shown, names, list(map(without_password, addresses)), prints))
        who = self.in_force.yarn.plugins
        if who and not is_told:
            yield Fact("code", f"{who} le agrega código a yarn, y corre con cada orden (plugins)", seal_of("plugins", who))

    def _yarn_variables(self) -> Iterator[Fact]:
        """Las que el proyecto les pone a los programas que corren al instalar. Con una, el instalador de un paquete honesto
        corre o descarga otra cosa. Los valores no se dicen: pueden ser contraseñas."""
        found = []
        for source in self.in_force.project:
            if self.in_force.gives_variables(source):
                values = {name[4:]: value for name, value in source.options.items() if name.startswith("env.")}
                found.append((source.path, values or {"env": ""}))
        for path in dict.fromkeys(self.in_force.variable_files()):
            if path == ODD:
                self._doubt(os.path.join(self.root, YARN_MARKS[0]), Problem(
                    "no dice claro de qué archivos salen las variables (injectEnvironmentFiles)"))
                continue
            try:
                content = read_file(path, MAX_NAMED_FILE).content
            except Problem as problem:
                self._doubt(path, problem)
                continue
            text = (content or b"").decode("utf-8", "replace").translate(OTHER_ENDS)
            found += [(path, dict.fromkeys(names, text)) for names in [sorted(set(VARIABLE.findall(text)))] if names]
        for path, values in found:
            shown, text = self._shown(path), " ".join(dict.fromkeys(values.values()))
            yield Fact("code", f"{shown} les pone variables a los programas que corren al instalar ({some(list(values))})",
                       seal_of("variables", shown, self._print(path), self._prints_in(os.path.dirname(path), text, shown)))

    def _made(self, asked: "Asked") -> Dict[Tuple[str, str], None]:
        """Los programas del proyecto que hacen un paquete en yarn, y cuál. Corren mientras se descarga."""
        asks = ((folder, ask.name, spec) for folder, _, ask in asked.places() for spec in asked.meanings(ask))
        found = {(self._shown(file), name): None for folder, name, spec in asks
                 if asked.understand(name, spec).kind == "made" for file in asked.files_of(folder, name, spec)}
        found.update(((self._shown(os.path.normpath(os.path.join(base, file))), name), None)
                     for base, seen in asked.lists for file, name in seen.makers)
        return found


def own_yarn(root: str, in_force: InForce) -> List[Fact]:
    """De todo eso, solo el yarn que trae el proyecto y lo que le agrega código, que corren con cualquier orden. Con los mismos
    sellos, y sin leer los demás archivos."""
    seals, manifests = Seals("yarn", root, in_force), {}
    with contextlib.suppress(Problem):
        manifests[root] = read_manifest(root)
    return YarnBrings(seals, manifests).own_yarn()
