"""Lo que corre solo en un repositorio, sin que la persona lo pida: una tarea del editor, los scripts de instalación, .envrc, un
contenedor de desarrollo, y los programas de un agente de IA.

Es normal tener algo de eso. Es malicioso si ejecuta lo que descarga o lo esconde. Los archivos se comparan como texto, y no
como los entiende cada programa: lo que un lector rechaza, otro lo acepta.
"""
import contextlib
import json
import os
import re
import sys
from functools import lru_cache
from itertools import islice
from posixpath import dirname, join, normpath
from typing import Callable, Container, Dict, Iterable, Iterator, List, NamedTuple, Optional, Pattern, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from commands import IN_BASE64, Commands, commands_in  # noqa: E402
from dependencies import GROUPS, MAX_SPEC, parse_loose, parse_small, values_of  # noqa: E402
from specs import understand  # noqa: E402
from domains import TooMuchWork  # noqa: E402
from flow import ASSIGN, IN_SIGHT, WORD, Call, Has, Ran  # noqa: E402
from lockfiles import Problem  # noqa: E402
from shell import Source, Work  # noqa: E402
from programs import HIDDEN_ADDRESS, Asked, asked_by, danger_in, in_script, until_closed  # noqa: E402
from settings import IN_OPTIONS, OF_REPOSITORY, TERMINAL, orders_in, place_of, unescaped  # noqa: E402
from signs import (  # noqa: E402
    SHELL_KINDS, Sign, is_script, many_spaces, obfuscated, sign, signs_in, suffix_of, without_comments,
)
from tasks import DANGEROUS, LOCAL_ADDRESS, TEMPLATE_LINK, as_json_text, is_workspace  # noqa: E402

# Los scripts que npm, pnpm o bun corren al instalar en la carpeta de un proyecto. Una prueba los compara con los de npm-guard
STAGES = ("pnpm:devPreinstall", "preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare", "postprepare",
          "predependencies", "dependencies", "postdependencies")
CALLS = re.compile(r"\b(?:npm|pnpm|yarn|bun|run)")  # npm run x, yarn x, run-s x y
SHORT_NAMES = {"t": "test", "tst": "test"}  # npm t
BEFORE_NAME = re.compile(r"(?:npm|pnpm|yarn|bun):")  # concurrently npm:x
PATTERN = re.compile(r"[*?{}\[\]()!]+")  # run-s 'x:*'
EXPRESSION = re.compile(r"/[^/]+/")  # pnpm run '/^x/'
MAX_PATTERNS = 50  # con más, valen todos los scripts
# «$CLAUDE_PROJECT_DIR/a.sh» es del proyecto
VARIABLE = re.compile(r"\$\([^()]{0,200}\)|\$\{[^{}]{0,200}\}|\$\w*|`[^`]{0,200}`")
ENDS = ("", ".js", ".cjs", ".mjs", ".ts", ".sh", "/index.js", "/index.cjs", "/index.mjs", "/index.ts")  # lo que agrega Node
ADDRESS = re.compile(rf"{IN_SIGHT.pattern}[^\s\"']*")  # lo que siga al sitio no cambia de quién es


BEFORE = {"sudo", "command", "exec"}
# Las opciones de cada programa que no cambian de dónde se descarga. Es una lista corta: con otra no se sabe, porque hay muchas
# que leen la dirección de un archivo o pasan por otro servidor
OPTIONS = {"curl": re.compile(
    r"-[fsSLvkN#]*(?:[oO]\S*)?|--(?:fail|silent|show-error|location|output|compressed|progress-bar|insecure|proto|tlsv1\.\d"
    r"|retry|retry-\S+|connect-timeout|max-time|create-dirs|remote-name)(?:=\S*)?"),
    "wget": re.compile(r"-[qcv]*(?:O\S*)?|-n[vc]|--(?:quiet|no-verbose|output-document|https-only|no-check-certificate|tries"
                       r"|timeout|show-progress)(?:=\S*)?"),
    "git": re.compile(r"-[bqv]|--(?:depth|branch|single-branch|quiet|recursive|recurse-submodules|filter)(?:=\S*)?")}
# Lo que cambia a qué servidor llegan todas, en una orden y en las variables de un contenedor
SETTINGS = r"(?:https?|all)_proxy|(?:CURL_)?HOME|WGETRC|HOSTALIASES"
REDIRECTS = re.compile(
    rf"(?<![\w$\{{])(?:{SETTINGS})\b|http\.proxy|insteadOf|\.(?:curl|wget)rc|/etc/(?:hosts|resolv|nsswitch)", re.I)
IN_VARIABLES = re.compile(rf"\"(?:{SETTINGS})\"\s{{0,9}}:\s{{0,9}}\"(?!\"|\$\{{localEnv:)", re.I)  # «localEnv» es el de la Mac


def _is_seen(one: Source, commands: Commands) -> bool:
    text = commands.as_run(one.text)
    words = [word for word in re.sub(r"[\"'\\]", "", ADDRESS.sub("", text)).split() if word not in BEFORE]
    while words and ASSIGN.match(words[0]):
        words.pop(0)
    options = OPTIONS.get(words[0]) if words else None
    return bool(options) and one.kind == "download" and "$" not in "".join(words) and "`" not in "".join(words) and all(
        options.fullmatch(word) for word in words if word[0] == "-" and word != "--") and all(
        _is_seen(other, commands) for other in one.more)


def is_redirected(text: str) -> bool:
    return bool(REDIRECTS.search(text))


def is_in_sight(commands: Commands) -> bool:
    """Si todo lo que descarga y ejecuta es de un sitio que se lee ahí mismo."""
    return bool(commands.dangers) and all(_is_seen(one, commands) for one in commands.dangers) and danger_in(
        commands, False) is None and not is_redirected(commands.text)


def _danger(text: str, commands: Commands, is_seen: bool = False) -> Optional[int]:
    """Dónde una orden que corre sola ejecuta lo que descarga, o esconde lo que hace. `text` es la orden sin comentarios. Con
    `is_seen`, lo que descarga está a la vista, y no cuenta."""
    place = None if is_seen else danger_in(commands)
    if place is None:
        place = obfuscated(text)
    if place is None:
        hidden = HIDDEN_ADDRESS.search(text)
        place = hidden.start() if hidden else next((place for place, _, _ in many_spaces(text, text)), None)
    # Nadie escribe una orden que no se termina de leer. Si lo que falló es la lectura, no se sabe
    return 0 if place is None and not commands.is_whole and not commands.is_broken else place


# --- Cada archivo ---


class Alone(NamedTuple):
    signs: List[Sign]
    words: Iterable[Ran] = ()  # las que pueden ser un archivo de los que corre
    commands: Optional[str] = None  # lo que corre, si no es todo el archivo
    calls: Iterable[Call] = ()  # los scripts de otro package.json que corre
    name: str = ""  # el de un paquete
    with_gyp: bool = False  # si también corre el binding.gyp de su carpeta, aunque nadie lo nombre
    is_understood: bool = True
    is_whole: bool = True  # si la lectura de sus órdenes no falló
    asked: Iterable[Ran] = ()  # los archivos de lo que solo corre si la persona lo pide
    inside: Iterable[Ran] = ()  # los de lo que corre adentro de un contenedor, sin nada que cambie a qué servidor llega
    calls_inside: Iterable[Call] = ()
    scripts: str = ""  # todos los de un package.json, también los que nada corre
    outside: Optional[str] = None  # lo que corre en la Mac, si lo demás corre en un contenedor


# En cualquier carpeta
NAMED = {
    "package.json": "package", ".envrc": "envrc", ".mcp.json": "servers", "devcontainer.json": "container",
    ".npmrc": "npmrc", ".pnpmfile.cjs": "plugin", ".pnpmfile.mjs": "plugin",
    ".devcontainer.json": "container", "opencode.json": "opencode", "opencode.jsonc": "opencode",
    "pnpm-workspace.yaml": "workspace",
}
IN_FOLDER = {
    ".vscode/tasks.json": "tasks", ".vscode/settings.json": "terminal",
    ".vscode/mcp.json": "servers", ".cursor/mcp.json": "servers", ".cursor/hooks.json": "agent",
    ".claude/settings.json": "agent", ".claude/settings.local.json": "agent", ".gemini/settings.json": "gemini",
    ".codex/hooks.json": "agent", ".codex/config.toml": "codex",
}
ENDS_OF_LINK = ("", *sorted({path[path.index("/"):] for path in IN_FOLDER}))  # con un enlace a esa carpeta
PLUGIN = re.compile(r"(?:.*/)?\.opencode/plugins?/.+\.[cm]?[jt]sx?", re.S)
PLUGINS = re.compile(r"(?:.*/)?(?:\.opencode(?:/plugins?)?|\.husky)", re.S)
HOOK = re.compile(r"(?:.*/)?\.husky/[^/.]+", re.S)


def role_of(path: str) -> Optional[str]:
    """Qué es ese archivo, si es de los que corren algo solos. El disco de una Mac no distingue mayúsculas, ni «ſ» de «s»."""
    path = path.casefold()
    parts = path.split("/")
    if is_workspace(parts[-1]):
        return "tasks"
    if PLUGIN.fullmatch(path):
        return "plugin"
    if HOOK.fullmatch(path):
        return "hook"
    return NAMED.get(parts[-1]) or IN_FOLDER.get("/".join(parts[-2:]))


# Una gramática aparte, más chica que la de la búsqueda de peligro. No reconocer algo nunca le quita el aviso.
HUSKY_START = '. "$(dirname -- "$0")/_/husky.sh"'
TOOLS = {"husky", "git", "dirname", "npm", "npx", "tsc", "typescript", "lint-staged", "prettier", "echo", "true"}
PLAIN = re.compile(r"[a-zA-Z0-9_./:@ \t\[\]-]+")
STAGE_KEY = re.compile(r'"(' + "|".join(map(re.escape, STAGES)) + r')"\s*:')


class Usual:
    """Primero se reúne lo que llama cada archivo. Solo al final se sabe si un paquete le dio su nombre a una orden,
    o si hay otra configuración: lint-staged busca también en los otros paquetes del repositorio."""

    def __init__(self) -> None:
        self.blocked: Set[str] = set()
        self.needed: Dict[Tuple[str, int], Set[str]] = {}
        self.lint: Set[str] = set()
        self.configured: Set[str] = set()
        self.complete = True
        self.work = 0

    def path(self, path: str) -> None:
        name = path.casefold().rpartition("/")[2]
        if name in TOOLS:
            self.blocked.add(name)
        if name.startswith((".lintstagedrc", "lint-staged.config.")):
            self.blocked.add("lint-staged")
        if name.startswith((".prettierrc", "prettier.config.")):
            self.blocked.add("prettier")
        if name in ("package.yaml", "package.yml"):
            self.blocked.update(("lint-staged", "prettier"))
        if "/.husky/_/" in "/" + path.casefold():
            self.blocked.add("hook")
        if "node_modules" in path.casefold().split("/") or name in (".pnp.cjs", ".pnp.js"):
            self.complete = False

    def note(self, path: str, text: str) -> None:
        if not self.complete:
            return
        if path.casefold().rpartition("/")[2] == "tsconfig.json":
            try:
                config = parse_small(text)
                if (not isinstance(config, dict) or "extends" in config or "references" in config
                        or not isinstance(config.get("compilerOptions", {}), dict)
                        or "plugins" in config.get("compilerOptions", {})):
                    self.blocked.add("tsc")
            except Problem:
                self.blocked.add("tsc")
            return
        # Si falla la lectura estricta de un paquete, no se sabe qué nombres declara.
        if role_of(path) == "package":
            self.complete = False
            doc = parse_small(text)
            if not isinstance(doc, dict):
                return
            self._names(doc)
            scripts = doc.get("scripts", {})
            if not isinstance(scripts, dict):
                return
            if "lint-staged" in doc:
                self._lint(path, doc["lint-staged"])
            self.complete = True
            self._stages(path, text, scripts)
        else:
            self.work = 0
            needed = {"hook"}
            if self._orders(text, {}, needed, 0):
                self.needed[path, 0] = needed

    def _stages(self, path: str, text: str, scripts: dict) -> None:
        # Package.add muestra una línea, no la identidad del script. Solo la usamos si corresponde a una sola
        # etapa, escrita literalmente, sin otra clave igual que pueda haber dado lugar al mismo hallazgo.
        stages = {name for name in STAGES if name in scripts}
        if not stages or "\\u" in text or "\u2028" in text or "\u2029" in text:
            return
        positions: Dict[str, int] = {}
        lines: Set[int] = set()
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        for match in STAGE_KEY.finditer(text):
            if match[1] not in stages:
                continue
            if match[1] in positions:
                return
            line = text.count("\n", 0, match.start()) + 1
            if line in lines:
                return
            lines.add(line)
            positions[match[1]] = line
        if positions.keys() != stages:
            return
        self.work = 0
        for name, line in positions.items():
            needed: Set[str] = set()
            if self._orders(scripts[name], scripts, needed, 0):
                self.needed[path, line] = needed

    def _names(self, doc: dict) -> None:
        name = doc.get("name", "").casefold().rpartition("/")[2]
        if name in TOOLS:
            self.blocked.add(name)
        bins = doc.get("bin", {})
        if isinstance(bins, (dict, list)):
            names = (key.casefold().replace("\\", "/").rpartition("/")[2] for key in bins)
            self.blocked.update(TOOLS.intersection(names))
        if "prettier" in doc:
            self.blocked.add("prettier")
        for group in GROUPS:
            for key, version in doc.get(group, {}).items():
                key = key.casefold()
                if key.startswith("@typescript/typescript-"):
                    key = "typescript"
                if key in TOOLS:
                    if type(version) is not str or len(version) > MAX_SPEC:
                        self.blocked.add(key)
                        continue
                    spec = understand(key, version)
                    if spec.kind != "registry" or spec.name != key or key == "tsc":
                        self.blocked.add(key)
        for field in ("overrides", "resolutions", "pnpm"):
            if field in doc:
                options = json.dumps(doc[field]).casefold()
                self.blocked.update(tool for tool in TOOLS if tool in options)

    def _lint(self, path: str, config: object) -> None:
        self.work = 0
        if isinstance(config, dict) and config:
            self.configured.add(path)
            for value in config.values():
                orders = value if isinstance(value, list) else [value]
                if not orders or not all(self._orders(one, {}, self.lint, 0, True) for one in orders):
                    break
            else:
                return
        self.blocked.add("lint-staged")

    def _orders(self, text: object, scripts: dict, needed: Set[str], depth: int, staged: bool = False) -> bool:
        # También limita ciclos y llamadas que duplican el trabajo en cada paso.
        if type(text) is not str or depth > 12 or len(text) > 4096 or not text.strip(" \t\n"):
            return False
        self.work += len(text) + 1
        if self.work > 16384:
            return False
        if staged:
            # No hay shell: se ejecuta un binario, incluso si se llama «echo» o «true».
            if text not in ("tsc", "tsc --noEmit", "prettier --write", "prettier --check", "true") and not re.fullmatch(
                    r"echo(?: [a-zA-Z0-9_.:-]+)*", text):
                return False
            needed.add(text.split()[0])
            return True
        for line in text.split("\n"):
            line = line.strip(" \t")
            if line == HUSKY_START and not scripts and not depth:
                needed.add("dirname")
                continue
            if not line or line in ("#!/bin/sh", "#!/usr/bin/env sh"):
                continue
            for order in re.split(r"&&|\|\||;", line):
                if not PLAIN.fullmatch(order) or not order.strip():
                    return False
                if not self._command(order.split(), scripts, needed, depth):
                    return False
        return True

    def _command(self, words: List[str], scripts: dict, needed: Set[str], depth: int) -> bool:
        if words[0] in ("echo", "true", "exit") or words[0] == "[" and words[-1] == "]":
            return True
        if words[:2] == ["command", "-v"] or words == ["cd", "."]:
            return True
        if words[:2] == ["npm", "run"] and len(words) == 3 and re.fullmatch(r"[\w.][\w.:-]*", words[2]):
            needed.add("npm")
            name = words[2]
            return name in scripts and all(self._orders(scripts[key], scripts, needed, depth + 1)
                                           for key in ("pre" + name, name, "post" + name) if key in scripts)
        if words[0] == "npx":
            needed.update(("npx", "npm"))
            words = words[2:] if words[1:2] == ["--no-install"] else words[1:]
            if words != ["lint-staged"]:
                return False
        if " ".join(words) not in ("husky", "husky install", "tsc", "tsc --noEmit", "lint-staged"):
            return False
        needed.add(words[0])
        return True

    def allows(self, path: str, line: int) -> bool:
        hook = role_of(path) == "hook"
        key = (path, 0 if hook else line)
        if not self.complete or key not in self.needed:
            return False
        tools = self.needed[key].copy()
        if "lint-staged" in tools:
            # Un hook de la raíz usa el paquete de la raíz. En una carpeta interna no se conoce la base de git.
            if hook and dirname(path) != ".husky":
                return False
            if ("package.json" if hook else path) not in self.configured:
                return False
            tools.update(self.lint)
            tools.add("git")
        if "tsc" in tools:
            tools.add("typescript")
        if "husky" in tools:
            tools.add("git")
        return tools.isdisjoint(self.blocked)


def has_plugins(folder: str) -> bool:
    """Si opencode o husky corren lo que haya en esa carpeta."""
    return bool(PLUGINS.fullmatch(folder.casefold()))


SCRIPT_OF_TASK = re.compile(r"\"script\"\s*:\s*\"([^\"\n]{1,300})\"")  # {"type": "npm", "script": "x"}


def _tasks(text: str, has: Has) -> Alone:
    raw = re.sub(r"\\u000[aAdD]", r"\\u0020", text)
    plain = as_json_text(raw)
    if '"runOn"' not in plain or '"folderOpen"' not in plain:
        return Alone([])
    alone = _configuration(without_comments(text, False), "tasks", plain.index('"runOn"'), has)
    words = [*alone.words, *(Ran("", one[0]) for one in WORD.finditer(plain))]
    calls = [*alone.calls, Call("", "", tuple(SCRIPT_OF_TASK.findall(plain)))]
    suspicious = as_json_text(LOCAL_ADDRESS.sub(" ", TEMPLATE_LINK.sub(" ", raw)))
    found = DANGEROUS.search(suspicious)
    signs = [sign("autorun_malicious", suspicious, found.start())] if found else alone.signs
    return Alone(signs, words, alone.commands, calls)


MAX_COMMANDS = 500  # de un binding.gyp, de un .npmrc o de un pnpm-workspace.yaml
FEATURE = re.compile(r"\"(\.{1,2}/[^\"\n]{1,300})\"\s*:")


def _first(pattern: Pattern, text: str) -> Tuple[List["re.Match[str]"], bool]:
    """Las primeras veces que está, y si son todas."""
    found = list(islice(pattern.finditer(text), MAX_COMMANDS + 1))
    return found[:MAX_COMMANDS], len(found) <= MAX_COMMANDS


def _configuration(text: str, role: str, shown: int, has: Has) -> Alone:
    """Lo que corre un archivo sin sus comentarios. `shown` es el lugar que se muestra si es normal."""
    plain = unescaped(text)
    orders, is_understood = orders_in(text, role)
    is_understood = is_understood or role != "codex"  # de un JSON que no se entiende se miran todos los textos
    words: Asked = {}
    calls: Dict[Call, None] = {}
    signs: List[Sign] = []
    doubts: List[Sign] = []
    seen: List[Sign] = []  # lo que un contenedor descarga a la vista
    inside: Asked = {}
    calls_inside: Dict[Call, None] = {}
    is_kept = not IN_VARIABLES.search(plain) and not any(is_redirected(order.text) for order in orders)
    is_whole, work = True, Work()
    for order in orders:
        commands = Commands(order.text, has=has, work=work)
        is_inside = order.is_inside and is_kept
        (inside if is_inside else words).update(commands.words)
        (calls_inside if is_inside else calls).update(commands.calls)
        is_whole = is_whole and not commands.is_broken
        is_seen = is_inside and is_in_sight(commands)
        if is_seen and not seen:
            seen = [sign("script_download", plain, place_of(plain, order, min(one.place for one in commands.dangers)))]
        place = None if signs else _danger(order.text, commands, is_seen)
        if place is not None:
            signs = [sign("autorun_malicious", plain, place_of(plain, order, place))]
        elif commands.doubts and not doubts:
            doubts = [sign("may_run_download", plain, place_of(plain, order, min(commands.doubts)))]
    if role == "container":  # "features": {"./a": {}}
        features, is_understood = _first(FEATURE, plain)
        (inside if is_kept else words).update((Ran("", join(found[1], "install.sh"), "sh"), None) for found in features)
    text = "\n".join(order.text for order in orders)
    outside = "\n".join(order.text for order in orders if not (order.is_inside and is_kept))
    signs = signs or [sign("autorun", plain, shown), *seen, *doubts]
    return Alone(signs, words, text, calls, is_understood=is_understood, is_whole=is_whole, inside=inside,
                 calls_inside=calls_inside, outside=outside)


PAIR = re.compile(r"\"((?:[^\"\\\n]|\\.){1,100})\"\s*:\s*\"([^\"\\\n]*(?:\\.[^\"\\\n]*){0,20000})\"")
SCRIPTS = re.compile(r"\"scripts\"\s*:")


class Looked(NamedTuple):
    """Lo que hace un script."""
    is_dangerous: bool
    is_seen: bool  # si lo es, y todo lo que descarga está a la vista
    is_doubtful: bool  # si parece que ejecuta lo que descarga
    is_whole: bool
    words: Asked
    calls: List[Call]


class Package:
    """Los scripts de un package.json: todos los de un nombre repetido, porque cada gestor puede tomar uno distinto. Si no se
    entiende, todo lo que parezca uno."""

    def __init__(self, text: str, has: Has) -> None:
        self.text, self.has, self.work = text, has, Work()
        self.name = ""
        self.patterns = 0
        self.looked: Dict[str, Looked] = {}
        self.signs: Dict[Sign, None] = {}
        group = SCRIPTS.search(text)  # una dependencia se puede llamar igual que un script
        self.start = group.end() if group else 0
        scripts: Dict[str, List[str]] = {}
        try:
            document = parse_loose(text)
            self.name = next((one for one in values_of(document, "name") if type(one) is str), "")
            for group in values_of(document, "scripts"):
                for name in group if isinstance(group, dict) else ():
                    scripts[name] = scripts.get(name, []) + [one for one in values_of(group, name) if type(one) is str]
        except Problem:
            for name, one in PAIR.findall(text):
                scripts.setdefault(unescaped(name, False), []).append(unescaped(one, False))
        self.scripts = {name: "\n".join(them) for name, them in scripts.items() if them}

    def look(self, name: str) -> Looked:
        if name not in self.looked:
            commands = Commands(self.scripts[name], has=self.has, work=self.work)
            others = [call for call in commands.calls if call.folder or call.package]  # los de aquí están en `called`
            is_dangerous = _danger(self.scripts[name], commands) is not None
            self.looked[name] = Looked(is_dangerous, is_dangerous and is_in_sight(commands), bool(commands.doubts),
                                       not commands.is_broken, commands.words, others)
        return self.looked[name]

    def named_by(self, words: Iterable[str]) -> Iterator[str]:
        """Los scripts que nombran esas palabras, con los que npm corre antes y después de cada uno."""
        for word in dict.fromkeys(words):
            word = BEFORE_NAME.sub("", word, count=1)
            parts = PATTERN.split(word)
            names: Iterable[str] = (SHORT_NAMES.get(word, word),)
            if len(parts) > 1 or EXPRESSION.fullmatch(word):
                self.patterns += 1
                is_any = len(parts) == 1 or self.patterns > MAX_PATTERNS
                names = [one for one in self.scripts if is_any or one.startswith(parts[0]) and one.endswith(parts[-1])]
            for name in names:
                yield from (one for one in ("pre" + name, name, "post" + name) if one in self.scripts)
            if self.patterns > MAX_PATTERNS:
                return

    def called(self, names: Iterable[str]) -> List[str]:
        """Esos scripts, y los que corren: «npm run x» no dice nada, importa lo que hace x."""
        called = dict.fromkeys(names)
        waiting = list(called)
        for name in waiting:  # crece mientras se recorre
            if CALLS.search(self.scripts[name]):
                words = [*WORD.findall(self.scripts[name]), *(one.word for one in self.look(name).words)]
                more = [one for one in dict.fromkeys(self.named_by(words)) if one not in called]
                called.update(dict.fromkeys(more))
                waiting += more
        return list(called)

    def add(self, code: str, name: str) -> None:
        place = re.compile(rf"{re.escape(json.dumps(name))}\s*:").search(self.text, self.start)
        self.signs[sign(code, self.text, place.start() if place else 0)] = None

    def doubt(self, names: Iterable[str]) -> None:
        name = next((one for one in names if self.look(one).is_doubtful and not self.look(one).is_dangerous), None)
        if name is not None:
            self.add("may_run_download", name)

    def alone(self, names: Iterable[str]) -> Alone:
        """Lo que se encontró, si corren solos esos scripts."""
        words: Asked = {}
        calls: Dict[Call, None] = {}
        for name in names:
            words.update(self.look(name).words)
            calls.update(dict.fromkeys(self.look(name).calls))
        text = "\n".join(self.scripts[name] for name in names)
        return Alone(list(self.signs), words, text, calls, self.name, is_whole=all(self.look(name).is_whole for name in names))


def _package(text: str, has: Has) -> Alone:
    package = Package(text, has)
    scripts = package.scripts
    run: Dict[str, None] = {}  # cada script que corre solo
    for stage in STAGES:
        if scripts.get(stage, "").strip():
            called = package.called([stage])
            run.update(dict.fromkeys(called))
            dangerous = next((name for name in called if package.look(name).is_dangerous), None)
            package.add("autorun_malicious" if dangerous else "autorun", dangerous or stage)
            package.doubt(called)
    # Los demás los corre la persona, y lo primero que hace es `npm start`
    found: Dict[str, str] = {}
    asked: Asked = {}
    is_whole = True
    for name in (one for one in scripts if one not in run):
        commands = Commands(scripts[name], has=has, work=package.work)
        asked.update(asked_by(commands))
        for code in in_script(commands):
            found.setdefault(code, name)
        is_whole = is_whole and commands.is_whole
    for code, name in found.items():
        package.add(code, name)
    # Sin un script propio, npm la compila al instalar
    is_compiled = not (scripts.get("install") or scripts.get("preinstall")) or any("gyp" in scripts[name] for name in run)
    alone = package.alone(run)
    return alone._replace(asked=asked, with_gyp=is_compiled, is_whole=alone.is_whole and is_whole,
                          scripts="\n".join(scripts.values()))


def called_in(text: str, words: Iterable[str], known: Set[str], has: Has, is_inside: bool = False) -> Alone:
    """Lo que corre un package.json cuando algo que corre solo llama a sus scripts desde otro lugar. `known` son los que ya se
    miraron, y quedan ahí los nuevos. `is_inside` si corre adentro de un contenedor: lo que está a la vista ya se dijo."""
    package = Package(text, has)
    called = [name for name in package.called(package.named_by(words)) if name not in known]
    known.update(called)
    for name in called:
        if package.look(name).is_dangerous and not (is_inside and package.look(name).is_seen):
            package.add("autorun_malicious", name)
    package.doubt(called)
    return package.alone(called)


# Lo que npm y pnpm cargan sin que nadie lo nombre
LOADED = re.compile(
    r"^[^\S\n]*(?:(node[-_]options)|script[-_]shell|(?:global[-_])?pnpmfile)[^\S\n]*=[^\S\n]*([^\n]+)", re.M | re.I)
IN_ENDS = re.compile(r"\A([\"'])(.*)\1\Z", re.S)
# Lo mismo en pnpm-workspace.yaml, donde el valor puede seguir en las líneas de abajo
IN_YAML = re.compile(r"(?:^|[{,])[^\S\n]*[\"']?(?:(nodeOptions)|scriptShell|(?:global)?[pP]npmfile)[\"']?[^\S\n]*:", re.M)
NEXT_KEY = re.compile(r"^[^\s#-]", re.M)
NOT_VALUE = r"\"([^\"\n]*)\"|'([^'\n]*)'|(?:^|(?<=\s))#[^\n]*|[>|][+-]?(?=\s)|-(?=\s)"
IN_LIST, IN_TEXT = re.compile(rf"{NOT_VALUE}|([^\s,\[\]{{}}]+)"), re.compile(rf"{NOT_VALUE}|(\S+)")


def _npmrc(text: str, has: Has) -> Alone:
    lines, is_understood = _first(LOADED, text)
    return _loads([(bool(one[1]), IN_ENDS.sub(r"\2", one[2].strip()), one.start(2)) for one in lines], text, is_understood, has)


def _workspace(text: str, has: Has) -> Alone:
    keys, is_understood = _first(IN_YAML, text)
    values: List[Tuple[bool, str, int]] = []
    for key, following in zip(keys, [*(one.start() for one in keys[1:]), len(text)]):
        end = NEXT_KEY.search(text, key.end(), following)
        pattern = IN_TEXT if key[1] else IN_LIST
        found = list(islice(pattern.finditer(text, key.end(), end.start() if end else following), MAX_COMMANDS))
        is_understood = is_understood and len(found) < MAX_COMMANDS
        pieces = [(one[one.lastindex], one.start()) for one in found if one.lastindex]
        together = [(" ".join(one for one, _ in pieces), key.start())] if key[1] else pieces
        values += [(bool(key[1]), one, place) for one, place in together]
    return _loads(values, text, is_understood, has)


def _loads(values: List[Tuple[bool, str, int]], text: str, is_understood: bool, has: Has) -> Alone:
    """Cada valor, si es de las opciones de Node, y dónde está."""
    signs: Dict[str, Sign] = {}
    words: Asked = {}
    orders: List[str] = []
    is_whole, work = True, Work()
    for is_options, value, place in values:
        if not (IN_OPTIONS.search(value) if is_options else OF_REPOSITORY.match(value)):
            continue
        orders.append(f"node {value}" if is_options else value)
        commands = Commands(orders[-1], has=has, work=work)
        words.update(commands.words)
        is_whole = is_whole and not commands.is_broken
        is_dangerous = _danger(orders[-1], commands) is not None or IN_BASE64.search(value)
        for code in ("autorun_malicious" if is_dangerous else "autorun", *["may_run_download"][:len(commands.doubts)]):
            signs.setdefault(code, sign(code, text, place))
    return Alone(list(signs.values()), words, "\n".join(orders), is_understood=is_understood, is_whole=is_whole)


def _plugin(text: str, path: str, environment: Container[str]) -> Alone:
    """Un programa: valen las reglas de un programa, y no las de una orden."""
    with contextlib.suppress(TooMuchWork):  # quien lee el archivo lo vuelve a encontrar, y lo dice
        for one in signs_in(text, path, True, is_script(text, path, True), environment):
            if one.code in ("runs_download", "hidden_code"):
                return Alone([one._replace(code="autorun_malicious")])
    return Alone([sign("autorun", text, len(text) - len(text.lstrip()))])


SHOWN = {  # qué se muestra de cada uno, y si sin eso no corre nada
    "agent": (re.compile(
        r'"(?:command|apiKeyHelper|awsAuthRefresh|awsCredentialExport|otelHeadersHelper)"\s*:'), True),
    "servers": (re.compile(r'"(?:command|url)"\s*:'), False),
    "gemini": (re.compile(r'"(?:command|url|httpUrl|(?:toolD|d)iscoveryCommand|(?:toolC|c)allCommand)"\s*:'), True),
    # «"command": {…}» son textos que la persona pide por su nombre
    "opencode": (re.compile(r'"command"\s*:\s*[\["]|"url"\s*:'), True),
    "codex": (re.compile(r"(?<![\w-])[\"']?(?:command|url)[\"']?\s*="), True),
    "container": (re.compile(r'"\w{1,40}Command"\s*:'), False), "envrc": (re.compile(r"\S"), True),
    "gyp": (re.compile(r"<!@?\("), False), "terminal": (re.compile(r"(?!)"), True),  # la de siempre no dice nada
}
SHOWN["hook"] = SHOWN["envrc"]
# Los que tienen comentarios, y si empiezan con «#». Los de un contenedor son parte de la plantilla que usa todo el mundo
WITH_COMMENTS = {"envrc": True, "hook": True, "codex": True, "gyp": True, "container": False, "gemini": False,
                 "opencode": False, "terminal": False}


READS = {"tasks": _tasks, "package": _package, "npmrc": _npmrc, "workspace": _workspace}


def alone_in(role: str, text: str, path: str, environment: Container[str], has: Has) -> Alone:
    """Lo que corre solo en un archivo con ese papel. `has` dice si el repositorio tiene un archivo, desde ese."""
    if role in READS:
        return READS[role](text, has)
    if role == "plugin" or role == "hook" and not is_script(text, path, True):
        return _plugin(text, path, environment)
    plain = without_comments(text, WITH_COMMENTS[role]) if role in WITH_COMMENTS else text
    shown, is_needed = SHOWN[role]
    is_shell = role in ("envrc", "hook")
    first = shown.search(plain if is_shell else unescaped(plain))
    if is_needed and not first:  # el texto solo dice dónde está: una orden sale de lo que se leyó
        orders, is_understood = orders_in(plain, role) if not is_shell else ([], True)
        order = next((one for one in orders if one.is_sure), None)
        if not order:
            is_empty = not plain.strip() or role == "terminal" and TERMINAL not in plain
            return Alone([], is_understood=is_understood or is_empty)
        return _configuration(plain, role, place_of(unescaped(plain), order, 0), has)
    place = first.start() if first else 0
    if is_shell:
        commands = commands_in(text, path, has)
        danger = _danger(plain, commands)
        found = sign("autorun", plain, place) if danger is None else sign("autorun_malicious", plain, danger)
        return Alone([found], commands.words, calls=commands.calls)
    if role == "gyp":
        return _gyp(unescaped(plain), shown, place, has)
    return _configuration(plain, role, place, has)


def _gyp(plain: str, shown: Pattern, place: int, has: Has) -> Alone:
    """Lo demás son los archivos que compila."""
    words: Asked = {}
    calls: Dict[Call, None] = {}
    doubts: List[Sign] = []
    is_whole, work = True, Work()
    all_found, is_understood = _first(shown, plain)
    for found in all_found:
        text = until_closed(plain, found.end())
        commands = Commands(text, has=has, work=work)
        words.update(commands.words)
        calls.update(commands.calls)
        danger = _danger(text, commands)
        if danger is not None:
            return Alone([sign("autorun_malicious", plain, found.end() + danger)], words, calls=calls)
        is_whole = is_whole and not commands.is_broken
        doubts = doubts or [sign("may_run_download", plain, found.end() + one) for one in commands.doubts[:1]]
    signs = [sign("autorun", plain, place), *doubts]
    return Alone(signs, words, calls=calls, is_understood=is_understood, is_whole=is_whole)


def files_run(words: Iterable[Ran], path: str,
              find: Callable[[str], Optional[Sequence[str]]]) -> Iterator[Tuple[str, str]]:
    """Los archivos del repositorio que nombran esas palabras de `path`, y con qué lenguaje se corren, si se sabe. `find` da los
    que tienen una ruta."""
    here = dirname(path)
    for folder, word, language in dict.fromkeys(words):
        word, folder = _inside(word), _inside(folder)
        for base in dict.fromkeys((here, dirname(here), "")):  # la de .vscode/tasks.json es la de arriba
            for place in dict.fromkeys((join(base, folder), base)):
                for end in ENDS:
                    # `sh a` no corre a.js
                    yield from ((one, "" if end else language) for one in find(normpath(join(place, word + end))) or ())


def has_file(path: str, find: Callable[[str], Optional[Sequence[str]]]) -> Has:
    """Para saber si el repositorio tiene un archivo que nombra una orden de `path`."""
    return lru_cache(maxsize=1000)(lambda one: any(True for _ in files_run([Ran("", one)], path, find)))


def packages_in(folder: str, path: str, find: Callable[[str], Optional[Sequence[str]]]) -> Iterator[str]:
    """Cada package.json donde lo que corre solo en `path` puede buscar un script, por la carpeta en la que está la orden."""
    here = dirname(path)
    for base in dict.fromkeys((here, dirname(here), "")):
        yield from find(normpath(join(base, _inside(folder), "package.json"))) or ()


def _inside(text: str) -> str:
    """Una ruta desde el repositorio: antes puede tener la carpeta donde está."""
    return VARIABLE.sub("", text, count=1).lstrip("/") if text[:1] in ("/", "$", "`") else text


SCRIPT = re.compile(rf"(?<![\w./@+-])[\w./@+-]{{1,300}}\.(?:{'|'.join(sorted(SHELL_KINDS))})\b")


def scripts_run(text: str, path: str, is_shell: bool, has: Has,
                find: Callable[[str], Optional[Sequence[str]]]) -> Iterator[Tuple[str, str]]:
    """Los scripts de la Terminal que nombra un programa que ya corre solo: también corren solos. Lo que un programa carga con
    `require` no se sigue."""
    words = commands_in(text, path, has).words if is_shell else [Ran("", one) for one in SCRIPT.findall(text)]
    for one, language in files_run(words, path, find):
        if language or suffix_of(one) in SHELL_KINDS or is_shell and "." not in one.rpartition("/")[2]:
            yield one, language
