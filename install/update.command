#!/bin/zsh -f
# Instala la versión nueva en la Terminal. Es lo que abre el botón «Instalar…» de la ventana, con la Terminal de Apple: por eso
# termina en .command y se puede ejecutar. Ahí sudo acepta la huella, si la persona la activó.
#
# Lo que descarga, compila y termina es repos/update_install.py, igual que cuando lo hace la ventana. Aquí solo va el orden, y
# cuándo detenerse: con una alerta sin resolver nunca llega a pedir la contraseña, que recibe sudo y nunca pasa por aquí.
#
# El paso de administrador reemplaza esta carpeta mientras corre. Por eso todo va en una función, que zsh ya leyó completa, y
# lo que corre después es lo de la versión nueva.
#
# Sale con:
#   0    quedó actualizado
#   1    algo no salió bien. Dice qué hacer, y si cambió algo
#   2    no la corre una persona en su Terminal. No cambió nada
#   3    hay una alerta sin resolver
#   130  la persona apretó Ctrl+C. Dice si cambió algo

source "${0:A:h}/shared.zsh" || exit 1

# ask_step ORDEN VERSIÓN: corre esa parte de update_install.py. Muestra lo que dice para la persona, y falla si no salió bien o
# si no se entiende la respuesta.
ask_step() {
  local said
  said=$("$PYTHON" -I -B "$CODE/repos/update_install.py" "$@" 2>/dev/null < /dev/null)
  print -rn -- "$said" | "$PYTHON" -I -B -c '
import json, sys
sys.path.insert(0, sys.argv[1])
from events import visible
try:
    answer = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    is_done, message = answer["ok"] is True, answer.get("message", "")
    if sys.argv[2] == "prepare":
        is_done = is_done and isinstance(answer["stage"], str)
except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
    is_done, message = False, "No se entendió la respuesta de update_install.py."
if isinstance(message, str) and message:
    sys.stdout.buffer.write((visible(message) + "\n").encode("utf-8", "replace"))
sys.exit(not is_done)' "$CODE/lib" "$1" 2>/dev/null
}

# how_it_is: después de detenerse, si cambió algo. Con la versión nueva ya puesta, la ventana no ofrece instalarla otra vez.
how_it_is() {
  if (( CHANGED )); then
    print -r -- "Quedó a medias: ya está la $NEW, pero falta terminar. Corre esto: $(finish_by_hand)"
  else
    print -r -- "No se instaló nada: sigue la $OLD. Para empezar otra vez, pulsa «Instalar…» en la ventana."
  fi
}
# finish_by_hand: la orden que termina una actualización que se cortó.
finish_by_hand() {
  local program
  program=$("$PYTHON" -I -B "$CODE/lib/updates.py" "$DATA" clone 2>/dev/null) || program='CARPETA DEL CLON'
  program+=/install.zsh
  print -r -- "zsh ${(qq)program}"
}
stop_here() {
  how_it_is
  exit $1
}

# wait_to_be_read: la Terminal termina la sesión con este archivo y, según sus ajustes, también cierra la ventana.
wait_to_be_read() {
  trap : INT
  while read -rs -t 0 -k 1; do :; done 2>/dev/null  # lo que se apretó mientras esperaba no cuenta: cerraría sin que lo lea
  print -rn -- $'\nAprieta Intro para terminar: '
  IFS= read -r
}

update() {
  integer code=0
  OLD= NEW=
  [[ -t 0 && -t 1 ]] || quit 2 'No cambió nada: esto lo corre una persona, en su Terminal.'
  trap 'code=$?; wait_to_be_read; exit $code' EXIT
  [[ -x $PYTHON ]] || quit 1 'Faltan las Command Line Tools de Apple. Instálalas con «xcode-select --install» y empieza otra vez.'
  OLD=$(<"$ROOT_DIR/VERSION")
  if ! NEW=$("$PYTHON" -I -B "$CODE/lib/updates.py" "$DATA" newest 2>/dev/null); then
    print -r -- "No hay una versión nueva que instalar: tienes la $OLD. Para buscar otra vez, usa «Buscar ahora» en «Ajustes»."
    print -r -- "Si una actualización se cortó, termínala con esto: $(finish_by_hand)"
    exit 1
  fi
  is_admin || quit 1 'No cambió nada: tu usuario no es administrador de esta Mac. Pulsa «Instalar…» en la ventana: ahí puede poner su contraseña alguien que lo sea.'
  trap 'print; stop_here 130' INT

  print -r -- "Vas a actualizar mac-code-guard de la versión $OLD a la $NEW."
  no_alerts || stop_here 3
  is_watching || no_malware "$ROOT_DIR/mac-code-guard.zsh" || stop_here $?
  print -r -- 'Descargando y compilando. Tarda cerca de un minuto…'
  ask_step prepare "$NEW" || stop_here 1
  done_with 'Se descargó y compiló.'
  no_alerts || stop_here 3  # compilar tarda: algo pudo aparecer

  trap '' HUP  # desde aquí, cerrar la ventana no la deja a medias: termina sola
  as_admin || code=$?
  (( ! STOPPED )) || { print; stop_here 130 }
  (( ! code )) || stop_here 1
  done_with "Quedó instalada la versión $NEW."
  print -r -- 'Arrancando la versión nueva. Tarda cerca de un minuto…'
  ask_step finish "$NEW" || stop_here 1
  print -r -- 'Abre una Terminal nueva para usarla.'
  exit 0
}

update
