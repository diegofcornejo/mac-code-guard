#!/bin/zsh -f
# El paso de administrador para desinstalar. Se corre después de uninstall.zsh, que muestra esta orden:
#
#   sudo -k /bin/zsh -f '/Library/Application Support/MacCodeGuard/install/uninstall-root.zsh'
#
# Quita el bloqueo de /etc/hosts, los tres agentes de arranque, la carpeta instalada y lo que haya dejado una instalación
# que se cortó. No toca nada más, y no sigue enlaces. Correrlo otra vez, o con media instalación, también sirve.
#
# Se corre la copia instalada, porque solo root pudo cambiarla. Si está dañada, la del clon hace lo mismo.
#
# Sale con:
#   0  no queda nada
#   1  no se quitó nada, o algo no se pudo quitar. Dice qué
#   2  la orden está mal escrita
#   3  no queda nada en el disco, pero la vigilancia o el ícono siguen abiertos hasta que se cierre la sesión

HERE=${0:A:h}
if ! source "$HERE/install-root.zsh" 2>/dev/null; then
  print -ru2 -- 'No se quitó nada: a mac-code-guard le falta una parte. Corre el uninstall-root.zsh del clon.'
  exit 1
fi

NOTHING='No se quitó nada'
SCRATCH=$ROOT_DIR.uninstall  # own_list.py también borra una lista. La de verdad se va con la carpeta

# clear_hosts: deja /etc/hosts como si nunca se hubiera instalado. Sin nada nuestro ahí, no hace falta ni Python.
clear_hosts() {
  local said lib=$HERE/../lib
  /usr/bin/grep -qF '# mac-code-guard' "$HOSTS" 2>/dev/null
  (( $? != 1 )) && [[ -e $HOSTS || -L $HOSTS ]] || return 0
  [[ -d $lib ]] || lib=$HERE/../src/lib
  find_python
  said=$(own_list "$lib" clear "$SCRATCH")
  (( $? == 0 )) || fail "el bloqueo de dominios de /etc/hosts sigue ahí. ${said:-Falta una parte de mac-code-guard: \
corre el uninstall-root.zsh del clon.}"
}

uninstall_everything() {
  if (( $# )); then
    print -ru2 -- 'Uso: sudo -k /bin/zsh -f uninstall-root.zsh, con su ruta completa y sin opciones.'
    exit 2
  fi
  only_admin
  trap '' PIPE
  without_keys remove_everything  # a medias sería peor
}

remove_everything() {
  local -a ours=("$PLISTS/$ID."${^AGENTS}.plist{,.new} "$NEXT" "$ROOT_DIR" "$SCRATCH.lock") left
  local item
  must trusted_folders
  require_ours "$SCRATCH" "$SCRATCH.lock"
  take_turn
  trap '/bin/rm -f -- "$LOCK" "$SCRATCH.lock"' EXIT

  clear_hosts
  /bin/rm -rf -- "${ours[@]}"
  for item in "${ours[@]}"; do
    [[ ! -e $item && ! -L $item ]] || left+=("$item")
  done
  if (( $#left )); then
    print -ru2 -- "No se pudo quitar: «${(j:», «:)left}». El bloqueo de dominios de /etc/hosts ya no está."
    exit 1
  fi
  print -r -- 'Listo: ya no están el bloqueo de dominios de /etc/hosts, los agentes de arranque ni la carpeta instalada.'
  if /bin/ps -axo comm= | /usr/bin/grep -qF -- "$ROOT_DIR/"; then
    print -r -- 'Alguien en esta Mac todavía tiene abierta la vigilancia o su ícono. Se cierran al salir de su sesión.'
    exit 3
  fi
  exit 0
}

uninstall_everything "$@"
