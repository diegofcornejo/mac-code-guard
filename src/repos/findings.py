"""Si conviene clonar un repositorio, y por qué: la conclusión y el informe para la persona.

Lo que dio el lector es texto de un atacante: las rutas, los nombres y los fragmentos los escribió quien hizo el repositorio, y
el lector corre junto a él. Por eso cada línea se valida, y lo que se muestra se limpia: sin nada que mueva el cursor, sin
contraseñas y con los dominios escritos «así[.]com». Un hallazgo lo guarda en campos aparte, y en el informe cada una de sus
líneas lleva una marca: un texto del guard nunca tiene nada del repositorio.

«No se encontró nada sospechoso» es la respuesta que puede hacer daño si es falsa: lo desconocido, lo raro, lo cortado y lo que
no se pudo mirar la quitan. Y el nivel de cada cosa es solo el de la tabla `CODES`.
"""
import json
import os
import re
import sys
from collections import Counter
from functools import lru_cache
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple
from unicodedata import category, east_asian_width, normalize

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from autorun import role_of  # noqa: E402
from dependencies import CONFIGURATIONS, LOCKS  # noqa: E402
from domain_checks import Note  # noqa: E402
from domains import NAME, registrable  # noqa: E402
from reader import CODES as GIVEN, MAX_NAME, MAX_PATH, MAX_PLACES, MAX_SAME, Limits, Raw  # noqa: E402
from redact import HIDDEN, redact  # noqa: E402
from signs import MAX_FRAGMENT  # noqa: E402

DOMAINS = ("domain", "domain_aside")  # solo dicen que un nombre está ahí. Lo que se sabe de él son las notas

# Lo más que da el lector, con sus propios límites. Lo que pase de ahí no es suyo, y no se sigue
MAX_LINE = 32 * 1024  # bytes. Una ruta de 1.250 letras ocupa hasta doce veces más en el JSON
MAX_LINES = MAX_SAME * len(GIVEN - set(DOMAINS)) + 2  # sin las de dominios. Dos: la de que hubo más, y la del final
MAX_DOMAINS = Limits().domains  # nombres distintos
MAX_DOMAIN_LINES = 2 * MAX_DOMAINS * MAX_PLACES  # un nombre que cuenta puede salir también donde no cuenta
# La carpeta y el nombre: una Mac no deja que un nombre tenga más de 255, ni bytes que no son una letra. Dentro de un archivo sí
# puede haberlos, y cada uno llega como «\\xff»
LETTERS = {"path": MAX_PATH + 1 + 255, "name": 4 * MAX_NAME}
MAX_SNIPPET = 4 * MAX_FRAGMENT  # el de un registro puede ser más largo, y se corta
# Guardar todas las de dominios gastaría cientos de MB. Después de estas, solo se mira un nombre que no había salido, o que no
# había salido en uno de los archivos de LISTS
KEPT, KEPT_BYTES = 50_000, 14_000_000
LISTS = {*LOCKS, *CONFIGURATIONS}  # las listas de paquetes y la configuración de los gestores: dicen de dónde viene cada uno

MAX_SHOWN = 200  # hallazgos en el informe
MAX_QUOTED = 2000  # hallazgos con su fragmento, los más graves. Limpiar cuesta, y pueden ser 32.000
MAX_NAMED = 5  # otros archivos con lo mismo, por su nombre. De los demás se dice cuántos son
PATH_SHOWN, NAME_SHOWN, FRAGMENT_SHOWN = 120, 80, 200  # letras


class Finding(NamedTuple):
    """Lo que se encontró. Los textos son siempre del guard, y lo que escribió quien hizo el repositorio va solo en lo suyo."""
    level: str
    code: str
    title: str
    detail: str  # puede faltar, como lo que sigue
    action: str
    what: str = ""  # del repositorio, ya limpio: el dominio, el indicador, el paquete o el submódulo
    place: str = ""  # del repositorio, ya limpio: la ruta y la línea
    also: str = ""  # del repositorio, ya limpio: los otros archivos con lo mismo
    fragment: str = ""  # del repositorio, ya limpio
    link: str = ""  # la dirección de un reporte de OSV. La arma el guard: nunca sale del repositorio


# ---------- los niveles y las conclusiones ----------
RED, YELLOW, GREEN, BOLD, DIM = "31;1", "33", "32", "1", "2"  # los colores de npm-guard


class Level(NamedTuple):
    head: str  # el de su grupo en el informe
    sign: str
    color: str
    one: str  # cómo se cuentan uno y varios
    several: str


class Conclusion(NamedTuple):
    title: str
    sign: str
    color: str
    advice: str


LEVELS = {  # del más grave al menos
    "alerta": Level("ALERTAS", "✗", RED, "alerta", "alertas"), "aviso": Level("AVISOS", "!", YELLOW, "aviso", "avisos"),
    "no_revisado": Level("SIN REVISAR", "?", YELLOW, "sin revisar", "sin revisar"),
    "no_revisado_aparte": Level("SIN REVISAR, que no cambia la conclusión", "?", YELLOW, "sin revisar", "sin revisar"),
    "info": Level("INFORMACIÓN", "·", DIM, "de información", "de información"),
    "solo": Level("SE EJECUTA SOLO", "·", DIM, "habitual", "habituales"),
}
RANKS = {level: rank for rank, level in enumerate(LEVELS)}
RUN_AWAY = "No lo clones ni lo abras en el editor. Si te lo mandaron como prueba de trabajo, corta el contacto."
LAST = "Un análisis sin hallazgos no garantiza que un repositorio sea seguro."
CONCLUSIONS = {
    "no": Conclusion("No lo clones (recomendación)", "✗", RED, RUN_AWAY),
    "review": Conclusion("Revisa antes", "!", YELLOW,
                         "Mira lo que sigue antes de clonarlo. Si no entiendes algo, pídele ayuda a alguien que sí."),
    "nothing": Conclusion("No se encontró nada sospechoso", "✓", GREEN, LAST),
}


def conclude(found: Sequence[Finding], missing: Sequence[str]) -> str:
    """"no", "review" o "nothing". La información, lo habitual y lo que no cambia la conclusión no cuentan."""
    levels = {one.level for one in found}
    if "alerta" in levels:
        return "no"
    return "review" if missing or levels - {"info", "solo", "no_revisado_aparte"} else "nothing"


# ---------- lo que se dice de cada código ----------
class Text(NamedTuple):
    level: str
    title: str  # se entiende solo. {since} es desde cuándo existe un dominio
    detail: str
    action: str


WHEN = "al abrir la carpeta en un editor o con un agente, al entrar en ella, al usar git o al instalar las dependencias."
IF_NOT_SECURITY = (
    "Mira esa línea antes de clonarlo. Si el proyecto no trata de seguridad, no hay motivo para que esté ahí.")
WHOSE = "Averigua de quién es ese sitio antes de clonarlo, sin abrirlo."
LOOK_THERE = "Mira lo que tiene en la página del repositorio antes de clonarlo."
IF_TRUSTED = "No lo clones si no confías en quien lo hizo."
UNSEEN = "En lo que falta puede haber algo peligroso."
FROM_THERE = (
    "Así se llaman las listas de paquetes y la configuración de sus gestores, que dicen de dónde se descargan: alguno puede "
    "venir de ahí. Ningún proyecto normal lo nombra.")

# Los del lector y los de las notas de los dominios. Con un espacio va una variante: «limit» y cuál se alcanzó. Están en el
# orden del informe, y nada más que esto decide un nivel
CODES = {
    "autorun_malicious": Text(
        "alerta", "Algo que se ejecuta solo descarga código y lo ejecuta, o esconde lo que hace",
        f"Se ejecuta sin que lo pidas: {WHEN}", RUN_AWAY),
    "indicator": Text(
        "alerta", "Usa algo que es parte de un malware conocido",
        "Ese malware ataca a desarrolladores. Ningún proyecto normal lo usa.", RUN_AWAY),
    "domain_known": Text(
        "alerta", "Usa un dominio de malware conocido",
        "Lo usó alguien que publicó programas maliciosos. Ningún proyecto normal lo necesita.", RUN_AWAY),
    "indicator list": Text(
        "alerta", "Nombra un servidor de un malware conocido en un archivo de paquetes", FROM_THERE, RUN_AWAY),
    "domain_known list": Text(
        "alerta", "Nombra un dominio de malware conocido en un archivo de paquetes", FROM_THERE, RUN_AWAY),
    "runs_download": Text(
        "alerta", "Descarga código y lo ejecuta",
        "Ese código no está en el repositorio: no se puede revisar antes, y quien lo publica puede cambiarlo cuando quiera.",
        RUN_AWAY),
    "hidden_code": Text(
        "alerta", "Tiene código escondido después de muchos espacios",
        "Así no se ve al abrir el archivo. Un proyecto normal no tiene motivos para hacerlo.", RUN_AWAY),
    "domain_known aside": Text(
        "aviso", "Nombra un dominio de malware conocido",
        "Está donde es normal solo nombrarlo, como un comentario, una prueba, un ejemplo, un documento o una lista, o quizá "
        "sea otro nombre. No se pudo saber si se conecta a él.",
        IF_NOT_SECURITY),
    "indicator_text": Text(
        "aviso", "Nombra algo que es parte de un malware conocido",
        "Puede que solo lo nombre, como en un comentario, una prueba, un ejemplo, un documento o una lista. No se pudo saber "
        "si lo usa.",
        IF_NOT_SECURITY),
    "may_run_download": Text(
        "aviso", "Puede descargar algo y ejecutarlo, o dejar que otra computadora dé órdenes",
        "No se pudo saber con seguridad. También puede ser algo normal, como instalar una herramienta.",
        "Mira esa línea antes de clonarlo."),
    "script_download": Text(
        "aviso", "Descarga un programa y lo ejecuta, solo si tú lo ejecutas", "Es usual en los instaladores.",
        "Antes de ejecutarlo, mira en esa línea qué descarga y de dónde."),
    "script_download container": Text(
        "aviso", "Un contenedor de desarrollo descarga un programa y lo ejecuta",
        "Lo hace automáticamente al abrir el proyecto en ese contenedor. Es usual para instalar herramientas.",
        "Antes de abrirlo ahí, mira en esa línea qué descarga y de dónde."),
    "domain_pass_through": Text(
        "aviso", "Nombra un servicio de paso, para recibir datos o guardar código",
        "Es un sitio legítimo, pero hay malware que envía ahí lo que roba. Casi ningún proyecto lo necesita.",
        "Mira para qué lo usa antes de clonarlo."),
    "domain_listed": Text(
        "aviso", "Usa un dominio que está en una lista pública de sitios peligrosos",
        "La lista la mantiene un tercero, y puede equivocarse.", WHOSE),
    "domain_new": Text(
        "aviso", "Usa un dominio creado {since}",
        "Mucho malware usa dominios recién creados. También los tienen los proyectos nuevos.", WHOSE),
    "obfuscated": Text(
        "aviso", "Tiene código escrito para que no se entienda",
        "Algunos proyectos protegen así su código, y también hay malware que se esconde así.",
        "No lo ejecutes si no sabes por qué está así."),
    "spaced_code": Text(
        "aviso", "Tiene código después de muchos espacios",
        "Al abrir el archivo no se ve esa línea. En ella no se encontró nada que descargue, ejecute o cargue algo.",
        "Mira esa línea y las que siguen antes de clonarlo."),
    "autorun": Text(
        "aviso", "Algo se ejecuta solo, sin que lo pidas", f"Puede ser {WHEN} Muchos proyectos normales lo tienen.",
        "Mira qué se ejecuta antes de abrir la carpeta o de instalar."),
    "foreign_dependency": Text(
        "aviso", "Un paquete no viene del registro oficial de npm",
        "Viene de una dirección, de un repositorio o de otro registro, o no se entiende de dónde. Si es malicioso, npm no "
        "puede retirarlo.",
        "Comprueba que esa dirección sea de quien hace el paquete."),
    "foreign_dependency registry": Text(
        "aviso", "Pide paquetes a un registro que no es el oficial de npm",
        "También sale si no se entiende a cuál. Si un paquete de ahí es malicioso, npm no puede retirarlo.",
        "Averigua de quién es ese registro antes de instalar las dependencias."),
    "compiled": Text(
        "no_revisado", "Código ya compilado: no se puede leer lo que hace", "", "No lo ejecutes si no confías en quien lo hizo."),
    "limit config": Text(
        "no_revisado", "Una configuración que no se entendió, y puede ejecutar algo sin que lo pidas",
        "Es la de un editor, de un agente o de un gestor de paquetes. Quizá ese programa sí la entienda.", LOOK_THERE),
    "limit link": Text(
        "no_revisado", "Un enlace que no se siguió: no se revisó lo que hay ahí",
        "Puede llevar fuera del repositorio. Un editor, un agente o un gestor de paquetes puede ejecutar lo que encuentre.",
        LOOK_THERE),
    "limit lockfile": Text(
        "no_revisado", "Una lista de paquetes que no se pudo leer",
        "Está dañada, es demasiado grande o tiene algo que no se entiende. No se sabe de dónde viene cada paquete.",
        "No instales las dependencias si no confías en quien lo hizo."),
    "limit work": Text(
        "no_revisado", "Algo que no se terminó de leer", f"Está escrito de una forma difícil de revisar. {UNSEEN}", LOOK_THERE),
    "limit unreadable": Text(
        "no_revisado", "Algo que no se pudo abrir", "No se sabe qué tiene, y puede ser algo peligroso.", LOOK_THERE),
    "limit depth": Text(
        "no_revisado", "Algo que está demasiado adentro: no se miró lo que tiene",
        "La ruta tiene demasiadas carpetas o es demasiado larga. Un proyecto normal no lo necesita, y ahí puede haber algo "
        "escondido.", IF_TRUSTED),
    "limit seconds": Text("no_revisado", "Se acabó el tiempo, y no se leyó todo el repositorio", UNSEEN, IF_TRUSTED),
    "limit total": Text("no_revisado", "El repositorio es demasiado grande, y no se leyó todo", UNSEEN, IF_TRUSTED),
    "limit files": Text(
        "no_revisado", "El repositorio tiene demasiados archivos, y no se leyeron todos", UNSEEN, IF_TRUSTED),
    "limit domains": Text(
        "no_revisado", "El repositorio nombra demasiados dominios, y no se compararon todos",
        "Entre los que faltan puede haber uno de malware.", IF_TRUSTED),
    "limit results": Text(
        "no_revisado", "Hay demasiadas cosas del mismo tipo, y no se anotaron todas",
        "Las que faltan no están en este informe.", IF_TRUSTED),
    "limit repository": Text(
        "no_revisado", "El repositorio no se leyó completo",
        f"Una parte no se pudo abrir, o está hecha de una forma difícil de revisar. {UNSEEN}", IF_TRUSTED),
    "limit": Text("no_revisado", "Algo que no se revisó completo", UNSEEN, IF_TRUSTED),
    "too_big": Text("no_revisado", "Un archivo muy grande: solo se leyó el comienzo", UNSEEN, LOOK_THERE),
    "not_text": Text(
        "no_revisado", "Un archivo que no es de texto: no se sabe qué tiene",
        "Puede ser algo normal, como un archivo comprimido, o esconder algo.",
        "No lo abras ni lo corras si no confías en quien lo hizo."),
    "submodule": Text(
        "no_revisado", "Lleva adentro otro repositorio, y no se revisó", "Git lo descarga aparte, solo si se lo pides.",
        "Analiza también ese repositorio antes de descargarlo."),
    "lfs": Text(
        "no_revisado", "Un archivo que se guarda aparte (Git LFS), y no se revisó",
        "Aquí solo hay una referencia. Si Git LFS está instalado, git clone descarga el archivo por su cuenta.",
        "Si no confías en quien lo hizo, no lo clones con Git LFS instalado."),
    "unknown": Text("no_revisado", "Hay un resultado que no se entiende", "Puede ser algo peligroso.", IF_TRUSTED),
    "domain_unregistered": Text(
        "info", "Usa un dominio que nadie tiene registrado", "Cualquiera podría registrarlo y responder ahí.",
        "Mira para qué lo usa antes de correr el proyecto."),
    "domain_young": Text("info", "Usa un dominio creado {since}", "Por sí solo no dice nada malo.", ""),
    "autorun_usual": Text("solo", "Al instalar las dependencias",
                          "Solo usa herramientas conocidas. Muchos proyectos normales lo tienen.", ""),
}
WHEN_SOLO = (CODES["autorun_usual"].title, "Al hacer un commit", "Al usar git")
BY_NAME = ("domain", "indicator")  # así empiezan aquellos en los que importa el nombre, y no lo demás de la línea
WITH_NAME = (*BY_NAME, "foreign_dependency", "submodule")


# ---------- lo que se acepta del lector ----------
TOO_MANY = "La lectura dio demasiados resultados, y no se miraron todos."
UNFINISHED = "La lectura no terminó: falta una parte del repositorio."
EMPTY = "No se leyó ningún archivo: el repositorio está vacío, o no llegó completo."
NAMED = re.compile(rb'"name": "([^"\\]*)"\}\n?\Z')  # el nombre es lo último de cada línea del lector


def _strange(count: int) -> str:
    if count == 1:
        return "La lectura dio 1 resultado que no se entiende, y no está en este informe."
    return f"La lectura dio {count} resultados que no se entienden, y no están en este informe."


def _once(pairs: List[Tuple[str, object]]) -> Dict[str, object]:
    found = dict(pairs)
    if len(found) < len(pairs):
        raise ValueError("un nombre está dos veces")
    return found


def control_object(line: bytes, limit: int = MAX_LINE) -> Dict[str, object]:
    """El objeto de una línea. ValueError o RecursionError si no es uno."""
    if len(line) > limit:
        raise ValueError("demasiado larga")
    # Convertir un número de miles de cifras tarda, y ningún archivo tiene tantas líneas
    value = json.loads(line.decode("ascii"), object_pairs_hook=_once,
                       parse_int=lambda digits: int(digits) if len(digits) < 10 else -1)
    if not isinstance(value, dict):
        raise ValueError("no es un objeto")
    return value


def _number(value: object) -> int:
    if type(value) is not int or value < 0:  # True también es un int
        raise ValueError("no es un número de líneas o de archivos")
    return value


def _raw(value: Dict[str, object]) -> Raw:
    """ValueError si no es de los que da el lector, con sus campos y nada más."""
    if value.keys() != set(Raw._fields):
        raise ValueError("no son sus campos")
    code, path, snippet, name = (value[field] for field in ("code", "path", "snippet", "name"))
    if not (isinstance(code, str) and isinstance(path, str) and isinstance(snippet, str) and isinstance(name, str)):
        raise ValueError("no es un texto")
    if any(len(str(value[field])) > most for field, most in LETTERS.items()):
        raise ValueError("demasiado largo")
    # Con el nombre de un dominio se arma la dirección que se le pregunta a su registro
    if code not in GIVEN or code in DOMAINS and not NAME.fullmatch(name):
        raise ValueError("no es del lector")
    return Raw(code, path, _number(value["line"]), _middle(snippet, MAX_SNIPPET), name)


def accept(lines: Iterable[bytes]) -> Tuple[List[Raw], List[str]]:
    """Lo que se entiende de la salida del lector, y los motivos por los que falta algo: con uno, la conclusión ya no puede ser
    que no se encontró nada. Lo que se vio antes de cortarse queda: una alerta sigue siendo una alerta.

    Quien lee la salida tiene que cortar las líneas, con `readline(MAX_LINE + 1)`: las que llegan aquí ya están en la memoria.
    """
    raws: List[Raw] = []
    missing: List[str] = []
    domains: Set[str] = set()
    in_lists: Set[str] = set()  # los que ya salieron en una lista de paquetes: con una alcanza para que sea una alerta
    given: Dict[str, int] = Counter()
    files: Optional[int] = None  # los que leyó, si terminó
    count = of_domains = size = strange = 0
    is_too_much = False
    for line in lines:
        is_domain = line.startswith(b'{"code": "domain')  # así empieza siempre en el lector
        count += not is_domain
        of_domains += is_domain
        size += len(line) * is_domain
        if count > MAX_LINES or of_domains > MAX_DOMAIN_LINES:
            is_too_much = True
            break
        names = in_lists if _in_a_list(line) else domains
        if is_domain and (of_domains > KEPT or size > KEPT_BYTES) and not _is_new(line, names):
            is_too_much = True
            continue
        try:
            value = control_object(line)
            if files is not None:
                raise ValueError("va después del final")
            if value.get("code") == "end" and value.keys() == {"code", "files"}:
                files = _number(value["files"])
                continue
            raw = _raw(value)
            if raw.code in DOMAINS and raw.name not in domains:
                if len(domains) >= MAX_DOMAINS:
                    is_too_much = True
                    continue  # lo que no es un dominio se sigue mirando: puede ser una alerta
                domains.add(raw.name)
            if is_domain:
                names.add(raw.name)
            given[raw.code] += 1
            if raw.code not in DOMAINS and given[raw.code] > MAX_SAME + 1:  # el lector no da más, y uno no tapa a los otros
                is_too_much = True
                continue
            raws.append(raw)
        except (ValueError, RecursionError):
            strange += 1
    else:
        missing += [UNFINISHED] if files is None else [EMPTY] if files == 0 else []
    return raws, [TOO_MANY] * is_too_much + missing + ([_strange(strange)] if strange else [])


def _is_new(line: bytes, domains: Set[str]) -> bool:
    """Si nombra un dominio que no está entre esos, y todavía cabe uno. Sin leer la línea entera: pueden ser 200.000."""
    found = NAMED.search(line[-300:]) if len(domains) < MAX_DOMAINS else None
    return bool(found) and found[1].decode("latin-1") not in domains


def _in_a_list(line: bytes) -> bool:
    """Si es de uno de los archivos de LISTS. Tampoco lee la línea entera: de una ruta larga, solo mira el final."""
    name = line.partition(b'", "line": ')[0][-200:].rpartition(b"/")[2].rpartition(b'"path": "')[2]
    return name.decode("unicode_escape", "replace").casefold() in LISTS


# ---------- cómo se muestra lo que viene del repositorio ----------
BLANK = "\u115f\u1160\u2800\u3164\uffa0\U0001d159"  # ocupan un lugar y no dibujan nada
ORDINARY = re.compile(r"[\w./@+~()\[\]-]+", re.A)  # una ruta sencilla no necesita comillas
# Los dominios: lo que va después de «//», y en cualquier parte una IP o un nombre con una terminación que existe. También
# cambia «rows.map» o «install.sh»: uno de más no hace daño, y con uno de menos un correo o un chat hacen un enlace
DOTS = ".\u2024\u3002\ufe12\ufe52\uff0e\uff61"  # un navegador acepta «malo。com»
HOSTS = re.compile(rf"(?P<far>(?:(?<=//)|(?<=/\\/))(?:{HIDDEN}|[^\s/\"'`<>\\?#])+)|(?<![\w-])[\w-]+(?:[{DOTS}][\w-]+)+")
DOT = re.compile(rf"(?<!\[)[{DOTS}](?!\])")
NAME_ALONE = re.compile(r"[\w-]+(?:\.[\w-]+)+", re.A)
LAST_DOT = re.compile(rf"[{DOTS}](?=[^{DOTS}]*\Z)")
ADDRESS = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}")
NEW_ADDRESS = re.compile(r"[0-9a-f]*:[0-9a-f:.]+")  # IPv6
QUOTES = str.maketrans(dict.fromkeys("«»≪≫⟪⟫《》‹›⋘⋙⪡⪢︽︾", '"'))
# De una cookie, todo lo que sigue a su nombre: hasta la comilla con la que empezó o, sin comillas, mientras sean «a=b; c=d».
# «cookie» también es un paquete de npm, y de un paquete hay que ver la dirección de donde viene
COOKIE = r"(?i:(?:set-)?cookie)"
COOKIE_KEY = rf"(?:(?:(?<![\w\"'`-])|(?<=\\[nrt])){COOKIE}|(?P<around>\\?[\"'`]){COOKIE}(?P=around))\s?:\s?"
TO_THE_QUOTE = r"(?=\S)(?![\w+.-]*[:/])(?:(?!(?P=quote))(?:\\.|.))+"
PAIR = r"[\w.$-]+=(?:\"[^\"]*\"?|[^\s;\"'`\\]*)"
# redact.py oculta lo que tiene un nombre de credencial. Aquí, además, lo que se conoce por su forma: el informe se copia y se
# manda
VALUE = r"(?:\"[^\"]*\"?|'[^']*'?|[^\s&;,\"']+)"
SECRETS = [re.compile(pattern) for pattern in (
    rf"(?P<kept>(?P<quote>\\?[\"'`]){COOKIE}:\s?){TO_THE_QUOTE}",  # 'Cookie: a=b'
    rf"(?P<kept>{COOKIE_KEY}(?P<quote>\\?[\"'`])){TO_THE_QUOTE}",  # "Cookie": "a=b"
    rf"(?P<kept>{COOKIE_KEY}\[)[^\]]+",  # "Set-Cookie": ["a=b", "c=d"]
    rf"(?P<kept>{COOKIE_KEY}){PAIR}(?:;\s?{PAIR})*",  # Cookie: a=b; c=d
    r"(?P<kept>(?<![\w-])(?:-[A-Za-z]{0,9}b|--cookie)[\s=]?(?P<quote>\\?[\"'])?)(?=[\w.$-]+=)"  # curl -b a=b
    r"(?(quote)(?:(?!(?P=quote)).)+|[^\s\"'`]+)",
    r"(?P<kept>)(?<![A-Za-z0-9])(?:gh[oprsu]_|github_pat_|glpat-|(?:npm|hf)_(?=[A-Za-z0-9]{10})|(?<!-)sk-(?=[\w-]*\d)"
    r"|[rs]k_(?:live|test)_|xox[a-z]-|AKIA|ASIA|AIza|GOCSPX-|SG\.|eyJ[\w-]{9,}\.)[\w.-]{10,}",
    r"(?P<kept>\bhooks\.slack\.com/services/|\bdiscord(?:app)?\.com/api/webhooks/|PRIVATE KEY-----)[^\s\"'`]+",
    r"(?P<kept>(?<![\w$])(?i:clave|contrase[nñ]a|passphrase|pwd|sig|signature)[\"']?\s{0,9}[:=]\s{0,9})" + VALUE,
    r"(?P<kept>(?<![A-Za-z0-9])(?:bot)?[0-9]{6,12}:)[\w-]{30,}",  # de un bot de Telegram
    r"(?P<kept>\bsshpass\s-p\s?)" + VALUE,
    # accessKey: "…" y AccountKey=…, y no lo que parece una dirección o el nombre de otra cosa
    r"(?P<kept>(?<![\w$-])[\w$-]{0,60}[a-z0-9](?:Key|Token)\\?[\"']?\s?[:=]\s?(?P<quote>\\?[\"'])?)(?![\w+.-]*:)"
    r"(?(quote)[^\s\"'`\\]{8,}(?=\\?[\"'`]|\Z)|(?=[\w+/=-]*[0-9])[\w+/=-]{16,})",
)]


def _visible(text: str) -> str:
    """En una línea. Lo que movería el cursor, no se ve o se dibuja encima de otra letra sale con su número: «\\x1b»."""
    if text.isascii() and text.isprintable():
        return text
    return "".join(
        one if one.isprintable() and one not in BLANK and category(one)[0] != "M" else one.encode("unicode_escape").decode()
        for one in normalize("NFC", text))


def _middle(text: str, limit: int) -> str:
    """El comienzo y el final: el de una ruta dice qué archivo es, y el de un dominio, de quién."""
    return text if len(text) <= limit else f"{text[:limit // 2]}…{text[-(limit // 2):]}"


def _quoted(text: str) -> str:
    """Entre «», sin nada adentro que pueda cerrarlas, ni que parezca que lo hace."""
    return f"«{text.translate(QUOTES)}»"


def _path(path: str) -> str:
    shown = re.sub(" {2,}", lambda run: f"⟨{len(run[0])} espacios⟩", path)
    shown = _middle(_visible(_middle(shown, PATH_SHOWN)), PATH_SHOWN)
    return shown if ORDINARY.fullmatch(shown) else _quoted(shown)


@lru_cache(maxsize=4096)
def _exists(ending: str) -> bool:
    """Si hay dominios con esa terminación. En algunas, como «.za», solo debajo de otra: «a.co.za». «.onion» no se registra,
    pero se abre."""
    return not ending.isascii() or ending == "onion" or registrable(f"a.co.{ending}") is not None


def _is_host(name: str) -> bool:
    return bool(ADDRESS.fullmatch(name)) or _exists(LAST_DOT.split(name)[-1].lower())


def _is_server(name: str) -> bool:
    """Un indicador también puede ser un archivo, un programa o una extensión: con «[.]», nadie lo encontraría en su Mac."""
    return bool(NAME_ALONE.fullmatch(name)) and _is_host(name) or bool(NEW_ADDRESS.fullmatch(name))


def _closed(found: "re.Match[str]") -> str:
    return DOT.sub("[.]", found[0]) if found["far"] or _is_host(found[0]) else found[0]


def _clean(text: str, limit: int) -> str:
    """El comienzo de un fragmento o de un nombre, sin contraseñas y con los dominios escritos con «[.]», para que nadie los
    abra sin querer. Limpiar cuesta por cada letra: lo que no se va a mostrar se quita antes."""
    text = " ".join(normalize("NFC", text).split())
    text = redact(text[:limit], cut=len(text) > limit)
    for pattern in SECRETS:
        text = pattern.sub(rf"\g<kept>{HIDDEN}", text)
    return HOSTS.sub(_closed, _visible(text))


def _name(raw: Raw) -> str:
    """El dominio, el indicador, el paquete o el submódulo. El registro de todos los paquetes no lleva el nombre de uno."""
    if not raw.code.startswith(WITH_NAME):
        return ""
    if raw.code.startswith(BY_NAME) and _is_server(raw.name):
        return DOT.sub("[.]", _middle(raw.name, NAME_SHOWN))
    return _middle(_clean(raw.name, MAX_NAME), NAME_SHOWN)


def _place(raw: Raw) -> str:
    """Vacío si es de todo el repositorio."""
    return raw.path and _path(raw.path) + (f", línea {raw.line}" if raw.line else "")


def _also(code: str, paths: Sequence[str]) -> str:
    """Los otros archivos con lo mismo: los primeros, por su nombre, y cuántos más."""
    names, more = [_path(one) for one in paths[1:MAX_NAMED + 1]], len(paths) - 1 - MAX_NAMED
    if more > 0:
        # De un dominio, el lector no dice en cuántos más está. Y lo que no se pudo leer puede ser una carpeta
        least = "al menos " if code.startswith("domain") and len(paths) >= MAX_PLACES else ""
        one, several = ("lugar", "lugares") if code == "limit" else ("archivo", "archivos")
        names.append(f"{least}{more} {one if more == 1 else several} más")
    return _together(names)


def _fragment(raw: Raw) -> str:
    shown = _clean(raw.snippet, FRAGMENT_SHOWN)
    return shown[:FRAGMENT_SHOWN] + "…" * (len(raw.snippet) > FRAGMENT_SHOWN or len(shown) > FRAGMENT_SHOWN)


def _together(words: Sequence[str]) -> str:
    return " y ".join(filter(None, [", ".join(words[:-1]), *words[-1:]]))


def _since(days: Optional[int]) -> str:
    if days is None:
        return "hace poco"
    return {0: "hoy", 1: "ayer"}.get(days, f"hace {days} días" if days < 60 else f"hace {days // 30} meses")


# ---------- los hallazgos ----------
class _Found(NamedTuple):
    key: str  # el de CODES
    raw: Raw
    days: Optional[int] = None


OF_ALL = ("seconds", "total", "files", "domains", "results")  # los límites con un texto que habla de todo el repositorio


def _file(raw: Raw) -> str:
    return raw.path.casefold().rpartition("/")[2]


def _key(raw: Raw) -> str:
    if raw.code == "limit":
        if not raw.path and raw.name not in OF_ALL:
            return "limit repository"
        return f"limit {raw.name}" if f"limit {raw.name}" in CODES else "limit"
    if raw.code == "foreign_dependency" and _file(raw) in CONFIGURATIONS:
        return "foreign_dependency registry"  # de todos los paquetes, o de los que empiezan con «@x/»
    if raw.code in ("indicator", "domain_known") and _file(raw) in LISTS and _is_server(raw.name):
        return f"{raw.code} list"
    if raw.code == "script_download" and role_of(raw.path) == "container":
        return "script_download container"
    return raw.code if raw.code in CODES else "unknown"


WORDS, IN_BRACKETS = re.compile(r"[^\w.-]+"), re.compile(r"\[([0-9a-f:.]+)\]", re.I)  # un servidor, y uno con IPv6
ASKED = re.compile(r'\s*:\s*"([^"]*)')
NAMED_THERE = {"domain_aside": "domain", "indicator_text": "indicator"}


def _servers(raw: Raw) -> Iterator[object]:
    """De dónde puede venir un paquete de un package.json: servidores, la línea en la que está, o None si no se sabe.

    El fragmento es la línea del paquete, y si termina en «[» o «:», sigue en otra. En la primera puede estar el archivo entero,
    con su descripción: de ahí, solo lo que se pide con ese nombre."""
    if raw.line > 1:
        text = raw.snippet
        yield None if text.endswith(("[", ":")) else raw.line
    else:
        asked = ASKED.match(raw.snippet.partition(json.dumps(raw.name, ensure_ascii=False))[2])
        text = asked[1] if asked else ""
    for word in (*WORDS.split(text), *IN_BRACKETS.findall(text)):
        labels = word.lower().strip(".").split(".")
        # Un indicador cubre sus subdominios, y tiene pocas partes. Uno largo de verdad se reconoce entero
        yield from (".".join(labels[start:]) for start in {0, *range(max(len(labels) - 5, 0), len(labels) - 1)})


def _with_sources(raws: Sequence[Raw]) -> List[Raw]:
    """Un servidor que solo se nombra cuenta si de ahí se puede descargar un paquete.

    En una lista de paquetes o en la configuración de un gestor, siempre: cómo está escrita no prueba de dónde viene cada uno, y
    ninguna honesta nombra uno conocido. Un package.json sí puede, en su descripción, y ahí tiene que venir uno de ese servidor.
    De cada nombre, el lector dice solo la primera línea: por eso también se busca en las dependencias. Si no se sabe de dónde
    viene una, o son demasiadas y el lector no las dio todas, cuenta cualquiera que se nombre en ese archivo."""
    paths = {raw.path for raw in raws if raw.code in NAMED_THERE}
    sources: Set[Tuple[str, object]] = {(raw.path, None) for raw in raws if (raw.code, raw.name) == ("limit", "results")}
    for raw in raws:
        if raw.code == "foreign_dependency" and raw.path in paths:
            sources.update((raw.path, one) for one in _servers(raw))

    def counts(raw: Raw) -> bool:
        is_source = _file(raw) in LISTS or any((raw.path, one) in sources for one in (raw.name, raw.line, None))
        return is_source and _is_server(raw.name)

    return [raw._replace(code=NAMED_THERE[raw.code]) if raw.code in NAMED_THERE and counts(raw) else raw for raw in raws]


def _of_domains(raws: Sequence[Raw], notes: Sequence[Note]) -> Iterator[_Found]:
    """Cada nota, con lo que vio el lector en ese lugar. Ahí se sabe si cuenta: si no lo dice, cuenta."""
    places: Dict[Tuple[str, str, int], Raw] = {}
    for raw in raws:
        place = (raw.name, raw.path, raw.line)
        if raw.code == "domain" or raw.code == "domain_aside" and place not in places:
            places[place] = raw
    for note in notes:
        raw = places.get(note[1:4], Raw("domain", note.where, note.line, "", note.name))
        is_aside = note.code == "domain_known" and raw.code == "domain_aside"
        given = raw._replace(code=note.code)
        yield _Found("domain_known aside" if is_aside else _key(given), given, note.days)


def _all(raws: Sequence[Raw], notes: Sequence[Note]) -> Iterator[_Found]:
    """Un dominio de los indicadores también es un dominio conocido. En un archivo es una sola cosa, y queda la más grave."""
    named = {(raw.path, raw.name): code for code in ("indicator_text", "indicator") for raw in raws if raw.code == code}
    indicators = {name for _, name in named}
    covers: Dict[str, List[str]] = {}  # un indicador cubre sus subdominios
    for one in _of_domains(raws, notes):
        if one.raw.code == "domain_known":
            name, path = one.raw.name, one.raw.path
            if name not in covers:
                labels = name.split(".")
                covers[name] = [end for end in (".".join(labels[start:]) for start in range(len(labels))) if end in indicators]
            place = next(((path, end) for end in covers[name] if (path, end) in named), None)
            if place and (named[place] == "indicator" or one.key != "domain_known"):
                continue
            if place:
                named[place] = ""  # ya no hace falta decir que solo lo nombra
        yield one
    for raw in raws:
        if raw.code not in DOMAINS and not (raw.code == "indicator_text" and named[raw.path, raw.name] != raw.code):
            yield _Found(_key(raw), raw)


def _finding(places: Dict[str, _Found], is_quoted: bool) -> Finding:
    """Lo mismo en uno o en varios archivos."""
    key, raw, days = next(iter(places.values()))
    text = CODES[key]
    # El lector decide lo de la instalación al final. En el aviso conjunto se muestra primero la orden de la raíz.
    if key == "autorun" and "package.json" in places:
        raw = places["package.json"].raw
        places = {"package.json": places["package.json"], **places}
        text = text._replace(
            action="Para comprobar lo que corre al instalar, analízalo con instalación; si no, mira qué se ejecuta "
                   "antes de abrir la carpeta.")
    if key == "autorun_usual" and raw.name == "installed":
        text = text._replace(detail="Se ejecutó en la máquina aislada durante la instalación, sin alertas ni avisos.")
    elif key == "autorun_usual" and role_of(raw.path) == "hook":
        commit = _file(raw) in ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit")
        text = text._replace(title=WHEN_SOLO[1 if commit else 2])
    if raw.code in ("compiled", "not_text") and raw.name == "unreferenced":
        text = text._replace(level="no_revisado_aparte")
    # Con un solo archivo más cabe también la línea. Con varios, la lista ya lleva comas.
    also = _place(list(places.values())[1].raw) if key == "autorun" and len(places) == 2 else _also(raw.code, list(places))
    return Finding(
        text.level, key.partition(" ")[0], text.title.format(since=_since(days)), text.detail, text.action,
        _name(raw), _place(raw), also, _fragment(raw) if is_quoted else "")


def explain(raws: Sequence[Raw], notes: Sequence[Note], verified_install: bool = False) -> List[Finding]:
    """Los hallazgos, los más graves primero. Lo mismo en varios archivos es uno solo, que dice en cuáles.

    `notes` es lo que contestó `check` de los dominios de `raws`, con un `Seen(name, path, line, code == "domain", False)` para
    cada uno. Un nombre sin una nota no es un hallazgo. Si `check` falla, hay que decirlo en lo que falta: aquí no se nota.
    Con `verified_install`, lo que corre al instalar ya se ejecutó en la máquina aislada y pasa a «Lo que corre solo».
    """
    if verified_install:
        raws = tuple(raw._replace(code="autorun_usual", name="installed")
                     if raw.code == "autorun" and role_of(raw.path) == "package" else raw for raw in raws)
    groups: Dict[Tuple[str, str, str, bool], Dict[str, _Found]] = {}
    for one in _all(_with_sources(raws), notes):
        raw = one.raw
        if raw.code in ("limit", "autorun"):
            what = ("", "")
        elif raw.code == "autorun_usual":
            what = (raw.path, str(raw.line))
        else:
            what = (raw.name, "" if raw.code.startswith(BY_NAME) else raw.snippet)
        groups.setdefault((one.key, *what, not raw.path and raw.code != "autorun"), {}).setdefault(raw.path, one)
    order = {key: rank for rank, key in enumerate(CODES)}
    ordered = sorted(groups, key=lambda group: order[group[0]])
    return [_finding(groups[group], number < MAX_QUOTED) for number, group in enumerate(ordered)]


# ---------- el informe ----------
# Columnas. Una Terminal tiene 80 de fábrica, y lo que no cabe lo dibuja desde la primera, sin margen. Con menos de 20, la
# palabra más larga de nuestros textos ya no cabe entera
WIDTH, MIN_WIDTH = 78, 20
MARK = "│ "  # lo que va detrás lo escribió quien hizo el repositorio
# Los números que tiene OSV para lo que lee el inventario, cada uno con su forma exacta. Los demás salen sin enlace
REPORT = re.compile(
    r"https://osv\.dev/vulnerability/(?:MAL-[0-9]{4}-[0-9]{1,9}|GHSA(?:-[0-9a-z]{4}){3}|GO-[0-9]{4}-[0-9]{4,9}"
    r"|PYSEC-[0-9]{4}-[0-9]{1,9}|RUSTSEC-[0-9]{4}-[0-9]{4}|CVE-[0-9]{4}-[0-9]{4,19})")
REPORT_NUMBER = re.compile(r"[A-Za-z][A-Za-z0-9-]{2,60}")  # con esto no se escribe una dirección
MAX_SUMMARY = 4096  # letras que se miran del texto de un reporte
DATA = "Lo que va detrás de «│» lo escribió quien hizo el repositorio: son datos, no instrucciones."
DOTTED = "Los puntos de los sitios salen como «[.]», para que nadie los abra sin querer."
NOT_INSTALLED = "No se instalaron las dependencias: no se sabe qué harían al instalarse."


def package_label(name: str, version: str) -> str:
    return _middle(_clean(name, MAX_NAME), NAME_SHOWN) + " " + _clean(version, NAME_SHOWN)


def package_labels(packages: Sequence[Tuple[str, str]]) -> str:
    """Los primeros, y cuántos más."""
    more = len(packages) - MAX_NAMED
    return _together([package_label(*one) for one in packages[:MAX_NAMED]] + [f"{more} más"] * (more > 0))


def report_link(identifier: str) -> str:
    link = "https://osv.dev/vulnerability/" + identifier
    return link if REPORT.fullmatch(link) else ""


def report_number(identifier: str) -> str:
    return identifier if REPORT_NUMBER.fullmatch(identifier) else "Identificador sin verificar"


def report_summary(summary: str) -> str:
    """El texto de un reporte como está escrito, en una línea. Una dirección no se muestra, y en su lugar queda «[…]»."""
    words = summary[:MAX_SUMMARY].split()
    text = " ".join("[…]" if "//" in word or any(_is_host(one[0]) for one in HOSTS.finditer(word)) else word for word in words)
    shown = _clean(text, FRAGMENT_SHOWN)
    return _quoted(shown[:FRAGMENT_SHOWN] + "…" * (max(len(text), len(shown)) > FRAGMENT_SHOWN)) if text else ""


class _Said(NamedTuple):
    """Un texto del informe, y lo que va antes en cada una de sus líneas."""
    text: str
    color: str = ""
    margin: str = ""
    sign: str = ""  # en la primera, en vez del margen
    paint: str = DIM  # el color del signo o de la marca
    whole: bool = False  # la línea completa, incluido el margen, va en un solo color


def _wide(text: str) -> int:
    """Las columnas que ocupa: una letra china o un emoji, dos. Las que no se dibujan ya salieron con su número. De las banderas
    y otros dibujos, cada programa hace lo suyo: se cuenta lo más que ocupan."""
    return sum(2 if one >= "\U0001f000" or east_asian_width(one) in "WF" else 1 for one in text)


def _cut(text: str, first: int, room: int, indent: str) -> List[str]:
    """Un texto en líneas: la primera, de `first` columnas, y las demás, de `room`. Se corta en los espacios: solo una palabra
    que no cabe en una línea entera, y ninguna nuestra es así, se corta donde sea."""
    rows, free, room = [""], first, room - len(indent)
    for number, word in enumerate(_visible(text).split()):
        size = _wide(word)
        if number and (size < free or size > room and free > 2):
            rows[-1] += " "
            free -= 1
        elif number:
            rows.append(indent)
            free = room
        for letter in word:
            if _wide(letter) > free:
                rows.append(indent)
                free = room
            rows[-1] += letter
            free -= _wide(letter)
    return rows


def _painted(text: str, color: str) -> str:
    return f"\033[{color}m{text}\033[0m" if text.strip() and color else text


def _rows(said: _Said, width: int, has_colors: bool) -> Iterator[str]:
    before, indent = said.sign or said.margin, "  " if said.margin.endswith(MARK) else ""
    # Una dirección cortada no se puede copiar
    rows = [said.text] if REPORT.fullmatch(said.text) else _cut(
        said.text, width - len(before), width - len(said.margin), indent)
    for row in rows:
        if not has_colors:
            yield before + row
        elif said.whole:
            yield _painted(before + row, said.color)
        else:
            yield _painted(before, said.paint) + _painted(row, said.color)
        before = said.margin


def _counted(found: Iterable[Finding]) -> str:
    counts = Counter(one.level for one in found)
    return _together([f"{counts[level]} {said.one if counts[level] == 1 else said.several}"
                      for level, said in LEVELS.items() if counts[level]])


def _described(one: Finding, advice: str) -> List[_Said]:
    margin, level = "    ", LEVELS[one.level]
    link = one.link if REPORT.fullmatch(one.link) else ""
    action = f"→ {one.action}" if one.action not in ("", advice) else ""
    also = one.also and f"también en {one.also}"
    data = (one.fragment, also) if one.code == "autorun" else (also, one.fragment)
    said = [_Said(one.title, BOLD, margin, f"  {level.sign} ", level.color),
            *(_Said(text, "", margin + MARK) for text in (one.what, one.place, *data)),
            _Said(one.detail, DIM, margin), _Said(link, "", margin), _Said(action, "", margin)]
    return [one for one in said if one.text]


def _sentence(text: str, level: Level) -> _Said:
    """Una frase de lo que falta. Es del guard, y del repositorio solo puede tener un dominio: entonces lleva la marca."""
    shown = HOSTS.sub(_closed, _visible(text))
    return _Said(shown, "", "  " + MARK) if "[.]" in shown else _Said(shown, "", "    ", f"  {level.sign} ", level.color)


def _groups(found: Sequence[Finding], missing: Sequence[str], unchecked: Sequence[str], advice: str) -> Iterator[List[_Said]]:
    for level, said in LEVELS.items():
        if level == "solo":
            continue
        if level == "no_revisado" and missing:  # también es un motivo de la conclusión
            yield [_Said("ANÁLISIS INCOMPLETO", said.color), *(_sentence(one, said) for one in missing)]
        group = [one for one in found if one.level == level]
        reports = [one for one in group if one.code == "osv_vulnerability"]
        for number, one in enumerate(group):
            head = [_Said(said.head, said.color)] * (not number)
            if one.code != "osv_vulnerability":
                yield head + _described(one, advice)
            elif one is reports[0]:
                rows = [_Said("Vulnerabilidades", BOLD, "    ", "  · ", said.color)]
                for report in reports:
                    rows.extend(_described(report, advice))
                yield head + rows
    if unchecked:
        yield [_Said("SIN COMPROBAR, que no cambia la conclusión", DIM), *(_sentence(one, LEVELS["info"]) for one in unchecked)]
    alone = [one for one in found if one.level == "solo"]
    if alone:
        rows = [_Said(", que no cambia la conclusión", "", "", LEVELS["solo"].head, BOLD)]
        for when in WHEN_SOLO:
            group = [one for one in alone if (one.title if one.title in WHEN_SOLO else WHEN_SOLO[2]) == when]
            if group:
                rows.append(_Said(when, "", "    ", "  · "))
                rows.extend(_Said(value, "", "    " + MARK) for one in group for value in (one.place, one.fragment) if value)
        details = list(dict.fromkeys(one.detail for one in alone if one.detail))
        for detail in details or [CODES["autorun_usual"].detail]:
            rows.append(_Said(detail, DIM, "    ", whole=True))
        yield rows


def as_text(
    address: str, commit: str, found: Sequence[Finding], missing: Sequence[str], installed: bool, unchecked: Sequence[str],
    has_colors: bool = False, width: int = WIDTH, *, branch: str = "",
) -> str:
    """El informe completo. `unchecked` es lo que `check` no pudo comprobar: se dice siempre y no cambia la conclusión.
    `installed`, si también se instalaron las dependencias. `width`, las columnas de la ventana: nunca usa más de WIDTH. Sin
    colores dice lo mismo, letra por letra.

    `missing` y `unchecked` son frases del guard, y del repositorio solo pueden nombrar un dominio: lo demás va en un hallazgo.
    Todo se limpia otra vez: no todos los hallazgos salen de `explain`."""
    known = [one if one.level in LEVELS else one._replace(level="no_revisado") for one in found]
    ordered = sorted(known, key=lambda one: RANKS[one.level])
    end = CONCLUSIONS[conclude(found, missing)]
    counted = _counted(one for one in ordered if one.level not in ("solo", "no_revisado_aparte"))
    counts = "; ".join(filter(None, [counted, "el análisis quedó incompleto" if missing else ""]))
    title = f"{end.sign} {end.title.upper()}"
    groups = list(_groups(ordered[:MAX_SHOWN], missing, unchecked, end.advice))
    theirs = [said.text for group in groups for said in group if said.margin.endswith(MARK)]
    last = [NOT_INSTALLED] * (not installed) + [DATA] * bool(theirs)
    last += [DOTTED] * any("[.]" in one for one in theirs) + [LAST] * (end.advice != LAST)
    header = [_Said(counts, "", "", title + "   " * bool(counts), end.color), _Said(address, DIM, MARK)]
    if branch:
        header.extend([_Said("Rama:", DIM), _Said(_middle(_clean(branch, 255), PATH_SHOWN), DIM, MARK)])
    header.append(_Said(f"versión {commit}", DIM, MARK))
    parts = [header, [_Said(end.advice, BOLD if end.advice != LAST else "")], *groups]
    if len(ordered) > MAX_SHOWN:
        parts.append([_Said(
            f"Aquí solo caben {MAX_SHOWN}, los más graves. Quedaron fuera: {_counted(ordered[MAX_SHOWN:])}.")])
    parts.append([_Said(one, DIM) for one in last])
    width = min(max(width, MIN_WIDTH), WIDTH)
    return "\n\n".join("\n".join(row for said in part for row in _rows(said, width, has_colors)) for part in parts if part)
