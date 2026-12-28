"""Qué espera, qué registro y qué regla de los scripts valen en una carpeta con yarn, y si el de la versión 1 puede esperar
con un filtro. Cuál corre, y qué archivos lee, lo dice yarn_run.py.
"""
import contextlib
import fnmatch
import itertools
import os
import re
import sys
from functools import cached_property, lru_cache
from typing import Dict, FrozenSet, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import (  # noqa: E402
    APPROVED, OTHER, PER_DAY, YARN_APPROVED, YARN_WAYS, Problem, dashed, read_file, text_of,
)
from in_force import (  # noqa: E402
    ADDRESS, LATEST, NPMRC, ODD, InForce, Registry, Said, Source, allowed_by_person, here, in_days, package_name,
)
from lockfiles import GROUPS, MAX_LOCK, plain_spec, yarn_format  # noqa: E402
from options import CHECKS, CREDENTIALS, OF_THE_ORDER, is_known_with_yarn_1  # noqa: E402
from specs import satisfies, understand, without_password  # noqa: E402
from wait_days import read_days  # noqa: E402
from workspaces import MANIFEST, YARN_LOCK, find_project, has_file, members, read_manifest, upwards  # noqa: E402
from yarn_order import Order, read_order  # noqa: E402
from yarn_run import (  # noqa: E402
    ADDED, BRINGS_YARN, FLAGS, GLOBAL_FOLDER, LINKS, MINIMUM, RC_NAMES, YARNRC, YARNRC_YML, ChosenFile, Where, added_options,
    chosen_files, corepack_files, files_of_newer, files_of_yarn_1, global_prefix, is_inside, own_programs, rc_files, rc_name,
    run_of, typed_values, without_secrets,
)

WITH_UNITS = (4, 11)  # antes, «7d» eran 7 minutos
NO_SCRIPTS = (4, 14)  # desde esta no corre los de los paquetes, si nadie dice nada
WAITS_ALONE = (4, 15)  # y desde esta espera 1 día
SCOPE_WAIT = (4, 17)  # y desde esta, cada scope con algo en npmScopes tiene su propia espera, que si no se dice es de 1 día
COMPLETES_KEYS = (4, 19)  # y desde esta, «a@^1» en «resolutions» es lo mismo que «a@npm:^1»
LOCK_OF_4 = 8  # el de yarn 4. Con uno más viejo sigue guardando en el proyecto lo que descarga
LOCK_OF_NO_SCRIPTS = 9  # con uno más viejo, `yarn install` escribe en el proyecto que corren todos, y que vale cualquier git
LOCK_OF_WAITS_ALONE = 10  # y con uno más viejo que este, que no hay espera

WAIT_DAYS = os.path.join(os.path.dirname(HERE), "etc", "wait-days")  # en la carpeta instalada
REGISTRY = "https://registry.yarnpkg.com"  # el de siempre
PUBLIC = re.compile("https://registry[.](?:npmjs[.]org|yarnpkg[.]com)/*")
JSR = Source("yarn", "yarn", {"@jsr:registry": "https://npm.jsr.io"})  # el que ya trae para ese scope
LOOSE = CREDENTIALS[:2] + ("_password",)  # sin dirección, yarn 1 las manda al registro que sea

OFFLINE = ("offline", "prefer-offline")
MIRROR = "yarn-offline-mirror"  # una carpeta con paquetes ya descargados
CACHES = ("cache-folder", "preferred-cache-folder")  # donde yarn 1 guarda los que descarga
FOLDERS = (*CACHES, LINKS)  # lo que hay ahí se instala, o queda como está, sin preguntarle al registro
MODULES = "modules-folder"  # la que usa en lugar de node_modules
PREFIX = "prefix"  # los programas de su carpeta bin quedan en el PATH de los scripts
# Las rutas que salen de la carpeta de su archivo. Las demás de yarn 1, de donde se corre
FROM_FILE = {"yarn": (GLOBAL_FOLDER,), "npm": (MIRROR,), "yarnrc": (MIRROR, CACHES[0], GLOBAL_FOLDER)}
ADDED_FROM_FILE = (CACHES[0], GLOBAL_FOLDER, MODULES)  # y con los guiones
UNPLUGGED, STORE = "pnp-unplugged-folder", "pnpm-store-folder"  # donde los más nuevos dejan paquetes, además de node_modules
WRITES = (UNPLUGGED, STORE, "install-state-path", "bstate-path", "pnp-data-path")  # todo lo que escriben, menos lo descargado
NO_LIST = "no-lockfile"
PACKS = "experimental-pack-script-packages-in-mirror"
INJECTED, ENV_FILE = "inject-environment-files", ".env.yarn"
APPROVED_GIT = "approved-git-repositories"
# Lo que yarn 4.14 o más nuevo escribe en el .yarnrc.yml del proyecto cuando pasa una lista vieja a su versión, y quita una
# protección. Con ese valor exacto se dicen dos líneas más, porque en la pregunta caben 160 letras en cada una. Nunca dicen
# que fue yarn: un `git pull` trae lo mismo.
MOVED_LIST = {APPROVED_GIT: "**", "enable-scripts": "true", "npm-minimal-age-gate": "0"}
SAME_AS_YARN = (
    "tiene líneas que yarn 4.14 o más nuevo también escribe ({})",
    "conserva las protecciones si borras esas líneas. Si no acabas de pasar a un yarn más nuevo, las puso otra persona",
)
OWN_CHECKS = ("enable-hardened-mode", "enable-immutable-installs", "enable-immutable-cache")  # si la persona las pide
OWN_PACKAGES = "enable-transparent-workspaces", "workspaces-experimental", "focus"
INIT, ADDED_BY_INIT = "init-fields", ("scripts", "bin", "workspaces", "resolutions", *GROUPS)  # lo que llega a correr
CACHE_KEY = "cache-key-override"  # hasta la 3, una parte del nombre del archivo de cada paquete, que así no se compara
CERTIFICATES = ("ca", "cafile")
HANDED = (*CACHES, *CERTIFICATES)  # lo que `global` y `create` se llevan de los archivos de donde se escriben
OTHER_FOLDER, OTHER_RC, OTHER_YARN = "cwd", "use-yarnrc", "install"
OTHER_FILES = (OTHER_FOLDER, OTHER_RC, "no-default-rc")  # las que cambian qué configuración lee
ELSEWHERE = ("proxy", "https-proxy", *OTHER_FILES)

PROXY = re.compile(r"http://(?:[^/?#@\s]*@)?[^/?#@\s:]+(?::\d{1,5})?/*", re.A | re.I)  # el que entiende el filtro
PROXY_VARIABLES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")  # en el orden de yarn 1
PUBLIC_PASSWORD = re.compile(r"//registry[.](?:npmjs[.]org|yarnpkg[.]com)/:(?:_authToken|_auth|_password)")
NPM_TOKEN = re.compile("npm_[A-Za-z0-9]{36}")
IN_LIST = re.compile(r'(?m)^"([^"\n]+)"')  # lo que se pidió, en yarn.lock. Uno con scope siempre va entre comillas
MAX_NAMES = 101  # paquetes que pueden ser privados: uno más de los que mira filter.py, que así sabe que faltan

def _names(text: str) -> FrozenSet[str]:
    return frozenset(map(dashed, text.split()))


# En yarn 2 o más nuevo, por dónde pasa lo que se descarga y en quién se confía, con los valores que no cambian nada
WAYS = {**dict.fromkeys(map(dashed, YARN_WAYS), ("", "[]", "{}")), "enable-strict-ssl": ("true",)}
PROTOCOL = "default-protocol"  # qué es una versión sola: con «npm:», una del registro
# Lo demás que puede traer un proyecto sin que cambie la espera, el registro ni qué scripts corren. No quiere decir que no
# cambie nada: eso lo dice project.py. Con una que no está aquí, no se sabe nada de las otras.
ASIDE = _names("""
    yarnPath ignorePath plugins npmScopes npmRegistries npmMinimalAgeGate npmPreapprovedPackages enableScripts registry
    approvedGitRepositories bstatePath cacheFolder cacheMigrationMode catalog catalogs changesetBaseRefs
    changesetIgnorePatterns checksumBehavior cloneConcurrency compressionLevel constraintsPath defaultLanguageName
    defaultSemverRangePrefix deferredVersionFolder enableAbsoluteVirtuals enableCacheClean enableColors enableConstraintsChecks
    enableGlobalCache enableHardenedMode enableHyperlinks enableImmutableCache enableImmutableInstalls enableInlineBuilds
    enableInlineHunks enableMessageNames enableMirror enableNetwork enableOfflineMode enableProgressBars enableStrictSettings
    enableTelemetry enableTimers enableTips enableTransparentWorkspaces httpRetry httpTimeout ignoreCwd immutablePatterns
    initEditorConfig initFields initLicense initScope initVersion injectEnvironmentFiles installStatePath lastUpdateCheck
    lockfileFilename logFilters minizip networkConcurrency nmHoistingLimits nmMode nmSelfReferences
    nodeExperimentalPackageMap nodeLinker nodePackageMapType npmAlwaysAuth npmAuditExcludePackages npmAuditIgnoreAdvisories
    npmAuditRegistry npmAuthIdent npmAuthToken npmPublishAccess npmPublishProvenance npmPublishRegistry packageExtensions
    patchFolder pnpDataPath pnpEnableEsmLoader pnpEnableInlining pnpFallbackMode pnpIgnorePatterns pnpMode pnpShebang
    pnpUnpluggedFolder pnpZipBackend pnpmInstallConcurrency pnpmStoreFolder preferAggregateCacheInfo preferDeferredVersions
    preferInteractive preferReuse preferTruncatedLines progressBarStyle supportedArchitectures taskPoolConcurrency taskPoolMode
    telemetryInterval telemetryUserId tsEnableAutoTypes virtualFolder winLinkType
    """)
IN_SCOPE = _names("npmAlwaysAuth npmAuthIdent npmAuthToken npmAuditRegistry npmMinimalAgeGate npmPublishRegistry") | {
    "", "registry"}

NO_SCRIPTS_OF_1 = "ignore-scripts"

UNITS = {"ms": 1 / 60000, "s": 1 / 60, "m": 1, "h": 60, "d": 1440, "w": 10080}  # en minutos


class YarnInForce(InForce):
    """Lo mismo que InForce, con yarn. Si no se sabe cuál corre, cuentan los archivos de los dos.

    `words` y `program` son los de which_yarn.
    """

    public = PUBLIC

    def __init__(
        self, manager: str = "yarn", folder: str = "", asked: Optional[float] = None, written: Sequence[str] = (),
        words: Sequence[str] = (), program: str = "yarn",
    ) -> None:
        folder = os.path.normpath(os.path.join(here(), folder))  # yarn quita los «..» sin seguir los enlaces
        folders = [os.path.realpath(one) for one in (folder, os.path.expanduser("~"))]
        self.words, self.program = tuple(words), program
        self.run = run_of(Where(*folders, os.environ.get("PATH", "").split(":"), self.words, program, {}))
        self.yarn, self.where = self.run.yarn, self.run.where
        self.may_be_1, self.may_be_newer = self.yarn.major < 2, self.yarn.major != 1
        # De uno que no se sabe cuál es, se dice lo que cambiaría en el más nuevo
        self.version = self.yarn[:2] if self.yarn.major else SCOPE_WAIT
        super().__init__(manager, folder, asked, written)
        self.project_folders = find_project("yarn", self.run.folder)
        # Una opción «--registry» de un archivo le gana a todo lo demás
        person, project = ([source._replace(part="added", options={"registry": options["registry"]})
                            for source, options in zip(places, map(added_options, places))
                            if self.may_be_1 and "registry" in options] for places in (self.person, self.project))
        self.added = [*person, *project]
        self.person += [*person, *([JSR] if self.may_be_newer else [])]

    def with_words(self, words: Sequence[str]) -> "YarnInForce":
        """Lo mismo, con esa orden."""
        if tuple(words) == self.words:
            return self
        return YarnInForce(self.part, self.folder, self.asked, self.written, words, self.program)

    # --- Los lugares ---

    @cached_property
    def nearest(self) -> str:
        """La carpeta en la que trabaja yarn 1: la del package.json más cercano."""
        folder = self.run.folder
        return next((place for place in upwards(folder) if has_file(place, (MANIFEST,))), folder)

    def _names(self) -> List[Tuple[str, str]]:
        """Los archivos que lee de cada carpeta."""
        old = [("npm", NPMRC), ("yarnrc", YARNRC)] if self.may_be_1 else []
        newer = [("yarn", rc_name())] if self.may_be_newer else []
        return [*old, *newer, *([("rc", YARNRC_YML)] if self.may_be_1 and ("yarn", YARNRC_YML) not in newer else [])]

    def _read(self, part: str, path: str) -> Optional[Source]:
        """Con «rc», solo lo que le agrega a la orden en yarn 1: ahí no busca nada más."""
        if part != "rc":
            return self.where.read(part, path)
        source = self.where.read("yarn" if path.endswith(".yml") else "yarnrc", path)
        return source and source._replace(
            part=part, options={name: value for name, value in source.options.items() if ADDED.fullmatch(name)})

    def _variables(self) -> Iterator[Source]:
        """Para yarn 1, las de npm les ganan a las suyas, y las suyas cuentan como de los dos. La última que está es la que
        vale, sin importar las mayúsculas, y también si está vacía."""
        found: Dict[Tuple[int, str, str], Source] = {}
        kinds = [("npm_config_", "npm"), ("yarn_", "npm"), ("yarn_", "yarnrc")] if self.may_be_1 else []
        kinds += [("yarn_", "yarn")] if self.may_be_newer else []
        for key, value in os.environ.items():
            for order, (prefix, part) in enumerate(kinds):
                if not key.lower().startswith(prefix):
                    continue
                name = key[len(prefix):].lower()
                if part == "yarn":
                    name = re.sub("[-_. ]+", "-", name).strip("-")
                    if name == "registry" or "@" in name or ":" in name:  # la primera es de yarn 1. Las otras no son de ninguno
                        continue
                    is_odd = "${" in value or value.startswith(("[]", "{}")) or name == "npm-scopes"
                    name, value = "registry" if name == "npm-registry-server" else name, ODD if is_odd else value
                else:
                    name = re.sub("([^_])_", r"\1-", name.replace("__", "."))
                    if "." in name:  # la guarda adentro de otra, donde no la busca
                        continue
                found[order, part, name] = Source(f"la variable {key}", part, without_secrets({name: value}))
        yield from (found[one] for one in sorted(found, key=lambda one: one[0]))

    def _own_files(self) -> List[Tuple[str, str]]:
        files: List[Tuple[str, str]] = []
        if self.may_be_1:
            files += [(part, path) for part, path, is_person in files_of_yarn_1(self.where, self.run.folder) if is_person]
            files += [(part, os.path.join(self.home, name)) for part, name in RC_NAMES.items()]
        if self.may_be_newer:
            files += [(part, path) for part, path, is_person in files_of_newer(self.where, self.yarn.major) if is_person]
        read = {path for part, path in files if part != "npm"}
        for folder in self.run.starts if self.may_be_1 else ():
            found = rc_files(self.where._replace(folder=folder))
            files += [("rc", path) for _, path, is_person in found if is_person and path not in read]
        return list(dict.fromkeys(files))

    def _project_sources(self) -> Iterator[Source]:
        """Primero los que pone --use-yarnrc: yarn 1 los lee como un .npmrc y un .yarnrc más, y les ganan a los otros. De ahí no
        saca opciones para la orden."""
        found = [source for source in self._usual_sources() if source]
        read = {(source.part, source.path) for source in found}
        named = [added_options(source).get(OTHER_RC, "") for source in found] if self.may_be_1 else []
        paths = [os.path.normpath(os.path.join(self.where.folder, name)) for name in named if name]
        for part, path in ((part, path) for path in dict.fromkeys(paths) for part in RC_NAMES if (part, path) not in read):
            source = self.where.read(part, path)
            if source:  # un archivo de yarn, leído como los de npm, tiene un nombre raro en cada línea
                yield source._replace(options={name: value for name, value in source.options.items()
                                               if not ADDED.fullmatch(name) and not re.search(r'[\s"]|:\Z', name)})
        yield from found

    def _usual_sources(self) -> Iterator[Optional[Source]]:
        """De la carpeta más cercana a la más lejana. yarn lee las que hay más arriba del proyecto también."""
        seen = set()
        for place in upwards(self.run.folder):
            for part, name in self._names() if not self.where.is_home(place) else ():
                seen.add(os.path.join(place, name))
                yield self._read(part, os.path.join(place, name))
        for part, path, is_person in files_of_yarn_1(self.where, self.where.folder) if self.run.is_global else ():
            source = None if is_person or path in seen else self.where.read(part, path)
            if source:
                seen.add(path)
                yield source._replace(options={
                    name: value for name, value in source.options.items() if name in HANDED or ADDED.fullmatch(name)})
        for folder in self.run.starts if self.may_be_1 else ():  # yarn 1 las busca desde donde se abre
            for _, path, is_person in rc_files(self.where._replace(folder=folder)):
                if not is_person and path not in seen:
                    seen.add(path)
                    yield self._read("rc", path)

    def _kept(self, source: Source, is_person: bool) -> Source:
        return source  # yarn 1 usa de .npmrc más que el registro, y cada función mira de qué archivo es una opción

    def _newer(self, project: Optional[Sequence[Source]] = None) -> List[Source]:
        """Lo que lee yarn 2 o más nuevo, en su orden. `project` son los archivos del proyecto que cuentan: si no se dice,
        todos."""
        if project is None:
            return self._all_newer
        out = {source.path for source in self.project} - {source.path for source in project}
        return [source for source in self._all_newer if not source.path or source.path not in out]

    @cached_property
    def _all_newer(self) -> List[Source]:
        files = (self.where.read(part, path) for part, path, _ in files_of_newer(self.where, self.yarn.major))
        return [*(source for source in self.variables if source.part == "yarn"), *filter(None, files)]

    @cached_property
    def _readings(self) -> List[List[Source]]:
        """Lo que puede leer: todos, uno solo de los del proyecto o ninguno. `yarn dlx` solo lee el de la raíz, y lo que un
        proyecto dice de sí mismo no protege a nadie."""
        theirs = [source for source in self.project if source.part == "yarn"]
        return [self._newer(), self._newer([]), *(self._newer([one]) for one in theirs)]

    def _places_of_1(self) -> List[Source]:
        """Donde yarn 1 busca un registro."""
        return [source for source in (*self.variables, *self.project, *self.person) if source.part in ("npm", "yarnrc")]

    @cached_property
    def _order(self) -> Order:
        return read_order(self.words, self.yarn.major)

    @cached_property
    def _typed(self) -> Set[str]:
        """Los nombres de las opciones de yarn que se escribieron. Si la orden no se entiende, de todas."""
        options = (*(self.words if self._order.odd else self._order.options), *self.written)
        return {option.partition("=")[0][2:] for option in options if option.startswith("--")}

    def _unsure(self) -> Iterator[str]:
        """Por qué no se sabe con qué configuración corre."""
        yield from filter(None, (self.run.why,))
        yield from (f"la orden tiene la opción --{name}" for name in OTHER_FILES if name in self._typed)
        yield from (f"{source.shown} {source.problem}" for source in self.project if source.problem)
        if self.may_be_1:
            yield from (f"{source.shown} le agrega a yarn la opción --{name}" for source in (*self.project, *self.person)
                        for name in OTHER_FILES if name in added_options(source))
            if global_prefix(self.where) is None:
                yield "no se sabe qué node lo corre, y de eso depende qué configuración lee"
        if self.may_be_newer:
            for source in self._newer():
                moved, unknown = self._strange(source)
                yield from (f"{source.shown} tiene la opción {name}" for name in (*moved, *unknown))

    def _strange(self, source: Source) -> Tuple[List[str], List[str]]:
        """Las opciones de yarn 2 o más nuevo con las que no se sabe nada de lo demás: las que cambian de dónde saca los
        paquetes y sus fechas, y las que no se conocen. De las de la persona, solo si la llevan al proyecto."""
        moved, unknown, is_theirs = [], [], source in self.project
        base = os.path.dirname(source.path) or self.where.folder
        for name, value in source.options.items() if source.part == "yarn" and self.may_be_newer else ():
            scope, _, inner = name.partition(":") if name.startswith("@") else ("", "", "")
            first = name.partition(".")[0]
            if first == PROTOCOL and value != "npm:" or first == GLOBAL_FOLDER and (
                    is_theirs or value == ODD or self.where.is_of_project(os.path.normpath(os.path.join(base, value)))):
                moved.append(first)
            elif is_theirs and scope and inner not in IN_SCOPE:
                unknown.append("npm-scopes." + inner)
            elif is_theirs and not scope and first not in (PROTOCOL, *ASIDE, *WAYS) and not ADDED.fullmatch(name):
                unknown.append(first)
        return moved, unknown

    @cached_property
    def is_unsure(self) -> bool:
        return any(self._unsure())

    # --- La espera ---

    def _days(self, text: str) -> Optional[float]:
        """Los días que entiende ese yarn. None si no es una espera."""
        if self.version < WITH_UNITS:
            found = re.match(r"([0-9]{1,9})(?![0-9])()", text)
        else:
            found = re.fullmatch(r"([0-9]{0,9}[.]?[0-9]{1,9})(ms|[smhdw])?", text)
        return float(found[1]) * UNITS[found[2] or "m"] / PER_DAY["yarn"] if found else None

    def _wait_in(self, places: Sequence[Source], scope: str = "") -> float:
        """La que vale con esos archivos y nada más, para ese scope o para lo que no tiene uno con su propia espera."""
        if any(source.problem for source in places):
            return 0
        if self.version >= SCOPE_WAIT and any(scope in _scopes_in(source.options.get("npm-scopes", "")) for source in places):
            name, missing = f"{scope}:{self.wait_name}", 1
        else:
            name, missing = self.wait_name, int(self.version >= WAITS_ALONE and not self._has_old_list())
        return next((self._days(source.options[name]) or 0 for source in places if name in source.options), missing)

    def _has_old_list(self) -> bool:
        number = self.list_format()  # de una que no se entiende, se cree que es vieja
        return number is not None and number < LOCK_OF_WAITS_ALONE

    def list_format(self) -> Optional[int]:
        """El número de su yarn.lock como lo cuenta yarn: -1 si es de yarn 1, y None si no hay o está vacío. 0 si no se
        entiende."""
        try:
            content = read_file(os.path.join(self.project_folders.root or self.run.folder, YARN_LOCK), MAX_LOCK).content
            number = yarn_format(text_of(content)) if content and content.strip() else None
        except Problem:
            return 0
        return -1 if number == 1 else number

    def _is_left_out(self, name: str) -> bool:
        """Si está en una lista de los que no esperan. Lo que no se entiende puede ser cualquiera."""
        listed = [APPROVED.fullmatch(one) for source in self._newer() for one in _approved(source)]
        return any(not one or fnmatch.fnmatchcase(name, one["name"]) for one in listed)

    def usual_wait(self) -> float:
        if self.yarn.can_wait:
            return self._wait_in(self._newer_of_person())
        return 0 if self.why_no_filter else self.days_of_filter

    def _newer_of_person(self) -> List[Source]:
        return [source for source in self._newer([]) if source.path]

    def wait(self, name: str) -> float:
        scope = name.partition("/")[0] if name.startswith("@") else ""
        if self.yarn.major == 1 and not self.yarn.is_own:
            # Solo espera con el filtro. No pasa por ahí lo de un scope con su propio registro, ni lo que haya en una carpeta
            # con paquetes ya descargados
            is_outside = scope and any(f"{scope}:registry" in source.options for source in self._places_of_1())
            return 0 if is_outside or self._has_downloaded or self.why_no_filter else self.days_of_filter
        # La orden solo puede quitarla
        if self.asked is not None or not self.yarn.can_wait or self.is_unsure or self._is_left_out(name):
            return 0
        if any(map(self._ways_of_newer, self.project)):  # quien está en el medio puede cambiar las fechas
            return 0
        # Como con los demás gestores, un proyecto la puede acortar, pero no alargar
        return min(self._wait_in(places, scope) for places in self._readings)

    def waits_for(self, version: str) -> bool:
        """Si esa espera también es para lo que se pide así. La de yarn 2 o más nuevo no mira las etiquetas, menos «latest»."""
        return self.yarn.major == 1 or version in ("", LATEST) or satisfies("0.0.0", version) is not None

    @cached_property
    def why_no_wait(self) -> str:
        """Por qué no se puede contar con que yarn espere, "" si espera."""
        if self.yarn.can_wait:
            return next(self._unsure(), "")
        return self.why_no_filter

    @property
    def days_of_filter(self) -> float:
        return read_days(WAIT_DAYS)[0] if self.asked is None else self.asked

    def _wait_changes(self, source: Source) -> Iterator[Said]:
        if source.part != "yarn" or self.version < MINIMUM:
            return
        person, text = self._newer_of_person(), "cambia la espera antes de instalar una versión nueva"
        if self.wait_name in source.options:
            usual, days = self._wait_in(person), self._days(source.options[self.wait_name])
            if days is None:
                yield Said(f"{text}, y no se entiende cuál pone", (self.wait_name,))
            elif days != usual:
                yield Said(f"{text}: de {in_days(usual)} a {in_days(days)}", (self.wait_name,))
        for scope in _scopes_in(source.options.get("npm-scopes", "")):
            usual, days = self._wait_in(person, scope), self._wait_in([source, *person], scope)
            if days != usual and self.version >= SCOPE_WAIT:
                names = ("npm-scopes", f"{scope}:{self.wait_name}")
                yield Said(f"{text} de {scope}: de {in_days(usual)} a {in_days(days)}", names)
        if set(_approved(source)) - {one for own in person for one in _approved(own)}:
            yield Said("quita la espera a algunos paquetes", (dashed(YARN_APPROVED),))

    # --- La versión que se instala si no se escribe una ---

    def tag(self) -> str:
        return LATEST  # yarn no tiene una opción que la cambie

    # --- El registro ---

    def _registry_in(self, source: Source, scope: str) -> Optional[str]:
        if scope and source.part == "yarn" and source.options.get("npm-scopes") == ODD:
            return ""
        return source.options.get(f"{scope}:registry" if scope else "registry")

    @staticmethod
    def _scope_in(source: Source) -> str:
        return ""  # la opción «scope» de npm no cambia nada en yarn

    def _orders(self, project: Optional[Sequence[Source]] = None) -> Iterator[List[Source]]:
        """Los lugares donde cada yarn busca el registro, en su orden: vale el primero que lo dice. `project` son los archivos
        del proyecto que cuentan: si no se dice, todos."""
        if self.may_be_newer:
            for is_joined in (self.yarn.major > 3,) if self.yarn.major else (True, False):
                yield [*_with_scopes(self._newer(project), is_joined), JSR]
        if not self.may_be_1:
            return
        # yarn 1 empieza en la carpeta del package.json. Con `yarn init`, en la que se corre
        for first in dict.fromkeys((self.nearest, self.run.folder)):
            found = list(self.added)
            for part in RC_NAMES:  # primero todo lo de npm
                files = (self.where.read(part, path) for kind, path, _ in files_of_yarn_1(self.where, first) if kind == part)
                variables = (source for source in self.variables if source.part == part and source not in self.order)
                known = (source for source in files if source and (
                    project is None or source in project or source not in self.project))
                found += _without_hidden([*variables, *known])
            yield from ([*typed, *found] for typed in ((self.order, ()) if self.run.is_moved else (self.order,)))

    def registry(self, name: str) -> Optional[Registry]:
        if self.is_unsure:
            return Registry("", OTHER, False, next(self._unsure()))
        scope = name.partition("/")[0] if name.startswith("@") else ""
        found = [self._registry_from(order, [*filter(None, (scope,)), ""]) for order in self._orders()]
        return min(filter(None, found), key=lambda registry: registry.is_usual, default=None)

    def registry_changes(self, source: Source) -> List[Said]:
        """También si un scope de la persona, o que iría a su registro, pasa al público: ahí el nombre puede ser de otro."""
        said = super().registry_changes(source)
        scopes = [name.partition(":")[0] for name in source.options if name.startswith("@") and name.endswith(":registry")]
        orders = list(zip(self._orders([]), self._orders([source])))
        for scope in dict.fromkeys((*scopes, *_scopes_in(source.options.get("npm-scopes", "")))):
            for before, after in orders:
                own = self._registry_from(before, [scope, ""])
                if own and not self._registry_from(after, [scope, ""]):
                    said.append(Said(f"cambia el registro de {scope}: los paquetes vendrían del público, y no de {own.host}",
                                     (f"{scope}:registry", "npm-scopes")))
                    break
        return said

    def public_registry(self) -> str:
        """El que vale ahí, si es el público: yarn y npm tienen cada uno su dirección."""
        found = [self._registry_in(source, "") for order in self._orders() for source in order]
        return next((address.rstrip("/") for address in found if address and PUBLIC.fullmatch(address)), REGISTRY)

    # --- Los scripts ---

    @property
    def holds_scripts(self) -> bool:
        """Si npm-guard hace que yarn no corra ninguno, y después corre él los permitidos y los del proyecto (yarn_project.py).
        Tiene que ser seguro que es yarn 1: los más nuevos se detienen con esa variable."""
        return self.yarn.major == 1 and self.yarn.is_trusted

    @property
    def skips_scripts(self) -> bool:
        """Si en yarn 1 alguien ya pidió que no corra ninguno. Entonces npm-guard tampoco los corre."""
        places = [source for source in (*self.variables, *self.project, *self.person) if source.part == "yarnrc"]
        said = next((source.options[NO_SCRIPTS_OF_1] for source in places if NO_SCRIPTS_OF_1 in source.options), "")
        return said == "true" or NO_SCRIPTS_OF_1 in self._typed or any(
            NO_SCRIPTS_OF_1 in added_options(source) for source in (*self.project, *self.person))

    @property
    def is_production(self) -> bool:
        """Si yarn 1 instala sin lo que es para desarrollar: lo dice la orden, un archivo o, si no, NODE_ENV."""
        typed = [value for name in ("prod", "production") for value in typed_values(self.words, name)]
        typed += [added_options(source)["production"] for source in (*self.project, *self.person)
                  if "production" in added_options(source)]
        if typed:
            return typed[0] != "false"
        if self._used_by_1("production")[0] not in ("", "false", "null"):
            return True
        return os.environ.get("NODE_ENV") == "production" and "false" not in map(
            os.environ.get, ("NPM_CONFIG_PRODUCTION", "YARN_PRODUCTION"))

    @property
    def is_forced(self) -> bool:
        """Si yarn 1 corre otra vez los scripts que ya corrieron."""
        return bool(typed_values(self.words, "force")) or self._used_by_1("force")[0] not in ("", "false", "null") or any(
            "force" in added_options(source) for source in (*self.project, *self.person))

    @property
    def moves_folder(self) -> bool:
        """Si un archivo hace que yarn 1 instale en otra carpeta que la que se sabe."""
        return bool(self.run.why) or any(OTHER_FOLDER in added_options(source) for source in (*self.project, *self.person))

    @property
    def has_other_modules(self) -> bool:
        """Si yarn 1 no deja los paquetes en node_modules."""
        return bool(self._added_folders(MODULES))

    def known(self) -> Set[str]:
        """Ningún yarn lee la lista de npm. Con yarn 1 la lee npm-guard."""
        is_used = self.holds_scripts and not self.skips_scripts
        return set(map(package_name, allowed_by_person() or ())) if is_used else set()

    @cached_property
    def runs_scripts(self) -> bool:
        """Si yarn va a correr los scripts de los paquetes, o no se sabe."""
        if self.may_be_1:
            return not self.holds_scripts and not self.ignores_scripts()
        places = self._newer()
        said = next((source.options["enable-scripts"] for source in places if "enable-scripts" in source.options), None)
        is_closed = self._is_closed_alone() if said is None else FLAGS.get(said) is False
        return not is_closed or any(source.problem for source in places)

    def ignores_scripts(self, is_outside: bool = False) -> bool:
        """Solo con yarn 1, que no lee la opción de npm. En los más nuevos, los del proyecto corren igual.

        Con `is_outside`, si tampoco corren los de un paquete de git: yarn lo prepara en otra carpeta, donde el .yarnrc de ese
        paquete les gana a los de la persona, y la opción de la orden no llega. Solo la variable, y la pone npm-guard."""
        if is_outside:
            return self.holds_scripts
        if self.yarn.major != 1 or self.yarn.is_own or self.is_unsure:
            return False
        typed = [] if self.run.is_moved else self.order
        for order in self._orders():
            read = [*typed, *(source for source in order if source.part == "yarnrc" and source not in self.order)]
            said = next((source.options["ignore-scripts"] for source in read if "ignore-scripts" in source.options), "")
            if said != "true" or any(source.problem for source in read):
                return False
        return True

    def stops_scripts(self, name: str) -> bool:
        """Si se sabe que yarn no va a correr los de ese paquete, porque alguien lo escribió. Es de los que vienen del registro:
        los de uno de git corren mientras se descarga, y esta opción no los para."""
        if self.holds_scripts:
            return name not in self.known()
        if not self.yarn.is_trusted or self.yarn.major < 2 or self.is_unsure or self._is_allowed(name):
            return False
        for places in self._readings:
            said = next((source.options["enable-scripts"] for source in places if "enable-scripts" in source.options), "")
            if FLAGS.get(said) is not False or any(source.problem for source in places):
                return False
        return True

    def _is_allowed(self, name: str) -> bool:
        """Si el package.json del proyecto deja correr los de ese paquete, o no se entiende."""
        for folder in self.project_folders.folders:
            try:
                listed = read_manifest(folder).get("dependenciesMeta")
            except Problem:
                return True
            for key, one in listed.items() if isinstance(listed, dict) else ():
                if package_name(key) == name and isinstance(one, dict) and one.get("built", False) is not False:
                    return True
        return False

    def _allows_scripts(self, source: Source) -> str:
        """La opción con la que ese lugar deja correr los que la persona no deja, "" si no hay una."""
        name = {"yarnrc": "ignore-scripts", "yarn": "enable-scripts"}.get(source.part, "")
        if name not in source.options:
            return ""
        if source.part == "yarnrc":
            own = next((one.options[name] for one in self.person if one.part == source.part and name in one.options), "")
            return name if own == "true" != source.options[name] else ""
        return name if self.is_off_by_person and FLAGS.get(source.options[name]) is not False else ""

    @property
    def is_off_by_person(self) -> bool:
        """Si en yarn 2 o más nuevo, sin lo que dice el proyecto, no corren los scripts de los paquetes."""
        own = self._said_by_person("enable-scripts")
        return self.may_be_newer and (self._is_closed_alone() if own is None else FLAGS.get(own) is False)

    def _said_by_person(self, name: str) -> Optional[str]:
        """Lo que dice de esa opción de yarn 2 o más nuevo, en una variable o en un archivo. None si nada."""
        return next((one.options[name] for one in (*self.variables, *self.person)
                     if one.part == "yarn" and name in one.options), None)

    def _is_closed_alone(self) -> bool:
        """Si ese yarn no corre los scripts de los paquetes ni descarga de git cuando nadie dice nada. Con una lista vieja sí,
        pero solo `yarn install`: las demás órdenes no miran de cuándo es."""
        number = self.list_format() if self.run.command in ("", "install") else None
        return self.version >= NO_SCRIPTS and (not number or number >= LOCK_OF_NO_SCRIPTS)

    # --- La lista de paquetes ---

    def other_list(self) -> Iterator[Tuple[Source, List[str]]]:
        """También con las opciones que un archivo le agrega a la orden en yarn 1."""
        if self.yarn.major < 4:
            yield from ((source, [self._listed(names)]) for source, names in super().other_list())
        if self.may_be_1 and NO_LIST in self._typed:
            yield Source("la orden que escribiste", "yarnrc", {}), [f"--{NO_LIST}"]
        for source in (*self.project, *self.person) if self.may_be_1 else ():
            if NO_LIST in added_options(source):
                yield source, [f"--{NO_LIST}"]

    def is_same_range(self, written: str, asked: str) -> Optional[bool]:
        """Si lo que dice una clave de «resolutions», como el ^1 de «a@^1», es lo que alguien pide. None si depende del yarn:
        antes de la 4 los compara como están escritos, y después les pone «npm:» a los dos, o solo al segundo."""
        if plain_spec(written) != plain_spec(asked):
            return False
        is_plain = plain_spec(written) == written
        is_sure = written == asked if 0 < self.yarn.major < 4 else self.version >= COMPLETES_KEYS or not is_plain
        return True if is_sure and self.yarn.major else None

    def asks_for_own(self) -> bool:
        """Si pide al registro los paquetes que están en el área de trabajo."""
        newer, old, focus = OWN_PACKAGES
        files = [*self.variables, *self.project, *self.person]
        return self.option(newer) not in (None, "true", "1") or self.may_be_1 and (
            focus in self._typed or any(focus in added_options(source) for source in files)
            or any(source.options.get(old) == "false" for source in files if source.part in RC_NAMES))

    # --- Lo que trae el proyecto ---

    def lost(self) -> Iterator[Tuple[Source, str]]:
        """Lo que hace que yarn instale algo que no se mira. Ningún proyecto honesto lo pone, y seguirlo sería largo."""
        yield from ((source, f"hace que yarn use otra lista de paquetes ({names[0]})") for source, names in self.other_list()
                    if names != [f"--{NO_LIST}"])
        for source in self.project if self.may_be_1 else ():
            yield from ((source, f"hace que {text} (--{name})") for name, text in (
                (OTHER_FOLDER, "yarn instale otra carpeta"), (OTHER_YARN, "«yarn init» use otro yarn"))
                if name in added_options(source))
        yield from ((source, f"hace que yarn saque paquetes de otro lugar ({self._listed([CACHE_KEY])})")
                    for source in self.project if self._uses_cache_key(source))

    def _uses_cache_key(self, source: Source) -> bool:
        return source.part == "yarn" and self.may_be_newer and self.yarn.major < 4 and CACHE_KEY in source.options

    def added_by_init(self) -> Iterator[Tuple[Source, Said]]:
        """Desde la 4, `yarn init` instala el proyecto que acaba de hacer, con lo que haya ahí. Antes, solo si busca otro yarn:
        ese lee lo que yarn 1 no."""
        if self.run.command != "init" or 0 < self.yarn.major < 4 and not any(map(BRINGS_YARN.match, self.words)):
            return
        files = self.project if self.may_be_newer else filter(None, (
            self.where.read(part, path) for part, path, is_person in files_of_newer(self.where, 4) if not is_person))
        for source in files:
            names = [name for name in source.options if name.partition(".")[0] == INIT and source.part == "yarn"]
            if any(source.options[name] == ODD or (*name.split("."), "")[1] in ADDED_BY_INIT for name in names):
                yield source, Said("agrega scripts o paquetes al proyecto que hace «yarn init», y yarn lo instala ahí mismo "
                                   f"({self._listed([INIT])})", tuple(names), True)

    def chosen_files(self) -> List[ChosenFile]:
        return chosen_files(self.where)

    def files_that_choose(self) -> List[str]:
        """Además del que elige un archivo de yarn: de esos también depende cuál corre."""
        return [*own_programs(self.where), *corepack_files(self.where)]

    def plugins_in(self, source: Source) -> Tuple[List[str], List[str]]:
        """Los archivos con código para yarn que dice ese lugar, como están escritos, y de dónde se descarga cada uno."""
        found: Dict[str, List[str]] = {"path": [], "spec": []}
        for name, value in source.options.items() if source.part == "yarn" else ():
            first, _, last = name.partition(".-.")
            if first.partition(".")[0] == "plugins" and value not in ("", "[]") and (last or "path") in found:
                found[last or "path"] += [one for one in value.split("\n") if one not in ("", "[]")]
        return found["path"], found["spec"]

    def gives_variables(self, source: Source) -> bool:
        """Si en yarn 1 ese archivo les pone variables a los scripts."""
        return source.part in RC_NAMES and source.options.get("env") == ODD

    def variable_files(self) -> List[str]:
        """Los archivos del proyecto con variables que yarn 4 les pasa a los programas que corre. ODD si no se entiende."""
        if not self.may_be_newer or 0 < self.yarn.major < 4:
            return []
        says = [source for source in (*self.project, *self.person) if source.part == "yarn" and INJECTED in source.options]
        named = [one if one == ODD else os.path.join(os.path.dirname(source.path), one.rstrip("?"))
                 for source in says if source in self.project
                 for one in source.options[INJECTED].split("\n") if one not in ("", "[]")]
        return named if says else [os.path.join(self.run.folder, ENV_FILE)]  # la busca antes de saber cuál es la raíz

    @property
    def has_rules(self) -> bool:
        """Si yarn 4 revisa las reglas del proyecto cada vez que instala."""
        return self.option("enable-constraints-checks") not in (None, "false", "0")

    def has_own_jsr(self) -> bool:
        """Si la persona puso de qué registro sale lo que se pide con «jsr:», y no es solo el que yarn ya trae."""
        return any(set(JSR.options) & set(source.options) for source in self.person if source is not JSR)

    def paths_of(self, name: str) -> List[str]:
        """Las rutas que dice esa opción de yarn 2 o más nuevo, que salen de la carpeta de su archivo. ODD si no se entiende."""
        found = [(source, source.options.get(name, "")) for source in (*self.variables, *self.project, *self.person)
                 if source.part == "yarn"]
        return list(dict.fromkeys(ODD if value == ODD else self._from_file(source, value) for source, value in found if value))

    def _from_file(self, source: Source, value: str) -> str:
        return os.path.normpath(os.path.join(os.path.dirname(source.path) or self.where.folder, value))

    def installed_folders(self) -> List[str]:
        """Las carpetas, además de node_modules, donde yarn deja como está el paquete que ya encuentra."""
        root = self.project_folders.root or self.run.folder
        old = [*self._added_folders(MODULES), f"{root}/.pnp/unplugged"] if self.may_be_1 else []
        newer = [*(self.paths_of(UNPLUGGED) or [f"{root}/.yarn/unplugged"]), *self.paths_of(STORE)] if self.may_be_newer else []
        return [folder for folder in (*old, *newer) if folder != ODD]

    def left_by_another_install(self) -> List[str]:
        """El archivo donde yarn 2 o más nuevo guarda, para la próxima vez, qué programas trae cada paquete. Solo le cree cuando
        hace node_modules."""
        if not self.may_be_newer or self.option("node-linker") != "node-modules":
            return []
        root = self.project_folders.root or self.run.folder
        found = self.paths_of("install-state-path")[:1] or [f"{root}/.yarn/install-state.gz"]
        return [path for path in found if path != ODD and os.path.exists(path)]

    def linked_folders(self) -> List[str]:
        """Las de los enlaces, si son del proyecto: su node_modules/.bin queda en el PATH de los scripts de yarn 1."""
        return [folder for folder in self._added_folders(LINKS) if self.where.is_of_project(folder)] if self.may_be_1 else []

    def _added_folders(self, name: str) -> List[str]:
        """Las que dice esa opción de la orden de yarn 1, también si la agrega un archivo."""
        typed = [os.path.normpath(os.path.join(self.where.folder, value)) for value in typed_values(self.words, name) if value]
        added = [(source, added_options(source).get(name, "")) for source in (*self.project, *self.person)]
        return typed + [self._folder_in(source, name, value, True) for source, value in added if value not in ("", ODD)]

    def folder_that_counts(self, source: Source, option: str) -> str:
        """La carpeta de esa opción, si es del proyecto y yarn corre o instala lo que haya ahí. "" si no: con otra cosa adentro,
        esa opción es otra."""
        added = ADDED.fullmatch(option)
        name, value = added[1] if added else option, source.options.get(option, "")
        if name not in (PREFIX, GLOBAL_FOLDER):
            return ""
        folder = os.path.join(self._folder_in(source, name, value, bool(added)), "bin" if name == PREFIX else "")
        return folder if self.where.is_of_project(folder) else ""

    def _keeps_in_project(self) -> bool:
        """Si yarn 2 o más nuevo guarda lo que descarga en la carpeta del proyecto, y no en una para todos."""
        said = self.option("enable-global-cache")
        if said is not None:
            return FLAGS.get(said) is not True
        return self.yarn.major < 4 or 1 < (self.list_format() or 0) < LOCK_OF_4

    def kept_folders(self) -> Dict[str, bool]:
        """Las carpetas del proyecto de donde yarn saca paquetes sin descargarlos, y si ahí guarda los que descarga. En la de
        los enlaces no."""
        found: Dict[str, bool] = {}
        places = (*self.variables, *self.project, *self.person)
        for source in places if self.may_be_1 else ():
            for name in self._downloaded(source):
                values = (added_options(source).get(name, ""), source.options.get(name, ""))
                for value, is_added in zip(values, (True, False)):
                    if value not in ("", "false", ODD):
                        folder = self._folder_in(source, name, value, is_added)
                        found[folder] = name != LINKS or found.get(folder, False)
        if self.may_be_newer and self._keeps_in_project():
            said = [source for source in places if source.part == "yarn" and source.options.get(CACHES[0])]
            found.update((self._cache_of_newer(source), True) for source in said)
            if not said:
                found[os.path.join(self.project_folders.root or self.run.folder, ".yarn", "cache")] = True
        return {folder: is_written for folder, is_written in found.items() if self.where.is_of_project(folder)}

    def _cache_of_newer(self, source: Source) -> str:
        return self._from_file(source, source.options[CACHES[0]])

    def made_folder(self) -> str:
        """Donde yarn 1 busca los paquetes que ya hizo, para no correr sus instaladores. "" si no los usa."""
        places = [source for source in (*self.variables, *self.project, *self.person) if source.part in RC_NAMES]
        is_used = any(source.options.get(PACKS, "false") != "false" for source in places)
        mirrors = [self._folder_in(source, MIRROR, source.options[MIRROR], False) for source in places
                   if source.options.get(MIRROR, "false") not in ("false", ODD)]
        return os.path.join(mirrors[0], "prebuilt") if self.may_be_1 and is_used and mirrors else ""

    # --- Lo que hay que decir ---

    @cached_property
    def why_no_filter(self) -> str:
        """Por qué el filtro de yarn 1 no sirve con esa orden, "" si sirve. El orden importa solo para la persona."""
        return next(self._why_not(), "")

    def _why_not(self) -> Iterator[str]:
        major, minor, is_own, why, _ = self.yarn
        if not major or major > 1 and why and not self.yarn.can_wait:
            yield f"no se sabe qué yarn va a correr: {why}"
        if is_own:
            yield "el proyecto trae su propio yarn"
        if self.yarn.plugins:
            yield f"{self.yarn.plugins} le puede agregar código a yarn (plugins)"
        if major > 1 and self.yarn.can_wait:
            yield f"yarn {major}.{minor} tiene su propia espera"
        if major > 1:
            yield f"yarn {major}.{minor} no tiene espera: hace falta la {MINIMUM[0]}.{MINIMUM[1]} o una más nueva"
        yield from (f"se pide instalar sin internet (--{name})" for name in OFFLINE if name in self._typed)
        # Una de estas le gana al filtro, aunque diga el registro público
        yield from (f"la orden tiene la opción --{name}" for name in ("registry", *ELSEWHERE) if name in self._typed)
        for source in (*self.variables, *self.project, *self.person):
            yield from _why_not_with(source, source in self.project)
        if self.run.is_global:
            yield from (f"la orden tiene la opción --{name}" for name in FOLDERS if name in self._typed)
            yield from (f"«yarn {self.run.command}» usaría la carpeta con paquetes que dice {source.shown} ({name})"
                        for source in (*self.variables, *self.project, *self.person)
                        for name in self._downloaded(source) if name != MIRROR)  # esa no se la lleva
        yield from self._unsure()
        for order in self._orders():
            found = self._registry_from(order, [""])
            if found:
                yield f"el registro principal es {found.host}, por {found.shown}"
        yield from (text for text, _ in (self.filter_proxy, self.filter_cafile) if text)

    def _used_by_1(self, name: str) -> Tuple[str, str]:
        """El valor de una opción que no es un registro, y dónde está: yarn 1 mira primero lo suyo y después lo de npm, donde
        reemplaza ${…}."""
        places = (*self.variables, *self.project, *self.person)
        source = next((source for part in ("yarnrc", "npm") for source in places
                       if source.part == part and name in source.options), None)
        value = source.options[name] if source else ""
        if source and source.part == "npm" and source.path:
            value = re.sub(r"\$\{([^}]+)\}", lambda found: os.environ.get(found[1], ODD), value)
        return value, source.shown if source else ""

    @cached_property
    def filter_proxy(self) -> Tuple[str, str]:
        """Por qué el filtro no puede usar el de la persona, y cuál es: «false» si ninguno, y "" si vale el de su entorno."""
        value, shown = self._used_by_1("https-proxy")
        if value in ("", "null"):  # para https, yarn 1 usa entonces el otro
            value, shown = self._used_by_1("proxy")
            value = "" if value == "false" else value
        if value in ("", "null"):
            name = next(filter(os.environ.get, PROXY_VARIABLES), "")
            if not name or PROXY.fullmatch(os.environ[name]):
                return "", ""
            from filter import CannotStart, proxy_for  # noqa: PLC0415  (tarda en cargar, y casi nunca hace falta)
            with contextlib.suppress(CannotStart):  # NO_PROXY puede decir que no se use
                proxy_for(urlsplit(REGISTRY).hostname)
                return "", ""
            value, shown = ODD, f"la variable {name}"
        if value != "false" and not PROXY.fullmatch(value):
            return f"el filtro no entiende el proxy de {shown}: tiene que ser como http://servidor:puerto", ""
        return "", value

    @cached_property
    def filter_cafile(self) -> Tuple[str, str]:
        """Lo mismo, con el archivo de certificados. Si no existe, yarn lo dice y sigue sin él."""
        alone, shown = self._used_by_1("ca")
        value, place = self._used_by_1("cafile")
        if value in ("", "false", "null"):
            if alone not in ("", "false", "null"):  # yarn 1 usa uno o el otro
                return f"en {shown} hay un certificado (ca), y el filtro solo lee los de un archivo (cafile)", ""
            value, place = os.environ.get("NODE_EXTRA_CA_CERTS", ""), "la variable NODE_EXTRA_CA_CERTS"
        path = os.path.join(self.where.folder, self.home + value[1:] if value.startswith("~/") else value)
        if not value.isprintable() or value == ODD:
            return f"no se entiende qué archivo de certificados dice {place}", ""
        return "", path if value and os.path.isfile(path) else ""

    @cached_property
    def _has_downloaded(self) -> bool:
        places = (*self.variables, *self.project, *self.person)
        return bool(self._typed & {*FOLDERS}) or any(map(self._downloaded, places))

    def _downloaded(self, source: Source) -> List[str]:
        """Las opciones de ese lugar con las que yarn 1 instala lo que haya en una carpeta. La de los que ya descargó y la de
        los enlaces importan solo si son del proyecto."""
        written, added = source.options if source.part in RC_NAMES else {}, added_options(source)
        if not self.may_be_1:
            return []
        found = [MIRROR] if {**written, **added}.get(MIRROR, "false") != "false" else []
        for name in FOLDERS:
            # Sin los guiones no hay una para los enlaces
            values = [(added.get(name, ""), True), (written.get(name, "") if name in CACHES else "", False)]
            if any(value and (source in self.project or value == ODD or self.where.is_of_project(
                    self._folder_in(source, name, value, is_added))) for value, is_added in values):
                found.append(name)
        return found

    def _folder_in(self, source: Source, name: str, value: str, is_added: bool) -> str:
        """Cuál es. ~ es la carpeta personal solo en lo que no se resolvió antes."""
        is_fixed = bool(source.path) and name in (ADDED_FROM_FILE if is_added else FROM_FILE.get(source.part, ()))
        if value.startswith("~/") and not (is_fixed or is_added):
            return os.path.normpath(os.path.join(self.home, value[2:]))
        return os.path.normpath(os.path.join(os.path.dirname(source.path) if is_fixed else self.where.folder, value))

    def _filter_changes(self, source: Source) -> Iterator[Said]:
        """Lo que ese lugar deja afuera del filtro de yarn 1. Si pone otro registro, ya lo dice registry_changes."""
        downloaded = self._downloaded(source)
        if downloaded:
            names = tuple(name for name in source.options if name in downloaded or ADDED.fullmatch(name))
            yield Said(f"hace que yarn instale lo que hay en una carpeta, sin espera ({', '.join(downloaded)})", names)
        if source not in self._places_of_1():
            return
        usual = {name for own in self.person for name in own.options}
        for name, address in source.options.items():
            scope, _, option = name.partition(":")
            if scope.startswith("@") and option == "registry" and name not in usual and PUBLIC.fullmatch(address):
                yield Said(f"quita la espera a los paquetes de {scope}, porque les pone su propio registro", (name,))

    def _added_changes(self, source: Source) -> Iterator[Said]:
        """Lo que cambian las opciones que un archivo le agrega a la orden en yarn 1."""
        added = added_options(source) if self.may_be_1 else {}
        names = tuple(name for name in source.options if ADDED.fullmatch(name))
        offline, elsewhere = (", ".join(f"--{name}" for name in some if name in added) for some in (OFFLINE, ELSEWHERE))
        if offline:
            yield Said(f"hace que yarn instale lo que ya tiene guardado, y así no hay espera ({offline})", names)
        if "registry" in added:
            host = host_of(added["registry"])
            yield Said(f"cambia el registro con una opción (--registry): los paquetes vendrían de {host}", names)
        if elsewhere:
            yield Said(f"cambia por dónde pasa lo que se descarga, o qué configuración lee yarn ({elsewhere})", names)

    def _ways_of_newer(self, source: Source) -> List[str]:
        """Las de yarn 2 o más nuevo que cambian por dónde pasa la descarga."""
        found = ((name.partition(".")[0], name, value) for name, value in source.options.items() if source.part == "yarn")
        return sorted({first for first, name, value in found
                       if value not in WAYS.get(first, (value,)) and self.is_new(name, value)})

    def _list_changes(self, source: Source) -> Iterator[Said]:
        """Lo que hace que yarn acepte otro paquete que el de la lista, o que saque de una carpeta los que ya se descargaron."""
        written = {name: value for name, value in source.options.items() if source.part == "yarn"}
        added = added_options(source) if self.may_be_1 else {}
        for name, usual in CHECKS.items():
            is_changed = written.get(name, usual) != usual and self.is_new(name, written[name])
            if is_changed or name in added:
                shown = self._listed([name]) if is_changed else f"--{name}"
                yield Said(f"deja que yarn acepte un paquete que no es el que dice {YARN_LOCK} ({shown})", tuple(
                    one for one in source.options if one == name or ADDED.fullmatch(one)))
        dropped = [name for name in OWN_CHECKS if name in written and FLAGS.get(written[name]) is not True
                   and FLAGS.get(self._said_by_person(name)) is True]
        if dropped:
            yield Said(f"quita una revisión que tú le pides a yarn ({self._listed(dropped)})", tuple(dropped))
        folder = written.get(CACHES[0], "")
        if folder and self.is_new(CACHES[0], folder) and self._keeps_in_project() and (
                folder == ODD or not self.where.is_of_project(self._cache_of_newer(source))):
            yield Said(f"cambia de dónde salen los paquetes que ya se descargaron ({self._listed(CACHES[:1])})", CACHES[:1])

    def _folder_changes(self, source: Source) -> Iterator[Said]:
        """Lo que yarn escribe o borra al instalar en un lugar que no es del proyecto."""
        base = os.path.dirname(source.path) or self.where.folder
        found = [(self._listed([name]), source.options.get(name, ""), base) for name in WRITES if source.part == "yarn"]
        if self.may_be_1:
            found.append((f"--{MODULES}", added_options(source).get(MODULES, ""), base))
        places = [(shown, value if value in ("", ODD) else os.path.normpath(os.path.join(start, value)))
                  for shown, value, start in found]
        out = [shown for shown, path in places if path not in ("", ODD) and not self.where.is_of_project(path)
               and not is_inside(path, base)]
        odd = [shown for shown, path in places if path == ODD]
        for text, some in (("hace que yarn escriba fuera del proyecto, y puede borrar lo que haya ahí", out),
                           ("no dice claro dónde escribe yarn", odd)):
            if some:
                yield Said(f"{text} ({', '.join(some)})", tuple(
                    name for name in source.options if name in WRITES or ADDED.fullmatch(name)))

    def _script_changes_of_1(self, source: Source) -> Iterator[Said]:
        """Las opciones que yarn 1 les pasa a los scripts. De las variables no: esas ya las tienen."""
        written = source.options if source.part != "yarn" and source in self.project else {}
        options = written if source.part in RC_NAMES else {}
        programs = self._program_changes(source) if options else []
        # En la segunda, yarn instala node-gyp si la Mac no tiene uno, con el package.json y la configuración que haya ahí
        programs += [name for name, value in options.items() if name in (PREFIX, GLOBAL_FOLDER) and self.is_new(name, value)]
        programs += [name for name in written if name.startswith("--") and ADDED.fullmatch(name)[1] == GLOBAL_FOLDER]
        if programs:
            yield Said(f"cambia qué programas corren al instalar ({', '.join(programs)})", tuple(programs), True)
        others = tuple(name for name, value in options.items() if not ADDED.fullmatch(name) and self.is_new(name, value)
                       and not is_known_with_yarn_1(name, value))
        for name, value in written.items():
            added, handed = ADDED.fullmatch(name), value[2:].partition("=")[0] if value.startswith("--") else ""
            if added and value not in ("true", "false") and not {added[1], handed} & OF_THE_ORDER:
                others += (name,)
        if others:
            yield Said(f"pone opciones desconocidas, y no se sabe qué cambian ({self._listed(others, source.part)})", others)

    def _git_changes(self, source: Source) -> Iterator[Said]:
        """Desde la 4.14, los repositorios de donde se puede descargar. Antes, todos."""
        text = source.options.get(APPROVED_GIT, "") if source.part == "yarn" and self.version >= NO_SCRIPTS else ""
        found = [without_password(one) for one in text.split("\n") if one not in ("", "[]")]
        is_open = self._said_by_person(APPROVED_GIT) is None and not self._is_closed_alone()
        if found and not is_open and self.is_new(APPROVED_GIT, text):
            yield Said("deja descargar paquetes de git, que pueden correr código al instalarse: "
                       f"{', '.join(found)} ({self._listed([APPROVED_GIT])})", (APPROVED_GIT,))

    def _strange_changes(self, source: Source) -> Iterator[Said]:
        moved, unknown = self._strange(source)
        unknown = [name for name in unknown if name != CACHE_KEY or not self._uses_cache_key(source)]  # eso lo dice `lost`
        for text, names in ((f"cambia de dónde saca yarn los paquetes, o lo que sabe de ellos ({self._listed(moved)})", moved),
                            (f"pone opciones desconocidas, y no se sabe qué cambian ({self._listed(unknown)})", unknown)):
            if names:
                yield Said(text, tuple(name for name in source.options if name.partition(".")[0] in names))

    def said(self, source: Source, names: Optional[Set[str]] = None) -> List[Said]:
        said = [*self._wait_changes(source), *self._filter_changes(source), *self._added_changes(source)]
        is_newer = source.part == "yarn"
        ways, scripts = (self._ways_of_newer if is_newer else self._way_changes)(source), self._allows_scripts(source)
        if ways:
            shown = self._listed(ways) if is_newer else ", ".join(ways)
            said.append(Said(f"cambia por dónde pasa lo que se descarga, o en quién se confía ({shown})", tuple(
                name for name in source.options if {name.partition(".")[0], name.rpartition(":")[2]} & {*ways})))
        if scripts:
            shown = self._listed([scripts]) if is_newer else scripts
            said.append(Said(f"cambia qué puede correr código al instalarse ({shown})", (scripts,)))
        said += [*self._list_changes(source), *self._folder_changes(source), *self._git_changes(source),
                 *self._strange_changes(source), *self._script_changes_of_1(source)]
        named = {name for one in said for name in one.names}
        written = {name: [one for one in value.split("\n") if one not in ("", "[]")]  # una lista empieza con «[]»
                   for name, value in source.options.items()
                   if name in named and source.part == "yarn" and source in self.project}
        same = tuple(name for name, value in MOVED_LIST.items() if written.get(name) == [value])
        return said + [Said(text.format(self._listed(same)), same) for text in SAME_AS_YARN if same]

    def changes(self, names: Optional[Set[str]] = None) -> List[str]:
        return list(dict.fromkeys(super().changes(names)))  # una variable puede contar como de npm y de yarn


def _without_hidden(places: Iterable[Source]) -> Iterator[Source]:
    """Los de una parte de yarn 1, en su orden. El primero que tiene una opción le gana a los demás aunque esté vacía, y
    entonces ninguno la dice."""
    hidden: Set[str] = set()
    for source in places:
        nothing = ("", "false", "null") if source.part == "npm" else ("", "false")
        hidden |= {name for name, value in source.options.items()
                   if value in nothing and (name in ("registry", "ignore-scripts") or name.endswith(":registry"))}
        kept = {name: value for name, value in source.options.items() if name not in hidden}
        yield source if len(kept) == len(source.options) else source._replace(options=kept)


def _with_scopes(places: Sequence[Source], is_joined: bool) -> List[Source]:
    """En yarn 2 o más nuevo, un scope que está en npmScopes sin su registro va al de siempre, y no al principal. Si
    `is_joined`, después de juntar lo que dicen todos los archivos. Si no, cuenta solo el primero que tiene ese scope."""
    def missing(some: Sequence[Source]) -> Dict[str, str]:
        return {f"{scope}:registry": REGISTRY for source in some for scope in _scopes_in(source.options.get("npm-scopes", ""))}

    if is_joined:
        return [*places, Source("yarn", "yarn", missing(places))]
    return [source._replace(options={**missing([source]), **source.options}) if source.options.get("npm-scopes") else source
            for source in places]


@lru_cache(maxsize=64)
def _scopes_in(text: str) -> Dict[str, None]:
    """Los que tienen algo en npmScopes."""
    return {scope: None for scope in text.split("\n") if scope.startswith("@")}


def _approved(source: Source) -> List[str]:
    """Los que no esperan. yarn también entiende una lista escrita con comas."""
    text = source.options.get(dashed(YARN_APPROVED), "")
    return text.split("\n")[1:] if text.startswith("[]") else [one.strip() for one in text.split(",") if one.strip()]


def host_of(address: str) -> str:
    found = ADDRESS.fullmatch(address)
    return found[1].lower() if found else OTHER


# --- El filtro de yarn 1 ---


class FilterPlan(NamedTuple):
    reason: str  # por qué el filtro no sirve en esa carpeta. Vacío si sirve
    registry: str  # a cuál le pregunta
    days: int
    cafile: str = ""
    proxy: str = ""  # el que la persona puso en un archivo: puede tener una contraseña. «false» si ninguno
    names: Tuple[str, ...] = ()  # los que pueden ser privados

    def line(self) -> str:
        """Para npm-guard.zsh."""
        return "\t".join(("filter", str(self.days), self.registry, self.cafile, self.proxy, *self.names))


def _why_not_with(source: Source, is_project: bool) -> Iterator[str]:
    if source.problem:  # puede tener cualquiera de estas cosas
        yield f"{source.shown} {source.problem}"
    added = added_options(source)
    yield from (f"{source.shown} pide instalar sin internet (--{name})" for name in OFFLINE if name in added)
    yield from (f"{source.shown} le agrega a yarn la opción --{name}" for name in ("registry", *ELSEWHERE) if name in added)
    if source.part == "npm":  # yarn se la mandaría al filtro
        loose = (name for name in LOOSE if name in source.options)
        yield from (f"en {source.shown} hay una contraseña de npm sin dirección ({name})" for name in loose)
    if is_project and any(source.options.get(name, "false") != "false" for name in ("proxy", "https-proxy")):
        yield f"{source.shown} cambia el proxy"
    if is_project and any(source.options.get(name, "false") not in ("", "false") for name in CERTIFICATES):
        yield f"{source.shown} cambia en qué certificados se confía"


def _has_password(in_force: YarnInForce) -> bool:
    """Si la persona tiene una contraseña para el registro público, en un archivo: yarn 1 no lee una variable con su dirección.
    La que trae un proyecto es de quien lo escribió, y yarn usa esa: cuenta solo si la saca de una variable de la persona que
    tenga una de npm. El proyecto elige cuál nombra, y otras, como HOME, siempre están."""
    own, brought = ([value for source in places for name, value in source.options.items() if PUBLIC_PASSWORD.fullmatch(name)]
                    for places in (in_force.person, in_force.project))
    return bool(own or brought) and all(NPM_TOKEN.fullmatch(os.environ.get(value[2:-1], "")) for value in brought)


def _asked_by_project(in_force: YarnInForce) -> Iterator[str]:
    """Lo que pide, como nombre@versión, sin los que son del mismo proyecto."""
    root = in_force.project_folders.root or in_force.run.folder
    documents = []
    with contextlib.suppress(Problem):
        documents += map(read_manifest, dict.fromkeys((root, in_force.nearest, *members("yarn", root))))
    own = [document.get("name") for document in documents]
    for group in (document.get(group) for document in documents for group in GROUPS):
        yield from (f"{name}@{version}" for name, version in (group if isinstance(group, dict) else {}).items()
                    if name not in own and isinstance(version, str))
    with contextlib.suppress(Problem):
        listed = text_of(read_file(os.path.join(root, YARN_LOCK), MAX_LOCK).content or b"")
        yield from (found[1] for found in IN_LIST.finditer(listed))


def _may_be_private(in_force: YarnInForce, packages: Sequence[str]) -> Iterator[str]:
    """Los paquetes con scope que la orden o el proyecto le piden al registro público, si la persona tiene una contraseña para
    él. yarn la busca por la dirección del registro, y no la encuentra con la del filtro."""
    if not _has_password(in_force):
        return
    from filter import IS_NAME  # noqa: PLC0415  (cargarlo toma tiempo). Si no acepta uno, no dice nada de los demás
    places = (*in_force.variables, *in_force.project, *in_force.person)
    options = {name for source in places for name in source.options}
    seen = set()
    for spec in itertools.chain(packages, () if in_force.run.is_global else _asked_by_project(in_force)):
        spec = spec.partition("@npm:")[2] or spec  # x@npm:@a/b@1 es @a/b
        name = package_name(spec)
        if name in seen or name[:1] != "@" or not IS_NAME.fullmatch(name) or len(name) > 214 or (
                f"{name.partition('/')[0]}:registry" in options):
            continue
        if understand(name, spec[len(name) + 1:]).kind == "registry":  # y no una carpeta, o un repositorio
            seen.add(name)
            yield name


def plan_filter(in_force: YarnInForce, words: Sequence[str], packages: Sequence[str] = ()) -> FilterPlan:
    """Si en esa carpeta yarn 1 puede esperar, con un filtro entre yarn y el registro público. `words` es lo que se escribió
    después de yarn, y `packages`, los que nombra. Un motivo se lee después de «yarn no va a esperar»."""
    in_force = in_force.with_words(words)
    days, reason = int(in_force.days_of_filter), in_force.why_no_filter
    if reason:
        return FilterPlan(reason, "", days)
    names = itertools.islice(_may_be_private(in_force, packages), MAX_NAMES)
    return FilterPlan("", in_force.public_registry(), days, in_force.filter_cafile[1], in_force.filter_proxy[1], tuple(names))
