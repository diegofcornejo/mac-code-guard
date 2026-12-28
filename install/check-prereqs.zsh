#!/bin/zsh -f
# Dice si mac-code-guard se puede instalar en esta Mac con este clon. No cambia nada, y muestra todo lo que falte:
#
#   zsh install/check-prereqs.zsh --clone RUTA
#
# RUTA es la ruta completa de la copia del repositorio con la que se va a instalar.
#
# Sale con:
#   0  se puede instalar
#   1  no se puede: falta algo. Lo dice en las líneas «Mal:»
#   2  la orden está mal escrita
#   3  se puede, pero este clon no es la versión publicada, o no se pudo saber. Lo dice en las líneas «Ojo:»

source "${0:A:h}/shared.zsh" || exit 1
source "$LIB/git.zsh" 2>/dev/null || quit 1 'A mac-code-guard le falta una parte. Trae otra vez el repositorio con git.'

USAGE='Uso: zsh install/check-prereqs.zsh --clone RUTA. La ruta es completa, por ejemplo la que imprime «pwd».'
TOOLS=$SYS/Library/Developer/CommandLineTools
MIN_MACOS=$(sed -n 's/^MIN_MACOS=\([0-9.]*\).*/\1/p' "$INSTALL/build.zsh")  # solo está escrita ahí
LIMIT=30  # segundos para preguntarle a GitHub

UNPUBLISHED=0
warn() {
  print -r -- "Ojo: $1"
  UNPUBLISHED=1
}

check_macos() {
  local version=$(sw_vers -productVersion 2>/dev/null)
  local -a has=(${(s:.:)version}) needs=(${(s:.:)MIN_MACOS})
  if [[ $version != <->(.<->)# || $MIN_MACOS != <->.<-> ]]; then
    bad 'no se pudo saber qué versión de macOS tienes.'
  elif (( has[1] < needs[1] || (has[1] == needs[1] && ${has[2]:-0} < needs[2]) )); then
    bad "esta Mac tiene macOS $version, y hace falta $MIN_MACOS o más nueva. Actualízala en Ajustes → General."
  else
    good "macOS $version."
  fi
}

# check_tools: lo de Apple para compilar, y su Python. Falla si no están, porque sin ellas `git` tampoco funciona.
check_tools() {
  if [[ ! -x $TOOLS/usr/bin/swiftc || ! -d $TOOLS/SDKs/MacOSX.sdk || ! -x $TOOLS/usr/bin/python3 ]]; then
    bad 'no están las Command Line Tools de Apple, o están incompletas. Instálalas con «xcode-select --install». El Xcode de la App Store no las reemplaza.'
    return 1
  fi
  if ! "$TOOLS/usr/bin/python3" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    bad 'el Python de las Command Line Tools de Apple no funciona o es muy viejo. Actualízalas en Ajustes → General → Actualización de software.'
    return 1
  fi
  good 'están las Command Line Tools de Apple.'
}

check_person() {
  [[ " $(id -Gn 2>/dev/null) " == *' admin '* ]] ||
    note 'tu usuario no es administrador de esta Mac. Uno de los pasos necesita a alguien que lo sea, con su contraseña.'
  ! other_shell || note "$REPLY"
}

# inside CARPETA: el clon está en ella o es ella, también por un enlace. Compara las carpetas y no cómo están escritas:
# macOS no distingue mayúsculas, y la de iCloud tiene más de una ruta.
inside() {
  local place=${CLONE:A}
  [[ -d $1 ]] || return 1
  while true; do
    [[ ! $place -ef $1 ]] || return 0
    [[ $place != / ]] || return 1
    place=${place:h}
  done
}

# check_place: la búsqueda de versiones corre sin permisos especiales, y macOS no la deja entrar a esas carpetas.
check_place() {
  local folder name
  for folder name in "$HOME/Desktop" Escritorio "$HOME/Documents" Documentos "$HOME/Downloads" Descargas \
    "$HOME/Library/Mobile Documents" 'iCloud Drive'; do
    inside "$folder" || continue
    bad "el clon está en $name, y macOS no deja buscar versiones nuevas ahí. Muévelo, por ejemplo a tu carpeta personal, y vuelve a correr esto con su ruta nueva."
  done
  for folder in "$DATA" "$ROOT_DIR"; do
    inside "$folder" || continue
    bad 'el clon está dentro de una carpeta que mac-code-guard borra o reemplaza. Muévelo, por ejemplo a tu carpeta personal.'
  done
}

# reason: por qué falló git, con el mismo texto que usa la búsqueda de versiones.
reason() {
  "$PYTHON" -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); from updates import REASONS; print(". ".join(REASONS[sys.argv[2]]))' \
    "$LIB" "$REASON" 2>/dev/null || print -r -- 'algo falló con git.'
}

# clean_address DIRECCIÓN: sin usuario ni contraseña, que pueden ir antes de una @ o después de un ?.
clean_address() {
  local address=${1%%$'\n'*} scheme= rest
  case $address in
    *://*)
      scheme=${address%%://*}:// rest=${${address#*://}%%[?\#]*}
      address=$scheme${${rest%%/*}##*@}${rest#${rest%%/*}} ;;
    /*) ;;
    *) address=${address##*@} ;;
  esac
  print -r -- "${address//[^[:print:]]/?}"
}

# check_clone: es un repositorio, de dónde viene y si es la versión publicada.
check_clone() {
  local version head changes
  DEADLINE=$(( EPOCHREALTIME + LIMIT ))
  if ! WORK=$(mktemp -d "${TMPDIR:-/tmp}/mac-code-guard.XXXXXX"); then
    bad 'no se pudo crear una carpeta temporal.'
    return
  fi
  if ! open_clone; then
    bad "«${(V)CLONE}» no se puede usar: $(reason)"
    return
  fi
  if [[ ! -f $CLONE/install/build.zsh ]] || ! read_start "$CLONE/VERSION" 64 || [[ $REPLY != <0-9999>.<0-9999>.<0-9999>$'\n' ]]; then
    bad "«${(V)CLONE}» no es una copia de mac-code-guard."
    return
  fi
  version=${REPLY%$'\n'}
  good "el clon es «${(V)CLONE:A}», con la versión $version."

  if ! ask remote get-url origin; then
    warn 'el clon no dice de dónde viene, porque no tiene «origin»: no se buscarán versiones nuevas.'
    return
  fi
  note "viene de $(clean_address "$REPLY")"
  ask rev-parse --verify HEAD && head=$REPLY && shows_changes &&
    ask status --porcelain --untracked-files=normal && changes=$REPLY && installed_changes || {
    warn "no se pudo saber si el clon es la versión publicada: $(reason)"
    return
  }
  changes+=$REPLY
  [[ -z $changes ]] || warn 'hay archivos cambiados en el clon, y se instalarían así. Míralos con «git status --ignored».'
  DEADLINE=$(( EPOCHREALTIME + LIMIT ))
  if ! ask ls-remote origin refs/heads/main; then
    warn "no se pudo preguntar cuál es la versión publicada: $(reason)"
  elif [[ -z $REPLY ]]; then
    warn 'ahí no hay ninguna versión publicada: no tiene la rama main.'
  elif [[ ${REPLY%%$'\t'*} != $head ]]; then
    warn 'el clon no es la última versión publicada. Con «git pull --ff-only» se pone al día.'
  elif [[ -z $changes ]]; then
    good 'el clon es la última versión publicada.'
  fi
}

[[ $# == 2 && $1 == --clone && $2 == /* && -d $2 ]] || quit 2 "$USAGE"
CLONE=$2

trap 'stop; [[ -z $WORK ]] || rm -rf -- "$WORK"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

HAS_TOOLS=0
check_macos
! check_tools || HAS_TOOLS=1
check_person
check_place
if (( HAS_TOOLS )); then
  check_clone
else
  note "no se revisó «${(V)CLONE}»: git viene con esas herramientas."
fi

if (( RESULT )); then
  print -r -- 'Todavía no se puede instalar.'
  exit 1
elif (( UNPUBLISHED )); then
  print -r -- 'Se puede instalar, pero mira antes lo que dice «Ojo».'
  exit 3
fi
print -r -- 'Todo listo para instalar.'
