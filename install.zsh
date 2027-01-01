#!/bin/zsh -f
# Instala mac-code-guard de principio a fin, o lo actualiza si ya está. Lo corre la persona, en su Terminal:
#
#   zsh install.zsh
#
# No instala nada por su cuenta: corre en orden los programas de install/, los mismos del paso a paso, y se detiene en cuanto
# uno dice que no. Muestra una línea por cada paso que sale bien, y todo lo que dijo el que no.
# Con una alerta nunca llega a pedir la contraseña, que recibe sudo y nunca pasa por aquí.
# Lo que la persona tiene que confirmar lo confirma ella, en la ventana que se abre al final.
#
# Sale con:
#   0    quedó instalado
#   1    algo no salió bien. Dice qué hacer, y si cambió algo
#   2    la orden está mal escrita, o no la corre una persona en su Terminal. No cambió nada
#   3    hay una alerta
#   130  la persona apretó Ctrl+C. Dice si cambió algo

CLONE=${0:A:h}
# MACGUARD_TEST_ROOT elige qué `sudo` recibe la contraseña, y otro programa la pudo dejar en la Terminal: solo vale en la Mac
# simulada de las pruebas, con el clon justo ahí.
[[ $CLONE == ${${MACGUARD_TEST_ROOT-}:A}/home/clon ]] || unset MACGUARD_TEST_ROOT
THEIR_PATH=$PATH THEIR_LOCALE=${LC_ALL-}  # common.zsh los cambia
source "$CLONE/install/shared.zsh" || exit 1

AGENT_GUIDE=docs/instalacion-con-agente.md
PROGRAM=$CLONE/install.zsh
AGAIN="zsh ${(qq)PROGRAM}"
PENDING=()  # lo que se dice al final

# how_it_is: después de detenerse, si cambió algo. Tiene que ser cierto siempre.
how_it_is() {
  if (( CHANGED )); then
    print -r -- "Quedó a medias. Para terminar, corre otra vez: $AGAIN"
  elif [[ -e $ROOT_DIR/VERSION ]]; then
    print -r -- "No se instaló nada: sigue lo que ya tenías. Para empezar otra vez: $AGAIN"
  else
    print -r -- "No se instaló nada. Para empezar otra vez: $AGAIN"
  fi
}
# stop_here CÓDIGO [TEXTO]
stop_here() {
  [[ -z ${2-} ]] || print -r -- "$2"
  how_it_is
  exit $1
}

# step PROGRAMA ARGUMENTO…: lo corre como si la persona lo pegara en su Terminal: setup-user.zsh busca con su PATH qué npm, pnpm y
# bun tiene. Deja lo que dice en SAID, también sus errores, y sale con su código.
step() {
  SAID=$(
    PATH=$THEIR_PATH
    if [[ -n $THEIR_LOCALE ]]; then LC_ALL=$THEIR_LOCALE; else unset LC_ALL; fi
    exec /bin/zsh -f "$@" 2>&1 < /dev/null
  )
}
# without PATRÓN…: las líneas de SAID que no son así, sin las vacías.
without() {
  local pattern
  local -a lines=(${(f)SAID})
  for pattern in "$@"; do lines=(${lines:#${~pattern}}); done
  (( ! $#lines )) || print -rl -- "${lines[@]}"
}
# keep_notes: de lo que dijo un paso que salió bien, las notas que no son de siempre quedan para el final.
keep_notes() {
  local line
  local -a usual=("Nota: $NOT_FINISHED" "Nota: $NO_PERMISSION_OFF" "${PENDING[@]}")
  for line in ${(M)${(f)SAID}:#Nota: *}; do
    [[ $line == 'Nota: las Terminales '* ]] || (( ${usual[(Ie)$line]} )) || PENDING+=("$line")
  done
}
show_pending() { (( ! $#PENDING )) || print -rl -- '' 'Queda pendiente:' "${PENDING[@]}"; }

# stop_at_alert: ya está instalado, y hay una alerta.
stop_at_alert() {
  show_pending
  print -r -- "
La versión $(<"$ROOT_DIR/VERSION") ya quedó instalada. $ALERT_HELP"
  exit 3
}

check_mac() {
  local address
  local -a origins
  integer code=0
  step "$CLONE/install/check-prereqs.zsh" --clone "$CLONE" || code=$?
  if (( code != 0 && code != 3 )); then
    without 'Bien: *'
    stop_here 1
  fi
  origins=(${(M)${(f)SAID}:#Nota: viene de *})
  address=${${(L)origins[1]-}#nota: viene de }
  address=${${address%/}%.git}
  (( $#origins == 1 && ${ADDRESSES[(Ie)$address]} )) ||
    stop_here 1 "Este clon no viene de $ADDRESSES[1], así que no se sabe qué instalaría. Clona ese y corre el suyo."
  if (( code )); then
    without 'Bien: *' 'Nota: viene de *'
    print -rn -- '¿Seguir así? [s/N] '
    IFS= read -r REPLY || { print; REPLY= }
    is_yes "$REPLY" || stop_here 1
  fi
  done_with 'Esta Mac tiene lo que hace falta.'
}

build() {
  print -r -- 'Compilando. Tarda cerca de un minuto…'
  step "$CLONE/install/build.zsh" || stop_here 1 "$SAID"
  done_with 'Compiló.'
}

install_it() {
  integer code=0
  (( ! IS_INSTALLED )) || no_alerts || stop_here 3  # compilar tarda: algo pudo aparecer
  trap '' HUP  # desde aquí, cerrar la ventana no la deja a medias
  as_admin || code=$?
  (( ! STOPPED )) || { print; stop_here 130 }
  (( code == 0 )) && [[ $(<"$ROOT_DIR/VERSION") == "$(<"$CLONE/VERSION")" ]] 2>/dev/null || stop_here 1
  done_with "Quedó instalada la versión $(<"$ROOT_DIR/VERSION")."
}

# protect: una protección que falta no detiene la instalación. Se dice al final, que es donde se lee.
protect() {
  integer code=0
  step "$CLONE/install/setup-user.zsh" --clone "$CLONE" || code=$?
  [[ $SAID == *'Cómo quedó:'* ]] || stop_here 1 "$SAID"
  PENDING+=(${${(f)${SAID##*Cómo quedó:}}:#*: listo*})
  RESULT=$code
  SAID=${SAID%%Cómo quedó:*}
  without '*: ya tenía todo.'
  (( code || $#PENDING )) || done_with 'npm, pnpm, bun, yarn y la Terminal quedaron protegidos.'
}

start() {
  print -r -- 'Arrancando la vigilancia…'
  step "$CLONE/install/start.zsh" || { without 'Bien: *' "Nota: ${(b)NOT_FINISHED}"; stop_here 1 }
  done_with 'La vigilancia está encendida.'
  keep_notes
}

verify() {
  step "$CLONE/install/verify.zsh" "$@" || { without 'Bien: *' "Nota: ${(b)NOT_FINISHED}"; stop_here 1 }
  keep_notes
}

# open_window: la app solo la abre launchd. Se le deja un pedido, y ella abre su ventana.
open_window() {
  "$PYTHON" -I -B "$CODE/lib/store.py" "$DATA" write request-show-window < /dev/null > /dev/null 2>&1
}

(( ! $# )) || quit 2 'Uso: zsh install.zsh. No lleva opciones.'
[[ -t 0 && -t 1 ]] ||
  quit 2 "No cambió nada: esto lo corre una persona, en su Terminal. Si eres un agente, sigue $AGENT_GUIDE."
is_admin || quit 1 "No cambió nada: tu usuario no es administrador de esta Mac, y un paso lo necesita. En $AGENT_GUIDE está cómo instalar con la ayuda de alguien que lo sea."
trap 'print; stop_here 130' INT

IS_INSTALLED=0
[[ ! -e $ROOT_DIR/VERSION ]] || IS_INSTALLED=1
IS_UPDATE=0  # además, la persona ya terminó de instalarlo
(( ! IS_INSTALLED )) || ! is_finished || IS_UPDATE=1

# Sin Python no se puede preguntar. Entonces lo dice check-prereqs.zsh.
[[ $IS_INSTALLED == 0 || ! -x $PYTHON ]] || no_alerts || stop_here 3
check_mac
(( IS_UPDATE )) && is_watching || no_malware "$CLONE/src/mac-code-guard.zsh" || stop_here $?
build
install_it
protect
start

code=0
if (( IS_UPDATE )); then
  step "$ROOT_DIR/mac-code-guard.zsh" --finish-install || code=$?
  (( code != 3 )) || { print -r -- "$SAID"; stop_at_alert }
  (( ! code )) || PENDING+=("$SAID")
  verify
else
  verify --not-finished
fi
no_alerts || stop_at_alert  # la vigilancia ya miró, y es lo primero
done_with 'Todo está en su lugar.'
show_pending

if (( ! IS_UPDATE )); then
  open_window
  print -r -- "
Falta un paso, y es tuyo: en la ventana que se abre, confirma los avisos, si hay, y pulsa «Terminar la instalación». Si no se
abre, haz clic en el candado de la barra de menú y elige «Ver qué falta…».
Abre una Terminal nueva: las que ya estaban abiertas siguen sin las protecciones."
elif (( code )); then
  open_window
  print -r -- "
La versión $(<"$ROOT_DIR/VERSION") ya quedó instalada. Cuando resuelvas lo de arriba, corre en una Terminal nueva:
mac-code-guard --finish-install"
  exit 1
else
  print -r -- "
Listo: mac-code-guard está en la versión $(<"$ROOT_DIR/VERSION"). Abre una Terminal nueva para usarla."
fi
exit RESULT
