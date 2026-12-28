"""Oculta credenciales en los textos que se guardan o se muestran."""
import re
from typing import List, Match

# Credenciales. Cada patrón conserva el grupo `kept` y oculta lo que sigue. Se aplican en orden.
# Los nombres solo se buscan al inicio de una palabra: si no, un texto largo tardaría minutos.
NAME = (
    r"(?<![\w-])(?=[\w-]*(?:(?P<auth>AUTH)|TOKEN|SECRET|PASSWORD|PASSWD|PASS(?![\w-])|API[_-]?KEY|[_-]KEY"
    r"|(?<=_)PASS_(?!THROUGH|COUNT)"  # DB_PASS_PROD, y no COMPASS_X ni BYPASS_CACHE
    r"|PRIVATE|CREDENTIAL|_PWD(?![\w-])))"
)
# \0 marca dónde se cortó el texto: lo que ahí sigue abierto se oculta aunque no se vea su final.
QUOTED = r"\\?\"[^\"\n]*[\"\0]|\\?'[^'\n]*['\0]"
VALUE = rf"(?:{QUOTED}|[^\s;]+?(?=[\"']?(?:[\s;]|\Z)))"
# En «auth: {token: abc}» el secreto es el del último nombre: los anteriores también se ocultan.
INNER_NAMES = r"(?:[^\s;]*(?::|[ \t]+=+)[ \t]+)*"
# «Authorization: Basic abc»: el esquema se oculta junto con el valor.
SCHEME = r"(?(auth)(?:[\w-]+[ \t]+(?![^\s;]*:[ \t]))?)"
HIDDEN = "<oculto>"
URL_PART = r"[^\s/:@?#\"'`;|&<>]"  # del usuario o de la clave. Después de un «?» ya no hay: es el dominio, y se muestra
SECRETS = [re.compile(pattern, re.I | re.A) for pattern in (
    r"(?P<kept>://)[^\s/]*\0",
    r"\b(?P<kept>Bearer[ \t]+)[^\s\"']+",
    # https://TOKEN:x-oauth-basic@ y https://TOKEN:x@: el secreto es el usuario. Uno así de largo no es un nombre.
    rf"(?P<kept>://){URL_PART}+(?=:x-oauth-basic@)",
    rf"(?P<kept>://){URL_PART}{{16,}}(?=:{URL_PART}+@)",
    r"(?P<kept>://[^\s/:@]*:)[^\s/]+(?=@)",  # https://usuario:clave@
    rf"(?P<kept>://){URL_PART}{{16,}}(?=:?@)",  # https://TOKEN@
    # curl -u usuario:clave. Con un límite, para no recorrer el resto por cada «-u».
    r"(?<![\w-])(?P<kept>(?:-[a-z]*u|--user)[ \t=]+(?![ \t=])(?P<quote>[\"'])?[^\s:\"']{0,200}:(?!//))"
    rf"(?(quote)[^\"'\n]+|(?:{QUOTED}|[^\s\"']+))",
    # NOMBRE=valor y NOMBRE: valor. Primero el valor entre comillas, para no recorrer el resto
    # de la línea por cada nombre. En «AUTH= curl …» no hay esquema: curl es la orden.
    # Con (?![ \t]), aquí y en curl, lo que separa se recorre una sola vez.
    NAME + rf"(?P<kept>[\w-]+\\?[\"']?(?P<spaced>[ \t]+)?:?=+>?[ \t]*(?![ \t]))"
    rf"(?:{QUOTED}|{INNER_NAMES}(?(spaced){SCHEME}){VALUE})",
    NAME + r"(?<!://)(?P<kept>[\w-]+\\?[\"']?[ \t]*:(?!=)[ \t]*(?![ \t]))"
    rf"(?!(?:Bearer[ \t]+)?{HIDDEN})(?:{QUOTED}|{INNER_NAMES}{SCHEME}{VALUE})",
    NAME + r"(?P<kept>--[\w-]+[ \t]+)(?![-|&<>]|\w+://)" + VALUE,  # --nombre valor
    NAME + r"(?P<kept>(?<=:)_[\w-]+[ \t]+)(?![-|&<>])" + VALUE,  # npm config set //servidor/:_authToken valor
    # fish: «set -gx NOMBRE valor…». Lo que está entre paréntesis es una orden, no el valor.
    rf"(?P<kept>(?<![\w-])set(?:env)?(?:[ \t]+-[\w-]+){{0,8}}[ \t]+{NAME}[\w-]+[ \t]+)(?![|&(]){VALUE}[^\n;|&()]*",
)]

# --- Valores que ocupan varias líneas ---

PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY[A-Z ]{0,10}-----")
# Lo que queda de esa línea y las que siguen, mientras parezcan de una llave.
KEY_LINES = re.compile(
    r"[^\n]*(?:\n[ \t#]*(?:(?:[A-Za-z0-9+/=]{20,}|(?:Proc-Type|DEK-Info):[^\n]*)[ \t]*)?\\?(?=\n|\Z)){0,400}")
# Lo que sigue a «Bearer», a «X-Api-Key:» o a «curl -u usuario:», si está en otra línea.
CONTINUED = re.compile(rf"""
    (?P<kept>(?:\bBearer|{NAME}[\w-]+:|(?<![\w-])(?:-[a-z]*u|--user)[ \t=]+["']?[^\s:"'=]{{0,200}}:)[ \t]*)
    (?P<value>(?:\\\n[ \t]*){{1,9}}(?!Bearer\b)[^\s"']*)    # «Bearer» no es el valor: viene después
""", re.I | re.A | re.X)
SPACE = r"(?:[ \t]+(?:\\\n[ \t]*){0,9}|(?:\\\n[ \t]*){1,9})"
# Lo que va antes del valor de una credencial, o un texto donde una comilla no abre nada.
BEFORE_VALUE = re.compile(rf"""
    (?P<name>
        (?P<fish>(?<![\w-])set(?:env)?(?:{SPACE}-[\w-]+){{0,8}}{SPACE})?
        (?P<around>["'](?=[^"'\n]*\n))?          # "NOMBRE=valor", con una comilla que sigue en otra línea
        {NAME}(?P<option>--)?[\w-]+
        (?(fish){SPACE}(?![|&(])|(?(option)(?:=|{SPACE})|\+?=))
    )
    | \\[^\n]                                   # con \ delante, una comilla no abre nada
    | ^[ \t]*\#[^\n]*                            # un comentario
    | "[^"\\\n]*(?:\\[^\n][^"\\\n]*){{0,999}}" | '[^'\n]*'    # un texto que se cierra en su línea
""", re.I | re.A | re.M | re.X)
COMMAND = re.compile(r'"?(?:\$\(|`)')
# Las partes de una palabra, como las lee la Terminal. Una comilla sin cerrar llega hasta el final.
PIECE = re.compile(r"""\\\n[ \t]*|\\.|"[^"\\]*|'[^']*'?|[^\s;"'\\]+""", re.S)
ESCAPED = re.compile(r"""\\.?[^"\\]*""", re.S)
NEXT_WORD = re.compile(rf"{SPACE}(?![|&(])")


def redact_lines(lines: List[str]) -> List[str]:
    """Las mismas líneas de un archivo, sin las credenciales que ocupan varias.

    Hace falta el archivo completo: una línea del medio no dice de qué es parte. Lo demás lo oculta `redact`.
    """
    text = CONTINUED.sub(lambda found: found["kept"] + _hide(found["value"]), _hide_keys("\n".join(lines)))
    done = []
    copied = start = 0
    while True:
        match = BEFORE_VALUE.search(text, start)
        if not match:
            return "".join([*done, text[copied:]]).split("\n")
        start = match.end()
        if match["name"]:
            start = _end_of_value(text, match)
            done += [text[copied:match.end()], _hide(text[match.end():start])]
            copied = start


def _hide_keys(text: str) -> str:
    done = []
    copied = 0
    for key in PRIVATE_KEY.finditer(text):
        if key.start() < copied:
            continue
        end = text.find("-----", key.end())
        if end < 0 or not text.startswith("-----END", end):  # sin su final no puede ocultar todo lo que sigue
            end = KEY_LINES.match(text, key.end()).end()
        done += [text[copied:key.end()], _hide(text[key.end():end])]
        copied = end
    return "".join([*done, text[copied:]])


def _hide(value: str) -> str:
    return "\n".join([HIDDEN] * (value.count("\n") + 1)) if value else ""


def _end_of_value(text: str, before: Match[str]) -> int:
    limit = len(text)
    if COMMAND.match(text, before.end()):  # sus comillas no se entienden, y no pueden ocultar las líneas que siguen
        line_end = text.find("\n", before.end())
        limit = line_end if line_end >= 0 else limit
    if before["around"]:
        end = text.find(before["around"], before.end(), limit)
        return end if end >= 0 else limit
    end = _end_of_word(text, before.end(), limit)
    while before["fish"]:  # todas las palabras son valores
        space = NEXT_WORD.match(text, end, limit)
        following = _end_of_word(text, space.end(), limit) if space else end
        if not space or following == space.end():
            break
        end = following
    return end


# Un solo patrón también serviría, pero Python guarda algo por cada repetición: con un archivo
# hostil de 500 KB gastaba más de 200 MB.
def _end_of_word(text: str, position: int, limit: int) -> int:
    while True:
        piece = PIECE.match(text, position, limit)
        if not piece:
            return position
        position = piece.end()
        if piece[0].startswith('"'):
            while text.startswith("\\", position, limit):
                position = ESCAPED.match(text, position, limit).end()
            position = min(position + 1, limit)  # la comilla que cierra


def redact(text: str, cut: bool = False) -> str:
    """Oculta credenciales y resume los bloques de espacios que esconden texto.

    Con `cut`, el texto es solo el comienzo de otro más largo y puede terminar a mitad de una credencial.
    """
    end = "\0" if cut else ""
    for pattern in SECRETS:
        text = pattern.sub(rf"\g<kept>{HIDDEN}", text + end).rstrip("\0")
    return re.sub(r"\s{30,}", lambda run: f"⟨{len(run[0])} espacios⟩", text.replace("\t", "  "))
