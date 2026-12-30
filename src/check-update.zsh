#!/bin/zsh -f
# Busca en GitHub si hay una versión nueva de mac-code-guard, con el clon y las credenciales de la persona:
#
#   check-update.zsh           lo corre launchd cada 6 horas (launchd/update.plist). No hace nada si la última búsqueda
#                              salió bien y fue hace menos de 20 horas
#   check-update.zsh --force   busca ahora y dice el resultado
#
# También mira src/repos/data/lists.json de main y guarda en lists-check.json, junto a update.json, qué listas de dominios
# son distintas de las de esta Mac (lib/lists_state.py). No las aplica ni cambia nada instalado: eso lo hace la persona
# desde la ventana, con permiso de macOS.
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
MAX_LISTS_MANIFEST=$(( 64 * 1024 ))  # el manifiesto de listas del repositorio, como lists_state.py

MAIN=refs/remotes/origin/main
TAGS=refs/mac-code-guard/tags/v*
TAG=       # la etiqueta vX.Y.Z más nueva de las publicadas
RELEASE=   # el commit de TAG, del que se leen CHANGELOG.md y su versión

updates() { "$PYTHON" -I -B "$LIB/updates.py" "$DATA" "$@" 2>/dev/null; }
lists_state() { "$PYTHON" -I -B "$LIB/lists_state.py" "$@"; }
# lists_failed MOTIVO: guarda por qué no se pudo consultar las listas nuevas, sin cambiar lo que ya se sabía. No dice nada.
lists_failed() { lists_state failed "$DATA" "$1" >/dev/null 2>&1; }
# pause SEGUNDOS: también con fracciones. zselect cuenta en centésimas enteras, y con «50.» no espera nada.
pause() {
  integer hundredths=$(( $1 * 100 ))
  zselect -t $hundredths
}

# get ARCHIVO BYTES: deja en $WORK ese archivo del commit de la etiqueta. Sale con 1 si no está o pasa de ese tamaño, y
# con 2 si falla.
get() {
  local -a found
  run git -C "$CLONE" ls-tree -l "$RELEASE^{commit}" $1 || return 2
  found=(${=$(<"$WORK/output")})  # modo, tipo, objeto, tamaño y nombre
  [[ $found[2] == blob ]] || return 1
  [[ $found[4] == <-> ]] || return 2
  (( found[4] <= $2 )) || return 1
  run git -C "$CLONE" cat-file blob $found[3] && mv "$WORK/output" "$WORK/$1" || return 2
}

# fetch: trae main y las etiquetas de versión, aparte de las etiquetas de la persona. Con todo escrito, no importa lo que
# diga la configuración del clon.
fetch() {
  # El mantenimiento de git seguiría corriendo aparte.
  run git -C "$CLONE" fetch --quiet --no-tags --no-recurse-submodules --no-write-fetch-head --no-auto-maintenance \
    origin "+refs/heads/main:$MAIN" "+refs/tags/v*:$TAGS" || { explain other; return 1 }
}

# get_lists_manifest: mira src/repos/data/lists.json de main y guarda en lists-check.json qué listas son distintas de las
# de esta Mac. No toca las listas instaladas ni pide permisos: lo que encuentra lo aplica la persona, más tarde. Si no lo
# logra, lo deja dicho ahí sin cambiar lo que ya se sabía, y la búsqueda de versiones sigue igual. No imprime nada.
get_lists_manifest() {
  local saved=$REASON commit='' reason
  local -a sizes
  if run git -C "$CLONE" rev-parse --verify --quiet "$MAIN" && [[ $(<"$WORK/output") =~ '^[0-9a-f]{40}$' ]]; then
    commit=$(<"$WORK/output")  # de dónde sale el manifiesto, para la ventana
  fi
  if ! run git -C "$CLONE" show "${MAIN}:src/repos/data/lists.json"; then
    REASON=$saved
    lists_failed read
    return 0
  fi
  REASON=$saved
  if ! zstat -A sizes +size -- "$WORK/output" || (( sizes[1] > MAX_LISTS_MANIFEST )); then
    lists_failed read
    return 0
  fi
  if ! mv "$WORK/output" "$WORK/lists.json"; then
    lists_failed read
    return 0
  fi
  if ! reason=$(lists_state check "$DATA" "$WORK/lists.json" "$ROOT_DIR" ${commit:+"$commit"} 2>&1); then
    lists_failed "${reason:-other}"
  fi
  return 0
}

# latest_tag: deja en TAG la etiqueta vX.Y.Z más nueva, y en RELEASE su commit. TAG queda vacía si no hay ninguna.
# Falla como `get`; no confunde una etiqueta de otra forma con una versión.
latest_tag() {
  local tag
  TAG= RELEASE=
  run git -C "$CLONE" for-each-ref --sort=-version:refname --format='%(refname:lstrip=3)' $TAGS || {
    explain other; return 1
  }
  for tag in ${(f)"$(<"$WORK/output")"}; do
    [[ $tag =~ '^v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$' ]] || continue
    TAG=$tag RELEASE=refs/mac-code-guard/tags/$tag
    return 0
  done
}

# search: deja en $WORK el VERSION y el CHANGELOG.md de la última etiqueta vX.Y.Z publicada. Si no puede, sale con 1 y
# deja en REASON por qué. Lo que cambie en main sin una etiqueta nueva no se anuncia.
search() {
  DEADLINE=$(( EPOCHREALTIME + LIMIT )) REASON=
  open_clone || return 1
  if ! fetch; then
    [[ $REASON == locked ]] || return 1
    pause $LOCK_WAIT  # otra búsqueda, o un «git pull» de la persona
    REASON=
    fetch || return 1
  fi
  get_lists_manifest
  latest_tag || return 1
  [[ -n $TAG ]] || { REASON=release; return 1 }

  local result=0
  get VERSION $MAX_VERSION || result=$?
  (( result != 1 )) || { REASON=version; return 1 }
  (( result )) || get CHANGELOG.md $MAX_CHANGELOG || result=$?
  (( result != 2 )) || { explain other; return 1 }
  [[ ${$(<"$WORK/VERSION")//[[:space:]]/} == ${TAG#v} ]] || { REASON=version; return 1 }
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
