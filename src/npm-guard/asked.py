"""Qué paquetes pide un proyecto, y cuáles no trae su lista.

La lista la pudo escribir un atacante. No basta con que diga qué se pidió: lo que le falta, o no cumple lo que alguien pide,
el gestor lo descarga aunque no esté en ella. Por eso se busca cada cosa que se pide donde la buscaría el gestor.
"""
import contextlib
import os
import re
import sys
from functools import cached_property
from typing import Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple
from urllib.parse import quote

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import Limit, NotUnderstood, Problem, dashed, read_file, text_of  # noqa: E402
from in_force import InForce  # noqa: E402
from lockfiles import (  # noqa: E402
    GROUPS, NPM_LOCKS, YARN_LOCK, Ask, Folder, Node, Package, Seen, from_range, is_yes, located, optional_in, plain_spec,
    unpatched, yaml_values,
)
from specs import (  # noqa: E402
    ANY, Spec, folders_in, from_jsr, is_git_in_npm, is_tag, limits_of, satisfies, understand, unwrapped, without_password,
)

ADDS = "packageExtensions"  # con esto, npm 12, bun y yarn le agregan cosas a lo que pide otro paquete
# Las tablas que cambian qué se instala, y cuántas claves tiene cada cambio
PNPM_TABLES = {"overrides": 2, "catalog": 2, "catalogs": 3}
YARN_TABLES = {"catalog": 2, "catalogs": 3, ADDS: 4}
PLAIN_NAME = re.compile(r"(?:@[\w.~-]+/)?[\w.~-]+", re.A)
LAST_NAME = re.compile(r"((?:@[^/@\s]+/)?[^/@\s]+)(?:@([^/]*))?$")


class Rule(NamedTuple):
    """Un cambio de «overrides» o «resolutions»: cuando algo pide `name`, se usa `value`."""

    name: str
    value: str
    is_sure: bool  # si no, puede que siga valiendo lo que se pidió
    # Los de yarn dicen a quién se lo cambian. None si ese yarn no entiende la clave
    above: Optional[Tuple[str, ...]] = ()  # para yarn 1, los que están antes en la ruta
    limits: Optional[Tuple[str, str, str]] = ("", "", "")  # para los más nuevos: quién lo pide, cuál de ese, y qué pide


Direct = Dict[str, List[str]]  # lo que pide la raíz de cada paquete, una vez por cada grupo donde está


ODD = "?"  # lo que se pide sin ser un texto


def _table(value: object) -> Dict[str, object]:
    return value if isinstance(value, dict) else {}


def _is_from(node: Package, name: str, spec: str, is_same: bool) -> bool:
    """Si es lo que se descargaría para ese pedido, que no es una versión. Un nombre como «v1» no dice de qué commit es: vale
    con `is_same`, si es lo mismo que se pidió al escribir la lista."""
    there = located(name, "", spec)
    if there.repository:
        is_commit = re.fullmatch("[0-9a-f]{40,64}", there.revision, re.I)
        is_start = is_same and len(node.revision) > 6 and there.revision.startswith(node.revision)  # así lo escribe bun
        is_clear = there.revision in node.revision or is_start if is_commit else is_same or there.revision == node.revision
        return node.repository == there.repository and is_clear
    return node.source == there.source and (bool(there.source) or node[:2] == there[:2])


def _node_for(seen: Seen, place: str, name: str, spec: str) -> Optional[Node]:
    """Lo que da la lista a quien pide eso. yarn.lock no dice lugares: dice qué da para cada cosa que se pide, y si es un
    archivo del proyecto, también a quién."""
    if seen.name != YARN_LOCK:
        return seen.find(place, name)
    bound = seen.bound.get(f"{name}@{spec}", {})
    return seen.nodes.get(f"{name}@{spec}") or bound.get(f"workspace:{place or '.'}") or next(iter(bound.values()), None)


def _named_by(key: str) -> Tuple[str, str]:
    """El paquete que cambia esa clave, y su versión. En «a>b», «a/b» o «a@^1>b@2» es el b."""
    last = LAST_NAME.search(re.split(r"(?<=[^ |@])>", key)[-1].strip())
    return (last[1], last[2] or "") if last else (key, "")


def _changes(value: object, direct: Direct) -> Iterator[Tuple[str, Rule]]:
    """Cada cambio, con su clave. Solo es seguro un nombre con una versión, un rango, otro paquete o un lugar, o con «$nombre» si
    la raíz pide ese una sola vez: los demás cada gestor los entiende a su manera, y queda lo que podrían querer decir."""
    waiting = [({} if value is None else value if isinstance(value, dict) else {"overrides": None}, True)]
    while waiting:
        rules, is_first = waiting.pop()
        for key, one in rules.items():
            name, version = _named_by(key)
            is_plain = is_first and bool(PLAIN_NAME.fullmatch(key))
            if isinstance(one, dict):  # adentro están los que solo valen para lo que usa ese paquete
                waiting.append((one, False))
                is_plain = False
                if "." not in one and not version:
                    continue
                one = one.get(".", version)  # sin «.», npm pone la versión de la clave
            if key == ".":
                continue
            values = direct.get(one[1:], [one]) if isinstance(one, str) and one[:1] == "$" else [one]
            for spec in values:
                spec = spec if type(spec) is str else ODD  # un número no es de este tipo
                real = understand(name, spec)
                is_clear = limits_of(spec) is not None or real.kind in ("git", "web", "archive", "folder") or bool(
                    real.name) and real.name != name
                yield key, Rule(name, spec, is_plain and len(values) == 1 and spec not in ANY and is_clear)  # «*» no cambia nada


def tables_in(path: str, depths: Dict[str, int]) -> Dict[Tuple[str, ...], str]:
    """Lo que hay en esas tablas de un archivo YAML."""
    found: Dict[Tuple[str, ...], str] = {}
    content = read_file(path).content
    for _, place, value in yaml_values(text_of(content or b"").replace("\r\n", "\n")):
        above = depths.get(place[0], 0) - len(place)  # cuántas claves le faltan para ser un cambio
        if place[0] not in depths or above > 0 and value in ("", "{}"):
            continue
        if place[0] == ADDS and place[2:3] not in ((), ("dependencies",)):  # las demás no instalan nada
            continue
        if above or value in ("…", "{}", "[]") or "-" in place[1:]:
            raise NotUnderstood()
        found[place] = value
    return found


# Una clave de «resolutions». Para yarn 1 es una ruta, como a/**/b. Para los más nuevos, a@npm:1.0.0/b@npm:^2
STEPS = re.compile(r"(?:@[^/]+/)?[^/]+")
ONE = r"((?:@[^/@]+/)?[^/@]+)(?:@([^/]+))?"
RESOLUTION = re.compile(rf"(?!\*\*?/)(?:{ONE}/)?{ONE}")


def _name_of_key(key: str) -> str:
    return key[:1] + key[1:].partition("@")[0]


def _above_in_1(key: str) -> Optional[Tuple[str, ...]]:
    """Los que están antes del nombre en esa ruta. None si yarn 1 no la usa: con «a@1» nunca encuentra nada."""
    steps = STEPS.findall(key)
    return None if "/".join(steps) != key or key[-1:] in "*/" or "@" in steps[-1][1:] else tuple(steps[:-1])


class Asked:
    """Lo que piden los package.json de un proyecto, y lo que pide cada paquete de su lista."""

    def __init__(self, manager: str, root: str, in_force: InForce) -> None:
        self.manager, self.root, self.in_force = manager, root, in_force
        self.manifests: Dict[str, Dict[str, object]] = {}  # las llena quien lee el proyecto, igual que las que siguen
        self.inside: Set[str] = set()  # las carpetas del área de trabajo
        self.linked: Set[str] = set()  # las que un package.json pide como paquetes, sin ser del área de trabajo
        self.lists: List[Tuple[str, Seen]] = []  # cada lista, con su carpeta
        self.replaced: Dict[str, str] = {}  # los paquetes que están en el área de trabajo, con su versión
        self.unclear: Dict[str, Problem] = {}  # los archivos donde no se sabe qué se cambia, y por qué
        self.rules: Dict[str, Dict[str, List[Rule]]] = {}  # por raíz, los cambios de cada paquete
        self.odd: Dict[str, Dict[str, None]] = {}  # por archivo, las claves de los que no se entienden
        self.catalogs: Dict[Tuple[str, str], List[str]] = {}
        self.added: List[Tuple[str, str, str, Ask]] = []  # lo que yarn le agrega a otro: archivo, a cuál y a qué versiones
        self.lacking = 0  # cuántos paquetes pide alguien y la lista no trae

    # --- Cómo se pide ---

    @property
    def _is_newer_yarn(self) -> bool:
        return self.manager == "yarn" and self.in_force.may_be_newer

    def inner(self, name: str, spec: str) -> Tuple[str, str]:
        """El paquete que se descarga. De un «patch:» de yarn, el que cambia."""
        if self._is_newer_yarn and spec.startswith("patch:"):
            with contextlib.suppress(NotUnderstood):
                name, address = unpatched(f"{name}@{spec}", [])
                spec = plain_spec(address)
        return from_jsr(name, spec) if self._is_newer_yarn and spec.startswith("jsr:") else (name, spec)

    def understand(self, name: str, spec: str) -> Spec:
        if self._is_newer_yarn and spec.startswith("exec:"):
            return Spec("made" if self.files_of(self.root, name, spec) else "unknown")
        found = understand(*self.inner(name, spec))
        if self.manager == "npm" and found.kind == "web" and is_git_in_npm(spec):
            return Spec("git")
        return Spec("folder") if found.kind == "registry" and self._is_word_of_a_folder(spec) else found

    def _is_word_of_a_folder(self, spec: str) -> bool:
        """Si en yarn 1 esa palabra, que no es una versión, es una carpeta del proyecto: la usa en lugar del registro."""
        return self.manager == "yarn" and self.in_force.may_be_1 and limits_of(spec) is None and ":" not in spec and (
            os.path.isfile(os.path.join(self.in_force.nearest, spec, "package.json")))

    def readable(self, spec: str) -> str:
        """Como se muestra: sin contraseñas, y en yarn con lo que lleva adentro un «patch:»."""
        return unwrapped(spec) if self.manager == "yarn" else without_password(spec)

    def files_of(self, folder: str, name: str, spec: str) -> List[str]:
        """Los archivos del proyecto que usa un «patch:» o un «exec:» de yarn que se pide en esa carpeta."""
        found: List[str] = []
        with contextlib.suppress(NotUnderstood):
            if spec.startswith("exec:"):
                found += filter(None, from_range(spec[len("exec:"):])[:1])
            elif spec.startswith("patch:"):
                where = quote(f"x@workspace:{os.path.relpath(folder, self.root)}", safe="")
                unpatched(f"{name}@{spec}" + ("" if "::" in spec else f"::locator={where}"), found)
                folder = self.root
        return [os.path.normpath(os.path.join(folder, one)) for one in found]

    # --- Lo que pide cada package.json ---

    def _skips(self, ask: Ask) -> bool:
        """Si nadie instala un paquete porque se pida así: yarn no instala los de «peerDependencies»."""
        return ask.kind.startswith("peer") and (
            self.manager == "yarn" or self.manager == "npm" and self.in_force.option("legacy-peer-deps") == "true")

    def wanted(self, folder: str) -> Iterator[Ask]:
        document = self.manifests.get(folder, {})
        is_outside = not (folder + "/").startswith(self.root + "/")
        more = _table(document.get(ADDS)).values() if self.manager not in ("pnpm", "yarn") else ()
        groups = [group for group in GROUPS if self.manager != "yarn" or group != "peerDependencies"]
        for group, specs in ((group, one.get(group)) for one in (document, *map(_table, more)) for group in groups):
            if specs not in (None, []) and not isinstance(specs, dict):
                yield Ask(folder, group, ODD, group)
            # De una carpeta que se pide como un paquete, solo npm instala lo que usa para desarrollar, y si está adentro.
            if folder in self.linked and (group == "devDependencies" if self.manager != "npm" else is_outside):
                continue
            for name, spec in _table(specs).items():
                said = group == "peerDependencies" and optional_in(document, name)
                is_optional = is_yes(said) if self.manager == "npm" else said is True  # así lo mira pnpm. De bun no se sabe
                yield Ask(folder, name, spec if type(spec) is str else ODD, "peerOptional" if is_optional else group)

    def read_changes(self, roots: List[str]) -> None:
        """Las tablas que cambian lo que se pide. Solo cuentan las de la raíz: si puede haber más de una, cada una con su
        lista. Las de pnpm están juntas en la del área de trabajo."""
        catalogs: List[Tuple[str, object]] = []
        for root in roots:
            document, path = self.manifests.get(root, {}), os.path.join(root, "package.json")
            if self.manager == "npm":
                self._note(root, path, document.get("overrides"), root)
                continue
            if self.manager == "pnpm":  # desde la 11, ya no lee los de package.json
                for value in (_table(document.get("pnpm")).get("overrides"), document.get("resolutions")):
                    self._note(roots[0], path, value, root, False)
                continue
            if self.manager == "yarn":
                self._note_yarn(root, path, document.get("resolutions"))
                continue
            for name in ("overrides", "resolutions"):
                self._note(root, path, document.get(name), root)
            for place in (document, _table(document.get("workspaces"))):
                catalogs += [("", place.get("catalog")), *_table(place.get("catalogs")).items()]
        depths = {"pnpm": PNPM_TABLES, "yarn": YARN_TABLES}.get(self.manager, {})
        for source in self.in_force.project:
            said = {name.partition(".")[0] for name in source.options}
            if source.part != self.manager or not said & {*map(dashed, depths)}:
                continue
            try:
                tables = tables_in(source.path, depths)
            except Problem as problem:
                self.unclear[source.path] = problem if isinstance(problem, Limit) else NotUnderstood()
                continue
            if self.manager == "pnpm":
                overrides = {place[1]: value for place, value in tables.items() if place[0] == "overrides"}
                self._note(roots[0], source.path, overrides, roots[0])
            catalogs += [(place[1] if len(place) > 2 else "", {place[-1]: value}) for place, value in tables.items()
                         if place[0] in ("catalog", "catalogs")]
            for (_, who, _, name), value in ((place, value) for place, value in tables.items() if place[0] == ADDS):
                extended, _, versions = who[1:].partition("@")
                self.added.append((source.path, who[:1] + extended, versions, Ask("", name, value, "dependencies")))
        for which, table in catalogs:
            for name, spec in _table(table).items():
                if type(spec) is str:
                    self.catalogs.setdefault((which.replace("default", ""), name), []).append(spec)

    def _note(self, root: str, path: str, value: object, asks_in: str, is_sure: bool = True) -> None:
        """Anota los cambios de esa tabla. En `asks_in` está lo que nombran los «$nombre»."""
        direct: Direct = {}
        for ask in self.wanted(asks_in):
            direct.setdefault(ask.name, []).append(ask.spec)
        rules = self.rules.setdefault(root, {})
        for key, rule in _changes(value, direct):
            others = rules.setdefault(rule.name, [])
            is_clear = rule.is_sure and all(one.value == rule.value for one in others)
            if not is_clear:
                self.odd.setdefault(path, {})[key] = None
            others.append(rule._replace(is_sure=is_clear and is_sure))

    def _note_yarn(self, root: str, path: str, value: object) -> None:
        """Lo mismo con «resolutions» de yarn, donde cada clave dice a quién se lo cambia."""
        rules = self.rules.setdefault(root, {})
        for key, one in ({} if value is None else value if isinstance(value, dict) else {"resolutions": None}).items():
            above = _above_in_1(key) if self.in_force.may_be_1 else None
            found = RESOLUTION.fullmatch(key) if self._is_newer_yarn else None
            if above is None and not found:
                if self._is_newer_yarn:  # yarn 1 avisa, y sigue sin esa
                    self.odd.setdefault(path, {})[key] = None
                continue
            name, spec = found[3] if found else STEPS.findall(key)[-1], one if type(one) is str else ODD
            wanted = self.understand(name, plain_spec(spec))
            if wanted.kind == "registry" and limits_of(wanted.range) is None and not self._is_newer_yarn:
                continue  # tampoco usa una etiqueta
            if wanted.kind == "unknown":
                self.odd.setdefault(path, {})[key] = None
            limits = (found[1] or "", found[2] or "", found[4] or "") if found else None
            rules.setdefault(name, []).append(Rule(name, spec, True, above, limits))

    def changes_of(self, name: str, root: Optional[str] = None) -> List[Rule]:
        """Lo que le cambia esa raíz a un paquete. Sin `root`, cualquiera."""
        where = self.rules.values() if root is None or self.manager == "pnpm" else [self.rules.get(root, {})]
        return [rule for rules in where for rule in rules.get(name, ())]

    def real(self, name: str, spec: str) -> List[str]:
        """Lo que dice el catálogo, si se pide de uno."""
        found = [spec]
        if understand(name, spec).kind == "catalog":
            found = self.catalogs.get((spec.strip()[8:].strip().replace("default", ""), name), found)
        return [plain_spec(one.strip()) for one in found] if self.manager == "yarn" else found

    def meanings(self, ask: Ask, root: Optional[str] = None) -> List[str]:
        """Lo que de verdad se pediría, después de los cambios de esa raíz. Son varios si no se sabe cuál vale."""
        if self.manager == "yarn":
            return list(dict.fromkeys(self._meanings_in_yarn(ask, root)))
        rules = self.changes_of(ask.name, root)
        is_sure = bool(rules) and all(rule.is_sure for rule in rules) and (root is not None or len(self.rules) == 1)
        found = [] if is_sure else self.real(ask.name, ask.spec)
        found = [*found, *(one for rule in rules for one in self.real(ask.name, rule.value))]
        return [one for one in dict.fromkeys(found) if one != "-"]  # con «-», pnpm lo quita

    def _meanings_in_yarn(self, ask: Ask, root: Optional[str]) -> Iterator[str]:
        """Vale el primer cambio que es para quien lo pide."""
        roots = [{}] if ask.kind == "overrides" or not self.rules else (
            self.rules.values() if root is None else [self.rules.get(root, {})])
        for rules in roots:
            is_changed: Optional[bool] = False
            for rule in rules.get(ask.name, ()):
                is_changed = self._is_for(rule, ask)
                if is_changed is not False:
                    yield from self.real(ask.name, rule.value)
                if is_changed:
                    break
            if not is_changed:
                yield from self.real(ask.name, ask.spec)

    def _is_for(self, rule: Rule, ask: Ask) -> Optional[bool]:
        """Si ese cambio de yarn es para quien pide eso. None si no se sabe."""
        document = self.manifests.get(ask.place)
        node = next((seen.nodes[ask.place] for _, seen in self.lists if ask.place in seen.nodes), None)
        real = node.name if isinstance(node, Package) else str((document or {}).get("name"))
        found = []
        if self.in_force.may_be_1:
            is_first = document is not None and ask.place not in self.linked
            found.append(self._is_in_path(rule, {real, _name_of_key(ask.place) if node else real}, is_first))
        if self.in_force.may_be_newer:
            version = f"npm:{node.version}" if isinstance(node, Package) and not node.source else ""
            found.append(self._is_within(rule, real, version, ask.spec))
        return found[0] if len({*found}) == 1 else None

    def _is_in_path(self, rule: Rule, names: Set[str], is_first: bool) -> Optional[bool]:
        """Para yarn 1, que mira toda la ruta: de la lista solo se sabe quién lo pide. `is_first` es si lo pide el proyecto."""
        if rule.above is None:
            return False
        steps = [one for one in rule.above if one != "**"]
        if not steps or any(set(one) & set("*?[]{}()!+|\\") for one in steps):
            return None if steps else True
        is_near = rule.above[-1] == "**" or steps[-1] in names
        return None if is_near and not is_first and set(steps) <= self._listed_names else False

    @cached_property
    def _listed_names(self) -> Set[str]:
        return {name for _, seen in self.lists for key, node in seen.nodes.items()
                for name in (_name_of_key(key), node.name if isinstance(node, Package) else "")}

    def _is_within(self, rule: Rule, name: str, version: str, spec: str) -> Optional[bool]:
        """Para los más nuevos, que comparan quién lo pide y qué pide. Sin `version`, no se sabe cuál es quien lo pide."""
        if rule.limits is None:
            return False
        who, its, asked = rule.limits
        if who and who != name:
            return False
        found = [self.in_force.is_same_range(its, version) if version else None] if its else []
        found += [self.in_force.is_same_range(asked, spec)] if asked else []
        return False if False in found else None if None in found else True

    def all_rules(self) -> List[Rule]:
        return [rule for rules in self.rules.values() for some in rules.values() for rule in some]

    def places(self) -> Iterator[Tuple[str, str, Ask]]:
        """Todo lo que se pide: la carpeta desde la que se busca, dónde está escrito y qué es."""
        manifests = [(folder, os.path.join(folder, "package.json"), ask) for folder in list(self.manifests)
                     for ask in self.wanted(folder)]
        yield from manifests
        for rule in self.all_rules():
            yield self.root, self.table, Ask("", rule.name, rule.value, "overrides")
        yield from ((self.root, path, ask) for path, _, _, ask in self.added)
        for base, seen in self.lists:
            yield from ((os.path.join(base, ask.place), os.path.join(base, seen.name), ask) for ask in seen.asks
                        if not self.is_read(base, seen, ask) and not (self.manager == "yarn" and self._skips(ask)))

    @property
    def table(self) -> str:
        """Cómo se llama la tabla de los cambios."""
        return "resolutions" if self.manager == "yarn" else "overrides"

    def renamed(self, base: str, seen: Seen, known: Set[str]) -> Iterator[Tuple[str, str, bool, bool]]:
        """Los paquetes de la lista de npm que corren con el permiso de otro de `known`, y de cuál. Si la dirección no dice cómo se
        llama uno, npm usa el nombre con que lo pide el primero que encuentra. Después va si es seguro: no lo es si alguien lo pide
        con el suyo, o si no se sabe si vale un cambio de «overrides». Y al final, si el otro nombre es el de su dirección."""
        found: Dict[int, Tuple[Package, List[Set[str]]]] = {}
        asks = [(os.path.relpath(folder, base), ask) for folder in self.manifests for ask in self.wanted(folder)]
        for place, ask in (*asks, *((ask.place, ask) for ask in seen.asks)):
            names: Dict[int, Set[str]] = {}
            for spec in self.meanings(ask, base):
                node = _node_for(seen, "" if place == "." else place, ask.name, spec)
                if id(node) in seen.nameless:
                    # Con una dirección de yarn.lock, npm olvida de qué paquete es un alias
                    alias = {ask.name} if seen.name == YARN_LOCK and id(node) not in seen.bare else set()
                    found.setdefault(id(node), (node, []))
                    names.setdefault(id(node), set()).update({understand(ask.name, spec).name, *alias})
            for number, some in names.items():
                found[number][1].append(some)
        for number, (node, asked) in found.items():
            said = seen.nameless[number]
            asked = [{said}] if said in known else asked
            is_its_own = any(node.name in names for names in asked)
            for name in sorted(set().union(*asked) & known - {node.name}):
                yield node.name, name, {name} in asked and not is_its_own, name == said

    # --- Lo que no trae la lista ---

    def _is_there(self, base: str, seen: Seen, ask: Ask, spec: str, is_entry: bool) -> bool:
        """Si la lista trae lo que el gestor usaría para eso."""
        folder = ask.place if is_entry else "" if ask.place == base else os.path.relpath(ask.place, base)
        node = _node_for(seen, ask.place if is_entry else seen.places.get(folder, folder), ask.name, spec)
        wanted = self.understand(ask.name, spec)
        if is_entry and seen.name == "bun.lock" and spec == ask.spec:  # bun usa el que encuentra, aunque no cumpla
            return node is not None or ask.kind != "dependencies"
        if node is None:
            return ask.kind == "peerOptional"
        if is_entry and ask.kind.startswith("peer") and f"{ask.place}/node_modules/{ask.name}" in seen.nodes:
            return False  # npm no acepta que lo traiga adentro quien lo pide, y lo resuelve otra vez
        if isinstance(node, Folder):
            found = [self.manifests[one] for start in (os.path.join(base, folder), base)
                     for one in find_folders(start, node.path) if one in self.manifests]
            return bool(found) and wanted.kind == "registry" and (
                wanted.range in ANY or bool(satisfies(str(found[0].get("version")), wanted.range)))
        # Si se pide lo mismo que al escribir la lista
        is_same = is_entry or seen.name == YARN_LOCK or seen.asked.get(folder, {}).get(ask.name) in (spec, ask.spec)
        if wanted.kind in ("git", "web", "archive"):
            return _is_from(node, ask.name, spec, is_same and not (wanted.kind == "web" and seen.name in NPM_LOCKS))
        # También si no se sabe en qué quedó, como un catálogo que no está. El que la lista cambia por otro se dice aparte
        if node.name != wanted.name and (wanted[:2] != ("registry", ask.name) or node.listed):
            return False
        if is_tag(wanted.range):  # no se puede comparar con la versión
            return is_same and id(node) not in seen.bare
        return wanted.range in ANY or bool(satisfies(node.version, wanted.range)) or self._is_changed(base, ask, node)

    def _is_changed(self, base: str, ask: Ask, node: Package) -> bool:
        """Si para yarn 1 está bien que no sea lo que se pide, porque lo cambió «resolutions». En su lista, lo que se pide y el
        cambio son dos claves de la misma entrada."""
        return self.manager == "yarn" and self.in_force.may_be_1 and any(
            self._is_for(rule, ask) is not False and satisfies(node.version, plain_spec(rule.value))
            for rule in self.changes_of(ask.name, base))

    @cached_property
    def _asks(self) -> Dict[str, List[Ask]]:
        """Por nombre, todo lo que pide alguien."""
        found: Dict[str, List[Ask]] = {}
        for ask in (*(ask for folder in self.manifests for ask in self.wanted(folder)),
                    *(ask for _, seen in self.lists for ask in seen.asks)):
            found.setdefault(ask.name, []).append(ask)
        return found

    def is_replaced(self, package: Package) -> bool:
        """Si es otro paquete que el que dice la lista de yarn 1 porque lo puso «resolutions», y no quien cambió la lista."""
        name = _name_of_key(package.listed)
        return self.manager == "yarn" and any(
            self._is_for(rule, ask) is not False for rule in self.changes_of(name)
            if self.understand(name, plain_spec(rule.value)).name == package.name for ask in self._asks.get(name, ()))

    def _needs(self, name: str, spec: str) -> bool:
        """Si es un paquete que se descarga. De las carpetas y de lo que no se entiende se avisa aparte."""
        if name in self.replaced and (spec in ANY or satisfies(self.replaced[name], spec)):
            return False
        return self.understand(name, spec).kind not in ("folder", "workspace", "unknown", "made")

    def is_ignored(self, base: str, seen: Seen) -> bool:
        """Si a la lista de bun le falta algo que pide uno de sus paquetes: entonces bun no la usa. Y yarn 1 no usa la de uno
        más nuevo."""
        if self.manager == "yarn":
            return seen.format > 1 and not self.in_force.may_be_newer
        return seen.name == "bun.lock" and any(
            ask.kind == "dependencies" and seen.find(ask.place, ask.name) is None for ask in seen.asks
            if any(self._needs(ask.name, spec) for spec in self.meanings(ask, base)))

    def unlisted(self, packages: Iterable[Package], is_used: bool = True) -> List[Tuple[str, str]]:
        """Los paquetes que pide alguien y la lista no trae. Sin `is_used`, la lista no es la que va a usar el gestor."""
        lists = [one for one in self.lists if not self.is_ignored(*one)] if is_used else []
        found: Dict[Tuple[str, str], None] = {}
        for folder in self.manifests:
            near = [one for one in lists
                    if (folder + "/").startswith(one[0] + "/") or one[0] == self.root and folder in self.inside]
            for ask in self.wanted(folder):
                if self._skips(ask):
                    continue
                if not near and ask.kind != "peerOptional":
                    found.update(((ask.name, spec), None) for spec in self.meanings(ask) if self._needs(ask.name, spec))
                for base, seen in near:
                    found.update(((ask.name, spec), None) for spec in self.meanings(ask, base)
                                 if self._needs(ask.name, spec) and not self._is_there(base, seen, ask, spec, False))
        for base, seen in lists:
            found.update(dict.fromkeys(seen.missing))
            for ask in seen.asks:
                if self.is_read(base, seen, ask) or self._skips(ask):
                    continue
                found.update(((ask.name, spec), None) for spec in self.meanings(ask, base)
                             if self._needs(ask.name, spec) and not self._is_there(base, seen, ask, spec, True))
        for _, name, versions, ask in self.added:
            if not self._is_installed(name, versions, lists, found):
                continue
            for base, seen in lists or [(self.root, Seen(YARN_LOCK))]:
                found.update(((ask.name, spec), None) for spec in self.meanings(ask, base)
                             if self._needs(ask.name, spec) and not self._is_there(base, seen, ask, spec, True))
        for root, rules in self.rules.items():
            # Los de una raíz con lista ya se compararon con ella. Pero pnpm-lock.yaml no dice qué se pidió.
            if any(base == root and seen.name != "pnpm-lock.yaml" for base, seen in lists):
                continue
            values = [(rule.name, spec) for some in rules.values() for rule in some for spec in self.real(rule.name, rule.value)]
            found.update(((name, spec), None) for name, spec in values if spec != "-" and self._needs(name, spec)
                         and not (lists and all(self._brings(seen, name, spec) for _, seen in lists)))
        self.lacking = len(found)
        listed = {(one.name, one.version) for one in packages if not one.source}  # esas versiones ya se revisan
        return [(name, spec) for name, spec in dict.fromkeys(self.inner(*one) for one in found)
                if (understand(name, spec).name, understand(name, spec).range.lstrip("v=")) not in listed]

    @staticmethod
    def _is_installed(name: str, versions: str, lists: List[Tuple[str, Seen]], found: Iterable[Tuple[str, str]]) -> bool:
        """Si se va a instalar ese paquete. De uno que no está en la lista, no se sabe en qué versión."""
        nodes = [node for _, seen in lists for node in seen.nodes.values() if isinstance(node, Package) and node.name == name]
        return any(versions in ANY or satisfies(node.version, versions) is not False for node in nodes) or name in {
            one for one, _ in found}

    def is_read(self, base: str, seen: Seen, ask: Ask) -> bool:
        """Si lo pide una carpeta del proyecto: vale lo que dice su package.json, no la lista."""
        is_package = "node_modules/" in ask.place or isinstance(seen.nodes.get(ask.place), Package)
        return seen.name != "bun.lock" and not is_package and (
            os.path.realpath(os.path.join(base, ask.place)) in self.manifests)

    def _brings(self, seen: Seen, name: str, spec: str) -> bool:
        """Si la lista trae lo que pone ese cambio, o si ya lo tenía y no le toca a nadie."""
        nodes = [node for node in seen.nodes.values() if isinstance(node, Package)]
        wanted, is_same = self.understand(name, spec), spec in seen.overrides.values()

        def is_it(node: Package) -> bool:
            if wanted.kind != "registry":
                return (is_same or wanted.kind != "archive") and _is_from(node, name, spec, is_same)
            return node.name == wanted.name and (wanted.range in ANY or bool(satisfies(node.version, wanted.range)))

        return any(map(is_it, nodes)) or not any(node.name == name for node in nodes) and any(
            value == spec and _named_by(key)[0] == name for key, value in seen.overrides.items())


def find_folders(base: str, text: str, is_there: Callable[[str], bool] = os.path.isdir) -> List[str]:
    """Las carpetas que existen, de las que puede nombrar ese texto. O los archivos, con otro `is_there`."""
    found: Dict[str, None] = {}
    for one in folders_in(text):
        path = os.path.join(base, os.path.expanduser(one) if one.startswith("~/") else one)
        for place in (path, os.path.normpath(path)):
            if is_there(place):
                found[os.path.realpath(place)] = None
    return list(found)


def shown_spec(spec: str) -> str:
    return "" if spec == ODD else f" ({re.sub(r'//[^/]*@', '//@', without_password(spec))})"
