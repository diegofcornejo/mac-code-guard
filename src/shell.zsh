# Lo carga ~/.zshrc en cada Terminal: el comando mac-code-guard (y su forma corta mcg) con la protección de npm, pnpm, bun y yarn.

MAC_CODE_GUARD=${${(%):-%x}:A:h}  # la carpeta de este archivo

# El comando corre con un entorno limpio, como el de la vigilancia: las variables de la Terminal no cambian lo que se
# revisa. La ruta va escrita adentro porque un agente de programación empieza con una copia de las funciones de la
# persona, sin sus variables. Si el programa ya no está, sale con 5, como cuando algo no se pudo revisar.
# `npm-guard` es un subcomando: se carga en la Terminal de la persona, con sus variables y su PATH.
function {
  'emulate' -L zsh  # entre comillas: la persona puede tener un alias
  'setopt' no_aliases
  # Los alias ya se expanden al leer este bloque, antes de ejecutar no_aliases.
  'local' _mcg_name file=${(qq)MAC_CODE_GUARD}/mac-code-guard.zsh
  'local' npm_guard=${(qq)MAC_CODE_GUARD}/npm-guard/npm-guard.zsh
  # Con csh_junkie_quotes las comillas no pueden cruzar un salto de línea.
  'local' display='local -a _mcg_display=(); if [[ ${1-} == --analyze-repo ]]; then '
  display+='if (( ${+NO_COLOR} )); then _mcg_display+=(NO_COLOR=1); fi; '
  display+='if [[ ${funcstack[2]-} == _clone_guard_analyze ]]; then _mcg_display+=(MACGUARD_QUIET_INSTALL_NOTICE=1); '
  display+='if [[ ${MACGUARD_QUIET_ENGINE-} == 1 ]]; then _mcg_display+=(MACGUARD_QUIET_ENGINE=1); fi; fi; fi;'
  for _mcg_name in mac-code-guard mcg; do
    functions[$_mcg_name]="if [[ \${1-} == npm-guard ]]; then shift; if [[ -z \${_npm_guard_folder-} ]] || (( ! \${+functions[_npm_guard_order]} )); then [[ ! -r $npm_guard ]] || source $npm_guard; fi; if (( \${+functions[_npm_guard_order]} )); then _npm_guard_order npm-guard \"\$@\"; else print -ru2 -- 'No se encontró npm-guard: se desinstaló o le falta una parte. Si lo quieres, vuelve a instalarlo.'; return 5; fi; elif [[ -r $file ]]; then $display /usr/bin/env -i HOME=\"\$HOME\" USER=\"\${USER-}\" TMPDIR=\"\${TMPDIR:-/tmp}\" LANG=es_ES.UTF-8 \"\${_mcg_display[@]}\" /bin/zsh -f $file \"\$@\"; else print -ru2 -- 'No se encontró mac-code-guard: se desinstaló o le falta una parte. Si lo quieres, vuelve a instalarlo.'; return 5; fi"
  done
}

if [[ -r $MAC_CODE_GUARD/npm-guard/npm-guard.zsh ]]; then
  source "$MAC_CODE_GUARD/npm-guard/npm-guard.zsh"
fi

if [[ -r $MAC_CODE_GUARD/clone-guard.zsh ]]; then
  source "$MAC_CODE_GUARD/clone-guard.zsh"
fi
