"""Qué va a hacer una orden de yarn: qué paquetes nombra, si instala el proyecto y en qué carpeta corre.

yarn 1 y los más nuevos no tienen las mismas órdenes, y las opciones que se llevan la palabra que sigue tampoco son las mismas.
Salen de su código: `cli/index.js` y `cli/commands` de yarn 1.22, y los `commands` de cada plugin de yarn 4.19. Si no se sabe
cuál corre, cuenta lo que haría cualquiera.

Una palabra es la orden, un script o un nombre solo si se entendió todo lo que va antes: con una opción que no está en estas
listas no se sabe si es su valor, y no se adivina. Después de los nombres da igual: se revisa de más, y nunca de menos.
"""
import os
import re
import sys
from typing import Dict, FrozenSet, Iterator, List, NamedTuple, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from yarn_run import BRINGS_YARN, WITH_VALUE  # noqa: E402

PROJECT, RUN, CREATE, GLOBAL, INIT, PLUGIN = "project", "run", "create", "global", "init", "plugin"
ELSEWHERE = re.compile(r"\.{0,2}[\\/]|https?:", re.I)  # un complemento de yarn que no es uno oficial, que va por su nombre
CWD, NO_WAIT, NO_SCRIPTS = "--cwd", "--no-time-gate", "--ignore-scripts"
WRITTEN = ("--registry", NO_SCRIPTS)  # las de yarn 1 que cambian lo que vale, y no son de una carpeta
HELP, VERSION = ("--help", "-h"), ("--version", "-v")
MODES = ("skip-build", "update-lockfile")  # con las dos, yarn 3 o más nuevo no corre ningún script

# Las órdenes que instalan lo que dice el proyecto. Las que faltan tienen algo más que mirar
OLD = frozenset(("install", "add", "remove", "upgrade", "upgrade-interactive", "upgradeInteractive", "import", "unplug"))
NEW = frozenset(("install", "add", "remove", "up", "dedupe", "upgrade-interactive", "rebuild", "link", "unlink", "unplug",
                 "version", "search"))
WITH_PROJECT = ("install", "add", "unplug")  # con las que yarn 1 corre los scripts del proyecto. Con las demás, los de ninguno
OWN = ("", *OLD, "create", "global", "init", "workspace")  # las de yarn 1 que no le pasan a otro lo que sigue
WITH_MODE = frozenset(("install", "add", "remove", "up", "dedupe", "upgrade-interactive"))  # las que aceptan --mode


def _names(**orders: str) -> Dict[str, FrozenSet[str]]:
    return {order.replace("_", "-"): frozenset(names.split()) for order, names in orders.items()}


# Las opciones que se llevan la palabra que sigue: las de todas las órdenes, y las de cada una. --mode es de los más nuevos, y
# yarn 1 se come lo que sigue a una que no conoce
OPTIONAL = frozenset(("--prod", "--production", "--emoji", "--scripts-prepend-node-path", "--pattern", "-P"))  # valen sin uno
OLD_VALUES = _names(
    add="--mode", install="--mode", remove="--mode", upgrade_interactive="-S --scope --mode", upgradeInteractive="-S --scope",
    upgrade="-S --scope -P --pattern", init="-i --install", **{"global": "--prefix"})
NEW_VALUES = _names(
    dedupe="-s --strategy", dlx="-p --package", create="-p --package", init="-n --name", pack="-o --out --filename",
    foreach="--from --include --exclude -j --jobs", sources="--path --repository --branch --plugin")
# Las que van solas: en todos los yarn y en cualquier lugar, desde yarn 2, y en el lugar de un nombre
ALONE = frozenset("""
    --check-files --disable-pnp --enable-pnp --flat --focus --force --frozen-lockfile --har --ignore-engines --ignore-optional
    --ignore-platform --ignore-scripts --json --link-duplicates --no-bin-links --no-default-rc --no-lockfile
    --no-node-version-check --no-progress --non-interactive --offline --pnp --prefer-offline --pure-lockfile --silent
    --skip-integrity-check --strict-semver --update-checksums --verbose -s""".split())
NEW_ALONE = frozenset("""
    --check-cache --check-resolutions --immutable --immutable-cache --inline-builds --production --refresh-lockfile
    --skip-builds""".split())
BY_NAME = _names(
    create="-q --quiet " + NO_WAIT, dlx="-q --quiet " + NO_WAIT, plugin="--checksum --no-checksum", init="-2 -i -p -w -y "
    "--assume-fresh-project --install --private --workspace --yes", foreach="-A -R -W -a -i -n -p -t -v --all --dry-run "
    "--interlaced --no-private --parallel --recursive --since --topological --topological-dev --worktree",
    **{"global": "--latest"})
MAY_HAVE_VALUE = frozenset().union(OPTIONAL, *OLD_VALUES.values(), *NEW_VALUES.values())
AFTER_ORDER, NOT_THERE = "Escríbela después de la orden.", "Quítalo, y repite la orden."
GO_THERE = "Entra a esa carpeta con cd, y repite la orden."
NAME_FIRST = "El nombre va justo después de «{0}», como en yarn {0} {1}."


class Order(NamedTuple):
    kind: str = ""  # "" si no instala nada, como `yarn dev`
    command: str = ""
    packages: Tuple[str, ...] = ()
    folders: Tuple[str, ...] = ()  # por las que pasa, desde donde se escribió
    words: Tuple[str, ...] = ()  # lo que corre en la última
    written: Tuple[str, ...] = ()  # como --nombre=valor
    skips_wait: bool = False  # con --no-time-gate
    skips_build: bool = False  # con la opción de yarn 2 o más nuevo para no correr ningún script
    can_add: bool = False  # si al final se le puede agregar una opción
    options: Tuple[str, ...] = ()  # las de yarn, por su nombre: lo que sigue al de un paquete en `dlx` es de otro programa
    odd: str = ""  # la palabra por la que no se entiende
    advice: str = ""


class Odd(Exception):
    pass


class Word(NamedTuple):
    name: str  # la opción, "" si no es una
    value: str  # el de la opción, o la palabra
    start: int
    end: int


def _values(command: str, major: int) -> FrozenSet[str]:
    if major == 1:
        return WITH_VALUE | OLD_VALUES.get(command, frozenset())
    # Las de yarn 1 hacen que los más nuevos se detengan. --production, en ellos, va sola
    return WITH_VALUE - OPTIONAL | {"--mode"} | NEW_VALUES.get(command, frozenset())


def _read(words: Sequence[str], start: int, takes: FrozenSet[str]) -> Iterator[Word]:
    """Las palabras desde `start`, con cada opción junto a su valor. Después de «--» ninguna es una opción."""
    number, is_plain = start, False
    while number < len(words):
        word, first = words[number], number
        number += 1
        if is_plain or not word.startswith("-"):
            yield Word("", word, first, number)
            continue
        if word == "-":
            raise Odd(word, "Si es parte de una opción, quita el espacio.")
        if word == "--":
            is_plain = True
            continue
        name, equal, value = word.partition("=")
        if re.fullmatch("-[^-].+", name, re.S):  # -DE son -D y -E
            if any("-" + letter in takes for letter in name[1:]):
                raise Odd(name, "Escribe cada letra por separado.")
            for letter in name[1:-1]:
                yield Word("-" + letter, "", first, number)
            name = "-" + name[-1]
        if not equal and name in takes:
            value = words[number] if number < len(words) else "-"
            if value.startswith("-") and name in OPTIONAL:
                value = ""
            elif value.startswith("-"):
                raise Odd(name, f"Escribe su valor con un =, como en {name}=valor.")
            else:
                number += 1
        yield Word(name, value, first, number)


class _Reader:
    """Lo que se va sabiendo de una orden."""

    def __init__(self, words: Sequence[str], major: int) -> None:
        self.words, self.major = words, major
        self.found = Order()
        self.options: List[Word] = []  # las de yarn, y no las de un script

    @property
    def skips_wait(self) -> bool:
        return any(option.name == NO_WAIT and "=" not in self.words[option.start] for option in self.options)

    def _split(self, start: int, command: str, is_whole: bool) -> Tuple[List[str], int]:
        """Lo que no son opciones, y dónde sigue. Sin `is_whole`, solo lo primero, que es la orden o un nombre: lo demás es de
        otro programa, y antes todo se tiene que entender."""
        plain: List[str] = []
        end, takes, odd = start, _values(command, self.major), ""
        known = takes | ALONE | BY_NAME.get(command, frozenset()) | (NEW_ALONE if self.major != 1 else frozenset())
        for word in _read(self.words, start, takes):
            end, has_value = word.end, "=" in self.words[word.start]
            if word.name:
                self.options.append(word)
                # Para yarn 1, --exact=x son --exact y el paquete x, y -s=x son tres opciones
                if self.major == 1 and has_value and not word.name.startswith("--"):
                    raise Odd(word.name, "Escríbela con su nombre largo.")
                if self.major == 1 and has_value and word.name not in takes | MAY_HAVE_VALUE:
                    raise Odd(word.name, "Va sola, sin un valor.")
                odd = odd or ("" if word.name in known else word.name)
                continue
            if odd and not is_whole:
                raise Odd(odd, AFTER_ORDER)
            if word.value == "--" and not is_whole:
                raise Odd("--", NOT_THERE)
            plain.append(word.value)
            if not is_whole:
                break
        if odd and command and not is_whole and not plain:
            raise Odd(odd, AFTER_ORDER)
        return plain, end

    def _has(self, *names: str) -> bool:
        return any(option.name in names for option in self.options)

    def read(self, start: int = 0) -> Order:
        found, after = self._split(start, "", False)
        command = found[0] if found else ""
        is_help = any(self.words[option.start] in HELP for option in self.options)
        if found and not is_help and "--" in self.words[start:after - 1]:
            raise Odd("--", NOT_THERE)
        if is_help or not command and self._has(*VERSION) or command and "".join(self.words[after:after + 1]) in HELP:
            return Order(command=command)
        if self.major != 1 and self._has("-s") and self._is_next("dedupe", after):  # ahí se lleva un valor
            raise Odd("-s", AFTER_ORDER)
        order = self._install(after) if not command else self._command(command, after)
        return order._replace(command=order.command or command)

    def _is_next(self, command: str, start: int) -> bool:
        """Si entre `start` y esa orden solo hay opciones, con sus valores."""
        while start < len(self.words) and self.words[start] != command and self.words[start].startswith("-"):
            start += 1
            start += self.words[start:start + 1] != [command] and not "".join(self.words[start:start + 1]).startswith("-")
        return self.words[start:start + 1] == [command]

    def _inner(self, start: int) -> Order:
        """La orden que corre en otra carpeta del área de trabajo."""
        order = self.read(start)
        if any(option.name == CWD and option.start >= start for option in self.options):
            raise Odd(CWD, GO_THERE)
        return order

    def _workspace(self, after: int) -> Order:
        name, start = "".join(self.words[after:after + 1]), after + 1
        if name.startswith("-"):
            raise Odd(name, NAME_FIRST.format("workspace", "app dev"))
        start += self.words[start:start + 1] == ["--"]
        self._check_first(start)
        if self.major != 1 and _is_folder("".join(self.words[start:start + 1])):
            raise Odd(self.words[start], GO_THERE)
        order = self._inner(start) if name else Order()
        if self.major == 1 and len(self.words) > start + 1 and self.words[start] in HELP:
            raise Odd(self.words[start], "Quítala, y repite la orden.")
        # yarn 1 lee como suyo lo que va antes del «--», y el de esa carpeta lee como suyo lo que va después
        if self.major == 1 and "--" in self.words[start:] and (order.kind or order.command in OWN):
            raise Odd("--", NOT_THERE)
        return order

    def _check_first(self, start: int) -> None:
        """Con `create` y `workspace`, yarn 1 separa esa opción de la palabra que sigue."""
        if self.major == 1 and "".join(self.words[start:start + 1]) in WITH_VALUE:
            raise Odd(self.words[start], AFTER_ORDER)

    def _check_created(self, after: int) -> None:
        """yarn 1 guarda para sí la palabra que sigue a `create` y, si más allá hay un «--», también las demás que van antes."""
        first, second = (*self.words[after:after + 2], "", "")[:2]
        if first.startswith("-") and first != "--" and second.startswith("-") and second != "--":
            raise Odd(second.partition("=")[0], NAME_FIRST.format("create", "vite"))
        until = self.words.index("--", after + 1) if "--" in self.words[after + 1:] else after
        for number in range(after + 1, until):
            name = self.words[number].partition("=")[0]
            if name in WITH_VALUE:
                raise Odd(name, "Escríbela antes de la orden.")
            if name.startswith("-"):
                self.options.append(Word(name, "", number, number + 1))

    def _install(self, start: int) -> Order:
        return Order(PROJECT, can_add="--" not in self.words[start:], command="install")

    def _command(self, command: str, after: int) -> Order:
        if command == "workspace":
            return self._workspace(after)
        if command == "create" or self.major != 1 and command == "dlx":
            self._check_first(after)
            if self.major == 1:
                self._check_created(after)
            named, _ = self._split(after, command, False)
            asked = [option.value for option in self.options if option.name in ("-p", "--package")]
            is_starter = command == "create" and not asked  # con -p se descarga ese, con el nombre que tiene
            return Order(CREATE if is_starter else RUN, packages=tuple(filter(None, asked or named)))
        if command == "init":
            return self._init(after)
        if self.major == 1:
            return self._global(after) if command == GLOBAL else self._project(command, after) if command in OLD else Order()
        if command == "workspaces":
            return self._workspaces(after)
        if command in ("plugin", "set"):
            return self._set(command, after)
        if command == "pack":
            self._split(after, command, True)
            return Order(PROJECT if self._has("--install-if-needed") else "")
        return self._project(command, after) if command in NEW else Order()

    def _set(self, command: str, after: int) -> Order:
        """Lo que le cambia algo a yarn. Un complemento corre apenas llega."""
        order, named = " ".join((command, *self.words[after:after + 1])), []
        if order == "set resolution":
            self._split(after + 1, command, True)
            return Order(PROJECT)
        if self.words[after + 1:after + 3] == ["from", "sources"]:
            self._split(after + 3, "sources", True)
            # En la carpeta de --path puede haber ya una copia de otro origen, y yarn usa esa. Un número en --branch es un
            # cambio que cualquiera le propone a yarn
            named = [option.value if option.name == "--repository" or ELSEWHERE.match(option.value) else f"./{option.value}"
                     for option in self.options if option.name in ("--repository", "--path")]
            named += [f"{option.name} {option.value}" for option in self.options if option.name in ("--branch", "--plugin")]
        elif order == "plugin import":
            found, end = self._split(after + 1, command, False)
            self._split(end, command, True)
            named = [one for one in found if ELSEWHERE.match(one)]
        return Order(PLUGIN if named else "", packages=tuple(named))

    def _project(self, command: str, after: int) -> Order:
        plain, _ = self._split(after, command, True)
        if command == "dedupe" and self._has("-c", "--check") and not self._has("--no-check"):
            return Order()
        named: List[str] = []
        if command == "add":
            if self.major != 1 and "--" in self.words and self.words[-2:-1] == [CWD]:  # ahí yarn no mira el «--»
                raise Odd(CWD, GO_THERE)
            named = plain
        elif command == "up":  # un patrón solo sirve para los que el proyecto ya pide
            named = [one for one in plain if not set(one) & set("*?[]{}()!")]
        elif command == "upgrade":
            named = self._upgraded(plain)
        return Order(PROJECT, packages=tuple(filter(None, named)), can_add="--" not in self.words[after:] and (
            command == "install" if self.major in (2, 3) else command in WITH_MODE))

    def _upgraded(self, plain: Sequence[str]) -> List[str]:
        """Sin una versión, yarn 1 sigue con el rango que ya dice el proyecto."""
        return [one for one in plain if self._has("-L", "--latest") or "@" in one[1:]]

    def _global(self, after: int) -> Order:
        found, end = self._split(after, GLOBAL, False)
        if "--" in self.words[after:end]:
            raise Odd("--", NOT_THERE)
        named, _ = self._split(end, GLOBAL, True)
        # Para yarn 1, _add es add, y no cuentan los espacios de las puntas. \ufeff también es uno para JavaScript
        order = re.sub(r"[_.\- ]", "", "".join(found).replace("\ufeff", " ").strip())
        if order == "upgradeinteractive":  # los paquetes se eligen después, en una lista
            return Order(GLOBAL, command="upgrade-interactive")
        if order == "remove":  # yarn vuelve a enlazar los que quedan, y correría los scripts de todos
            return Order(GLOBAL, command="remove")
        if order not in ("add", "upgrade"):
            return Order()
        return Order(GLOBAL, packages=tuple(self._upgraded(named) if order == "upgrade" else named))

    def _workspaces(self, after: int) -> Order:
        order = "".join(self.words[after:after + 1])
        if order == "focus":
            self._split(after + 1, order, True)
            return Order(PROJECT)
        if order != "foreach":
            return Order()
        before = list(self.options)
        _, end = self._split(after + 1, order, False)
        # -p es de foreach, y no de lo que corre
        self.options = [option for option in self.options if option in before or option.name == CWD]
        return self._inner(end - 1)

    def _init(self, after: int) -> Order:
        plain, _ = self._split(after, "init", self.major == 1)
        named = plain if self.major != 1 else []  # para yarn 1 no quieren decir nada
        if self.major != 4 and not named and not any(map(BRINGS_YARN.match, self.words[after:])):
            return Order()  # solo escribe un package.json
        return Order(INIT, packages=tuple(named))


def as_npm(spec: str, major: int) -> List[str]:
    """Lo que se pide, como lo escribiría npm. En yarn 2 o más nuevo, x@npm:otro es la etiqueta «otro» de x, y en el 1 es otro
    paquete. Si no se sabe cuál corre, van los dos."""
    name, _, asked = spec.partition("@npm:")
    if not name or not asked or "@" in asked[1:] or major == 1:
        return [spec]
    return [*([spec] if not major and re.match("[@a-zA-Z]", asked) else []), f"{name}@{asked}"]


def created(spec: str, major: int) -> List[str]:
    """El paquete que descarga `yarn create`, si no falla. yarn 1 quita lo que sigue al nombre, desde la barra, y los más nuevos
    no repiten el «create» de uno que ya lo tiene."""
    if not major:
        return list(dict.fromkeys(created(spec, 1) + created(spec, 4)))
    if major == 1:
        parts = spec.split("/")
        scope = parts.pop(0) + "/" if spec.startswith("@") else ""
        name = "-".join(filter(None, ("create", *parts[:1])))
        return [] if spec[:1] in ("/", ".") or scope == "@/" else [scope + name]
    found = re.fullmatch(r"(@[^/]+/)?([^@/]+)(@.+)?", re.sub("^(@[^@/]+)(?=@|$)", r"\1/create", spec), re.S)
    if not found:
        return []
    scope, name, version = found.groups("")
    return [f"{scope}{name if re.match('create(-|$)', name) else 'create-' + name}{version}"]


def _is_folder(word: str) -> bool:
    """Si para yarn 2 o más nuevo es la carpeta en que corre lo demás, y no una orden."""
    return bool(re.search(r"[\\/]", word)) and not re.fullmatch("@[^/]+/[^@/]+", word)


def _moved(words: Sequence[str], major: int) -> Tuple[List[str], List[str], List[str]]:
    """Las carpetas por las que pasa la orden, lo que corre en la última, y la opción que las dice."""
    folders, rest, options = [], list(words), []
    while True:
        reader = _Reader(rest, major)
        order = reader.read()
        moves = [option for option in reader.options if option.name == CWD]
        if len(moves) > 1 or moves and not moves[0].value:
            raise Odd(CWD, "Escribe una sola carpeta.")
        first = next(iter(rest), "")
        if moves:
            folders.append(moves[0].value)
            options.append(CWD)
            del rest[moves[0].start:moves[0].end]
            if _Reader(rest, major).read()[:3] != order[:3]:  # la de antes se llevaría la palabra que le seguía
                raise Odd(CWD, GO_THERE)
        elif order.command == first and major != 1 and _is_folder(first):
            folders.append(first)  # `yarn packages/app add x` corre ahí
            del rest[0]
        else:
            return folders, rest, options


def _either(words: Sequence[str], old: Order, new: Order) -> Order:
    """Lo que haría cualquiera de los dos."""
    if old.odd or new.odd:
        return old if old.odd else new
    if old.kind and new.kind and old.kind != new.kind:  # una opción que para uno se lleva la orden, y para el otro no
        return Order(odd=next((word for word in words if word.startswith("-")), words[0]).partition("=")[0], advice=AFTER_ORDER)
    if old.kind and new.kind and old.folders != new.folders:
        return Order(odd=CWD, advice=GO_THERE)
    found = new if new.kind or not old.kind else old
    return found._replace(
        packages=tuple(dict.fromkeys((*old.packages, *new.packages))), written=old.written,
        options=tuple(dict.fromkeys((*old.options, *new.options))),
        skips_wait=old.skips_wait or new.skips_wait, skips_build=new.skips_build)


def read_order(words: Sequence[str], major: int) -> Order:
    """Lo que hace yarn con esas palabras. `major` es su versión, 0 si no se sabe."""
    if not major:
        return _either(words, read_order(words, 1), read_order(words, 4))
    try:
        folders, rest, options = _moved(words, major)
        reader = _Reader(rest, major)
        found = reader.read()
    except Odd as error:
        return Order(odd=error.args[0], advice=error.args[1])
    written = tuple(f"{option.name}={option.value or 'true'}" for option in reader.options if option.name in WRITTEN)
    return found._replace(
        folders=tuple(folders), words=tuple(rest), written=written if major == 1 else (), skips_wait=reader.skips_wait,
        options=(*options, *dict.fromkeys(option.name for option in reader.options)),
        skips_build=major != 1 and any(option.name == "--skip-builds" if major == 2 else
                                       option.name == "--mode" and option.value in MODES for option in reader.options))
