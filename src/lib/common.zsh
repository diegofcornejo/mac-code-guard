# Rutas, lectura segura de archivos y hallazgos. Se carga antes que indicators.zsh y checks.zsh.
#
# La vigilancia tiene Acceso total al disco y lee lugares donde cualquier programa escribe:
# los nombres y contenidos son datos, nunca órdenes, patrones ni opciones.

zmodload zsh/system
zmodload -F zsh/stat b:zstat

# Todo se compara byte a byte. Con otro idioma, un texto con bytes inválidos hace fallar la
# comparación, y así se podría esconder un proceso.
export LC_ALL=C

LIB=${${(%):-%x}:A:h}

# Solo las pruebas definen MACGUARD_TEST_ROOT: la lanzadora limpia el entorno. En la Terminal la pudo dejar otro programa, y
# elegiría qué `sudo` recibe la contraseña: lo que está instalado de verdad no la usa.
[[ $LIB != '/Library/Application Support/MacCodeGuard/lib' ]] || unset MACGUARD_TEST_ROOT
SYS=${MACGUARD_TEST_ROOT:+$MACGUARD_TEST_ROOT/root}
PATH=${MACGUARD_TEST_ROOT:+$MACGUARD_TEST_ROOT/bin:}/usr/bin:/bin:/usr/sbin:/sbin

ROOT_DIR="$SYS/Library/Application Support/MacCodeGuard"
DATA="$HOME/Library/Application Support/MacCodeGuard"
export OWN_LIST="$ROOT_DIR/etc/own-list"  # los dominios y archivos que agregó la persona: lib/own_list.py
WAIT_DAYS=$ROOT_DIR/etc/wait-days  # cuántos días esperan npm, pnpm, bun y yarn, si la persona lo eligió: lib/wait_days.py

# saved_python: la ruta del Python que revisó la instalación. Falla si ya no se puede correr: lleva el número de versión,
# así que deja de existir cuando se actualizan las Command Line Tools.
saved_python() {
  local saved
  [[ -r $ROOT_DIR/etc/python ]] && saved=$(<"$ROOT_DIR/etc/python") && [[ $saved == /* && -f $saved && -x $saved ]] &&
    print -r -- "$saved"
}

# choose_python: deja en PYTHON el que se usa. Si el de la instalación no está, el de la misma carpeta de Apple, donde
# solo root escribe: sin Python, la vigilancia quedaría ciega y no se podría reparar ni desinstalar.
choose_python() {
  [[ -z $SYS ]] || return 0  # en una prueba, el que diga la prueba
  PYTHON=$(saved_python) || PYTHON=/Library/Developer/CommandLineTools/usr/bin/python3
}
choose_python

# full_disk_access: deja en REPLY si la vigilancia tiene Acceso total al disco: 1, 0 o unknown. Sin ese permiso, macOS no
# deja abrir la lista donde guarda los permisos. Cuenta la del sistema: en macOS 27.3 la de la persona no existe.
full_disk_access() {
  local list said fd
  for list in "$SYS" "$HOME"; do
    list+='/Library/Application Support/com.apple.TCC/TCC.db'
    if said=$(sysopen -r -o nonblock -u fd -- "$list" 2>&1); then
      [[ -f $list && ! -L $list ]] || break  # otra cosa en su lugar se abre sin el permiso
      REPLY=1
      return
    fi
    case $said in
      *': '(operation not permitted|permission denied)) REPLY=0; return ;;
      *': '(no such file or|not a)' directory') ;;
      *) break ;;  # existe, y no se abrió por otra razón
    esac
  done
  REPLY=unknown
}

# read_wait: deja en REPLY los días de espera que eligió la persona, o 7 si no eligió. Si el archivo está dañado, falla y deja
# el motivo. Sin un motivo, lo que falló es el programa.
read_wait() { REPLY=$("$PYTHON" -I -B "$LIB/wait_days.py" "$WAIT_DAYS" show 2>/dev/null) }
days_text() { [[ $1 == 1 ]] && print '1 día' || print -r -- "$1 días"; }

# --- Qué hacer ---
#
# Lo que se le pide a la persona, según lo que salió. Las de Python están en advice.py, con los mismos nombres, y dicen lo mismo.

ALERT_STEPS='desconecta la Mac de internet, no escribas contraseñas en ella y no borres nada. Desde otro equipo, cambia tus contraseñas y cierra tus sesiones.'
ALERT_ACTION="Haz esto ahora: $ALERT_STEPS"
FIND_OUT='averigua de dónde salió. Si no lo logras, trátalo como una alerta.'  # algo que la persona no reconoce
KEEP_AND_FIND_OUT="no lo borres: $FIND_OUT"
WHO_DID_IT='averigua qué programa lo hizo. Si no lo logras, trátalo como una alerta.'  # algo que ella no cambió
IF_YOU_DID_IT='Si lo hiciste tú'  # una alerta que empieza así puede ser de la persona: mira advice.py
IF_YOU_PUT_IT='Si lo pusiste tú'
NOT_ASKED='y no te lo pidieron en una entrevista, una oferta de trabajo o una página web, márcalo como revisado.'
FAILURE='es una falla de mac-code-guard: cuéntala en su repositorio, sin contraseñas ni llaves.'
IF_REPEATED="Si se repite, $FAILURE"

# --- Hallazgos ---

FINDINGS=()              # un elemento por hallazgo: siete campos, cada uno terminado en NUL
typeset -gaU BLOCKED=()  # secciones que no se pudieron revisar completas

CONTROLS=()  # los caracteres de control, menos el tabulador y el salto de línea
() { local code; for code in {0..8} {11..31} 127; do CONTROLS+=("${(#)code}"); done }

# finding NIVEL SECCIÓN CÓDIGO SUJETO TÍTULO DETALLE ACCIÓN
# El sujeto identifica el problema, así que no puede cambiar entre revisiones.
finding() {
  local text control
  local -a fields
  for text; do
    # Un NUL inventaría campos, y otros caracteres de control pueden engañar a la Terminal. Se parte el texto
    # y se une con «?» porque ${text//…/?} lo recorre entero por cada cambio: con 2 MB tardaría minutos.
    for control in "${CONTROLS[@]}"; do text="${(j:?:)${(@ps:$control:)text}}"; done
    fields+=("$text")
  done
  FINDINGS+=("${(pj:\0:)fields}"$'\0')
}

# could_not LUGAR: cómo empieza lo que no se pudo hacer con LUGAR, que puede ser uno o varios.
could_not() { [[ $1 == (los|las|todos)' '* ]] && print 'No se pudieron' || print 'No se pudo'; }

# blocked SECCIÓN LUGAR [MOTIVO]: algo no se pudo mirar. Los problemas abiertos de esa sección siguen abiertos.
# Sin MOTIVO, es porque macOS no deja leerlo.
blocked() {
  local could_not=$(could_not "$2")
  BLOCKED+=($1)
  if [[ -n ${3-} ]]; then
    finding aviso $1 blocked "$2" "$could_not revisar $2: $3" 'Si ahí hay un problema, no se puede ver.' \
      "Mira por qué está así. Si no lo reconoces, $KEEP_AND_FIND_OUT"
    return
  fi
  finding aviso $1 blocked "$2" "$could_not leer $2: macOS no lo permite" \
    "$could_not revisar $2. Si ahí hay un problema, no se puede ver." \
    "Comprueba que MacCodeGuard tenga permiso en Ajustes → Privacidad y seguridad → Acceso total al disco. \
Si ya lo tiene, mira los permisos de lo que no se pudo leer: otro programa pudo cambiarlos. Si están bien, $FAILURE"
}

# not_finished LUGAR SECCIÓN…: justo después de `programa | read_findings ||`. Dice que esa revisión falló o no
# terminó a tiempo. No es cosa de permisos, así que el consejo de `blocked` no sirve.
not_finished() {
  local -a codes=($pipestatus)
  local reason='la revisión falló' section
  (( ! ${codes[(Ie)142]} )) || reason='la revisión no terminó a tiempo'  # 128 + SIGALRM: su propio límite
  for section in "${@[2,-1]}"; do
    BLOCKED+=($section)
    finding aviso $section blocked "$1" "$(could_not "$1") revisar $1: $reason" 'Si ahí hay un problema, no se puede ver.' \
      "$IF_REPEATED"
  done
}

# Agrega los hallazgos que un programa de Python escribe por stdout. Va al final de una
# tubería: `programa | read_findings`. Falla si llegan cortados.
# De un hallazgo `blocked` solo se usan la sección, el sujeto, que es el lugar, y el detalle, que es el motivo.
read_findings() {
  local field
  local -a fields
  while IFS= read -rd '' field; do
    fields+=("$field")
    (( $#fields == 7 )) || continue
    if [[ $fields[3] == blocked ]]; then
      blocked $fields[2] "$fields[4]" "$fields[6]"
    else
      finding "${fields[@]}"
    fi
    fields=()
  done
  [[ -z $field ]] && (( ! $#fields ))
}

# show TEXTO: lo deja en REPLY como se muestra: en una sola línea y con ~ en vez del HOME.
show() {
  REPLY=${1//"$HOME"\//\~/}
  REPLY=${REPLY#$SYS}
  REPLY=${REPLY//$'\n'/\\n}
}

# --- Lectura ---

READ_LIMIT=$(( 1024 * 1024 ))

# open_path RUTA: abre un archivo o una carpeta y deja el descriptor en REPLY.
# Sale con 1 si no existe y con 2 si no se puede abrir.
open_path() {
  local fd message
  # nonblock: abrir un FIFO sin eso espera para siempre a que alguien escriba.
  if sysopen -r -o nonblock,cloexec -u fd -- "$1" 2>/dev/null; then
    REPLY=$fd
    return 0
  fi
  message=$(sysopen -r -o nonblock,cloexec -u fd -- "$1" 2>&1) || true
  [[ $message == *': '(no such file or|not a)' directory' ]] && return 1
  return 2
}

# read_start RUTA BYTES: deja en REPLY el comienzo de un archivo normal. Sigue enlaces, así que
# el contenido sirve para comparar, no para mostrarlo. Sale igual que open_path.
read_start() {
  local fd chunk content= result=0
  local -a mode
  REPLY=
  open_path "$1" || return
  fd=$REPLY REPLY=
  zstat -s -A mode -f $fd +mode
  if [[ $mode == -* ]]; then
    while (( $#content < $2 )); do
      sysread -i $fd -s $(( $2 - $#content )) chunk || { result=$?; break }
      content+=$chunk
    done
  else
    result=2
  fi
  exec {fd}<&-
  (( result != 2 )) || return 2  # 5 es el final del archivo
  REPLY=$content
}

# read_file RUTA: como read_start, pero falla con 2 si el archivo pasa de READ_LIMIT.
read_file() {
  read_start "$1" $(( READ_LIMIT + 1 )) || return
  (( $#REPLY <= READ_LIMIT )) || return 2
}

# check_path SECCIÓN RUTA: si no se puede leer, lo informa. Si no existe, no dice nada.
# Sirve para distinguirlos: con -e, algo dentro de una carpeta cerrada también parece que no existe.
check_path() {
  local result=0 fd
  open_path "$2" || result=$?
  case $result in
    0) fd=$REPLY; exec {fd}<&- ;;
    2) show "$2"; blocked $1 "$REPLY" ;;
  esac
}
