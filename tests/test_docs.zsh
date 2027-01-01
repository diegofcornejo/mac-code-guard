# Los documentos, contra el código: lo que mandan correr existe, y en el repositorio no queda nada personal.

GUIDES=(
  README.md AGENTS.md CLAUDE.md CHANGELOG.md
  docs/{instalacion-con-agente,instalacion-manual,como-funciona,desarrollo,indicadores,diseno}.md
)

# Los archivos que se publican. En la copia que usa tests/all.zsh, sin .git, son todos.
published() {
  if [[ -e $REPO/.git ]]; then
    git -C "$REPO" -c core.quotePath=off ls-files -co --exclude-standard
  else
    (cd "$REPO" && print -rl -- **/*(D.))
  fi
}

# every_file: deja en FILES los archivos que se publican. Falla si no se pudieron buscar, si no hay ninguno o si git escribe
# el nombre de uno entre comillas, porque así no es su ruta y la búsqueda se lo saltaría.
every_file() {
  local list
  local -a quoted
  list=$(published) && [[ -n $list ]] || return
  FILES=(${(f)list})
  quoted=(${(M)FILES:#\"*})
  (( ! $#quoted ))
}

# every_document: deja en DOCUMENTS los que lee una persona o su agente, con su ruta completa.
every_document() {
  local -a FILES
  every_file || return
  DOCUMENTS=("$REPO/"${^${(M)FILES:#(*.md|docs/*.html)}})
}

# every_program: deja en PROGRAMS los programas que se instalan y los que instalan.
every_program() {
  local -a FILES
  every_file || return
  PROGRAMS=("$REPO/"${^${(M)FILES:#((src|app|install)/*|install.zsh)}})
}

# search PATRÓN RUTA…: las líneas con PATRÓN, que es de Python. No sale con error si no hay ninguna.
search() {
  "$PYTHON" -I -B -c '
import re, sys
from pathlib import Path
pattern = re.compile(sys.argv[1], re.I)
for path in sys.argv[2:]:
    text = Path(path).read_bytes().decode("utf-8", "replace") if Path(path).is_file() else ""
    for number, line in enumerate(text.splitlines(), 1):
        if pattern.search(line):
            print(f"{path}:{number}: {line.strip()[:200]}")' "$@"
}

# La carpeta personal de alguien. Un ejemplo se escribe /Users/tu-usuario. En las pruebas hay nombres inventados.
personal() {
  local -a FILES
  every_file || return
  search '/Users/(?!tu-usuario\b)' "$REPO/"${^FILES:#tests/*}
}

# En las listas de dominios hay nombres como «sos.pl».
voseo() {
  local -a FILES
  every_file || return
  FILES=(${FILES:#src/repos/data/*})
  local words='vos|sos|podés|tenés|querés|sabés|debés|hacés|elegí|ejecutá|abrí|corré|instalá|verificá|ingresá'
  words+='|hacé|poné|mirá|usá|pegá|copiá|cerrá|revisá|avisá|borrá|dejá|probá|agregá|buscá|guardá|esperá'
  search "\\b($words)\\b" "$REPO/"${^FILES:#tests/test_docs*.zsh}
}

nothing() {
  [[ -z $1 ]] || { print -r -- "$1"; return 1; }
}

# finds_nothing BÚSQUEDA: buscó en el repositorio y no encontró nada.
finds_nothing() {
  local found
  found=$($1) || { print -r -- "No se pudo buscar: $1"; return 1; }
  nothing "$found"
}

# fails_with VARIABLE=VALOR… ORDEN…: con esas variables, la orden falla.
fails_with() {
  while [[ $1 == *=* ]]; do
    local "$1"
    shift
  done
  not "$@" 2>/dev/null
}

# Si no, una falla pasaría como «no hay nada».
test_a_search_that_cannot_run_fails() {
  make_home
  local search
  mkdir "$T/"{no-list,empty,unreadable}
  print -r -- 'esto no es git' > "$T/no-list/.git"
  print -r -- nada > "$T/no-list/a.md"
  print -r -- nada > "$T/unreadable/README.md"
  for search in personal voseo first_person old_name; do
    chmod 600 "$T/unreadable/README.md"
    REPO=$T/unreadable finds_nothing $search
    fails_with PYTHON=/usr/bin/false REPO=$T/unreadable finds_nothing $search
    fails_with REPO=$T/no-list finds_nothing $search
    fails_with REPO=$T/empty finds_nothing $search
    chmod 0 "$T/unreadable/README.md"
    fails_with REPO=$T/unreadable finds_nothing $search
  done
  # git escribe entre comillas los nombres con una comilla: no es la ruta de ningún archivo, y no se buscaría en él.
  git init -q "$T/quoted"
  mkdir "$T/quoted/src"
  print -r -- nada | tee "$T/quoted/a.md" > "$T/quoted/src/a.zsh"
  for search in every_file every_document every_program; do
    REPO=$T/quoted $search
    fails_with REPO=$T/no-list $search
    fails_with REPO=$T/empty $search
  done
  print -r -- nada > "$T/quoted/a\"b.md"
  for search in every_file every_document every_program; do
    fails_with REPO=$T/quoted $search
  done
}

test_nothing_personal() {
  make_home
  print -rl -- 'Por ejemplo, /Users/tu-usuario/clon.' 'El clon está en /Users/ana/clon.' > "$T/README.md"
  [[ $(REPO=$T personal) == "$T/README.md:2: "* ]]
  finds_nothing personal
}

# Un ícono puede llevar la fecha, el programa con el que se hizo o un comentario. El nuestro solo lleva los dibujos, en todos
# los tamaños, y de cada uno sus lados y su espacio de color.
test_icon_does_not_say_who_made_it() {
  "$PYTHON" -I -B - "$REPO/app/AppIcon.icns" <<'EOF'
import plistlib
import struct
import sys
from pathlib import Path

data = Path(sys.argv[1]).read_bytes()
assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
parts, place = {}, 8
while place < len(data):
    name, size = struct.unpack(">4sI", data[place:place + 8])
    parts[name.decode()], place = data[place + 8:place + size], place + size
words = {text for text in plistlib.loads(parts.pop("info"))["$objects"] if isinstance(text, str)}
assert words == {"$null", "name", "assetcatalog-reference", "icon"}, words
assert set(parts) == {"ic04", "ic05", "ic07", "ic08", "ic09", "ic10", "ic11", "ic12", "ic13", "ic14"}, set(parts)
for name, part in parts.items():
    if name in ("ic04", "ic05"):  # los de 16 y 32 puntos son solo colores
        assert part[:4] == b"ARGB", name
        continue
    assert part[:8] == b"\x89PNG\r\n\x1a\n", name
    place = 8
    while place < len(part):
        size, kind = struct.unpack(">I4s", part[place:place + 8])
        body, place = part[place + 8:place + 8 + size], place + size + 12
        assert kind in (b"IHDR", b"sRGB", b"eXIf", b"IDAT", b"IEND"), f"{name} trae {kind}"
        if kind == b"eXIf":
            tags = [struct.unpack(">H", body[at:at + 2])[0] for at in range(28, 64, 12)]
            assert len(body) == 68 and tags == [0xA001, 0xA002, 0xA003], f"{name}: {body}"
EOF
}

# Quien tiene la Mac en otro idioma no encuentra un nombre escrito solo en español.
test_guides_name_the_macos_window_in_both_languages() {
  "$PYTHON" -I -B - "$REPO/docs/instalacion-con-agente.md" "$REPO/docs/instalacion-manual.md" <<'EOF'
import re
import sys
from pathlib import Path

ROWS = (  # en inglés, y en español de España y de Latinoamérica
    ("Bypass System Protections", "Eludir protecciones del sistema", "Invalidar protecciones del sistema"),
    ("Choose Folders", "Seleccionar carpetas"),
    ("OK",),
    ("Turn On Full Disk Access", "Activar acceso total al disco", "Activar acceso completo al disco"),
    ("Modify Settings",),
    ("Quit & Reopen", "Salir y volver a abrir", "Cerrar y volver a abrir"),
)
for name in sys.argv[1:]:
    step = re.search(r"^### (?:Paso )?5\..*?(?=^### )", Path(name).read_text(), re.M | re.S).group()
    table = [line for line in step.splitlines() if line.strip().startswith("|") and "**" in line]
    for names in ROWS:
        if not any(all(f"**{text}**" in line for text in names) for line in table):
            sys.exit(f"{name}: ninguna fila tiene {names}")
    for text in ("(Full Disk Access)", "Acceso completo al disco", "Choose Folders for “MacCodeGuard.app”"):
        if text not in " ".join(step.split()):
            sys.exit(f"{name}: falta {text}")
EOF
}

test_no_voseo() {
  make_home
  print -r -- 'Primero Elegí una carpeta.' > "$T/README.md"
  [[ $(REPO=$T voseo) == *README.md:1:* ]]
  finds_nothing voseo
}

# first_person: los textos que lee la persona y hablan como si el programa fuera alguien: «no pude leer». De los programas mira lo
# que muestran, sin los comentarios. De los documentos, todo menos lo que dice la persona o su agente: los bloques para copiar, las
# citas, las preguntas y, en la guía del agente, lo que va entre «».
first_person() {
  local -a FILES
  every_file || return
  print -rl -- $FILES | "$PYTHON" -I -B -c '
import io, re, sys, tokenize
from pathlib import Path

# Casi todo lo que termina así es «yo» o «nosotros» en pasado o en futuro. Estas palabras no: si otra da una falsa alarma, va aquí.
OTHERS = "qué porqué así aquí ahí allí sí esté caché dé demos últimos legítimos próximos mínimos máximos".split()
WORDS = re.compile(r"(?<![\w@-])(?:(?!(?:" + "|".join(OTHERS) + r")\b)\w+(?:[éí]|[aei]mos)|yo|me|mi|mis|conmigo|nosotros|nuestr[oa]s?|"
                   r"soy|somos|dime|avísame|déjame|pude|puse|hice|puedo|tengo|hago|sigo|voy|estoy|creo|quiero|necesito|dejo|"
                   r"guardo|busco|encuentro|entiendo|conozco|reconozco|reviso|pregunto|recomiendo|muestro|leo|veo)(?![\w-])", re.I)
# Un botón del menú y la casilla de LuLu.
SAID_BY_THE_PERSON = re.compile(r"Ya revisé (?:el cambio|estos)|No me interesa, no me lo recuerdes")

def blank(found):
    return re.sub(r"[^\n]", " ", found.group())

def shown_by_python(text):
    """Las líneas con los textos que no son la explicación de una función."""
    lines, starts = [""] * (text.count("\n") + 2), True
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.STRING and not starts:
            for number, line in enumerate(token.string.split("\n"), token.start[0]):
                lines[number - 1] += " " + line
        if token.type not in (tokenize.COMMENT, tokenize.NL):
            starts = token.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING)
    return "\n".join(lines)

def said(name, text):
    if name.endswith(".md"):
        patterns = [r"^\s*```.*?^\s*```", r"^\s*>.*$", r"`[^`\n]*`", r"¿[^?]*\?"]
        if name.endswith("con-agente.md"):
            patterns.append(r"«(?:[^«»]|«[^«»]*»)*»")
        for pattern in patterns:
            text = re.sub(pattern, blank, text, flags=re.M | re.S if "```" in pattern else re.M)
        return text
    if name.endswith(".py"):
        return shown_by_python(text)
    return re.sub(r"(?m)(?:^|(?<=\s))//.*$" if name.endswith(".swift") else r"(?m)(?:^|(?<=\s))#(?=[ !]|$).*$", "", text)

for name in sys.stdin.read().splitlines():
    if re.match(r"(src|install|app/bar)/.*\.(py|zsh|sh|swift)$|README\.md$|docs/[^/]*\.md$", name):
        text = said(name, (Path(sys.argv[1]) / name).read_text(encoding="utf-8"))
        for number, line in enumerate(text.split("\n"), 1):
            words = WORDS.findall(SAID_BY_THE_PERSON.sub("", line))
            if words:
                print(f"{name}:{number}: {chr(44).join(words)}: {line.strip()[:200]}")' "$REPO"
}

test_programs_do_not_speak_in_first_person() {
  make_home
  mkdir -p "$T/"{src,docs,install,app/bar}
  local wrong right
  for wrong in 'No pude leer eso.' 'No sé qué es.' 'Lo intenté otra vez.' 'macOS no me deja.' 'No lo hemos probado.' '¿Qué hago?' \
               'Somos dos.' 'No soy de Apple.' 'Avísame después.' 'Déjame ver.'; do
    print -r -- "print -r -- '$wrong'" | tee "$T/src/a.zsh" > "$T/install/a.zsh"
    print -r -- "say(f'$wrong')  # nada" > "$T/src/a.py"
    print -r -- "say(\"$wrong\")  // nada" > "$T/app/bar/a.swift"
    [[ $(REPO=$T first_person | cut -d: -f1 | tr '\n' ' ') == 'app/bar/a.swift install/a.zsh src/a.py src/a.zsh ' ]] ||
      { print -r -- "No se dio cuenta: $wrong"; return 1; }
  done
  print -r -- 'No pude leer eso.' > "$T/docs/a.md"
  rm "$T/"{src,install,app/bar}/*
  [[ $(REPO=$T first_person) == 'docs/a.md:1: pude: '* ]]
  for right in 'No se pudo leer eso.' 'Mira qué hay aquí, así sí.' 'Los mismos de los últimos días.'; do
    print -rl -- '# aquí miré' "print -r -- '$right'  # lo que encontré" > "$T/src/a.zsh"
    print -rl -- '// aquí miré' "say(\"$right\")  // lo que encontré" > "$T/app/bar/a.swift"
    print -rl -- '"""Lo que miré."""' 'def f():' '    """No sé."""' "    say('$right')  # no sé" > "$T/src/a.py"
    print -rl -- "$right ¿Lo puse yo?" '> No lo hice yo.' '```' 'mi Mac' '```' > "$T/docs/a.md"
    REPO=$T finds_nothing first_person
  done
  finds_nothing first_person
}

# old_name: dónde quedó el nombre que el programa tenía antes, en el contenido o en el nombre de un archivo, escrito de
# cualquier forma y aunque siga en otra línea. También el nombre de su archivo principal con la terminación de antes. No mira
# en qué carpeta está el clon.
old_name() {
  local -a FILES
  every_file || return
  print -rl -- $FILES | "$PYTHON" -I -B -c '
import re, sys
from pathlib import Path
pattern = re.compile(r"random[\W_]{0,3}mac[\W_]{0,3}guard|mac-code-guard\.sh\b", re.I)
for name in sys.stdin.read().splitlines():
    if name.startswith("docs/superpowers/"):  # las notas de quien lo construyó, que no se publican
        continue
    if pattern.search(name):
        print(f"{name}: el nombre del archivo")
    path = Path(sys.argv[1], name)
    text = path.read_bytes().decode("utf-8", "replace") if path.is_file() else ""
    for found in pattern.finditer(text):
        print(f"{name}:{text[:found.start()].count(chr(10)) + 1}: {found[0]!r}")' "$REPO"
}

test_old_name_is_gone() {
  make_home
  local old=random
  mkdir "$T/$old-mac-guard"
  print -rl -- "$old-mac-guard" "${old:u}_MAC_GUARD" "${(C)old}MacGuard.app" "${(C)old}\\ Mac\\ Guard" "$old" 'mac guard' \
    mac-code-guard.'sh' 'mac-code-guard.zsh, mac-guard y un número random' > "$T/$old-mac-guard/a"
  print -r -- nada > "$T/$old-mac-guard/${old}_mac_guard.md"
  [[ $(REPO=$T/$old-mac-guard old_name | cut -d: -f1,2 | tr '\n' ' ') == \
    "a:1 a:2 a:3 a:4 a:5 a:7 ${old}_mac_guard.md: el nombre del archivo " ]]
  finds_nothing old_name
}

test_every_document_is_there() {
  local name
  for name in $GUIDES; do
    [[ -s $REPO/$name ]] || { print -r -- "Falta $name"; return 1; }
  done
}

# cited PATRÓN: cada texto distinto que coincide en los documentos, sin contar las direcciones de internet.
cited() {
  local -a DOCUMENTS
  every_document || return
  sed -E 's#https?://[^ )>]*##g' $DOCUMENTS | grep -oE "$1" | sort -u
}

# known OPCIÓN PROGRAMA: PROGRAMA, que es un archivo, tiene esa opción.
known() {
  grep -qE -- "(^|[^a-z-])$1([^a-z-]|\$)" "$2" || { print -r -- "«$1» no existe en ${2#$REPO/}"; return 1; }
}

test_commands_exist() {
  local line name option
  local -a lines
  test_every_document_is_there

  lines=(${(f)"$(cited '(install|src|app|tests|launchd|docs)/[A-Za-z0-9_./-]*[A-Za-z0-9_]')"})
  (( $#lines ))
  for name in $lines; do
    # En su copia, tests/all.zsh parte los archivos de muchas pruebas: test_x.py pasa a ser test_x__0.py y los demás.
    [[ -e $REPO/$name || -e $REPO/${name:r}__0.${name:e} ]] || { print -r -- "No existe: $name"; return 1; }
  done

  # Las del comando, según su propia ayuda
  make_home
  guard --help
  print -r -- "$OUT" > "$T/help"
  lines=(${(f)"$(cited 'mac-code-guard(\.zsh)?["'\'']? --[a-z-]+')"})
  (( $#lines ))
  for line in $lines; do
    known "${line##* }" "$T/help"
  done

  # Las de los scripts, que pueden ir después de otros datos
  lines=(${(f)"$(cited '(install/|/)[a-z-]+\.zsh["'\'']?( [^ `]+)* --[a-z-]+')"})
  (( $#lines ))
  for line in $lines; do
    name=${${line%%.zsh*}:t}.zsh
    for option in ${(M)${=line}:#--*}; do
      known "$option" "$REPO"/(install|src)/$name
    done
  done

  lines=(${(f)"$(cited '`(mcg|mac-code-guard) npm-guard [a-z]+')"})
  (( $#lines ))
  for line in $lines; do
    known "${line##* }" "$REPO/src/npm-guard/npm-guard.zsh"
  done
}

# commented RUTA…: los comentarios en un bloque para pegar. Los bloques «text» no se pegan en la Terminal.
commented() {
  "$PYTHON" -I -B -c '
import re, sys
from pathlib import Path
for path in sys.argv[1:]:
    language = None
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if fence := re.match(r"\s*```(\w*)", line):
            language = fence[1] if language is None else None
        elif language not in (None, "text") and re.search(r"(^|\s)#", line):
            print(f"{path}:{number}: {line.strip()}")' "$@"
}

# En la Terminal, zsh no toma # como un comentario: lo que sigue son más argumentos. Así, «git status --porcelain  # …» no
# muestra los archivos cambiados, y sale con 0.
test_blocks_to_paste_have_no_comments() {
  make_home
  print -rl -- '# Título' '```text' '# así no' '```' '  ```zsh' '  git status  # uno' '  # dos' '  print a#b' '  ```' '# Otro' \
    > "$T/a.md"
  [[ $(commented "$T/a.md") == "$T/a.md:6: git status  # uno
$T/a.md:7: # dos" ]]
  every_document
  nothing "$(commented $DOCUMENTS)"
}

# check_guides REPOSITORIO: lo que las guías dicen que sale de un programa, y que ningún programa dice. Mira las tablas y las
# listas que empiezan con un texto entre «»:
#   - cada texto entre «» está en el código, sin contar lo que va en lugar de «…» ni cómo empieza la línea;
#   - cada código de una tabla lo puede dar el último script que se nombra antes. No sabe si es el de esa fila.
check_guides() {
  "$PYTHON" -I -B - "$1" <<'EOF'
import re
import sys
from pathlib import Path

repo = Path(sys.argv[1])
GUIDES = ("instalacion-con-agente.md", "instalacion-manual.md")


def letters(text):
    """Sin espacios, comillas ni barras: en el código, un mismo texto puede ir en varias líneas."""
    return re.sub(r"""[\s"'\\]""", "", re.sub(r'\n\s*f"', "", text))


def quotes(text):
    """Lo que va entre «». Si uno tiene otro adentro, solo el de afuera."""
    found, depth, start = [], 0, 0
    for place, letter in enumerate(text):
        if letter == "«":
            depth += 1
            start = place + 1 if depth == 1 else start
        elif letter == "»" and depth:
            depth -= 1
            if not depth:
                found.append(text[start:place])
    return found


def codes(script):
    text = next((path.read_text() for path in repo.glob(f"*/{script}")), "")
    listed = re.findall(r"^#   (\d)  ", text, re.M)  # la lista del comienzo
    return {"0", *listed, *re.findall(r"\b(?:exit|quit|stop|return) (\d)\b", text)}


code = letters("\n".join(
    path.read_text() for folder in ("src", "install", "app") for path in sorted((repo / folder).rglob("*"))
    if path.suffix in (".zsh", ".sh", ".py", ".swift")))
for name in GUIDES:
    script, in_block, has_codes = "", False, False
    for number, line in enumerate((repo / "docs" / name).read_text().splitlines(), 1):
        line = line.strip()
        if line.startswith("```"):
            in_block = not in_block
        elif in_block:
            script = (re.findall(r"[\w-]+\.(?:zsh|sh)\b", line) or [script])[-1]
        if in_block or not line.startswith(("|", "- **«")):
            has_codes = False
            continue
        has_codes |= line.startswith("| Código")
        row = re.match(r"\| (\d+) \|", line)
        if has_codes and row and row[1] not in codes(script):
            print(f"{name}:{number}: {script} no sale con {row[1]}")
        shown = line if line.startswith("|") else " ".join(re.findall(r"\*\*(.+?)\*\*", line))
        for text in quotes(shown):
            for part in re.sub(r"^(Bien|Nota|Ojo|Mal): ", "", text).split("…"):
                if letters(part) not in code:
                    print(f"{name}:{number}: ningún programa dice «{part.strip()}»")
EOF
}

test_guides_say_what_the_programs_say() {
  make_home
  mkdir -p "$T/"{docs,src,app,install}
  print -rl -- '#   0  quedó' "print 'Quedó la' \\" "  'versión \$VERSION. Mira «Ojo».'" 'exit 3' > "$T/install/a.zsh"
  print -rl -- '```zsh' 'zsh install/a.zsh' '```' '| Código | Qué sale |' '| 0 | «Bien: Quedó la versión …» |' \
    '| 3 | «… Mira «Ojo».» |' > "$T/docs/instalacion-manual.md"
  print -r -- '- **«Quedó la versión …»:** sigue con «Otro paso».' > "$T/docs/instalacion-con-agente.md"
  nothing "$(check_guides "$T")"

  print -r -- '| 4 | «Quedó otra versión …» |' >> "$T/docs/instalacion-manual.md"
  print -r -- '- **«No quedó»:** detente.' >> "$T/docs/instalacion-con-agente.md"
  [[ $(check_guides "$T") == "instalacion-con-agente.md:2: ningún programa dice «No quedó»
instalacion-manual.md:7: a.zsh no sale con 4
instalacion-manual.md:7: ningún programa dice «Quedó otra versión»" ]]

  nothing "$(check_guides "$REPO")"
}

# Con una alerta, los pasos van siempre en el orden que dice el programa: dos órdenes distintos hacen dudar a quien tiene
# prisa.
test_alert_steps_have_one_order() {
  "$PYTHON" -I -B - "$REPO" <<'EOF'
import re
import sys
from pathlib import Path

repo = Path(sys.argv[1])
ORDER = r"desconect\w+ .*?contraseñas.*?borr\w+ .*?otro equipo.*?(contraseñas.*?sesiones|sesiones.*?contraseñas)"
PLACES = {
    "src/lib/common.zsh": ["^ALERT_STEPS=.*?$"],
    "src/lib/advice.py": [r"^ALERT_STEPS = .*?^\)"],
    "README.md": ["^> .*?^$", "^## Qué hacer ante una alerta$.*?^## "],
    "AGENTS.md": ["^\\*\\*¿.*?^$"],
    "docs/instalacion-con-agente.md": ["^#+ Si hay una alerta$.*"],
    "docs/como-funciona.md": [r"^## Las alertas$.*?^\|"],
}
for name, places in PLACES.items():
    for place in places:
        found = re.search(place, (repo / name).read_text(), re.M | re.S)
        assert found, f"{name}: no encuentro dónde lo dice"
        assert re.search(ORDER, found[0], re.I | re.S), f"{name}: otro orden, o falta algo:\n{found[0]}"

# Sin internet, el agente ya no contesta: lo primero que dice tiene que alcanzar.
FIRST = {"AGENTS.md": "^\\*\\*¿.*?^$", "docs/instalacion-con-agente.md": r"^## Si hay una alerta$.*?^1\. "}
for name, place in FIRST.items():
    found = re.search(place, (repo / name).read_text(), re.M | re.S)[0]
    for part in (ORDER, "otra Terminal", "README", r"sin\s+internet"):
        assert re.search(part, found, re.I | re.S), f"{name}: al primer mensaje le falta «{part}»:\n{found}"
EOF
}

# phrases all|shown PATRÓN RUTA…: dónde dicen eso, aunque la frase siga en otra línea. Con `shown`, sin contar los comentarios
# de los programas.
phrases() {
  "$PYTHON" -I -B - "$@" <<'EOF'
import ast
import re
import sys
from pathlib import Path

kind, pattern, *names = sys.argv[1:]
pattern = re.compile(pattern.replace(" ", r"\s+"), re.I)
for name in names:
    path = Path(name)
    if path.suffix not in (".md", ".html", ".py", ".zsh", ".sh", ".swift"):
        continue
    text = path.read_text()
    parts = [(1, text)]
    if kind == "shown" and path.suffix == ".py":
        tree = ast.parse(text)
        comments = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
        parts = [(node.lineno, node.value) for node in ast.walk(tree)
                 if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in comments]
    elif kind == "shown" and path.suffix not in (".md", ".html"):
        mark = "//" if path.suffix == ".swift" else r"#(?=\s)"
        parts = [(1, re.sub(rf"(?m)(^|(?<=\s)){mark}.*", "", text))]
    for first, part in parts:
        for found in pattern.finditer(part):
            around = " ".join(part[max(0, found.start() - 40):found.end() + 40].split())
            print(f"{name}:{first + part[:found.start()].count(chr(10))}: {around}")
EOF
}

# another_person RUTA…: lo que manda avisarle a otra persona, o nombra a alguien. mac-code-guard le avisa a quien está frente
# a la Mac, y esa persona es la que actúa. En una dirección o en un identificador el nombre va pegado a otras letras.
another_person() {
  # La línea de copyright de la licencia lleva el nombre del autor; no manda a avisarle a nadie.
  phrases all '\{contacto\}|\b(tu|su|al) contacto\b|avísale|avisarle|foto de la pantalla|\bdiego\b' "$@" |
    grep -v 'Copyright © 2026 Diego Cornejo\.' || true
}

test_nobody_has_to_tell_another_person() {
  make_home
  print -rl -- 'Avísale a alguien.' 'Dile a {contacto}.' 'Lo decide tu' 'contacto.' 'Es Diego.' 'com.diegocornejo.x' \
    'git@github.com:diegofcornejo/x.git' 'El último contacto fue ayer.' > "$T/a.md"
  [[ $(another_person "$T/a.md" | cut -d: -f2 | tr '\n' ' ') == '1 2 3 5 ' ]]
  every_program
  every_document
  nothing "$(another_person $PROGRAMS $DOCUMENTS)"
}

# taken_for_known RUTA…: lo que habla de un ataque sin decir cuál. Quien lee una alerta no sabe de qué campaña se habla.
taken_for_known() {
  phrases shown \
    '\best[ea] (campaña|malware)\b|\b(la|misma) campaña\b|\b(el|del|al) atacante\b|\b(el|del) malware\b(?! (conocido|que|BeaverTail)\b)' "$@"
}

test_no_text_takes_the_attack_for_known() {
  make_home
  print -rl -- 'Roba en esta' 'campaña.' 'Es del atacante.' 'Es del malware.' 'Un atacante, y el malware conocido.' > "$T/a.md"
  print -rl -- '"""Esta campaña."""' '# La campaña' 'x = ("Este "' '     "malware")' > "$T/b.py"
  print -rl -- '# este malware' "print 'la campaña'  # el atacante" > "$T/c.zsh"
  print -rl -- '/// este malware' 'let x = "el malware"  // la campaña' > "$T/d.swift"
  [[ $(taken_for_known "$T/"{a.md,b.py,c.zsh,d.swift} | sed "s#$T/##" | cut -d: -f1,2 | tr '\n' ' ') == \
    'a.md:1 a.md:3 a.md:4 b.py:3 c.zsh:2 d.swift:2 ' ]]
  # Estos dos la explican al comienzo, y son para quien quiere saber más.
  every_program
  every_document
  nothing "$(taken_for_known $PROGRAMS ${DOCUMENTS:#*/docs/(diseno|indicadores).md})"
}

# Lo que hay que hacer con cada tipo de aviso se escribe una vez en cada lenguaje, y dice lo mismo en todos.
test_each_advice_is_written_once() {
  make_home
  source "$REPO/src/lib/common.zsh"
  local name
  for name in ALERT_STEPS ALERT_ACTION FIND_OUT KEEP_AND_FIND_OUT WHO_DID_IT FAILURE IF_REPEATED IF_YOU_DID_IT IF_YOU_PUT_IT \
    NOT_ASKED; do
    print -r -- "$name=${(P)name}"
  done > "$T/zsh"
  "$PYTHON" -I -B - "$REPO" "$T/zsh" <<'EOF'
import sys
from pathlib import Path

repo = Path(sys.argv[1])
sys.path.insert(0, str(repo / "src/lib"))
import advice  # noqa: E402

for line in Path(sys.argv[2]).read_text().splitlines():
    name, _, text = line.partition("=")
    assert text and getattr(advice, name) == text, f"{name} no dice lo mismo:\n{getattr(advice, name)}\n{text}"

programs = {
    path.relative_to(repo): path.read_text() for folder in ("src", "app", "install") for path in (repo / folder).rglob("*")
    if path.suffix in (".zsh", ".sh", ".py", ".swift")
}
assert advice.WHO_DID_IT in programs[Path("app/bar/Model.swift")]
for part, places in (
    ("Desde otro equipo", {"src/lib/advice.py", "src/lib/common.zsh", "app/bar/Overview.swift"}),
    ("averigua de dónde salió", {"src/lib/advice.py", "src/lib/common.zsh"}),
    ("averigua qué programa lo hizo", {"src/lib/advice.py", "src/lib/common.zsh", "app/bar/Model.swift"}),
    ("es una falla de mac-code-guard", {"src/lib/advice.py", "src/lib/common.zsh"}),
    ("Si lo hiciste tú", {"src/lib/advice.py", "src/lib/common.zsh"}),
    ("Si lo pusiste tú", {"src/lib/advice.py", "src/lib/common.zsh"}),
    ("no te lo pidieron", {"src/lib/advice.py", "src/lib/common.zsh"}),
):
    found = {str(name): text.count(part) for name, text in programs.items() if part in text}
    assert found == dict.fromkeys(places, 1), f"«{part}» está en {found}"
EOF
}

# Una alerta de estas, marcada como revisada, ya no detiene la instalación. Agregar una es una decisión: hay que escribirla
# aquí. Las demás detienen siempre, y ninguna puede empezar así por descuido.
test_alerts_that_can_be_yours() {
  "$PYTHON" -I -B - "$REPO" <<'EOF'
import ast
import re
import sys
from pathlib import Path

YOURS = {
    "unpacked_extension", "forced_extension", "foreign_extension", "external_extension", "forced_policy",
    "install_sources_policy", "network_changed", "remote_access_enabled",
}
repo = Path(sys.argv[1])
lib = repo / "src/lib"
sys.path.insert(0, str(lib))
import advice, browsers, events, rcfiles, tasks  # noqa: E401, E402

actions = {code: kind.action for code, kind in browsers.KINDS.items() if kind.level == "alerta"}
for module in (rcfiles, tasks):
    for node in ast.walk(ast.parse(Path(module.__file__).read_text())):
        if isinstance(node, ast.Call) and node.args and getattr(node.args[0], "value", None) == "alerta":
            action = ast.Expression(node.args[-1])
            actions[node.args[1].value] = eval(compile(action, module.__file__, "eval"), vars(module))
for path in (lib / "checks.zsh", repo / "src/mac-code-guard.zsh"):
    text = path.read_text().replace("\\\n", " ")
    lines = re.findall(r"finding alerta .*", text)
    assert len(lines) == text.count("finding alerta"), path
    for line in lines:
        code = re.match(r"finding alerta \d+ (\w+) ", line)[1]
        action = re.search(r"""("[^"]*"|'[^']*')$""", line)[0][1:-1]
        actions[code] = re.sub(r"\$([A-Z_]+)", lambda name: getattr(advice, name[1]), action)
actions.pop("test")  # la de prueba se quita sola

# Ninguna se quedó sin mirar: son las mismas que explica el documento.
document = (repo / "docs/como-funciona.md").read_text()
table = document[document.index("\n## Las alertas\n"):document.index("\n## Los avisos, uno por uno\n")]
explained = {code for row in re.findall(r"^\|.*", table, re.M) for code in re.findall(r"`([a-z0-9]+(?:_[a-z0-9]+)+)`", row)}
assert set(actions) == explained, set(actions) ^ explained
assert all(actions.values()), actions
found = {code for code, action in actions.items() if events.can_be_yours({"action": action})}
assert found == YOURS, found ^ YOURS
for code, action in actions.items():
    assert len(action) < 330, f"{code}: {len(action)} letras no caben en la ventana"
    # A la víctima también le consta que lo puso ella: se lo pidió quien la engañó.
    assert (advice.NOT_ASKED in action) == (code in YOURS), code
for name in ("README.md", "docs/instalacion-con-agente.md", "docs/instalacion-manual.md", "docs/como-funciona.md"):
    for found in re.finditer("«Si lo hiciste tú»", text := " ".join((repo / name).read_text().split())):
        near = text[found.start():found.start() + 350]
        assert "en una entrevista, una oferta de trabajo o una página web" in near, f"{name}: {near}"
EOF
}

# Cada enlace a otro archivo del repositorio, con el título al que apunta.
test_links_work() {
  test_every_document_is_there
  every_document
  "$PYTHON" -I -B - $DOCUMENTS <<'EOF'
import re
import sys
from pathlib import Path


def anchors(path):
    text = re.sub(r"^```.*?^```", "", path.read_text(), flags=re.M | re.S)
    titles = re.findall(r"^#+ +(.+?) *$", text, flags=re.M)
    return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in titles}


bad = []
for name in sys.argv[1:]:
    document = Path(name)
    for link in re.findall(r"\]\(([^)\s]+)\)", document.read_text()):
        if re.match(r"[a-z]+:", link):
            continue
        target, _, anchor = link.partition("#")
        path = document.parent / target if target else document
        if not path.exists() or anchor and anchor not in anchors(path):
            bad.append(f"{name}: {link}")
print("\n".join(bad))
sys.exit(bool(bad))
EOF
}

# Lo que se lee en el menú sale de ahí, como texto normal: el Markdown se vería tal cual.
test_version_in_changelog() {
  "$PYTHON" -I -B - "$REPO" <<'EOF'
import re
import sys
from pathlib import Path

repo = Path(sys.argv[1])
sys.path.insert(0, str(repo / "src/lib"))
from events import MAX_TEXT  # noqa: E402
from updates import SECTION, numbers, read_changes, summarize  # noqa: E402

version = (repo / "VERSION").read_text().strip()
text = read_changes((repo / "CHANGELOG.md").read_text()).get(numbers(version))
assert text, f"CHANGELOG.md no dice qué cambia para ti en la {version}"
shown = summarize(f"## {version}\n### {SECTION}\n{text}", (0, 0, 0), numbers(version))
assert len(shown) < MAX_TEXT, f"son {len(text)} letras, y no caben en el aviso"
assert not re.search(r"[`\t]|\*\*|\]\(|^#", text, re.M), "tiene Markdown o tabulaciones"
EOF
}

# Se escriben así: malo[.]com. Un clic no debe llevar a nadie a un servidor de la campaña.
test_campaign_addresses_cannot_be_opened() {
  local address
  local -a only_documented=(188.43.33.250)  # el código no la busca
  test_every_document_is_there
  every_document
  source "$REPO/src/lib/indicators.zsh"
  for address in ${=C2_DOMAINS} ${=C2_IPS_STATIC} ${=C2_IPS_FAMILY} $only_documented; do
    nothing "$(search "${address//./\\.}" $DOCUMENTS)"
    grep -qF -- "${${address//./[.]}//:/[:]}" "$REPO/docs/indicadores.md" || { print -r -- "Falta $address"; return 1; }
  done
}
