"""Qué espera, qué registro y qué regla de los scripts valen en una carpeta.

Los archivos del proyecto y las variables les ganan a los archivos de la persona, y un repositorio ajeno trae los suyos.
No se le pregunta al gestor, porque algunos corren código del proyecto solo con iniciar: se leen los mismos archivos.

Lo que así no se puede saber es qué versión del gestor va a correr, y las viejas no entienden estas opciones.

Un archivo puede tener contraseñas, y el de un proyecto lo pudo escribir un atacante. De lo que hay escrito solo se
muestran días y el nombre de un servidor, y lo que no se entiende cuenta como un cambio.
"""
import os
import re
import sys
import time
from functools import cached_property
from typing import Dict, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple, Union

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import (  # noqa: E402
    ALLOW_SCRIPTS, FILES, NPM_BEFORE, NPM_SAFE, OTHER, PER_DAY, PNPM_STRICT, SETTINGS, Document, Layout, Problem, bare,
    dashed, pairs_in, parse, read_file, read_json,
)
from options import (  # noqa: E402
    ENV_NAME, KEPT, LISTS, NPM_SCRIPTS, NPX, OTHER_FILES, PNPM_SCRIPTS, PROGRAMS, STORE_NAMES, STORES, STRICT, TAG, USER_FILE,
    WAY, is_harmless, is_told,
)
from workspaces import BUNDLES, find_project  # noqa: E402

DEFAULT_DAYS = {"npm": 0, "pnpm": 1, "bun": 0}  # la que usa cada uno si nadie le dice nada
PROJECT_FILES = {"npm": ".npmrc", "pnpm": "pnpm-workspace.yaml", "bun": "bunfig.toml"}
# Cómo empiezan las variables que lee cada uno. Desde la 11, pnpm ya no lee las de npm.
PREFIXES = {
    "npm": {"npm_config_": "npm"}, "pnpm": {"pnpm_config_": "pnpm"}, "bun": {"bun_config_": "bun", "npm_config_": "npm"},
}
NPMRC = PROJECT_FILES["npm"]  # pnpm y bun también lo leen, para saber el registro
PUBLIC = re.compile("https://registry[.]npmjs[.]org/*")
# Una dirección con un solo servidor posible. En una mal escrita, lo que parece el servidor puede ser otra cosa, y
# hasta un pedazo de la contraseña: https://ana:cla/ve@sitio/
ADDRESS = re.compile(
    r"https?://(?:[^\s@/?#\\$]*@)?([a-z0-9-]+(?:[.][a-z0-9-]+)*(?::[0-9]{1,5})?)(?:/[^\s@:\\]*)?", re.A | re.I)
PNPM_NAMES = {"ignoreScripts": "ignore-scripts", **{shown: name for name, shown in PNPM_SCRIPTS.items()}}
ODD = "?"  # el valor de una opción que está, y no se entiende cómo
ONE_VARIABLE = re.compile(r"\$\{[A-Z_]\w*\}", re.A | re.I)
MAX_NAMES = 6  # de opciones, en una línea
REGISTRIES = {"pnpm": "registries", "bun": "scopes"}  # la tabla con el registro de cada scope
LATEST = "latest"
UNDERSTANDS = {"npm": (11, 19), "pnpm": (11,)}  # desde cuál entienden las protecciones, como en npm-guard.zsh


class Source(NamedTuple):
    """Un lugar que dice algo: un archivo, una variable o la orden que se escribió."""

    shown: str
    part: str  # con qué nombres: npm, pnpm o bun
    options: Dict[str, str]  # como en npm: minimumReleaseAge es minimum-release-age
    problem: Union[str, Problem] = ""  # por qué no se sabe qué dice
    path: str = ""  # solo de un archivo


class Said(NamedTuple):
    """Algo que cambia un lugar, para decirlo después de su nombre."""

    text: str
    names: Tuple[str, ...]  # las opciones que lo cambian
    is_code: bool = False  # si elige un programa que corre al instalar


class Environment(NamedTuple):
    """Lo que cambia un .env. bun lee los del proyecto antes que su configuración."""

    path: str
    code: List[Tuple[str, str]]  # lo que elige un programa: el nombre y el valor
    settings: List[Tuple[str, str]]
    problem: Union[str, Problem] = ""

    def says(self) -> Iterator[Tuple[str, str, List[Tuple[str, str]]]]:
        for kind, text, found in (
                ("code", " → otros programas", self.code), ("settings", " cambia cómo instala bun", self.settings)):
            if found:
                yield kind, f"{text} ({', '.join(sorted({name for name, _ in found}))})", found


class Registry(NamedTuple):
    shown: str
    host: str
    is_usual: bool  # es el de la configuración de la persona
    why: str = ""  # por qué no se sabe cuál es


def package_name(entry: str) -> str:
    """Sin su versión: @scope/pkg@1.2.3 es @scope/pkg."""
    return entry[:1] + entry[1:].split("@")[0]


def allowed_entries(document: Document, layout: Layout) -> Optional[List[str]]:
    """Lo que dice allow-scripts, con sus versiones. None si no se entiende."""
    if layout.scripts is None:
        return None
    entries = [entry.strip() for place in layout.scripts for entry in document.value(place).split(",")]
    return [entry for entry in entries if entry]


def npmrc_of(home: str) -> str:
    """El .npmrc de la persona."""
    path = os.environ.get("NPM_CONFIG_USERCONFIG") or os.environ.get("npm_config_userconfig")
    return os.path.realpath(path) if path else os.path.join(home, NPMRC)


def allowed_by_person() -> Optional[List[str]]:
    """Los paquetes que la persona deja correr scripts, como los escribe `mcg npm-guard permitir`. None si no se entiende."""
    try:
        document = Document(read_file(npmrc_of(os.path.expanduser("~"))).content or b"")
        return allowed_entries(document, parse("npm", document))
    except Problem:
        return None


def without_secret(value: str) -> str:
    """Lo que se guarda de una contraseña: el nombre de la variable, si es solo eso, como ${NPM_TOKEN}. Entonces es de la
    persona, y no de quien escribió ese archivo."""
    return value if ONE_VARIABLE.fullmatch(value) else ""


def read_source(part: str, path: str, shown: str) -> Optional[Source]:
    """None si no existe."""
    try:
        content = read_file(path).content
        if content is None:
            return None
        document = Document(content)
        layout = parse(part, document)
    except Problem as problem:
        return Source(shown, part, {}, problem, path)
    if part != "npm":
        options = {dashed(name): ODD if entry.value is None else entry.value for name, entry in layout.found.items()}
        return Source(shown, part, {**options, **{f"[{name}]": "" for name in layout.outside}}, path=path)
    options = {}
    for name, entry in ((name, entry) for name, entry in layout.found.items() if not name.endswith("[]")):
        is_secret = name.startswith("//") and name.rpartition(":")[2] not in WAY  # la contraseña de un servidor no hace falta
        value = ODD if entry.value is None else entry.value
        options[name] = without_secret(value) if is_secret else value
    # Una lista no es ninguno de los valores que se comparan, aunque una de sus líneas lo diga.
    options.update((name, "\n".join(["[]", *values])) for name, values in layout.lists.items())
    if ALLOW_SCRIPTS in options:
        entries = allowed_entries(document, layout)
        options[ALLOW_SCRIPTS] = ODD if entries is None else ",".join(entries)
    return Source(shown, part, options, path=path)


def has_own_list(path: str) -> bool:
    """Si ese package.json dice qué paquetes pueden correr código, o trae algunos adentro, o si no se entiende."""
    try:
        document = read_json(path)
    except Problem:
        return True
    return isinstance(document, dict) and any(map(document.get, ("allowScripts", *BUNDLES)))


def here() -> str:
    try:
        return os.getcwd()
    except OSError:  # la borraron
        return "/"


def in_days(days: float) -> str:
    if not days:
        return "ninguna"
    return "menos de 1 día" if days < 1 else f"{days:.0f} día{'s' if round(days) != 1 else ''}"


class InForce:
    """Lo que vale para un gestor en `folder`.

    `asked` son los días que se escribieron en la orden, y `written`, sus demás opciones: --nombre=valor y las de carpeta.
    El de yarn está en yarn.py.
    """

    public = PUBLIC
    holds_scripts = False  # solo con yarn 1, en yarn.py
    program = ""  # corepack@9 si es `corepack npm@9`, y corepack@? si no se sabe cuál corre

    def __init__(
        self, manager: str, folder: str = "", asked: Optional[float] = None, written: Sequence[str] = (),
    ) -> None:
        self.part = "npm" if manager == "npx" else manager
        self.asked = asked
        self.written = written
        self.now = time.time()
        self.setting = SETTINGS[self.part][0]
        self.wait_name = dashed(self.setting.name)
        self.home = os.path.realpath(os.path.expanduser("~"))
        self.folder = os.path.normpath(os.path.join(here(), folder))
        self.place = find_project(self.part, folder, written)
        options = [option.partition("=") for option in written if "=" in option]
        self.order = [Source(name, "npm" if name.endswith("registry") else self.part, {name[2:]: value})
                      for name, _, value in options]
        self.variables = [*self.order, *self._variables()]  # la orden le gana a lo demás
        own = [self._read(part, path) for part, path in self._own_files()]
        self.person = [self._kept(source, True) for source in own if source]
        self.project = [self._kept(source, False) for source in self._project_sources() if source]
        # npm usa la lista del proyecto en vez de la de la persona. npx no la mira.
        self.has_own_list = manager == "npm" and any(
            has_own_list(os.path.join(place, "package.json")) for place in self.place.folders)

    # --- Los lugares ---

    def _shown(self, path: str) -> str:
        return "~" + path[len(self.home):] if path.startswith(self.home + "/") else path

    def _read(self, part: str, path: str) -> Optional[Source]:
        return read_source(part, path, self._shown(path))

    def _variables(self) -> Iterator[Source]:
        for key, value in os.environ.items():
            for prefix, part in PREFIXES[self.part].items():
                if value and key.lower().startswith(prefix):
                    name = key[len(prefix):].lower().replace("_", "-")
                    yield self._kept(Source(f"la variable {key}", part, {name: value}), False)

    def _own_files(self) -> List[Tuple[str, str]]:
        """Los de la persona. Los mueven las mismas variables que mira `reads_another`, en install/setup-user.zsh."""
        def moved(*places: Tuple[str, str]) -> str:
            found = [os.path.join(os.environ[name], file) for name, file in places if os.environ.get(name)]
            return os.path.realpath(found[0]) if found else os.path.join(self.home, FILES[self.part])

        files = {
            "npm": [],
            "pnpm": [("pnpm", moved(("PNPM_CONFIG_HOME", "config.yaml"), ("XDG_CONFIG_HOME", "pnpm/config.yaml")))],
            "bun": [("bun", moved(("XDG_CONFIG_HOME", ".bunfig.toml")))],
        }[self.part]
        return [*files, ("npm", npmrc_of(self.home))]

    def _project_sources(self) -> Iterator[Optional[Source]]:
        for source in self.order if self.part == "bun" else ():  # bun lee ese en vez del bunfig.toml de la carpeta
            if "config" in source.options:
                yield self._read("bun", os.path.join(self.folder, source.options["config"]))
        for place in self.place.folders:
            for part in dict.fromkeys((self.part, "npm")):
                if place != self.home or part != "npm":  # ahí, .npmrc es el de la persona
                    yield self._read(part, os.path.join(place, PROJECT_FILES[part]))

    def _kept(self, source: Source, is_person: bool) -> Source:
        """De lo escrito para npm, pnpm y bun solo usan el registro y cómo se llega a él. La lista de la persona dice
        cuáles ya conoce."""
        if source.part == self.part:
            return source
        return source._replace(options={
            name: value for name, value in source.options.items()
            if name == "registry" or name.endswith(":registry") or (is_person and name == ALLOW_SCRIPTS)
            or name.rpartition(":")[2] in KEPT[self.part]})

    # --- La espera ---

    def _wait_of(self, source: Source) -> Optional[float]:
        """Los días que dice ese lugar. None si no dice nada. Si no se entiende, 0: así se mira la versión más nueva."""
        if source.problem:
            return 0 if source.part == self.part else None
        if self.part == "npm" and NPM_BEFORE in source.options:  # le gana a la espera, pero solo a la del mismo lugar
            return self._days_since(source.options[NPM_BEFORE])
        if self.wait_name in source.options:
            return (self.setting.number(source.options[self.wait_name]) or 0) / PER_DAY[self.part]
        return 0 if self._other_files(source) else None

    def _other_files(self, source: Source) -> List[str]:
        """Las opciones con las que ese proyecto, o la orden, cambia los demás archivos que lee npm."""
        return [name for name in OTHER_FILES if source not in self.person and name in source.options
                and (source in self.order or source.path)]

    def _days_since(self, text: str) -> float:
        import calendar  # noqa: PLC0415  (tarda en cargar, y casi nadie usa esa opción)
        date = re.match(r"(\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d:\d\d))?", text, re.A)
        try:
            moment = time.strptime(f"{date[1]} {date[2] or '00:00:00'}", "%Y-%m-%d %H:%M:%S") if date else None
            return max(0.0, (self.now - calendar.timegm(moment)) / 86400) if moment else 0
        except (ValueError, OverflowError):
            return 0

    def _left_out(self, source: Source) -> List[str]:
        """Las listas de paquetes que no esperan, como estén escritas. Con más de un nombre, no se sabe cuál vale."""
        return [value for name, value in source.options.items() if re.fullmatch(self.wait_name + "-excludes?", name)]

    def usual_wait(self) -> float:
        return min((days for days in map(self._wait_of, self.person) if days is not None), default=DEFAULT_DAYS[self.part])

    @cached_property
    def why_unprotected(self) -> str:
        """Por qué el gestor que se le pide a corepack puede no entender las protecciones. "" si las entiende."""
        asked, needs = self.program.partition("@")[2], UNDERSTANDS.get(self.part)
        if not asked or not needs:
            return ""
        from specs import lowest  # noqa: PLC0415  (tarda en cargar, y casi nadie lo escribe)
        if (lowest(asked) or (0,)) >= needs:
            return ""
        who = f"el {self.part} que elija corepack" if asked == "?" else f"{self.part}@{asked.partition('+')[0]}"
        return (f"con {who} puede que no se espere antes de instalar una versión nueva ni se frenen los scripts de los "
                f"paquetes: hace falta {self.part} {'.'.join(map(str, needs))} o uno más nuevo")

    def wait(self, name: str) -> float:
        """Cuántos días tiene que tener una versión de ese paquete."""
        if self.why_unprotected:
            return 0
        lists = [text for source in (*self.variables, *self.project, *self.person) for text in self._left_out(source)]
        # Con un patrón, o algo que no se entiende, puede ser cualquiera
        if any(name in text or set(text) & set("*?!\\$({") or re.search(r"[\w-]\[", text) for text in lists):
            return 0
        if self.asked is not None:
            return self.asked
        if any(map(self._other_files, self.order)):
            return 0
        together = {name: value for source in self.variables if source.part == self.part
                    for name, value in source.options.items()}  # para el gestor, las variables son un solo lugar
        days = self._wait_of(Source("", self.part, together))
        if days is not None:
            return days
        # Un proyecto la puede acortar, pero no alargar: así escondería una versión que sí se instala.
        return min([self.usual_wait(), *(days for days in map(self._wait_of, self.project) if days is not None)])

    def waits_for(self, version: str) -> bool:
        """Si esa espera también es para lo que se pide así."""
        return True

    def _is_loose(self, source: Source) -> bool:
        return self.part == "pnpm" and source.options.get(dashed(PNPM_STRICT), "true") != "true"

    def is_strict(self) -> bool:
        """Si con todas las versiones muy nuevas el gestor se niega. Si no, pnpm instala una igual."""
        for group in (self.variables, self.project, self.person):
            found = [source for source in group if dashed(PNPM_STRICT) in source.options]
            if found:
                return not any(map(self._is_loose, found))
        return True

    # --- La versión que se instala si no se escribe una ---

    def _tag_in(self, source: Source) -> Optional[str]:
        """La etiqueta que pone ese lugar, "" si no se entiende y None si no dice nada."""
        if source.part != self.part or self.part == "bun" or TAG not in source.options:
            return None
        tag = bare(source.options[TAG])
        return tag if re.fullmatch(r"[a-zA-Z][\w.-]*", tag, re.A) else ""

    def tag(self) -> str:
        for group in (*([source] for source in self.variables), self.project, self.person):
            found = [tag for tag in map(self._tag_in, group) if tag is not None]
            if found:
                return found[0] or LATEST
        return LATEST

    # --- El registro ---

    def _registry_in(self, source: Source, scope: str) -> Optional[str]:
        """La dirección que pone ese lugar. None si no dice nada, y "" si no se entiende cuál es."""
        options = source.options
        if source.part == "npm":
            return "" if scope == ODD and "scope" in options else options.get(f"{scope}:registry" if scope else "registry")
        if source.part == "pnpm":
            text, names = options.get("registries", ""), {scope or "default"}
        else:
            text, names = options.get("scopes", "") if scope else "", {scope, scope[1:]}
        pairs = pairs_in(text, source.part)
        # Con * o \ el nombre puede estar en otra parte, o escrito de otra forma.
        if pairs is None and (set(text) & set("*\\") or any(name in text for name in names)):
            return ""
        found = [value for name, value in (pairs or {}).items() if name in names]
        if len(found) > 1:
            return ""
        if not scope and "registry" in options:  # en pnpm se puede decir de las dos formas: basta con que una sea otro
            found.append(options["registry"])
        addresses = [address_in(value, source.part) for value in found]
        return next((address for address in addresses if not PUBLIC.fullmatch(address)), addresses[0] if addresses else None)

    def _registry_from(self, places: Sequence[Source], scopes: Sequence[str]) -> Optional[Registry]:
        for scope in scopes:
            for source in places:
                if source.problem and source in self.person:  # puede poner uno privado
                    return Registry(source.shown, OTHER, True)
                address = self._registry_in(source, scope)
                if address is None:
                    continue
                if self.public.fullmatch(address):
                    return None
                own = [text for text in (self._registry_in(place, scope) for place in self.person) if text is not None]
                is_usual = source in self.person or bool(own and address) and address.rstrip("/") == own[0].rstrip("/")
                host = ADDRESS.fullmatch(address)
                return Registry(source.shown, host[1].lower() if host else OTHER, is_usual)
        return None

    def registry(self, name: str) -> Optional[Registry]:
        """De dónde vendría ese paquete. None si es del registro público.

        Si el proyecto tiene más de un archivo, no se sabe cuál usa el gestor: basta con que uno cambie el registro.
        """
        own = name.partition("/")[0] if name.startswith("@") else ""
        # Lo que no tiene un registro propio, npm lo pide al del scope de su opción «scope»
        others = map(self._scope_in, (*self.variables, *self.project, *self.person))
        scopes = [*filter(None, (own, *others)), ""]
        says = [source for source in self.project
                if any(self._registry_in(source, scope) is not None for scope in scopes)]
        found = [self._registry_from([*self.variables, *project, *self.person], scopes)
                 for project in ([[source] for source in says] or [[]])]
        return min(filter(None, found), key=lambda registry: registry.is_usual, default=None)

    @staticmethod
    def _scope_in(source: Source) -> str:
        """El de la opción «scope» de npm en ese lugar, "" si no la tiene y ODD si no se entiende."""
        scope = source.options.get("scope", "") if source.part == "npm" else ""
        return "@" + scope.lstrip("@") if re.fullmatch(r"@?[\w.~-]+", scope, re.A) else ODD if scope else ""

    def registry_changes(self, source: Source) -> List[Said]:
        """Los registros que pone ese lugar y que no usa la persona."""
        table, said = REGISTRIES.get(source.part, ""), []
        scopes = {name.partition(":")[0]: name for name in source.options if name.startswith("@") and name.endswith(":registry")}
        pairs = pairs_in(source.options.get(table, ""), source.part) or {}
        scopes.update(("@" + name.lstrip("@"), table) for name in pairs if name != "default")
        for scope, name in {"": "registry", **scopes}.items():
            found = self._registry_from([source], [scope])
            if found and not found.is_usual:
                said.append(Said(f"cambia el registro{' de ' + scope if scope else ''}: los paquetes vendrían de {found.host}",
                                 (name, table)))
        scope = self._scope_in(source)
        found = self._registry_from([*self.variables, *self.project, *self.person], [scope]) if scope else None
        if found and scope not in map(self._scope_in, self.person):
            said.append(Said(f"cambia el registro: los paquetes vendrían de {found.host}, por su opción «scope»",
                             ("scope", f"{scope}:registry")))
        return said

    def usual_hosts(self) -> Set[str]:
        """Los servidores de los registros que puso la persona."""
        return {found[1].lower() for source in self.person for name, value in source.options.items()
                if "registr" in name or name == "scopes" for found in ADDRESS.finditer(value) if found}

    def is_new(self, name: str, value: str) -> bool:
        """Si no es lo mismo que ya puso la persona. Lo que no se entiende no se puede comparar."""
        return value in ("", ODD) or value != self._own_option(name)

    def _way_changes(self, source: Source) -> List[str]:
        """Las que cambian por dónde pasa la descarga. Las de un solo servidor se escriben //sitio/:cafile."""
        found = ((name.rpartition(":")[2], name, value) for name, value in source.options.items())
        return sorted({last for last, name, value in found
                       if last in WAY and bare(value) not in WAY[last] and self.is_new(name, value)})

    # --- Los scripts ---

    def _own_option(self, name: str, missing: str = "") -> str:
        return next((source.options[name] for source in self.person if name in source.options), missing)

    def _program_changes(self, source: Source) -> List[str]:
        """Los programas que elige ese lugar. En el de un proyecto, pueden ser suyos."""
        options = source.options
        return sorted(name for name, harmless in PROGRAMS.items() if name in options
                      and not re.fullmatch(harmless, bare(options[name]), re.A) and self.is_new(name, options[name]))

    def known(self) -> Set[str]:
        """Los paquetes que la persona permitió."""
        return {package_name(entry.strip()) for entry in self._own_option(ALLOW_SCRIPTS).split(",") if entry.strip()}

    def _script_changes(self, source: Source, names: Optional[Set[str]] = None) -> List[str]:
        options = source.options
        if self.part == "pnpm":
            was_off = any(one.options.get("ignore-scripts") == "true" for one in (*self.project, *self.person) if one is not source)
            return [shown for name, shown in PNPM_SCRIPTS.items() if options.get(name, "false") != "false"] + (
                ["ignoreScripts"] if was_off and options.get("ignore-scripts", "true") != "true" else [])
        changed = [name for name in NPM_SCRIPTS if name in options and self.is_new(name, options[name])
                   and not (name == STRICT and options[name] == self._own_option(name, "false"))]
        own_list = self._own_option(ALLOW_SCRIPTS)
        entries = set(options.get(ALLOW_SCRIPTS, own_list).split(","))
        is_plain = all(re.fullmatch(r"(?:@?[\w./-]+(?:@.*)?)?", entry, re.A) for entry in entries)
        if entries != set(own_list.split(",")) and (names is None or not is_plain or names & set(map(package_name, entries))):
            changed.append(ALLOW_SCRIPTS)
        return sorted(changed + [name for name, safe in NPM_SAFE.items()
                                 if options.get(name, safe) != safe and self.is_new(name, options[name])])

    def ignores_scripts(self, is_outside: bool = False) -> bool:
        """Si por la configuración no corre ningún script, tampoco los del proyecto. Con `is_outside`, si es así también en otra
        carpeta, donde npm no lee la del proyecto."""
        for group in (self.order if self.part == "bun" else self.variables, self.project, self.person):
            if any(source.problem or source.options.get("ignore-scripts", "true") != "true" for source in group):
                return False
            if group is self.person and any(map(self._other_files, (*self.order, *self.project))):
                return False  # puede que no lea ese archivo
            if group is self.project and is_outside:
                continue
            found = [source for source in group if source.part == self.part and "ignore-scripts" in source.options]
            # No se sabe cuál de los archivos del proyecto lee: lo tienen que decir todos
            if found and (group is not self.project or self.part == "pnpm" or len(found) == len(self.place.folders)):
                return True
        return False

    def stops_scripts(self, name: str) -> bool:
        """Si se sabe que npm no va a correr los scripts de ese paquete hasta que la persona lo permita."""
        return (self._own_option(STRICT) == "true" and name not in self.known() and not self.has_own_list
                and self.option("save-bundle") in (None, "false")
                and all(self._own_option(option, safe) == safe for option, safe in NPM_SAFE.items())
                and not any(map(self._script_changes, (*self.variables, *self.project)))
                and not any(source.problem or self._other_files(source) for source in (*self.order, *self.project)))

    # --- La lista de paquetes ---

    def option(self, name: str) -> Optional[str]:
        """El valor que gana, ODD si no se sabe cuál es y None si nadie lo pone."""
        for group in (self.variables, self.project, self.person):
            found = {source.options[name] for source in group if source.part == self.part and name in source.options}
            if found:
                return found.pop() if len(found) == 1 else ODD
        return None

    def other_list(self) -> Iterator[Tuple[Source, List[str]]]:
        """Quién hace que el gestor no use la lista de paquetes del proyecto, y con qué opciones."""
        for source in (*self.variables, *self.project, *self.person):
            names = [name for name, usual in LISTS[self.part].items() if source.part == self.part and name in source.options
                     and not keeps_list(source.options[name], usual, source.part)]
            if names:
                yield source, names

    # --- Lo demás que pone un proyecto ---

    def _other_changes(self, source: Source) -> List[Said]:
        """Lo que se conoce y no protege a nadie, y las opciones que no se conocen: con esas no se sabe qué cambia."""
        options, said = source.options, []
        stores = [name for name in STORES[self.part] if name in options and not (
            self.part == "bun" and set(pairs_in(options[name], source.part) or ("",)) <= {*STORE_NAMES})]
        if stores:
            said.append(Said(f"cambia de dónde salen los paquetes que ya se descargaron ({self._listed(stores)})", tuple(stores)))
        asks = [name for name in NPX if self.part == "npm" and name in options]
        if asks:
            said.append(Said(f"cambia qué instala o corre npx o npm init, o les quita la pregunta ({self._listed(asks)})", tuple(asks)))
        others = [name for name, value in options.items()
                  if not is_told(source.part, name) and not is_harmless(source.part, name, value)]
        if others:
            said.append(Said(f"pone opciones desconocidas, y no se sabe qué cambian ({self._listed(others)})", tuple(others)))
        return said

    def changes_npx(self) -> bool:
        """Si el proyecto hace que npx instale o corra algo que no se escribió, o que no pregunte."""
        return self.part == "npm" and any(name in source.options for source in self.project for name in NPX)

    def _listed(self, names: Sequence[str], part: str = "") -> str:
        """Como se escriben en su archivo. De las de un solo servidor, sin cuál."""
        shown = [name.strip("[]").rpartition(":")[2] for name in names]
        if (part or self.part) not in ("npm", "yarnrc"):
            shown = [re.sub("-([a-z])", lambda letter: letter[1].upper(), name) for name in shown]
        shown = sorted(set(shown))
        more = len(shown) - MAX_NAMES
        return ", ".join(shown[:MAX_NAMES]) + (f" y {more} más" if more > 0 else "")

    def environment(self) -> Iterator[Environment]:
        """Los .env que lee bun."""
        mode = os.environ.get("BUN_ENV") or os.environ.get("NODE_ENV") or ""
        mode = mode if mode in ("development", "test") else "production"
        for folder in self.place.folders if self.part == "bun" else ():
            for name in (".env", ".env.local", f".env.{mode}", f".env.{mode}.local"):
                path = os.path.join(folder, name)
                try:
                    text = (read_file(path).content or b"").decode("utf-8", "replace")
                except Problem as problem:
                    yield Environment(path, [], [], problem)
                    continue
                found = [(bool(one["code"]), (one[1], one[3])) for one in ENV_NAME.finditer(text.replace("\r", "\n"))]
                yield Environment(
                    path, [one for is_code, one in found if is_code], [one for is_code, one in found if not is_code])

    # --- Lo que hay que decir ---

    def said(self, source: Source, names: Optional[Set[str]] = None) -> List[Said]:
        """Lo que cambia ese lugar, menos el registro, que depende del paquete. `names` son los que se nombraron, si solo
        importan esos: una lista de permisos que no los tiene no cambia nada para ellos."""
        options, usual = source.options, self.usual_wait()
        said: List[Said] = []
        others = self._other_files(source)
        if USER_FILE in others:
            said.append(Said(f"hace que npm no lea tu configuración ({USER_FILE})", tuple(others)))
        elif others:
            said.append(Said(f"hace que npm lea otra configuración, que no se revisó ({', '.join(others)})", tuple(others)))
        days, has_before = self._wait_of(source), self.part == "npm" and NPM_BEFORE in options
        wait = (NPM_BEFORE if has_before else self.wait_name,)
        if not has_before and self.wait_name in options and self.setting.number(options[self.wait_name]) is None:
            said.append(Said("cambia la espera antes de instalar una versión nueva, y no se entiende cuál pone", wait))
        elif (has_before or self.wait_name in options) and days != usual:
            said.append(Said("cambia la espera antes de instalar una versión nueva: "
                             f"de {in_days(usual)} a {in_days(days)}", wait))
        if self._is_loose(source) and not any(map(self._is_loose, self.person)):
            said.append(Said("cambia la espera antes de instalar una versión nueva: si ninguna la cumple, pnpm instala una "
                             f"igual ({PNPM_STRICT})", (dashed(PNPM_STRICT),)))
        if any(text not in ("", "[]") for text in self._left_out(source)):
            said.append(Said("quita la espera a algunos paquetes", (self.wait_name + "-exclude", self.wait_name + "-excludes")))
        table = REGISTRIES.get(source.part, "")
        if pairs_in(options.get(table, ""), source.part) is None:
            said.append(Said("cambia el registro, y no se entiende cuál pone", (table,)))
        tag = self._tag_in(source)
        if tag is not None and (not tag or tag not in (LATEST, *map(self._tag_in, self.person))):
            said.append(Said(f"cambia qué versión se instala cuando no escribes una ({TAG})", (TAG,)))
        ways = self._way_changes(source)
        if ways:
            said.append(Said(f"cambia por dónde pasa lo que se descarga, o en quién se confía ({', '.join(ways)})",
                             tuple(name for name in options if name.rpartition(":")[2] in ways)))
        programs = self._program_changes(source)
        if programs:
            said.append(Said(f"cambia qué programas corren al instalar ({', '.join(programs)})", tuple(programs), True))
        scripts = self._script_changes(source, names)
        if scripts:
            said.append(Said(f"cambia qué puede correr código al instalarse ({', '.join(scripts)})",
                             tuple(PNPM_NAMES.get(name, name) for name in scripts)))
        return said + (self._other_changes(source) if source in self.project else [])

    def changes(self, names: Optional[Set[str]] = None) -> List[str]:
        """Lo que cambian el proyecto y las variables, para esos paquetes o para todos."""
        texts: List[str] = []
        for source in (*self.variables, *self.project):
            if source.problem:
                texts.append(f"{source.shown}: {source.problem}. No se sabe si cambia la espera, el registro o qué puede "
                             "correr código al instalarse")
            texts += [f"{source.shown} {said.text}" for said in self.said(source, names)]
        for file in self.environment():
            shown = self._shown(file.path)
            texts += [f"{shown}: {file.problem}. No se sabe si cambia cómo instala bun"] if file.problem else []
            texts += [shown + text for _, text, _ in file.says()]
        return texts


def keeps_list(value: str, usual: Union[str, Sequence[str], Dict[str, Sequence[str]]], part: str) -> bool:
    """Si con ese valor, en el archivo de ese gestor, usa la lista de siempre. `usual` es lo que dice LISTS."""
    if isinstance(usual, str):
        return value == usual
    pairs = pairs_in(value, part) or {}
    if isinstance(usual, dict):
        return value == "true" or bool(pairs) and all(bare(one) in usual.get(name, ()) for name, one in pairs.items())
    return set(pairs or (value,)) <= {"", *usual}


def address_in(text: str, part: str) -> str:
    """La dirección que hay en ese valor: sola, entre comillas o, con bun, en la «url» de una tabla."""
    return bare((part == "bun" and pairs_in(text, part) or {}).get("url", text))
