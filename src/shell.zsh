# Lo carga ~/.zshrc en cada Terminal: el comando mac-code-guard y la protección de npm, pnpm, bun y yarn.

MAC_CODE_GUARD=${${(%):-%x}:A:h}  # la carpeta de este archivo

# El comando corre con un entorno limpio, como el de la vigilancia: las variables de la Terminal no cambian lo que se
# revisa. La ruta va escrita adentro porque un agente de programación empieza con una copia de las funciones de la
# persona, sin sus variables. Si el programa ya no está, sale con 5, como cuando algo no se pudo revisar.
function {
  'emulate' -L zsh  # entre comillas: la persona puede tener un alias
  'setopt' no_aliases
  local name
  for name in mac-code-guard mcg; do
    functions[$name]="if [[ -r $1 ]]; then "\
"/usr/bin/env -i HOME=\"\$HOME\" USER=\"\${USER-}\" TMPDIR=\"\${TMPDIR:-/tmp}\" LANG=es_ES.UTF-8 /bin/zsh -f $1 \"\$@\"; "\
"else print -ru2 -- 'No se encontró mac-code-guard: se desinstaló o le falta una parte. Si lo quieres, vuelve a "\
"instalarlo.'; return 5; fi"
  done
} "${(qq)MAC_CODE_GUARD}/mac-code-guard.zsh"

if [[ -r $MAC_CODE_GUARD/npm-guard/npm-guard.zsh ]]; then
  source "$MAC_CODE_GUARD/npm-guard/npm-guard.zsh"
fi

if [[ -r $MAC_CODE_GUARD/clone-guard.zsh ]]; then
  source "$MAC_CODE_GUARD/clone-guard.zsh"
fi
