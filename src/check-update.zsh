#!/bin/zsh -f
# Busca en GitHub si hay una versión nueva de mac-code-guard, con el clon y las credenciales de la persona:
#
#   check-update.zsh           lo corre launchd cada 6 horas (launchd/update.plist). No hace nada si la última búsqueda
#                              salió bien y fue hace menos de 20 horas
#   check-update.zsh --force   busca ahora y dice el resultado
#
# git corre los programas que diga la configuración de la persona. Por eso esto nunca corre dentro de la lanzadora, que
# tiene Acceso total al disco, ni tiene ese permiso. Solo trae main: no cambia ningún archivo del clon.
#
# Lo que encuentra lo guarda y lo anuncia lib/updates.py. Sale con 0 también si no pudo buscar, con 1 si no se pudo
# guardar el resultado y con 2 si la opción no existe.

FORCE=0
if [[ $# == 1 && $1 == --force ]]; then
  FORCE=1
elif (( $# )); then
  print -ru2 -- 'Uso: check-update.zsh [--force]'
  exit 2
fi

unset EPOCHREALTIME  # si la Terminal trae una variable así, el reloj no se podría cargar
zmodload zsh/zselect
zmodload -F zsh/datetime p:EPOCHREALTIME
if ! source "${0:A:h}/lib/common.zsh" 2>/dev/null || ! source "$LIB/git.zsh" 2>/dev/null; then
  print -ru2 -- 'A mac-code-guard le falta una parte. Vuelve a instalarlo.'
  exit 1
fi

LIMIT=120       # segundos para cada búsqueda
RETRY_AFTER=60  # segundos que espera la automática para intentarlo otra vez
LOCK_WAIT=2     # segundos que espera si otro git está cambiando el clon
MAX_VERSION=64
MAX_CHANGELOG=$(( 256 * 1024 ))

MAIN=refs/remotes/origin/main

updates() { "$PYTHON" -I -B "$LIB/updates.py" "$DATA" "$@" 2>/dev/null; }
# pause SEGUNDOS: también con fracciones. zselect cuenta en centésimas enteras, y con «50.» no espera nada.
pause() {
  integer hundredths=$(( $1 * 100 ))
  zselect -t $hundredths
}

# get ARCHIVO BYTES: deja en $WORK ese archivo de main. Sale con 1 si no está o pasa de ese tamaño, y con 2 si falla.
get() {
  local -a found
  run git -C "$CLONE" ls-tree -l $MAIN $1 || return 2
  found=(${=$(<"$WORK/output")})  # modo, tipo, objeto, tamaño y nombre
  [[ $found[2] == blob ]] || return 1
  [[ $found[4] == <-> ]] || return 2
  (( found[4] <= $2 )) || return 1
  run git -C "$CLONE" cat-file blob $found[3] && mv "$WORK/output" "$WORK/$1" || return 2
}

# fetch: trae main. Con todo escrito, no importa lo que diga la configuración del clon.
fetch() {
  # El mantenimiento de git seguiría corriendo aparte.
  run git -C "$CLONE" fetch --quiet --no-tags --no-recurse-submodules --no-write-fetch-head --no-auto-maintenance \
    origin +refs/heads/main:$MAIN || { explain other; return 1 }
}

# search: deja en $WORK el VERSION y el CHANGELOG.md de main. Si no puede, sale con 1 y deja en REASON por qué.
search() {
  DEADLINE=$(( EPOCHREALTIME + LIMIT )) REASON=
  open_clone || return 1
  if ! fetch; then
    [[ $REASON == locked ]] || return 1
    pause $LOCK_WAIT  # otra búsqueda, o un «git pull» de la persona
    REASON=
    fetch || return 1
  fi

  local result=0
  get VERSION $MAX_VERSION || result=$?
  (( result != 1 )) || { REASON=version; return 1 }
  (( result )) || get CHANGELOG.md $MAX_CHANGELOG || result=$?
  (( result != 2 )) || { explain other; return 1 }
}

[[ -z $SYS || ! -r $MACGUARD_TEST_ROOT/overrides.zsh ]] || source "$MACGUARD_TEST_ROOT/overrides.zsh"  # en las pruebas

(( FORCE )) || exec > /dev/null 2>&1  # nadie la está mirando
(( FORCE )) || ! updates recent || exit 0

trap 'stop; [[ -z $WORK ]] || rm -rf "$WORK"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
if ! WORK=$(mktemp -d "${TMPDIR:-/tmp}/mac-code-guard.XXXXXX"); then
  REASON=other
elif ! CLONE=$(updates clone); then
  REASON=unknown
elif ! search && (( ! FORCE )) && [[ $REASON == (offline|slow) ]]; then
  pause $RETRY_AFTER  # cuando la Mac despierta, launchd empieza antes de que haya Wi-Fi
  search
fi

if [[ -z $REASON ]]; then
  updates found "$WORK"
else
  updates failed $REASON
fi && exit
print -ru2 -- 'Se buscó, pero no se pudo guardar el resultado. Mira el registro o vuelve a instalar mac-code-guard.'
exit 1
